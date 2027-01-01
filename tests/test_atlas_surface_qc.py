"""Known geometry, directed local defects, pilot parity and bounded batch dispatch."""

import json
import math

import numpy as np
import pytest

from diffeoforge import atlas_surface_qc as qc
from diffeoforge import mesh_filter_worker as worker
from diffeoforge.mesh import TriangleMesh, write_vtk_polydata
from diffeoforge.reference_attachment_comparison import compare_geometry


@pytest.mark.parametrize("scale", [1.e-100, 1.e-55, 1., 1.e55, 1.e100])
def test_point_to_face_distance_and_sampling_keep_units_at_extreme_scales(scale):
    from diffeoforge._surface_distance import distances

    vertices = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
    faces = np.array([[0, 1, 2]])
    points = np.array([[.2, .3, .04], [1.5, 0., 0.], [.7, .7, 0.]])
    actual = distances(points * scale, vertices * scale, faces) / scale
    np.testing.assert_allclose(actual, [.04, .5, math.sqrt(.08)], atol=1.e-14, rtol=0.)
    np.testing.assert_allclose(
        qc.surface_samples(vertices * scale, faces, 64) / scale,
        qc.surface_samples(vertices, faces, 64), atol=1.e-14, rtol=0.,
    )


@pytest.mark.parametrize("scale,far", [(1., 1.e60), (1., 1.e100), (1.e-100, 1.), (1., 1.e200)])
def test_mixed_scales_preserve_local_distances_and_area_weights(scale, far):
    from diffeoforge._surface_distance import distances

    vertices = np.eye(4, 3)[[3, 0, 1]] * scale
    faces = np.array([[0, 1, 2]])
    local = np.array([[.25, .25, 1.]]) * scale
    outlier = np.array([[far, 0., 0.]])
    result = distances(np.vstack([local, outlier]), vertices, faces)
    np.testing.assert_allclose(result / [scale, far], [1., 1.], atol=0., rtol=1.e-14)
    extra = np.vstack([vertices, outlier])
    np.testing.assert_allclose(distances(local, extra, faces) / scale, 1., atol=0., rtol=1.e-14)
    np.testing.assert_allclose(qc.surface_samples(extra, faces, 64) / scale,
                               qc.surface_samples(vertices, faces, 64) / scale, atol=1.e-14)


def test_unrepresentable_mixed_squared_distances_do_not_report_a_false_match():
    from diffeoforge._surface_distance import distances

    vertices = np.eye(4, 3)[[3, 0, 1]] * 1.e-200
    with pytest.raises(FloatingPointError, match="squared-distance range"):
        distances([[2.5e-201, 2.5e-201, 1.e-200], [1., 0., 0.]], vertices, [[0, 1, 2]])


def square(z=0., *, split=False):
    boundary = ((0., 0., z), (1., 0., z), (1., 1., z), (0., 1., z))
    if split:
        return TriangleMesh((*boundary, (.24, .4, z)),
                            ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)))
    return TriangleMesh(boundary, ((0, 1, 2), (0, 2, 3)))


def test_same_surface_different_triangulations_and_known_offsets(tmp_path):
    target = square()
    path = write_vtk_polydata(tmp_path / "target.vtk", target.vertices, target.triangles)
    pairs = [(path, square(z, split=True)) for z in (0., .125, -1.5)]
    values = list(qc.surface_qc_many(pairs))
    for row, expected in zip(values, (0., .125, 1.5), strict=True):
        assert row["target_diagonal"] == pytest.approx(math.sqrt(2))
        assert row["p95_percent"] == pytest.approx(100 * expected / math.sqrt(2), abs=1e-10)
        assert [x["seed"] for x in row["repeats"]] == [20261021, 20261022]
        for entry in [row, *row["repeats"]]:
            for key in ("p95", "target_to_reconstruction_p95", "reconstruction_to_target_p95"):
                assert entry[key] == pytest.approx(expected, abs=1e-12)
    assert json.loads(json.dumps(values, allow_nan=False)) == values


def test_local_extra_surface_cannot_be_hidden_by_pooling_the_directions():
    target = square()
    # Extra patch is 7.4% of the reconstruction but only 3.7% of both samples
    # pooled. Its three vertices are all above the interior of the target.
    extra = ((.1, .1, .25), (.5, .1, .25), (.1, .5, .25))
    result = TriangleMesh(target.vertices + extra, (*target.triangles, (4, 5, 6)))
    a, b = qc.surface_qc_many([(target, result), (result, target)])
    assert a["target_to_reconstruction_p95"] == pytest.approx(0., abs=1e-12)
    assert b["reconstruction_to_target_p95"] == pytest.approx(0., abs=1e-12)
    assert a["reconstruction_to_target_p95"] == b["target_to_reconstruction_p95"] == .25
    assert a["p95"] == b["p95"] == .25
    assert a["p95_percent"] == pytest.approx(25 / math.sqrt(2))
    assert b["p95_percent"] == pytest.approx(25 / math.sqrt(2 + .25 ** 2))


def test_nonuniform_error_matches_both_pilot_replicates_and_is_repeatable():
    target = square()
    mesh = square(split=True)
    sloped = TriangleMesh((*mesh.vertices[:-1], (.24, .4, .3)), mesh.triangles)
    pilot = compare_geometry(target, sloped)
    measured = qc.surface_qc(target, sloped)
    assert measured == qc.surface_qc(target, sloped)
    values = [r["p95"] for r in pilot["repeats"]]
    assert values[0] != values[1]
    assert [r["p95"] for r in measured["repeats"]] == values
    assert measured["p95"] == max(values)
    assert measured["target_diagonal"] == pilot["diagonal"]
    for row in [measured, *measured["repeats"]]:
        assert row["p95"] == max(row["target_to_reconstruction_p95"],
                                 row["reconstruction_to_target_p95"])
    for key in ("target_to_reconstruction_p95", "reconstruction_to_target_p95"):
        assert measured[key] == max(r[key] for r in measured["repeats"])


def test_worker_bounded_by_four_pairs_uses_independent_repeats_and_linear_quantile(monkeypatch):
    sizes = []

    def dispatch(operation, *, batch_size, **requests):
        assert operation == "distances"
        sizes.append(batch_size)
        payload = {}
        for i in range(batch_size):
            points = requests[f"points_{i}"]
            assert points.shape == (16384, 3)
            assert not np.array_equal(points[:8192], points[8192:])
            series = np.arange(8192) / 8192
            payload[f"distances_{i}"] = np.r_[series, series / 2]
        return payload

    monkeypatch.setattr(worker, "run_mesh_filter", dispatch)
    spec = qc.definition()
    assert spec["samples_per_repeat"] == 8192 and spec["repeats"] == 2
    assert spec["seeds"] == [20261021, 20261022]
    rows = list(qc.surface_qc_many((square(), square(split=True)) for _ in range(5)))
    assert sizes == [8, 2] and len(rows) == 5
    assert rows[0]["p95"] == pytest.approx(.95 * 8191 / 8192)
    assert list(qc.surface_qc_many([])) == []


def test_invalid_or_cancelled_measurements_never_use_a_vertex_fallback(monkeypatch):
    target = square()
    for bad in (TriangleMesh((), ()), TriangleMesh(target.vertices, ((0, 0, 1),)),
                TriangleMesh(target.vertices, ((0, 1, -1),)),
                TriangleMesh(target.vertices, ((0, 1, 4),))):
        with pytest.raises(ValueError):
            qc.surface_qc(target, bad)
    with worker.mesh_filter_cancellation(lambda: True), pytest.raises(InterruptedError):
        qc.surface_qc(target, target)
    monkeypatch.setattr(worker, "run_mesh_filter", lambda *a, **k: {
        "distances_0": np.full(16384, np.nan), "distances_1": np.zeros(16384)})
    with pytest.raises(ValueError, match="Nonfinite"):
        qc.surface_qc(target, target)


def test_atlas_opt_in_keeps_legacy_values_and_verifies_each_pair(tmp_path, monkeypatch):
    from test_reference_pca import _completed_reference_run

    from diffeoforge import reference_calibration_metrics as metrics
    from diffeoforge.mesh import read_vtk_polydata
    from diffeoforge.result_report import collect_run_report

    run = _completed_reference_run(tmp_path)
    report = collect_run_report(run)
    collect = metrics._collect_reference_calibration_metrics_from_report
    legacy = collect(report)
    assert legacy.metric_version == "0.2"
    assert legacy.residual_p95 == pytest.approx(0.1224935837467765, abs=1e-14)
    progress = []
    with monkeypatch.context() as context:
        context.setattr(metrics, "symmetric_nearest_vertex_distances",
                        lambda *_: pytest.fail("Atlas requested a vertex proxy"))
        result = collect(
            report, atlas_surface=True, progress_callback=lambda *p: progress.append(p)
        )
    assert isinstance(result, metrics.AtlasSurfaceMetrics)
    assert result.invalid_face_count == legacy.invalid_face_count
    assert result.distortion_p95 == legacy.distortion_p95
    assert result.subject_residual_p95 != legacy.subject_residual_p95
    assert list(result.surface_by_subject) == [s for s, _ in legacy.subject_residual_p95]
    assert result.subject_residual_p95 == tuple(
        (name, value["p95"]) for name, value in result.surface_by_subject.items())
    assert [p[2] for p in progress[1:]] == list(result.surface_by_subject)
    assert [(p[0], p[1]) for p in progress] == [(n, 5) for n in range(6)]
    assert legacy == collect(report)
    name = next(iter(result.surface_by_subject))
    target_path = run / "input" / "subjects" / name
    reconstruction, = (run / "output").glob(f"*__Reconstruction__*__subject_{name}.vtk")
    pilot = compare_geometry(read_vtk_polydata(target_path), read_vtk_polydata(reconstruction))
    assert result.surface_by_subject[name]["p95"] == max(r["p95"] for r in pilot["repeats"])
    assert result.surface_by_subject[name]["target_diagonal"] == pilot["diagonal"]

    def failed(*args):
        raise RuntimeError("Unavailable measurement")

    monkeypatch.setattr(qc, "surface_qc_many", failed)
    with pytest.raises(RuntimeError, match="Unavailable measurement"):
        collect(report, atlas_surface=True)
    target_path.write_bytes(target_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="changed after preparation"):
        collect(report, atlas_surface=True)


def test_blocked_sampler_keeps_all_faces_and_global_strata_bitwise():
    from diffeoforge.reference_fit_search import surface_samples

    n = 65539
    rng = np.random.default_rng(42)
    vertices = rng.random((n * 3, 3))
    vertices[-3:] *= 1000  # Last triangle has substantial area, across a block boundary.
    faces = np.arange(n * 3).reshape(n, 3)
    a, b, c = vertices[faces].transpose(1, 0, 2)
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    npoints = qc.SAMPLES
    idx = np.searchsorted(np.cumsum(areas), (np.arange(npoints) + .5) * areas.sum() / npoints)
    assert idx[0] < 65536 and idx[-1] == n - 1
    for seed in qc.SEEDS:
        u, w = np.random.default_rng(seed).random((2, npoints))
        u = np.sqrt(u)
        expected = ((1 - u[:, None]) * a[idx] + (u * (1 - w))[:, None] * b[idx]
                    + (u * w)[:, None] * c[idx])
        actual = surface_samples(vertices, faces, npoints, seed=seed)
        np.testing.assert_array_equal(actual, expected)


def test_blocked_bvh_keeps_the_last_face():
    from diffeoforge._surface_distance import distances

    n = 32769
    triangles = np.array([[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]]]) + (
        np.arange(n)[:, None, None] * [3., 0., 0.]
    )
    queries = [[.2, .2, 0.], [3. * (n - 1) + .2, .2, .5]]
    values = distances(queries, triangles.reshape(-1, 3), np.arange(n * 3).reshape(n, 3))
    np.testing.assert_array_equal(values, [0., .5])


@pytest.mark.parametrize("route", ["atlas", "lab"])
@pytest.mark.parametrize("side", ["target", "fit"])
def test_changed_surface_after_inventory_never_supplies_final_qc(
    tmp_path, monkeypatch, route, side,
):
    from test_reference_pca import _completed_reference_run

    from diffeoforge import reference_calibration_metrics as metrics
    from diffeoforge import reference_validation_metrics as lab
    from diffeoforge.result_report import collect_run_report

    run = _completed_reference_run(tmp_path)
    report = collect_run_report(run)
    name = min(p.name for p in (run / "input/subjects").glob("*.vtk"))
    fit, = (run / "output").glob(f"*__Reconstruction__*__subject_{name}.vtk")
    path = run / "input/subjects" / name if side == "target" else fit

    def replace():
        # A same-size edit after inventory verification must fail on the measured bytes.
        original = path.read_bytes()
        second = original.index(b"\n") + 1
        path.write_bytes(original[:second] + b"!" + original[second + 1:])

    if route == "atlas":
        with pytest.raises(ValueError, match="changed during geometry review"):
            metrics._collect_reference_calibration_metrics_from_report(
                report, atlas_surface=True, progress_callback=lambda *_: replace(),
            )
    else:
        real = lab.collect_reference_calibration_run_metrics

        def delayed(*args):
            base = real(*args)
            replace()
            return base

        monkeypatch.setattr(lab, "collect_reference_calibration_run_metrics", delayed)
        with pytest.raises(ValueError, match="changed during geometry review"):
            lab.collect_reference_validation_run_evidence(
                run, run_id=run.name, finalist_id="tested", cohort_id="full",
            )


def test_screening_mesh_cannot_replace_the_frozen_aligned_target(tmp_path):
    from diffeoforge.reference_calibration_metrics import _bound_subjects

    staged = {"a.vtk": tmp_path / "a.vtk"}
    manifest = [dict(role="subject", staged_path="input/subjects/a.vtk",
                     geometry=dict(sha256="0" * 64, bytes=123))]
    config = {"project": {"cold_individual_initialization": {
        "subject_sha256": {"a.vtk": "1" * 64},
    }}}
    with pytest.raises(ValueError, match="original aligned cohort"):
        _bound_subjects(staged, manifest, atlas_config=config)
