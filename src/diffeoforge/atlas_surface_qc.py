"""Post-fit geometric screening on the full target and reconstruction surfaces.

Use the same inputs to the sampler and distance worker as the initial
Current/Varifold comparison. Preserve both directions and both replicates
without computing the pilot's additional regional and volume diagnostics.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Any

import numpy as np

from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import TriangleMesh, read_vtk_arrays_with_metadata
from diffeoforge.reference_attachment_comparison import SAMPLES
from diffeoforge.reference_fit_search import independent_surface_distances, surface_samples

LEGACY_VERSION = "atlas-point-to-surface-v1"
VERSION = "atlas-point-to-surface-v2"
SEEDS = (20261021, 20261022)
_PAIRS_PER_BATCH = 4


@dataclass(frozen=True)
class BoundSurface:
    """The staged, aligned surface or reconstruction bound by a run inventory."""

    path: Path
    sha256: str
    size: int

    @property
    def name(self) -> str:
        return self.path.name


_Surface = Path | str | TriangleMesh | BoundSurface


def definition(version: str = VERSION) -> dict[str, Any]:
    """Return fresh JSON metadata describing the statistic, separate from the flag rule."""
    if version not in (LEGACY_VERSION, VERSION):
        raise ValueError("Unsupported atlas surface distance version")
    return {
        "version": version,
        "method": "point-to-surface",
        "samples_per_repeat": SAMPLES,
        "repeats": len(SEEDS),
        "seeds": list(SEEDS),
        "sampling": (
            "Per surface, select triangles at equal-area stratum midpoints in face order. "
            "Sample uniformly within each selected triangle using barycentric coordinates "
            "and NumPy default_rng reset to the repeat seed on each surface."
        ),
        "distance": (
            "Unsigned Euclidean distance to the closest point on the complete opposing "
            "triangle surface, measured in mesh coordinates "
            + ("with MeshLab." if version == LEGACY_VERSION
               else "in Float64 with a bounding volume hierarchy.")
        ),
        "aggregation": (
            "Linear 95th percentile per direction and repeat. Each directed P95 is the "
            "maximum over repeats. Symmetric P95 is the larger directed P95."
        ),
        "normalization": (
            "100 times absolute symmetric P95 divided by the target mesh's axis-aligned "
            "bounding-box diagonal."
        ),
    }


def _arrays(surface: _Surface) -> tuple[np.ndarray, np.ndarray]:
    if isinstance(surface, TriangleMesh):
        vertices = np.asarray(surface.vertices, dtype=np.float64)
        faces = np.asarray(surface.triangles)
    else:
        # A previous stat/hash check may predate a long batch. Bind the bytes
        # used for both sampling and distance queries to the original record.
        bound = isinstance(surface, BoundSurface)
        path = surface.path if bound else surface
        metadata, vertices, faces = read_vtk_arrays_with_metadata(path)
        if bound and (metadata.sha256 != surface.sha256 or metadata.bytes != surface.size):
            raise ConfigurationError(f"Surface changed during geometry review: {path.name}")
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices)
            or not np.isfinite(vertices).all() or faces.ndim != 2 or faces.shape[1] != 3
            or not len(faces) or faces.dtype.kind not in "iu" or faces.min() < 0
            or faces.max() >= len(vertices) or faces.max() > np.iinfo(np.int32).max):
        raise ValueError("Surface QC requires finite vertices and valid triangle indices")
    return vertices, faces


def _samples(vertices, faces):
    return [surface_samples(vertices, faces, SAMPLES, seed=seed) for seed in SEEDS]


def _repeat_percentiles(forward, reverse):
    repeats = []
    for seed, first, second in zip(SEEDS, forward, reverse, strict=True):
        a = float(np.quantile(first, 0.95, method="linear"))
        b = float(np.quantile(second, 0.95, method="linear"))
        repeats.append(dict(seed=seed, target_to_reconstruction_p95=a,
                            reconstruction_to_target_p95=b, p95=max(a, b)))
    return repeats


def absolute_p95(forward, reverse) -> float:
    """Keep the two directions and both replicates separate through the quantile."""
    return max(r["p95"] for r in _repeat_percentiles(forward, reverse))


def _summarize(diagonal, forward, reverse):
    repeats = _repeat_percentiles(forward, reverse)
    p95 = max(r["p95"] for r in repeats)
    percent = 100.0 * (p95 / diagonal)
    if not np.isfinite(percent):
        raise ValueError("Nonfinite normalized surface distance")
    return {
        "p95": p95,
        "target_diagonal": diagonal,
        "p95_percent": percent,
        "target_to_reconstruction_p95": max(r["target_to_reconstruction_p95"] for r in repeats),
        "reconstruction_to_target_p95": max(r["reconstruction_to_target_p95"] for r in repeats),
        "repeats": repeats,
    }


def _queries(pairs, diagonals):
    # Yield arrays directly to the size-bounded worker. Do not retain the
    # original Python vertex/face tuples or accumulate a cohort in memory.
    for target, reconstruction in pairs:
        av, af = _arrays(target)
        diagonal = float(np.linalg.norm(np.ptp(av, axis=0)))
        if not np.isfinite(diagonal) or diagonal <= 0:
            raise ValueError("Target mesh requires a finite positive bounding-box diagonal")
        bv, bf = _arrays(reconstruction)
        diagonals.append(diagonal)
        yield _samples(av, af), bv, bf
        yield _samples(bv, bf), av, af
        del av, af, bv, bf


def surface_distance_samples(
    pairs: Iterable[tuple[_Surface, _Surface]], *, legacy: bool = False,
) -> Iterator[tuple[float, list[np.ndarray], list[np.ndarray]]]:
    """Measure pairs in input order. Each direction has its own full mesh and spatial index."""
    pending = iter(pairs)
    while True:
        diagonals: list[float] = []
        batch = islice(pending, _PAIRS_PER_BATCH)
        queries = _queries(batch, diagonals)
        distances = (independent_surface_distances(queries, legacy=True)
                     if legacy else independent_surface_distances(queries))
        if len(distances) != 2 * len(diagonals):
            raise ValueError("Incomplete bidirectional surface measurements")
        if not diagonals:
            return
        for index, diagonal in enumerate(diagonals):
            yield diagonal, distances[2 * index], distances[2 * index + 1]


def surface_qc_many(
    pairs: Iterable[tuple[_Surface, _Surface]], *, legacy: bool = False,
) -> Iterator[dict[str, Any]]:
    """Measure each pair using both directions of the same two replicate samples."""
    for diagonal, forward, reverse in surface_distance_samples(pairs, legacy=legacy):
        yield _summarize(diagonal, forward, reverse)


def surface_qc(target: _Surface, reconstruction: _Surface) -> dict[str, Any]:
    """Return absolute directed and symmetric P95, normalized P95 and per-repeat values."""
    return next(surface_qc_many([(target, reconstruction)]))
