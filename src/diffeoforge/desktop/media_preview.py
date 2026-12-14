"""Dark presentation of the saved PCA plates, in memory only."""

from functools import lru_cache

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


def themed_plate(image: QImage, palette: QPalette, *, kind: str) -> QImage:
    """Use the original, unscaled gallery frame. Never invert heatmap colors."""
    base = palette.base().color()
    if image.isNull() or base.lightnessF() >= 0.5:
        return image
    paper = base.rgb()
    ink = palette.text().color().rgb()
    # Non-const bits() detaches a shared QImage, including decoded video frames.
    result = image.convertToFormat(QImage.Format.Format_ARGB32)
    pixels = np.ndarray(
        (result.height(), result.width()), dtype=np.uint32, buffer=result.bits(),
        strides=(result.bytesPerLine(), 4),
    )
    if kind == "movie":
        # H.264 compression turns flat white paper into a range of near-whites.
        background = (pixels & 0x00F0F0F0) == 0x00F0F0F0
    else:
        background = pixels == 0xFFFFFFFF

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
            band = pixels[424:450, origin + 10:origin + 132]
            band[:] = caption[(band >> 8) & 255]
    pixels[background] = paper
    return result
