"""Suggest separated surface discrepancies on one verified pair, without judging anatomy."""

import math

import numpy as np

from diffeoforge import pilot_regions
from diffeoforge.mesh_filter_worker import current_cancellation
from diffeoforge.reconstruction_feedback import topology_sha256
from diffeoforge.reference_fit_search import independent_surface_distances
from diffeoforge.regional_fit import mask
from diffeoforge.regional_material_patch import _check_cancelled, _free_neighbors

_COUNT = 12_288
_SEEDS = (20261216, 20261217)


def _samples(vertices, faces):
    """Stratify by triangle area, retaining face IDs for local support checks."""
    a, b, c = (vertices[faces[:, i]] for i in range(3))
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    cumulative = np.cumsum(areas)
    if not np.isfinite(cumulative[-1]) or cumulative[-1] <= 0:
        raise ValueError("Surface sampling needs finite positive area")
    points, indices = [], []
    for seed in _SEEDS:
        rng = np.random.default_rng(seed)
        positions = (np.arange(_COUNT) + rng.random(_COUNT)) / _COUNT
        # Rounding at the end of the CDF must not select a trailing zero-area face.
        upper = np.nextafter(cumulative[-1], 0.0)
        ids = np.searchsorted(
            cumulative, np.minimum(positions * cumulative[-1], upper), side="right"
        )
        u, w = rng.random((2, _COUNT, 1))
        u = np.sqrt(u)
        points.append((1 - u) * a[ids] + u * ((1 - w) * b[ids] + w * c[ids]))
        indices.append(ids)
    return points, indices


def _peaks(samples, errors, diagonal, tolerance):
    """Rank by the weaker repeat's typical high error, never by one extreme point."""
    points, indices = samples
    floor = max(tolerance, diagonal * 0.001)
    threshold = max(floor, float(np.median(errors)) + 0.25 * floor, float(np.quantile(errors, 0.9)))
    support = diagonal * 0.04
    remaining = np.where(errors[0] >= threshold, errors[0], -1.0)
    for _ in range(32):
        i = int(remaining.argmax())
        if remaining[i] < 0:
            break
        centre = points[0][i]
        high, severity = [], []
        for repeat, (xyz, ids, distance) in enumerate(zip(points, indices, errors, strict=True)):
            near = np.linalg.norm(xyz - centre, axis=1) <= support
            if repeat == 0:
                remaining[near] = -1.0
            hit = near & (distance >= threshold)
            if hit.sum() < max(6, near.sum() * 0.15):
                break
            high.append(np.unique(ids[hit]))
            severity.append(float(np.median(distance[hit])))
        if len(high) == 2:
            yield min(severity), centre, high, float(errors[0][i])


def _supported(faces, chosen, high, cancelled):
    """Require a connected patch in both repeats and reject single-vertex spikes."""
    patch = faces[chosen]
    neighbors = _free_neighbors(patch, np.arange(len(patch)), cancelled)
    hits = np.asarray([np.isin(chosen, ids) for ids in high])
    visited = set()
    for start in np.flatnonzero(hits[0]):
        if start in visited:
            continue
        component = [int(start)]
        visited.add(start)
        for count, i in enumerate(component):
            if count % 1024 == 0:
                _check_cancelled(cancelled)
            for other in neighbors(i):
                if other not in visited:
                    visited.add(other)
                    component.append(other)
        seen = hits[:, component]
        if seen.sum(axis=1).min() < 3:
            continue
        triangles = patch[np.asarray(component)[seen.any(axis=0)]]
        if len(triangles) >= 5 and not any(
            np.all((triangles == vertex).any(axis=1)) for vertex in triangles[0]
        ):
            return True
    return False


def _area(mesh, selected):
    vertices, faces = mesh
    a, b, c = vertices[faces[selected]].transpose(1, 0, 2)
    return float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2)


def _material(row, face_ids, reconstruction_sha256, topology):
    return dict(row, reconstruction=dict(
        sha256=reconstruction_sha256, topology_sha256=topology, face_ids=face_ids.tolist()))


class BrushCoverageError(ValueError):
    """At least one red area lacks triangle centres on one of the two meshes."""


def bind_manual(original, reconstruction, brushes, *, source_sha256, reconstruction_sha256):
    """Translate reviewed brush locations to the detector's material representation.

    The saved edit remains immutable. Only location and radius are inputs to this
    experiment. Never infer a different radius or silently drop a difficult mark.
    """
    rows = pilot_regions.validate({"source": brushes}, {"source": source_sha256})["source"]
    meshes = [(np.asarray(m.vertices, float), np.asarray(m.triangles, int))
              for m in (original, reconstruction)]
    topology = topology_sha256(*meshes[1])
    centres = [v[f].mean(axis=1) for v, f in meshes]
    bound = []
    missing = {}
    for index, row in enumerate(rows):
        _check_cancelled(current_cancellation())
        if not pilot_regions.is_local_brush(row):
            raise ValueError("Matched correction requires red surface brushes only")
        ids = [np.flatnonzero(mask(points, [row])) for points in centres]
        if surface := pilot_regions.missing_brush_surface(len(ids[0]), len(ids[1])):
            missing[chr(65 + index)] = surface
            continue
        brush = dict(row, version=pilot_regions.EDIT_VERSION, purpose="problem", symptom="detail")
        material = _material(brush, ids[1], reconstruction_sha256, topology)
        if "reconstruction" in row and row["reconstruction"] != material["reconstruction"]:
            raise ValueError("The marked material changed. Review the saved reconstruction.")
        bound.append(material)
    if missing:
        raise BrushCoverageError("Each brush must cover both surfaces. "
                                 + pilot_regions.brush_warning(missing))
    return pilot_regions.validate({"source": bound}, {"source": source_sha256})["source"]


def detect(original, reconstruction, *, source_sha256, reconstruction_sha256, tolerance):
    """Return up to three editable suggestions in original mesh coordinates.

    Both directions use full triangle surfaces. The search samples are distinct
    from the independent regional QC samples. No detection is an approval.
    """
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("Surface detection needs a positive distance tolerance")
    cancelled = current_cancellation()
    _check_cancelled(cancelled)
    meshes = [
        (np.asarray(m.vertices, float), np.asarray(m.triangles, int))
        for m in (original, reconstruction)
    ]
    if any(len(f) < 5 for _, f in meshes):
        return []
    if any(
        v.ndim != 2
        or v.shape[1] != 3
        or not np.isfinite(v).all()
        or f.ndim != 2
        or f.shape[1] != 3
        or f.min() < 0
        or f.max() >= len(v)
        for v, f in meshes
    ):
        raise ValueError("Surface detection needs valid three-dimensional triangles")
    diagonal = float(np.linalg.norm(np.ptp(meshes[0][0], axis=0)))
    samples = [_samples(*mesh) for mesh in meshes]
    distances = independent_surface_distances([(samples[i][0], *meshes[1 - i]) for i in range(2)])
    peaks = [
        (score, i, centre, high, gap)
        for i in range(2)
        for score, centre, high, gap in _peaks(samples[i], distances[i], diagonal, tolerance)
    ]
    if not peaks:
        return []
    centres = [v[f].mean(axis=1) for v, f in meshes]
    topology = topology_sha256(*meshes[1])
    marks = []
    for score, side, centre, high, gap in sorted(peaks, key=lambda p: -p[0]):
        _check_cancelled(cancelled)
        # Cover the error plus a local margin on both meshes. Do not turn a
        # large mismatch into an arbitrary whole-specimen brush.
        radius = max(0.045 * diagonal, score + 0.025 * diagonal, gap + 0.02 * diagonal)
        if radius > 0.11 * diagonal or any(
            np.linalg.norm(centre - m["center"]) <= radius + m["radius"] for m in marks
        ):
            continue
        row = dict(
            version=pilot_regions.EDIT_VERSION,
            symptom="detail",
            purpose="problem",
            source_sha256=source_sha256,
            space="original_mesh_coordinates",
            center=centre.tolist(),
            radius=radius,
        )
        ids = [np.flatnonzero(mask(c, [row])) for c in centres]
        if min(map(len, ids)) < 5:
            continue
        # A sliver touching the brush is a poor material target even on a
        # dense grid. Compare surface area rather than triangle counts.
        areas = [_area(mesh, selection) for mesh, selection in zip(meshes, ids, strict=True)]
        if min(areas) <= 0.05 * max(areas) or not _supported(
            meshes[side][1], ids[side], high, cancelled
        ):
            continue
        marks.append(_material(row, ids[1], reconstruction_sha256, topology))
        if len(marks) == 3:
            break
    if not marks:
        return []
    return pilot_regions.validate({"source": marks}, {"source": source_sha256})["source"]
