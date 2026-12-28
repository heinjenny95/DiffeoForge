"""Theme-aware PCA previews, keeping the white gallery exports intact."""

import hashlib
from functools import lru_cache
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage, QPalette


@lru_cache(maxsize=24)
def _ink_ramp(paper: int, ink: int, source_green: int):
    """Recreate the original antialias coverage between white and a known ink."""
    coverage = np.clip((255 - np.arange(256)) / (255 - source_green), 0, 1)
    colors = np.full(256, 0xFF000000, dtype=np.uint32)
    for shift in (16, 8, 0):
        start, end = (paper >> shift) & 255, (ink >> shift) & 255
        colors |= np.rint(start + coverage * (end - start)).astype(np.uint32) << shift
    return colors


def _shape_header(header, paper, ink):
    # pca_shape_plate.shape_plate uses three inks for text, observations and
    # out-of-range markers. Retain the distinction, including antialiased edges.
    red, green, blue = (header >> 16) & 255, (header >> 8) & 255, header & 255
    warning = red > green
    observed = (green > blue) & (green > red)
    axis = header == 0xFFCCD9DD
    header[:] = _ink_ramp(paper, ink, 60)[green]
    header[warning] = _ink_ramp(paper, 0xFFFFB381, 70)[green[warning]]
    header[observed] = _ink_ramp(paper, 0xFF72D8C6, 117)[green[observed]]
    header[axis] = 0xFF777D87


def plate_coverage(path, records):
    """Only read a coverage mask bound to this gallery's verified inventory."""
    path = Path(path)
    relative = f"plate-coverage/{path.name}"
    record = (records or {}).get(relative)
    if not record:
        return None  # Older caches have flattened plates only.
    raw = (path.parents[2] / relative).read_bytes()
    if len(raw) != record["bytes"] or hashlib.sha256(raw).hexdigest() != record["sha256"]:
        raise ValueError("Saved plate coverage changed since verification")
    mask = QImage.fromData(raw, "PNG")
    if mask.isNull():
        raise ValueError("Saved plate coverage could not be decoded")
    return mask.convertToFormat(QImage.Format.Format_Grayscale8)


def _pixels(image):
    return np.ndarray(
        (image.height(), image.width()), dtype=np.uint32, buffer=image.bits(),
        strides=(image.bytesPerLine(), 4),
    )


def mesh_thumbnail(image):
    """Undo old VTK white-matted RGBA fringes before scaling a score glyph."""
    if not image.hasAlphaChannel() or image.pixel(0, 0) != 0x00FFFFFF:
        return image
    result = image.convertToFormat(QImage.Format.Format_ARGB32)
    pixels = _pixels(result)
    alpha = pixels >> 24
    edge = (alpha > 0) & (alpha < 255)
    pixels[alpha == 0] = 0
    _unmatte(pixels, edge, alpha[edge])
    return result


def _unmatte(pixels, edge, alpha):
    """Original RGB = coverage * colour + (1 - coverage) * white."""
    samples = pixels[edge]
    restored = alpha.astype(np.uint32) << 24
    for shift in (16, 8, 0):
        limited = ((samples >> shift) & 255).astype(np.int32) + alpha.astype(np.int32) - 255
        colour = np.clip(np.rint(limited * 255 / alpha), 0, 255)
        restored |= colour.astype(np.uint32) << shift
    pixels[edge] = restored


def _legacy_edges(pixels, background, width=1):
    """Estimate white coverage just on boundaries of flattened frames.

    The most saturated local sample estimates the foreground. Operate on
    neighbours of paper, including holes, never on a whole colormap.
    """
    boundary = np.zeros_like(background)
    for d in range(1, width + 1):
        boundary[d:] |= background[:-d]
        boundary[:-d] |= background[d:]
        boundary[:, d:] |= background[:, :-d]
        boundary[:, :-d] |= background[:, d:]
    y, x = np.nonzero(boundary & ~background)
    if not len(y):
        return
    samples = pixels[y, x]

    def density(values):
        return 255 - np.minimum(np.minimum((values >> 16) & 255, (values >> 8) & 255),
                                values & 255)

    shade = density(samples)
    strongest = shade.copy()
    for dy, dx in ((width, 0), (-width, 0), (0, width), (0, -width)):
        neighbour = pixels[(y + dy).clip(0, pixels.shape[0] - 1),
                           (x + dx).clip(0, pixels.shape[1] - 1)]
        np.maximum(strongest, density(neighbour), out=strongest)
    # Keep fully saturated surfaces and ordinary shading changes unchanged.
    blend = (shade > 0) & (shade * 4 < strongest * 3)
    if width == 2:
        # All six-view movies use viridis. Chroma subsampling produces
        # two-pixel neutral flecks that lack a full foreground neighbour.
        blend |= (shade > 0) & (shade < 72)
        strongest = np.maximum(strongest, 155)
    blend &= (samples >> 24) == 255
    opacity = np.rint(255 * shade[blend] / strongest[blend])
    _unmatte(pixels, (y[blend], x[blend]), opacity)


def themed_plate(image: QImage, palette: QPalette, *, kind: str, coverage=None) -> QImage:
    """Use the original, unscaled gallery frame. Never invert heatmap colors."""
    base = palette.base().color()
    if image.isNull() or (base.lightnessF() >= 0.5 and coverage is None):
        return image
    paper = base.rgb()
    ink = palette.text().color().rgb()
    # Non-const bits() detaches a shared QImage, including decoded video frames.
    result = image.convertToFormat(QImage.Format.Format_ARGB32)
    pixels = _pixels(result)
    if kind == "movie":
        # H.264 compression turns flat white paper into a range of near-whites.
        background = (pixels & 0x00F0F0F0) == 0x00F0F0F0
    else:
        background = pixels == 0xFFFFFFFF

    if coverage is not None:
        if coverage.size() != image.size():
            raise ValueError("Plate and coverage dimensions differ")
        alpha = np.ndarray(pixels.shape, np.uint8, buffer=coverage.constBits(),
                           strides=(coverage.bytesPerLine(), 1))
        edge = (alpha > 0) & (alpha < 255)
        _unmatte(pixels, edge, alpha[edge])
        # Preserve text or legends printed over a transparent part of a view.
        background &= alpha == 0
        if base.lightnessF() >= 0.5:
            pixels[background] = 0
            return result
    elif kind in {"map", "movie", "shape"}:
        # Exclude every title, caption and the scalar legend from matte removal.
        width = 2 if kind == "movie" else 1
        if kind == "shape":
            top = {590: 216, 440: 65}.get(result.height(), 0)
            _legacy_edges(pixels[top:], background[top:])
        elif pixels.shape == (840, 1260):
            for band in (slice(90, 424), slice(450, 800)):
                _legacy_edges(pixels[band], background[band], width)
        else:
            _legacy_edges(pixels, background, width)

    if kind == "shape" and pixels.shape in {(590, 1260), (440, 1260)}:
        height = 216 if result.height() == 590 else 65
        _shape_header(pixels[:height], paper, ink)
    elif kind in {"map", "movie"} and pixels.shape == (840, 1260):
        # pca_media.six_plate places captions in two rows of three views.
        # The color bar occupies y=800..811 and must keep the original scale.
        title = _ink_ramp(paper, ink, 60)
        caption = _ink_ramp(paper, ink, 89)
        pixels[:42] = title[(pixels[:42] >> 8) & 255]
        for band in (pixels[42:90], pixels[812:]):
            band[:] = caption[(band >> 8) & 255]
        for origin in (0, 420, 840):
            # The first mesh row can extend behind the second row's labels.
            # Only recolour caption pixels outside the saved mesh silhouette.
            region = np.s_[424:450, origin + 10:origin + 132]
            band = pixels[region]
            np.copyto(band, caption[(band >> 8) & 255],
                      where=True if coverage is None else alpha[region] == 0)
    pixels[background] = 0 if coverage is not None else paper
    return result
