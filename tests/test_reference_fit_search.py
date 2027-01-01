import numpy as np
import pytest
from test_reference_adaptive_calibration import seed_stub
from test_reference_calibration_study import _review_ready_stage

import diffeoforge.reference_adaptive_calibration as adaptive
import diffeoforge.reference_calibration_study as study
import diffeoforge.reference_fit_search as search
from diffeoforge.config import load_config, validate_input_paths
from diffeoforge.mesh import TriangleMesh, sha256_file


def test_point_to_triangle_distance_ignores_vertex_density():
    vertices = [[0, 0, 0], [10, 0, 0], [0, 10, 0]]
    points = [[2, 2, 0], [2, 2, 1]]
    distances = search.distances_to_surface(points, vertices, [[0, 1, 2]])
    np.testing.assert_allclose(distances, [0, 1], atol=1e-6)


def test_original_fit_uses_full_bound_mesh_and_rejects_source_drift(tmp_path):
    a = tmp_path / "source.vtk"
    b = tmp_path / "fit.vtk"
    xyz = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
    search.write_vtk_polydata(a, xyz, [[0, 1, 2]])
    search.write_vtk_polydata(b, xyz + [0, 0, 0.125], [[0, 1, 2]])
    measured = search._original_fit(a, sha256_file(a), b)
    assert measured["p95"] == pytest.approx(0.125)
    assert measured["p99"] == pytest.approx(0.125)
    with pytest.raises(ValueError, match="Original target changed"):
        search._original_fit(a, sha256_file(b), b)


def test_area_sampling_covers_large_faces_not_many_tiny_vertices():
    surface = TriangleMesh(((0, 0, 0), (10, 0, 0), (0, 10, 0)), ((0, 1, 2),))
    fit = search.surface_fit(surface, surface)
    assert fit["p99"] < 1e-6
    points = search.surface_samples(surface.vertices, surface.triangles)
    np.testing.assert_array_equal(
        points, search.surface_samples(surface.vertices, surface.triangles)
    )
    assert points[:, 0].mean() == pytest.approx(10 / 3, abs=0.15)


@pytest.mark.parametrize("bounds", [(0, 4, 0, 4, 0, 4), (0, 4, 0, 0.1, 0, 2)])
def test_grid_capacity_is_bounded_and_covers_template(bounds):
    controls, spacing = search.control_grid(bounds)
    assert 64 <= len(controls) <= 200
    assert spacing > 0
    np.testing.assert_allclose(controls.min(axis=0), np.array(bounds)[::2])
    np.testing.assert_allclose(controls.max(axis=0), np.array(bounds)[1::2])


def test_search_preserves_originals_binds_working_targets_and_rejects_tampering(
    tmp_path, monkeypatch
):
    _, original = _review_ready_stage(tmp_path, monkeypatch)
    before = sha256_file(original.study_directory / "events.jsonl")
    created = search.create_search(original.study_directory, allow_checked_reduction=True)
    manifest = study._verify_manifest(created.study_directory)
    assert len(created.candidates) == 4
    assert sha256_file(original.study_directory / "events.jsonl") == before
    assert all(row["detail_check"]["status"] == "original"
               for row in manifest["fit_search"]["working_targets"])
    assert all(row["source_sha256"] == row["sha256"]
               for row in manifest["fit_search"]["working_targets"])
    for candidate in created.candidates:
        config = load_config(candidate.config_path)
        inputs = validate_input_paths(config, candidate.config_path)
        assert len(inputs.subjects) == original.plan.pilot_subject_count
        assert "working-targets" in str(inputs.input_directory)
        assert config["optimization"]["max_iterations"] == 40
        assert config["optimization"]["freeze_template"] is True
        assert config["optimization"]["freeze_control_points"] is True
        assert (
            inputs.template.read_bytes()
            == (
                original.study_directory
                / study._verify_manifest(original.study_directory)["inputs"]["template"]["copy"]
            ).read_bytes()
        )
    target = created.study_directory / manifest["fit_search"]["working_targets"][0]["copy"]
    target.write_text("changed")
    with pytest.raises(ValueError, match="working geometry"):
        study.load_reference_calibration_study(created.study_directory)


def test_fresh_search_uses_protected_originals_even_after_checked_screening(
    tmp_path, monkeypatch
):
    from diffeoforge import mesh_filter_worker

    _, original = _review_ready_stage(tmp_path, monkeypatch)
    previous = search.create_search(original.study_directory, allow_checked_reduction=True)
    monkeypatch.setattr(search, "TARGET_FACES", 1)
    monkeypatch.setattr(
        mesh_filter_worker, "run_mesh_filter",
        lambda *args, **kwargs: pytest.fail("Unexpected decimation"),
    )
    saved = previous.study_directory / study.STUDY_MANIFEST
    before = sha256_file(saved)
    created = search.create_search(
        original.study_directory,
        working_source=dict(directory=str(previous.study_directory), sha256=before),
    )
    root = created.study_directory
    manifest = study._verify_manifest(root)
    assert sha256_file(saved) == before
    assert manifest["fit_search"]["original_targets"] is True
    assert not (root / "working-targets").exists()
    targets = manifest["fit_search"]["working_targets"]
    expected = {r["filename"]: r["sha256"] for r in manifest["inputs"]["subjects"]}
    assert all(r["sha256"] == r["source_sha256"] == expected[r["filename"]]
               and not r["detail_check"]["attempts"] for r in targets)
    for candidate in created.candidates:
        config = load_config(candidate.config_path)
        inputs = validate_input_paths(config, candidate.config_path)
        assert inputs.input_directory == root / "inputs" / "subjects"
        assert {p.name: sha256_file(p) for p in inputs.subjects} == expected
    targets[0]["detail_check"]["status"] = "qualified"
    with pytest.raises(ValueError, match="requires its original"):
        search.verify_search(root, manifest)


def test_large_original_keeps_every_triangle_and_checks_the_final_block(tmp_path, monkeypatch):
    from diffeoforge import mesh_filter_worker, screening_detail

    monkeypatch.setattr(
        mesh_filter_worker, "run_mesh_filter",
        lambda *args, **kwargs: pytest.fail("Original targets must bypass decimation"),
    )
    # More than the default 20k budget, with a final face beyond a block boundary.
    n = 2 * search.TARGET_FACES + 1
    monkeypatch.setattr(screening_detail, "_FACE_BLOCK", n - 1)
    points = np.column_stack((np.arange(n + 2), np.arange(n + 2) % 2, np.zeros(n + 2)))
    faces = np.arange(n)[:, None] + np.arange(3)
    faces[1::2] = faces[1::2, ::-1]
    target = tmp_path / "long-strip.vtk"
    search.write_vtk_polydata(target, points, faces)
    row = dict(filename=target.name, copy=target.name, sha256=sha256_file(target))
    result = search._working_target(tmp_path, row, 0.1, original_only=True)
    assert result["faces"] == n
    assert result["sha256"] == row["sha256"] == sha256_file(target)
    assert result["copy"] == row["copy"]
    assert result["detail_check"]["status"] == "original"
    assert result["detail_check"]["attempts"] == []
    with pytest.raises(ValueError, match="changed during screening"):
        search._working_target(tmp_path, dict(row, sha256="0" * 64), 0.1, original_only=True)
    points[-1] = (points[-2] + points[-3]) / 2
    with pytest.raises(ValueError, match="nondegenerate"):
        screening_detail.prepare_target(points, faces, attachment_width=0.1, allow_reduction=False)


def test_finer_matching_falls_back_to_originals_without_changing_fit_settings(
    tmp_path, monkeypatch
):
    import copy

    from diffeoforge.screening_detail import KERNEL_FRACTION

    _, original = _review_ready_stage(tmp_path, monkeypatch)
    created = search.create_search(original.study_directory, allow_checked_reduction=True)
    manifest = study._verify_manifest(created.study_directory)
    candidate = created.candidates[0]
    config = load_config(candidate.config_path)
    width = config["model"]["attachment"]["kernel_width"]
    for row in manifest["fit_search"]["working_targets"]:
        # A synthetic recorded approximation suitable at this scale, too coarse at half-width.
        row["detail_check"].update(status="qualified", maximum=width * KERNEL_FRACTION * 0.75)
    source = created.study_directory
    directory = candidate.config_path.parent
    search.configure_trial(config, source, directory, manifest, candidate.candidate_id)
    assert "working-targets" in config["input"]["directory"]
    config["model"]["attachment"]["kernel_width"] = width / 2
    before = copy.deepcopy(config)
    search.configure_trial(config, source, directory, manifest, candidate.candidate_id)
    assert "inputs" in config["input"]["directory"]
    assert "working-targets" not in config["input"]["directory"]
    assert config["model"] == before["model"]
    assert config["optimization"] == before["optimization"]
    assert validate_input_paths(config, candidate.config_path).subject_count == (
        created.plan.pilot_subject_count
    )
    # Full confirmation remains full even when an approximation would be suitable.
    manifest["fit_search"]["confirmation_ids"] = [candidate.candidate_id]
    search.configure_trial(config, source, directory, manifest, candidate.candidate_id)
    assert "working-targets" not in config["input"]["directory"]


def test_legacy_working_targets_remain_readable_without_invented_detail_receipts(
    tmp_path, monkeypatch
):
    _, original = _review_ready_stage(tmp_path, monkeypatch)
    created = search.create_search(original.study_directory, allow_checked_reduction=True)
    manifest = study._verify_manifest(created.study_directory)
    candidate = created.candidates[0]
    manifest["fit_search"].pop("original_targets")
    for row in manifest["fit_search"]["working_targets"]:
        row.pop("detail_check")
    before = (created.study_directory / study.STUDY_MANIFEST).read_bytes()
    search.verify_search(created.study_directory, manifest)
    config = load_config(candidate.config_path)
    search.configure_trial(config, created.study_directory, candidate.config_path.parent,
                           manifest, candidate.candidate_id)
    assert "working-targets" in config["input"]["directory"]
    assert (created.study_directory / study.STUDY_MANIFEST).read_bytes() == before


def test_complete_search_refines_then_confirms_original_targets_without_qc(tmp_path, monkeypatch):
    runner, original = _review_ready_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(adaptive, "bind_learned_seed", seed_stub)

    def measured(root, manifest, candidate, run):
        originals = {
            r["filename"]: dict(p95=0.1, p99=0.2, mean=0.05, diagonal=1)
            for r in manifest["inputs"]["subjects"]
        }
        return dict(
            original_surface_fit=originals,
            fit_scope="full_targets"
            if candidate.candidate_id in manifest["fit_search"]["confirmation_ids"]
            else "screening",
        )

    monkeypatch.setattr(search, "measure_original_fit", measured)
    result = search.run_fit_search(runner)
    assert len(result.candidates) == 6
    assert not result.visual_reviews and not result.selected_candidate_ids
    assert len([c for c in result.candidates if c.metrics["fit_scope"] == "full_targets"]) == 1
    full = result.candidates[-1]
    config = load_config(full.config_path)
    assert "working-targets" not in config["input"]["directory"]
    assert config["model"]["deformation"].get("initial_momenta")
    assert config["optimization"]["freeze_template"] is False
    assert config["optimization"]["freeze_control_points"] is False
    evidence = study._stage_evidence(result, {})
    assert not any(e.converged for e in evidence[:-1])
    attempts = [c.attempts for c in result.candidates]
    reopened = search.run_fit_search(runner)
    assert [c.attempts for c in reopened.candidates] == attempts
    assert original.study_directory != reopened.study_directory


def test_exhausted_legacy_budget_no_longer_blocks_or_changes_saved_evidence(tmp_path, monkeypatch):
    runner, original = _review_ready_stage(tmp_path, monkeypatch)
    create = study.create_reference_calibration_study

    def legacy_create(*args, **kwargs):
        kwargs["fit_search"]["minutes"] = 15
        return create(*args, **kwargs)

    monkeypatch.setattr(study, "create_reference_calibration_study", legacy_create)
    created = search.create_search(original.study_directory)
    runner.study_directory = created.study_directory
    study._write_json(
        created.study_directory / "fit-search-budget.json",
        dict(limit_seconds=900, spent_seconds=900),
        overwrite=False,
    )
    files = [created.study_directory / name for name in (
        "fit-search-budget.json", study.STUDY_MANIFEST, "events.jsonl"
    )]
    before = {p: p.read_bytes() for p in files}
    calls = []
    monkeypatch.setattr(runner, "run_current_stage", lambda **k: calls.append(True) or created)
    search.run_fit_search(runner, single_stage=True)
    assert calls == [True] and not runner._cancel_requested
    assert {p: p.read_bytes() for p in files} == before


def test_manual_cancel_skips_work_and_releases_lock(tmp_path, monkeypatch):
    runner, original = _review_ready_stage(tmp_path, monkeypatch)
    created = search.create_search(original.study_directory)
    runner.study_directory = created.study_directory

    runner.request_cancel()
    monkeypatch.setattr(
        runner, "run_current_stage", lambda **k: pytest.fail("Started after manual cancellation")
    )
    result = search.run_fit_search(runner)
    assert runner._cancel_requested
    assert all(c.attempts == 0 for c in result.candidates)
    assert not (created.study_directory / "fit-search-active.lock").exists()


def test_tail_ranking_cannot_hide_one_bad_specimen_in_a_pooled_mean():
    from types import SimpleNamespace

    def candidate(p99):
        return SimpleNamespace(
            metrics=dict(
                invalid_face_count=0,
                original_surface_fit={
                    n: dict(p99=value, p95=value / 2, mean=0.01, diagonal=1)
                    for n, value in enumerate(p99)
                },
            )
        )

    assert search.fit_key(candidate([0.1, 0.1])) < search.fit_key(candidate([0.01, 0.5]))


def test_search_never_schedules_a_wall_clock_cancellation(tmp_path, monkeypatch):
    import threading

    runner, original = _review_ready_stage(tmp_path, monkeypatch)
    created = search.create_search(original.study_directory)
    runner.study_directory = created.study_directory
    monkeypatch.setattr(threading, "Timer", lambda *a, **k: pytest.fail("Deadline scheduled"))
    calls = []
    monkeypatch.setattr(runner, "run_current_stage", lambda **k: calls.append(True) or created)
    search.run_fit_search(runner, single_stage=True)
    assert calls == [True] and not runner._cancel_requested
    assert not (created.study_directory / "fit-search-budget.json").exists()


def test_callback_failure_releases_lock_and_reports_no_full_confirmation(tmp_path, monkeypatch):
    runner, original = _review_ready_stage(tmp_path, monkeypatch)
    created = search.create_search(original.study_directory)
    runner.study_directory = created.study_directory
    events = []

    def callback(event):
        events.append(event)
        if event["event"] == "fit_search_started":
            raise RuntimeError("Observer failed")

    monkeypatch.setattr(runner, "run_current_stage", lambda **k: pytest.fail("Engine launched"))
    with pytest.raises(RuntimeError, match="Observer failed"):
        search.run_fit_search(runner, event_callback=callback)
    assert not (created.study_directory / "fit-search-active.lock").exists()
    assert events[-1]["event"] == "fit_search_stopped"
    assert not events[-1]["full_target_completed"]
