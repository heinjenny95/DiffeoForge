"""Explicit, auditable size treatment for landmark-guided surface alignment."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from diffeoforge.mesh_scaling_contract import (
    DEFAULT_MESH_SCALING_MODE as DEFAULT_MESH_SCALING_MODE,
)
from diffeoforge.mesh_scaling_contract import (
    DEFAULT_TARGET_SIZE as DEFAULT_TARGET_SIZE,
)
from diffeoforge.mesh_scaling_contract import (
    MeshScalingMode as MeshScalingMode,
)
from diffeoforge.mesh_scaling_contract import (
    normalize_mesh_scaling_mode as normalize_mesh_scaling_mode,
)
from diffeoforge.mesh_scaling_contract import (
    scaling_mode_label as scaling_mode_label,
)
from diffeoforge.mesh_scaling_contract import (
    validate_target_size as validate_target_size,
)

# The first implementation used raw moments and had no marker in alignment settings.
MESH_SCALE_VERSION = "2"


@dataclass(frozen=True)
class MeshScaleMetrics:
    """Scale observations computed from one immutable triangular surface."""

    vertex_centroid_size: float
    area_weighted_rms_radius: float
    surface_area: float
    area_weighted_centroid: tuple[float, float, float]

    def __post_init__(self) -> None:
        values = (
            self.vertex_centroid_size,
            self.area_weighted_rms_radius,
            self.surface_area,
            *self.area_weighted_centroid,
        )
        if not all(math.isfinite(float(value)) for value in values):
            raise ValueError("mesh scale metrics must be finite")
        if self.vertex_centroid_size <= 0:
            raise ValueError("vertex centroid size must be greater than zero")
        if self.area_weighted_rms_radius <= 0 or self.surface_area <= 0:
            raise ValueError("surface scale metrics must be greater than zero")

    def as_manifest(self) -> dict[str, object]:
        return {
            "vertex_centroid_size": self.vertex_centroid_size,
            "area_weighted_rms_radius": self.area_weighted_rms_radius,
            "surface_area": self.surface_area,
            "area_weighted_centroid": list(self.area_weighted_centroid),
        }


def mesh_scale_metrics(
    vertices: Sequence[Sequence[float]] | np.ndarray,
    triangles: Sequence[Sequence[int]] | np.ndarray,
) -> MeshScaleMetrics:
    """Compute vertex-PAMS and tessellation-invariant surface scale measures.

    ``vertex_centroid_size`` reproduces the centroid-size definition commonly
    applied to a mesh vertex matrix. It depends on sampling density. The
    area-weighted RMS radius integrates first and second moments over every
    triangle, so subdivision of an unchanged piecewise-linear surface does not
    change the result apart from floating-point roundoff.
    """

    points = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(triangles, dtype=np.int64)
    if points.ndim != 2 or points.shape[1] != 3 or points.shape[0] < 3:
        raise ValueError("vertices must have shape (n, 3) with at least three rows")
    if faces.ndim != 2 or faces.shape[1] != 3 or faces.shape[0] < 1:
        raise ValueError("triangles must have shape (m, 3) with at least one row")
    if not bool(np.isfinite(points).all()):
        raise ValueError("vertices must contain only finite values")
    if int(faces.min()) < 0 or int(faces.max()) >= points.shape[0]:
        raise ValueError("triangles contain an out-of-range vertex index")

    # Work in a local frame. Scaling by a power of two keeps products in
    # range without rounding the coordinates of a collinear triangle.
    def local_unit(*coordinates: np.ndarray) -> float:
        extent = max(float(np.max(np.abs(values))) for values in coordinates)
        if not math.isfinite(extent) or extent == 0:
            raise ValueError("triangular surface has no positive finite extent")
        return math.ldexp(0.5, math.frexp(extent)[1])

    origin = points[faces[0, 0]]
    with np.errstate(over="ignore"):
        local = points - origin
    # Unreferenced vertices contribute to vertex size, but must not set
    # the numerical scale of the triangle integration.
    a = local[faces[:, 0]]
    b = local[faces[:, 1]]
    c = local[faces[:, 2]]
    vertex_unit = local_unit(local)
    local /= vertex_unit
    local -= np.mean(local, axis=0)
    np.square(local, out=local)
    vertex_size = math.sqrt(float(np.sum(local))) * vertex_unit
    del local

    unit = local_unit(a, b, c)
    a /= unit
    b /= unit
    c /= unit
    areas = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    total_area = float(np.sum(areas))
    surface_area = total_area * unit * unit
    if not math.isfinite(surface_area) or surface_area <= 0:
        raise ValueError("triangular surface has no positive finite area")

    triangle_centroids = (a + b + c) / 3.0
    centroid = np.sum(areas[:, None] * triangle_centroids, axis=0) / total_area

    def squared_lengths(vectors: np.ndarray) -> np.ndarray:
        return np.einsum("ij,ij->i", vectors, vectors)

    # The mean squared distance to a triangle's own centroid is the sum
    # of its squared edge lengths divided by 36. Add the centroid offset
    # before averaging so no nearly equal raw moments are subtracted.
    within = (squared_lengths(b - a) + squared_lengths(c - b) + squared_lengths(a - c)) / 36.0
    between = squared_lengths(triangle_centroids - centroid)
    mean_squared_radius = float(np.sum(areas * (within + between)) / total_area)
    if not math.isfinite(mean_squared_radius) or mean_squared_radius <= 0:
        raise ValueError("triangular surface has no positive finite RMS radius")

    return MeshScaleMetrics(
        vertex_centroid_size=vertex_size,
        area_weighted_rms_radius=math.sqrt(mean_squared_radius) * unit,
        surface_area=surface_area,
        area_weighted_centroid=tuple(float(value) for value in origin + unit * centroid),
    )


def scaling_factor(
    mode: MeshScalingMode | str,
    *,
    target_size: float,
    landmark_centroid_size: float,
    mesh_metrics: MeshScaleMetrics,
) -> float:
    """Return the one explicitly selected isotropic scale factor."""

    selected = normalize_mesh_scaling_mode(mode)
    target = validate_target_size(target_size)
    if not math.isfinite(landmark_centroid_size) or landmark_centroid_size <= 0:
        raise ValueError("landmark_centroid_size must be finite and greater than zero")
    if selected in {
        MeshScalingMode.PRESERVE_SIZE,
        MeshScalingMode.LANDMARK_RIGID_LEGACY,
    }:
        return 1.0
    if selected is MeshScalingMode.LANDMARK_CENTROID_LEGACY:
        return target / landmark_centroid_size
    if selected is MeshScalingMode.PAMS_VERTEX_CENTROID:
        return target / mesh_metrics.vertex_centroid_size
    return target / mesh_metrics.area_weighted_rms_radius
