"""Independent regional QA keeps identical MeshLab queries while sharing the child."""

from types import SimpleNamespace

import numpy as np
import pytest

from diffeoforge import mesh_filter_worker as worker
from diffeoforge import reference_fit_search as search
from diffeoforge import regional_joint_surface as joint
from diffeoforge import regional_quality


def _plane(z):
    v = np.array([[0, 0, z], [1, 0, z], [1, 1, z], [0, 1, z]], float)
    return SimpleNamespace(vertices=v, triangles=np.array([[0, 1, 2], [0, 2, 3]]))


def _independent(queries):
    return [search.grouped_surface_distances(groups, v, f) for groups, v, f in queries]


def _trace(monkeypatch):
    sizes = []
    native = worker.run_mesh_filter

    def trace(operation, **arrays):
        sizes.append(arrays.get("batch_size", 1))
        return native(operation, **arrays)

    monkeypatch.setattr(worker, "run_mesh_filter", trace)
    return sizes


def test_distinct_patch_endpoints_match_eight_independent_native_filters(monkeypatch):
    original, retained, candidate = _plane(0), _plane(0.06), _plane(0.025)
    candidate.vertices[0, 2] += 0.02
    candidate.vertices[3, 2] -= 0.01
    marks = [
        dict(center=p.tolist(), radius=0.15)
        for p in original.vertices[original.triangles].mean(axis=1)
    ]
    calls = _trace(monkeypatch)
    with monkeypatch.context() as old:
        old.setattr(search, "independent_surface_distances", _independent)
        expected = joint.measure_fields(original, retained, marks, candidate, retained)
    assert calls == [1] * 8
    calls.clear()
    measured = joint.measure_fields(original, retained, marks, candidate, retained)
    assert calls == [8]
    assert measured == expected
    assert len(measured) == 2 and len(measured[0]) == 2
    assert measured[0][0]["repeats"] != measured[0][1]["repeats"]
    assert measured[0][0]["repeats"] != measured[1][0]["repeats"]
    assert joint.widths(measured[0], 0.01) == joint.widths(expected[0], 0.01)


def test_missing_tip_fallback_matches_native_queries(monkeypatch):
    target, fitted = _plane(0), _plane(4)
    args = (
        target.vertices,
        target.triangles,
        fitted.vertices,
        fitted.triangles,
        [dict(center=[0.6, 0.3, 0], radius=0.2)],
    )
    with monkeypatch.context() as old:
        old.setattr(search, "independent_surface_distances", _independent)
        expected = regional_quality._distances(*args)
    assert regional_quality._distances(*args) == expected
    assert expected[0]["original_to_fit_p95"] == pytest.approx(4.0)


def test_native_surface_queries_preserve_empty_repeats_and_separate_search_limits():
    surface = _plane(0.0)
    v, f = surface.vertices, surface.triangles
    points = np.array([[0.5, 0.5, 0.01], [0, 0, 10.1], [1, 1, 0.0]])
    empty = np.empty((0, 3))
    queries = [
        ([points, empty, points[:1]], v, f),
        ([], v, f),
        ([empty], v, f),
        ([points + 1e6], v + 1e6, f),
        ([points], v + 1e2, f),
    ]
    expected = _independent(queries)
    measured = search.independent_surface_distances(queries)
    for a, b in zip(measured, expected, strict=True):
        for result, prior in zip(a, b, strict=True):
            assert result.shape == prior.shape and result.tobytes() == prior.tobytes()


def test_intersections_use_distinct_sets_and_keep_face_indices(monkeypatch):
    vertices = np.array(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0.1, 0.1, -1], [0.1, 0.1, 1], [0.1, 0.7, 1]], float
    )
    clean = vertices.copy()
    clean[3:, 0] += 2
    faces = np.arange(6).reshape(2, 3)
    requests = [dict(vertices=v, faces=faces) for v in (vertices, clean, vertices)]
    expected = [worker.run_mesh_filter("intersections", **r)["faces"] for r in requests]
    calls = _trace(monkeypatch)
    measured = worker.independent_measurements("intersections", requests)
    assert calls == [3]
    assert measured[0].tolist() == [0, 1] and not len(measured[1])
    for result, prior in zip(measured, expected, strict=True):
        assert result.tobytes() == prior.tobytes()


def test_payload_and_count_budgets_keep_large_geometry_on_single_path(monkeypatch):
    calls = []

    def fake(op, **arrays):
        size = arrays.get("batch_size", 1)
        calls.append(size)
        if size == 1:
            return dict(faces=arrays["faces"])
        return {f"faces_{i}": arrays[f"faces_{i}"] for i in range(size)}

    monkeypatch.setattr(worker, "run_mesh_filter", fake)
    monkeypatch.setattr(worker, "_MAX_FILTERS", 3)
    monkeypatch.setattr(worker, "_BATCH_BYTES", 24)
    rows = [
        dict(faces=np.full(n, i, dtype=np.int64)) for i, n in enumerate([1, 1, 1, 1, 1, 5, 1, 1])
    ]
    result = worker.independent_measurements("intersections", rows)
    assert calls == [3, 2, 1, 2]
    assert [row[0] for row in result] == list(range(len(rows)))


def test_cancel_before_dispatch_discards_the_pending_batch(monkeypatch):
    monkeypatch.setattr(worker, "_worker_command", lambda: pytest.fail("Unexpected worker"))
    stop = False

    def requests():
        nonlocal stop
        yield dict(faces=np.zeros((1, 3)))
        stop = True
        yield dict(faces=np.zeros((1, 3)))

    with worker.mesh_filter_cancellation(lambda: stop), pytest.raises(InterruptedError):
        worker.independent_measurements("intersections", requests())
    assert worker.current_cancellation() is None


@pytest.mark.parametrize(
    "bad", [None, np.array([np.nan]), np.array([-0.01]), np.array([0.01, 0.02])]
)
def test_bad_second_result_never_returns_partial_measurements(monkeypatch, bad):
    output = {"distances_0": np.array([0.01])}
    if bad is not None:
        output["distances_1"] = bad
    monkeypatch.setattr(worker, "run_mesh_filter", lambda *a, **kw: output)
    v, f = _plane(0).vertices, _plane(0).triangles
    with pytest.raises((ValueError, RuntimeError), match="Incomplete|Nonfinite"):
        search.independent_surface_distances([([v[:1]], v, f)] * 2)


def test_exact_surface_can_still_have_a_reverse_patch_residual():
    """A missing projection can start with more inferred faces than the marked tip."""
    from diffeoforge import pilot_regions

    n = 49
    y, x = np.indices((n, n))
    x, y = x.ravel() / (n - 1), y.ravel() / (n - 1)
    a = np.arange(n * n).reshape(n, n)[:-1, :-1].ravel()[:, None]
    faces = np.vstack((a + [0, 1, n], a + [1, n + 1, n]))
    tips = sum(np.maximum(0, 1 - np.hypot(x - t, y - .5) / .12) for t in (.25, .75))

    def shape(height):
        return SimpleNamespace(vertices=np.column_stack([x, y, height * tips]), triangles=faces)

    original, short = shape(.30), shape(.075)
    marks = [dict(center=[t, .5, .30], radius=.16) for t in (.25, .75)]
    patches, = joint.measure_fields(original, short, marks, original)
    whole = pilot_regions.measure(original, original, marks)
    for patch, surface in zip(patches, whole, strict=True):
        assert patch["reverse_selected_faces"] > patch["selected_faces"]
        for pair in patch["repeats"]:
            assert pair["original_to_fit_p95"] < 1e-8
            assert pair["fit_to_original_p95"] > .01
        for pair in surface["repeats"]:
            assert max(pair["original_to_fit_p95"], pair["fit_to_original_p95"]) < 1e-8
