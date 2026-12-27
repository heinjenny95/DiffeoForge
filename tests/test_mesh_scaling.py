from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from diffeoforge.analysis.mesh_scaling import (
    MeshScalingMode,
    mesh_scale_metrics,
    scaling_factor,
)
from diffeoforge.mesh import read_vtk_polydata


def _square() -> tuple[np.ndarray, np.ndarray]:
    vertices = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [1.0, 1.0, 0.0],
            [0.0, 1.0, 0.0],
        ],
        dtype=np.float64,
    )
    triangles = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    return vertices, triangles


def _subdivided_square() -> tuple[np.ndarray, np.ndarray]:
    vertices = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [1.0, 1.0, 0.0],
            [0.0, 1.0, 0.0],
            [2.0 / 3.0, 1.0 / 3.0, 0.0],
            [1.0 / 3.0, 2.0 / 3.0, 0.0],
        ],
        dtype=np.float64,
    )
    triangles = np.array(
        [
            [0, 1, 4],
            [1, 2, 4],
            [2, 0, 4],
            [0, 2, 5],
            [2, 3, 5],
            [3, 0, 5],
        ],
        dtype=np.int64,
    )
    return vertices, triangles


@pytest.mark.parametrize("offset", [0.0, 1e3, 1e7, 1e8, -1e7, -1e8, 1e15])
def test_unit_triangle_has_translation_invariant_scale(offset: float) -> None:
    vertices = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]) + offset
    faces = np.array([[0, 1, 2]])
    before = vertices.copy()
    vertices.setflags(write=False)
    faces.setflags(write=False)
    metrics = mesh_scale_metrics(vertices, faces)

    # Uniform triangle with E[x² + y²] = 1/3 and squared centroid norm 2/9.
    assert metrics.area_weighted_rms_radius == pytest.approx(1 / 3, rel=1e-14)
    assert metrics.vertex_centroid_size == pytest.approx(np.sqrt(4 / 3), rel=1e-14)
    assert metrics.surface_area == 0.5
    np.testing.assert_array_equal(
        metrics.area_weighted_centroid, (offset + 1 / 3, offset + 1 / 3, offset)
    )
    np.testing.assert_array_equal(vertices, before)
    np.testing.assert_array_equal(faces, [[0, 1, 2]])


@pytest.mark.parametrize("scale", [1.0, 10.0, 1e-100, 1e100])
def test_rotated_triangle_scales_in_local_units(scale: float) -> None:
    # Two orthonormal directions with nonzero components along all three axes.
    directions = np.array([[0.0, 0.0, 0.0], [0.6, 0.8, 0.0], [-0.64, 0.48, 0.6]])
    metrics = mesh_scale_metrics(directions * scale, [[0, 1, 2]])
    assert metrics.area_weighted_rms_radius == pytest.approx(scale / 3, rel=1e-14, abs=0)
    assert metrics.surface_area == pytest.approx(scale**2 / 2, rel=1e-14, abs=0)
    assert metrics.vertex_centroid_size == pytest.approx(scale * np.sqrt(4 / 3), rel=1e-14, abs=0)


@pytest.mark.parametrize("offset", [0.0, 1e8, -1e8])
def test_area_weighted_scale_is_invariant_to_surface_subdivision(offset: float) -> None:
    shift = np.array([offset, -offset, offset])
    vertices, faces = _square()
    coarse = mesh_scale_metrics(vertices + shift, faces)
    vertices, faces = _subdivided_square()
    subdivided = mesh_scale_metrics(vertices + shift, faces)

    assert coarse.surface_area == pytest.approx(1.0)
    assert subdivided.surface_area == pytest.approx(1.0)
    for metrics in (coarse, subdivided):
        np.testing.assert_allclose(
            metrics.area_weighted_centroid, shift + (0.5, 0.5, 0.0), rtol=0, atol=1e-14
        )
        assert metrics.area_weighted_rms_radius == pytest.approx(np.sqrt(1 / 6), rel=1e-14)
    assert coarse.area_weighted_rms_radius == pytest.approx(
        subdivided.area_weighted_rms_radius, rel=1e-14
    )
    assert coarse.vertex_centroid_size != pytest.approx(
        subdivided.vertex_centroid_size
    )


def test_unreferenced_vertex_does_not_set_the_surface_scale() -> None:
    vertices = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1e100, 0, 0]]
    metrics = mesh_scale_metrics(vertices, [[0, 1, 2]])
    assert metrics.surface_area == 0.5
    assert metrics.area_weighted_rms_radius == pytest.approx(1 / 3, rel=1e-14)
    assert metrics.vertex_centroid_size == pytest.approx(np.sqrt(0.75) * 1e100, rel=1e-14)


def test_reference_mesh_scales_remain_consistent() -> None:
    # Baseline from the original moment integral on the near-origin reference meshes.
    expected = {
        "template.vtk": 0.7989789700105936,
        "subject-01.vtk": 0.7895368766202479,
        "subject-02.vtk": 0.8165933781747912,
        "subject-03.vtk": 0.789786190621105,
        "subject-04.vtk": 0.7954356317876671,
        "subject-05.vtk": 0.8178391290995479,
    }
    meshes = Path(__file__).parents[1] / "examples" / "synthetic" / "meshes"
    for name, radius in expected.items():
        mesh = read_vtk_polydata(meshes / name)
        metrics = mesh_scale_metrics(mesh.vertices, mesh.triangles)
        assert metrics.area_weighted_rms_radius == pytest.approx(radius, rel=1e-14)


def test_scaling_modes_are_numerically_distinct_and_explicit() -> None:
    metrics = mesh_scale_metrics(*_square())

    assert scaling_factor(
        MeshScalingMode.PRESERVE_SIZE,
        target_size=1.0,
        landmark_centroid_size=4.0,
        mesh_metrics=metrics,
    ) == 1.0
    assert scaling_factor(
        MeshScalingMode.LANDMARK_CENTROID_LEGACY,
        target_size=2.0,
        landmark_centroid_size=4.0,
        mesh_metrics=metrics,
    ) == pytest.approx(0.5)
    assert scaling_factor(
        MeshScalingMode.PAMS_VERTEX_CENTROID,
        target_size=2.0,
        landmark_centroid_size=4.0,
        mesh_metrics=metrics,
    ) == pytest.approx(2.0 / metrics.vertex_centroid_size)
    assert scaling_factor(
        MeshScalingMode.PAMS_AREA_WEIGHTED,
        target_size=2.0,
        landmark_centroid_size=4.0,
        mesh_metrics=metrics,
    ) == pytest.approx(2.0 / metrics.area_weighted_rms_radius)


@pytest.mark.parametrize(
    "vertices,triangles,message",
    (
        (np.zeros((2, 3)), np.array([[0, 1, 1]]), "vertices"),
        (np.zeros((3, 3)), np.array([[0, 1, 3]]), "out-of-range"),
        (np.zeros((3, 3)), np.array([[0, 1, 2]]), "surface"),
        (1e8 + np.arange(9).reshape(3, 3), np.array([[0, 1, 2]]), "surface"),
    ),
)
def test_scale_metrics_reject_invalid_or_degenerate_geometry(
    vertices: np.ndarray,
    triangles: np.ndarray,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        mesh_scale_metrics(vertices, triangles)
