"""Synthetic parity checks for regional preservation and edge subdivision."""

import io

import numpy as np
import pytest

from diffeoforge import mesh_filter_worker, regional_quality, source_refinement
from diffeoforge import reference_fit_search as search
from diffeoforge._conforming_children import children
from diffeoforge.regional_fit import mask


def _surfaces():
    vertices = np.array([[0., 0, 0], [1., 0, 0], [1., 1, 0], [0., 1, 0]])
    faces = np.array([[0, 1, 2], [0, 2, 3]])
    baseline = vertices.copy()
    baseline[:, 2] = .1 * vertices[:, 0]
    fitted = baseline.copy()
    fitted[:, 2] += .02 * vertices[:, 1]
    plan = dict(focus_regions=[dict(center=[.2, .5, 0], radius=.15)],
                protection_halo=.02, protection_close_distance=.045)
    return vertices, faces, baseline, faces, fitted, faces, plan, .001


def test_native_preservation_uses_two_workers_with_bitwise_identical_distances(monkeypatch):
    tv, tf, ov, of, fv, ff, plan, tolerance = _surfaces()
    groups, kept, baseline, fitted, expected = [], [], [], [], []
    for seed in (2026102903, 2026102904):
        points = search.surface_samples(tv, tf, 8192, seed=seed)
        points = points[~mask(points, plan["focus_regions"], halo=plan["protection_halo"])]
        old = search.distances_to_surface(points, ov, of)
        keep = old <= plan["protection_close_distance"]
        assert 0 < keep.sum() < len(points) < 8192
        new = search.distances_to_surface(points[keep], fv, ff)
        groups.append(points)
        kept.append(points[keep])
        baseline.append(old)
        fitted.append(new)
        before, after = float(np.quantile(old[keep], .95)), float(np.quantile(new, .95))
        expected.append(dict(points=int(keep.sum()), before_p95=before, after_p95=after,
                             bound=before + tolerance, passed=after <= before + tolerance))

    calls = []
    native = mesh_filter_worker.run_mesh_filter

    def trace(operation, **arrays):
        assert operation == "distances"
        result = native(operation, **arrays)
        calls.append((arrays["points"], result["distances"]))
        return result

    monkeypatch.setattr(mesh_filter_worker, "run_mesh_filter", trace)
    actual = regional_quality._preservation_rows(tv, tf, ov, of, fv, ff, plan, tolerance)
    assert actual == expected and not any(row["passed"] for row in actual)
    assert len(calls) == 2
    for (points, values), queries, distances in zip(
        calls, (groups, kept), (baseline, fitted), strict=True,
    ):
        assert points.tobytes() == np.concatenate(queries).tobytes()
        assert values.tobytes() == np.concatenate(distances).tobytes()


@pytest.mark.parametrize("retained", [None, 0, 1])
def test_no_eligible_samples_do_not_count_as_evidence(monkeypatch, retained):
    samples = [np.array([[.4, .4, 0]]), np.array([[.8, .8, 0]])]
    monkeypatch.setattr(search, "surface_samples",
                        lambda *_, seed: samples[seed - 2026102903])
    calls = []

    def distance(points, *_):
        calls.append(points)
        if len(calls) == 1:
            return np.array([.045 if seed == retained else .05 for seed in (0, 1)])
        return np.array([.045])

    monkeypatch.setattr(search, "distances_to_surface", distance)
    rows = regional_quality._preservation_rows(*_surfaces())
    if retained is None:
        assert len(calls) == 1 and rows == []
    else:
        assert len(calls) == 2 and np.array_equal(calls[1], samples[retained])
        assert len(rows) == 1 and rows[0]["points"] == 1 and rows[0]["passed"]


def test_empty_halo_query_still_fails_closed(monkeypatch):
    monkeypatch.setattr(search, "surface_samples", lambda *_, seed: np.array(
        [[.8, .8, 0] if seed == 2026102903 else [.2, .5, 0]],
    ))
    with pytest.raises(RuntimeError, match="No surface samples"):
        regional_quality._preservation_rows(*_surfaces())


def test_cancellation_between_preservation_workers(monkeypatch):
    calls = []
    monkeypatch.setattr(mesh_filter_worker, "_worker_command", lambda: pytest.fail("New worker"))
    native = search.distances_to_surface

    def distance(points, *geometry):
        if calls:
            return native(points, *geometry)
        calls.append(len(points))
        return np.zeros(len(points))

    monkeypatch.setattr(search, "distances_to_surface", distance)
    with mesh_filter_worker.mesh_filter_cancellation(lambda: bool(calls)):
        with pytest.raises(InterruptedError, match="cancelled"):
            regional_quality._preservation_rows(*_surfaces())
    assert len(calls) == 1


def _saved_bytes(array):
    stream = io.BytesIO()
    np.save(stream, array)
    return stream.getvalue()


@pytest.mark.parametrize("indices", [[], [0, 2], [0, 1, 2, 3, 4]])
def test_midpoints_children_and_saved_edges_match_row_sort(indices):
    rng = np.random.default_rng(998)
    vertices = rng.normal(size=(70001, 3))
    # Include shared edges, reversed winding and keys beyond signed 32-bit.
    faces = np.array([[70000, 69998, 69999], [69999, 70000, 0], [0, 1, 70000],
                      [69999, 69998, 70000], [0, 2, 1]], dtype=np.int64)
    selected = np.zeros(len(faces), dtype=bool)
    selected[indices] = True
    chosen = faces[selected]
    edges = np.unique(np.sort(np.concatenate(
        (chosen[:, [0, 1]], chosen[:, [1, 2]], chosen[:, [2, 0]]),
    ), axis=1), axis=0)
    expected = np.vstack((vertices, vertices[edges].mean(1)))
    output, parents = children(faces, edges, len(vertices))
    result = source_refinement._subdivide_with_edges(vertices, faces, selected)
    for got, old in zip(result, (expected, output, parents, edges), strict=True):
        assert _saved_bytes(got) == _saved_bytes(old)
