"""Independent finite-face reference for atlas-point-to-surface-v1."""

import bisect
import math

import numpy as np
import pytest
from synthetic_truth_v1 import surface_pairs

from diffeoforge.atlas_surface_qc import surface_qc_many
from diffeoforge.mesh import TriangleMesh

SEEDS = (20261021, 20261022)
COUNT = 8192
FORWARD = "target_to_reconstruction_p95"
REVERSE = "reconstruction_to_target_p95"


def _samples(mesh, seed):
    vertices, faces = mesh
    areas = [
        0.5 * math.hypot(*np.cross(b - a, c - a))
        for a, b, c in vertices[faces]
    ]
    ends = [math.fsum(areas[:i]) for i in range(1, len(areas) + 1)]
    chosen = [bisect.bisect_left(ends, (i + 0.5) * ends[-1] / COUNT) for i in range(COUNT)]
    rng = np.random.default_rng(seed)
    root = np.sqrt(rng.uniform(size=COUNT))
    third = root * rng.uniform(size=COUNT)
    weights = np.column_stack((1 - root, root - third, third))
    return np.einsum("ni,nij->nj", weights, vertices[faces[chosen]])


def _squared(vectors):
    return np.einsum("ij,ij->i", vectors, vectors)


def _all_faces(points, target):
    """Project to face planes and segments, including segment endpoints."""
    vertices, faces = target
    best = np.full(len(points), np.inf)
    for a, b, c in vertices[faces]:
        normal = np.cross(b - a, c - a)
        edges = ((a, b), (b, c), (c, a))
        inside = np.ones(len(points), dtype=bool)
        for start, stop in edges:
            direction = stop - start
            offset = points - start
            inside &= (offset @ np.cross(normal, direction)) >= 0
            fraction = np.clip((offset @ direction) / (direction @ direction), 0., 1.)
            best = np.minimum(best, _squared(offset - fraction[:, None] * direction))
        height = ((points[inside] - a) @ normal) ** 2 / (normal @ normal)
        best[inside] = np.minimum(best[inside], height)
    return np.sqrt(best)


def _p95(source, target, seed):
    values = sorted(_all_faces(_samples(source, seed), target))
    fraction, lower = math.modf(0.95 * (COUNT - 1))
    i = int(lower)
    return values[i] + fraction * (values[i + 1] - values[i])


def _expected(name, source, target, seed):
    if name in ("identical", "remeshed"):
        return 0., 0.
    if name == "tiny_shift":
        return 2**-30, 2**-30
    return _p95(source, target, seed), _p95(target, source, seed)


def _mesh(arrays):
    vertices, faces = arrays
    return TriangleMesh(tuple(map(tuple, vertices)), tuple(map(tuple, faces)))


def test_two_directions_and_replicates_with_known_geometry():
    cases = surface_pairs()
    inputs = [(_mesh(a), _mesh(b)) for a, b in cases.values()]
    results = list(surface_qc_many(inputs))
    assert results == list(surface_qc_many(inputs))
    for (name, (source, target)), row in zip(cases.items(), results, strict=True):
        expected = np.array([_expected(name, source, target, seed) for seed in SEEDS])
        diagonal = math.dist(source[0].min(axis=0), source[0].max(axis=0))
        assert [r["seed"] for r in row["repeats"]] == list(SEEDS)
        measured = np.array([[r[FORWARD], r[REVERSE]] for r in row["repeats"]])
        error = float(np.max(np.abs(measured - expected)))
        percent = abs(row["p95_percent"] - 100 * expected.max() / diagonal)
        print(name, row["p95"], error, percent)
        limit = 1e-13 if name == "tiny_shift" else 1e-10
        assert error <= limit, name
        assert percent <= 1e-8, name
        assert abs(row["target_diagonal"] - diagonal) <= 1e-10
        assert abs(row["p95"] - expected.max()) <= limit
        np.testing.assert_allclose(
            [row[FORWARD], row[REVERSE]], expected.max(axis=0), rtol=0, atol=limit,
        )


def test_wholly_collapsed_triangles_cannot_yield_an_apparently_exact_match():
    valid = surface_pairs()["identical"][0]
    collapsed = np.zeros_like(valid[0]), valid[1]
    with pytest.raises(ValueError, match="positive bounding-box diagonal"):
        list(surface_qc_many([(_mesh(collapsed), _mesh(valid))]))


def test_boxes_and_all_face_enumeration_agree_for_every_point(monkeypatch):
    from synthetic_truth_v1 import ROTATION, octahedron

    from diffeoforge import _surface_distance

    # Exercise bounded frontier splits on a non-power-of-two tree.
    monkeypatch.setattr(_surface_distance, "_MAX_PAIRS", 127)
    rng = np.random.default_rng(20261221)
    v, f = octahedron(2)
    v = v @ ROTATION + rng.normal(size=v.shape) * 0.02 + [1024, -2048, 4096]
    f = f[:-1]
    points = rng.normal(size=(257, 3)) + [1024, -2048, 4096]
    expected = _all_faces(points, (v, f))
    actual = _surface_distance.distances(points, v, f)
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-10)
    np.testing.assert_array_equal(actual, _surface_distance.distances(points, v, f[::-1]))
    one_by_one = [_surface_distance.distances(point[None], v, f)[0] for point in points[:8]]
    np.testing.assert_array_equal(actual[:8], one_by_one)


@pytest.mark.parametrize("batch_size", [127, 32768])
def test_overlapping_boxes_prune_before_expanding_to_leaves(monkeypatch, batch_size):
    """A loose initial triangle must not cause a near-exhaustive leaf scan."""
    from synthetic_truth_v1 import ROTATION, octahedron

    from diffeoforge import _surface_distance

    vertices, faces = octahedron(4)
    vertices = (vertices / np.linalg.norm(vertices, axis=1)[:, None]) @ ROTATION
    faces = faces[:-1]  # An incomplete last branch at several tree heights.
    triangles = vertices[faces[::7]]
    a, b, c = triangles.transpose(1, 0, 2)
    normal = np.cross(b - a, c - a)
    normal /= np.linalg.norm(normal, axis=1)[:, None]
    on_face = triangles.mean(axis=1)
    points = np.vstack((on_face, on_face + 1e-4 * normal))

    # Count actual triangle evaluations instead of timing a particular machine.
    evaluations = 0
    original = _surface_distance._triangle_squared

    def counted(queries, candidates):
        nonlocal evaluations
        evaluations += len(queries)
        return original(queries, candidates)

    monkeypatch.setattr(_surface_distance, "_MAX_PAIRS", batch_size)
    monkeypatch.setattr(_surface_distance, "_triangle_squared", counted)
    result = _surface_distance.distances(points, vertices, faces)
    np.testing.assert_allclose(result[:len(on_face)], 0., rtol=0, atol=1e-13)
    np.testing.assert_allclose(result[len(on_face):], 1e-4, rtol=0, atol=1e-13)
    assert evaluations < 24 * len(points)


def test_slender_and_degenerate_nearest_triangles():
    from diffeoforge._surface_distance import distances

    # The skinny triangle has a real interior at a binary height that
    # disappears when forming |ab|^2 |ac|^2 - (ab.ac)^2.
    eps = 2**-28
    v = np.array([[0., 0, 0], [1., 0, 0], [1., eps, 0], [-1., 0, 0]])
    f = np.array([[0, 1, 2], [0, 3, 3], [3, 3, 3]])
    points = np.array([[0.75, eps/2, 0], [-0.5, 0.125, 0], [-1.25, 0, 0]])
    np.testing.assert_allclose(distances(points, v, f), [0., 0.125, 0.25], rtol=0, atol=1e-10)
    with pytest.raises(ValueError):
        distances(points, v, np.array([[0, 1, -1]]))


def test_v1_surface_protocol_never_mixes_with_v2(tmp_path):
    import json

    from diffeoforge.atlas_surface_qc import LEGACY_VERSION, VERSION, definition
    from diffeoforge.desktop.atlas_qc import WORKFLOW, surface_version
    from diffeoforge.desktop.result_review import ModernResultReviewError

    assert surface_version(tmp_path) == VERSION
    folder = tmp_path / "reviews"
    folder.mkdir()
    original = {"version": 2, "distance_definition": definition(LEGACY_VERSION)}
    saved = json.dumps(original)
    (folder / WORKFLOW).write_text(saved, encoding="utf-8")
    assert surface_version(tmp_path) == LEGACY_VERSION
    assert "MeshLab" in definition(LEGACY_VERSION)["distance"]
    assert "Float64" in definition()["distance"]
    mixed = {"source": {"registration_metric": VERSION}, "distance_definition": definition()}
    (folder / "registration-qc-draft.json").write_text(json.dumps(mixed), encoding="utf-8")
    with pytest.raises(ModernResultReviewError, match="Conflicting"):
        surface_version(tmp_path)
    assert (folder / WORKFLOW).read_text(encoding="utf-8") == saved


def test_archived_v1_surface_screen_replays_original_meshlab_filter():
    from importlib.util import find_spec

    if find_spec("pymeshlab") is None:
        pytest.skip("PyMeshLab is required only for the historical screen")
    source, target = surface_pairs()["translated"]
    inputs = [(_mesh(source), _mesh(target))]
    legacy = next(surface_qc_many(inputs, legacy=True))
    current = next(surface_qc_many(inputs))
    assert "repeats" in legacy
    for row in legacy["repeats"]:
        # v1 rounded each sample before percentile interpolation.
        measured = _all_faces(_samples(source, row["seed"]), target)
        expected = np.quantile(measured.astype(np.float32).astype(np.float64), 0.95)
        assert abs(row[FORWARD] - expected) < 1e-12
    assert abs(current["p95"] - legacy["p95"]) > 1e-10


@pytest.mark.parametrize("rk2", [True, False])
def test_report_methods_follow_profile_and_stopping_choice(rk2):
    from diffeoforge.reference_production import PROFILE
    from diffeoforge.scientific_report import _numerical_methods

    mode = {"mode": "optimizer_convergence"}
    config = {
        "runtime": {"production_profile": PROFILE, "precision": "float64"},
        "model": {"deformation": {"use_rk2": rk2}},
        "optimization": {"method": "gradient_ascent", "convergence_tolerance": 1e-6},
        "project": {"atlas_stop": mode},
    }
    text = _numerical_methods("deformetrica_reference", config)
    assert PROFILE in text and "binary64" in text
    assert ("Heun" if rk2 else "Euler") in text
    assert "strong Wolfe" in text and "scaled raw gradient tolerance" in text
    mode["mode"] = "morphospace_stability"
    text = _numerical_methods("deformetrica_reference", config)
    assert "200 and 400" in text and "gradient tolerance" not in text
    mode["mode"] = "iteration_target"
    text = _numerical_methods("deformetrica_reference", config)
    assert "fixed number" in text and "gradient tolerance" not in text
    del config["runtime"]["production_profile"]
    text = _numerical_methods("deformetrica_reference", config)
    assert "historical" in text and PROFILE not in text


def test_reopen_and_verify_v1_atlas_report_without_upgrading_its_screen(tmp_path):
    from importlib.util import find_spec

    from test_reference_pca import _reference_run_with_pca

    from diffeoforge.atlas_surface_qc import LEGACY_VERSION, definition
    from diffeoforge.desktop.reference_result_review import (
        review_reference_result,
        save_registration_qc_draft,
    )
    from diffeoforge.scientific_report import (
        collect_scientific_atlas_report,
        verify_scientific_atlas_report,
        write_scientific_atlas_report,
    )

    if find_spec("pymeshlab") is None:
        pytest.skip("PyMeshLab is required only for the historical screen")
    run = _reference_run_with_pca(tmp_path, created_at="2026-08-30T12:00:00+00:00")
    old = review_reference_result(run, legacy_surface=True, create_pca_if_missing=False)
    assert old.registration_qc_definition == definition(LEGACY_VERSION)
    draft = save_registration_qc_draft(old, {})
    original = draft.read_bytes()
    restored = collect_scientific_atlas_report(run)
    assert "MeshLab" in restored.methods_text
    assert restored.review.registration_qc == old.registration_qc
    assert restored.review.registration_qc_definition == definition(LEGACY_VERSION)
    saved = write_scientific_atlas_report(restored, tmp_path / "report")
    assert verify_scientific_atlas_report(saved.directory).directory == saved.directory
    assert draft.read_bytes() == original
