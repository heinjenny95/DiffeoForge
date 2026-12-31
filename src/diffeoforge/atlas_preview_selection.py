"""Choose contrasting aligned specimens for display only, in native atlas order."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

import numpy as np

from diffeoforge.shape_descriptor import normalized_shape_matrix, surface_shape_descriptor

_TILES = 4
# Bound the optional shape pass before opening any staged surfaces. The descriptor
# sorts triangles per mesh, so limit both peak working memory and cumulative work.
_MAX_SUBJECTS = 128
_MAX_BYTES = 64 * 1024 * 1024
_MAX_CELLS = 1_000_000
_MAX_MESH_CELLS = 200_000


def _surface_shapes(subjects, read_geometry):
    if len(subjects) > _MAX_SUBJECTS:
        return None
    total_bytes = total_cells = 0
    for row in subjects:
        info = row.get("geometry")
        if not isinstance(info, Mapping):
            return None
        size, cells = info.get("bytes"), info.get("cells")
        if type(size) is not int or size <= 0 or type(cells) is not int:
            return None
        total_bytes += size
        total_cells += cells
        if not 0 < cells <= _MAX_MESH_CELLS or total_bytes > _MAX_BYTES or total_cells > _MAX_CELLS:
            return None

    try:
        descriptors = []
        for index, row in enumerate(subjects):
            vertices, faces = read_geometry(index)
            if len(faces) != row["geometry"]["cells"]:
                return None
            descriptors.append(surface_shape_descriptor(vertices, faces))
            del vertices, faces
        return normalized_shape_matrix(descriptors)
    except InterruptedError:
        raise
    except (OSError, ValueError, RuntimeError, IndexError, TypeError, ArithmeticError):
        # Compare everyone on the same basis. The caller still verifies each
        # selected surface independently before displaying it.
        return None


def _proportions(subjects):
    try:
        extents = np.asarray(
            [row["geometry"]["bounding_box_extents"] for row in subjects], dtype=float
        )
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if (
        extents.shape != (len(subjects), 3)
        or not np.isfinite(extents).all()
        or (extents < 0).any()
        or (np.count_nonzero(extents, axis=1) < 2).any()
    ):
        return None
    extents /= extents.max(axis=1, keepdims=True)
    return extents / np.linalg.norm(extents, axis=1, keepdims=True)


def select_subjects(
    subjects: Sequence[Mapping],
    read_geometry: Callable[[int], tuple],
) -> tuple[tuple[int, ...], str]:
    """Return display indices into the ordered subject rows and a tooltip.

    Start farthest from the cohort mean, then maximize distance to the nearest
    chosen specimen. Four passes suffice without a pairwise distance matrix.
    """
    count = len(subjects)
    if count <= _TILES:
        return tuple(range(count)), "All specimens"
    shapes = _surface_shapes(subjects, read_geometry)
    basis = "aligned surface shapes"
    if shapes is None:
        shapes = _proportions(subjects)
        basis = "bounding-box proportions"
    if shapes is None:
        return tuple(range(_TILES)), "First four in atlas order. Shape comparison unavailable."

    # Ignore roundoff from rescaling. Equal distances favor native order.
    from_mean = np.linalg.norm(shapes - shapes.mean(axis=0), axis=1).round(12)
    if not from_mean.any():
        return tuple(range(_TILES)), f"First four in atlas order. Matching {basis}."
    chosen = [int(np.argmax(from_mean))]
    nearest = np.full(count, np.inf)
    while len(chosen) < _TILES:
        separation = np.linalg.norm(shapes - shapes[chosen[-1]], axis=1)
        np.minimum(nearest, separation, out=nearest)
        nearest[chosen[-1]] = -np.inf
        chosen.append(int(np.argmax(nearest.round(12))))
    return tuple(sorted(chosen)), f"Approximate shape contrast based on {basis}, ignoring size."
