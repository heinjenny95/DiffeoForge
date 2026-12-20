"""The compact material graph preserves free-face and edge traversal order."""

import numpy as np
import pytest

from diffeoforge import regional_material_patch as material
from diffeoforge.mesh_filter_worker import mesh_filter_cancellation


def grid(n):
    y, x = np.indices((n, n))
    a = (y[:-1, :-1] * n + x[:-1, :-1]).reshape(-1, 1)
    faces = np.vstack((a + [0, 1, n], a + [1, n + 1, n]))
    vertices = np.column_stack((x.ravel(), y.ravel(), np.zeros(n * n))) / (n - 1)
    return vertices, faces


@pytest.mark.parametrize("seed", range(4))
def test_grid_neighbors_reproduce_insertion_order_with_holes_and_high_indices(seed):
    _, faces = grid(19)
    rng = np.random.default_rng(seed)
    rng.shuffle(faces)
    faces[::3] = faces[::3, ::-1]
    # The high half of these IDs differs, while some low 32 bits coincide.
    faces = np.vstack((faces, faces + 2**32))
    free = np.flatnonzero(rng.random(len(faces)) > 0.15)
    actual = material._free_neighbors(faces, free, None)
    expected = material._all_incident_neighbors(faces, free, None)
    for i in range(len(faces)):
        assert actual(i) == expected(i)


def test_open_boundary_nonmanifold_and_duplicate_faces():
    faces = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4], [1, 0, 5], [6, 7, 8], [6, 7, 8]])
    all_faces = np.arange(len(faces))
    crowded = material._free_neighbors(faces, all_faces, None)
    assert crowded(0) == [1, 2, 3]
    assert crowded(3) == [0, 1, 2]
    assert crowded(4) == [5, 5, 5]
    sparse = material._free_neighbors(faces, np.array([0, 2, 4, 5]), None)
    assert sparse(2) == [0] and sparse(0) == [2] and sparse(1) == []
    assert sparse(4) == [5, 5, 5]
    assert material._free_neighbors(faces, all_faces[:1], None)(0) == []


@pytest.mark.parametrize("height", [0.09, 0.3])
def test_growth_of_two_brushes_with_protection_is_unchanged(monkeypatch, height):
    v, f = grid(35)
    target = v + [0, 0, height]
    brushes = [dict(center=[x, 0.5, height], radius=0.12) for x in (0.25, 0.75)]
    blocked = np.arange(len(f)) < 10
    args = v, f, target, f, brushes, np.flatnonzero(v[:, 1] < 0.1)
    options = dict(extend_partial=True, excluded_faces=blocked)
    with monkeypatch.context() as old:
        old.setattr(material, "_free_neighbors", material._all_incident_neighbors)
        expected, details = material.select(*args, **options)
    actual, evidence = material.select(*args, **options)
    assert actual.tobytes() == expected.tobytes() and evidence == details
    assert not actual[blocked].any()
    assert len(evidence) == 2


def test_cancellation_after_sort_and_during_patch_expansion(monkeypatch):
    vertices, faces = grid(50)

    def cancel_after_sort():
        return bool(sorted_edges)

    sorted_edges = []
    original = np.lexsort

    def track_sort(*args, **kwargs):
        sorted_edges.append(True)
        return original(*args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(np, "lexsort", track_sort)
        with pytest.raises(InterruptedError, match="cancelled"):
            material._free_neighbors(faces, np.arange(len(faces)), cancel_after_sort)

    visited = []
    original_neighbors = material._free_neighbors

    def trace(*args):
        lookup = original_neighbors(*args)

        def neighbors(i):
            visited.append(i)
            return lookup(i)

        return neighbors

    monkeypatch.setattr(material, "_free_neighbors", trace)
    with mesh_filter_cancellation(lambda: len(visited) > 10), pytest.raises(InterruptedError):
        material.select(
            vertices, faces, vertices + [0, 0, 2], faces, [dict(center=[0.5, 0.5, 2], radius=0.4)]
        )
    assert 10 < len(visited) <= 256
