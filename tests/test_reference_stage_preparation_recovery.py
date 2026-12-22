"""Synthetic interrupted stage transitions, with no native execution."""

import errno
import json
import os
from pathlib import Path

import pytest
from test_reference_calibration_study import _approve_for_test, _review_ready_stage

from diffeoforge import reference_calibration_study as study
from diffeoforge.cli import main


@pytest.fixture
def reviewed(tmp_path, monkeypatch):
    runner, first = _review_ready_stage(tmp_path, monkeypatch)
    root = first.study_directory
    for candidate in first.candidates[:2]:
        _approve_for_test(root, candidate.candidate_id)

    def never_run(*args, **kwargs):
        pytest.fail("A stage transition must not submit another fit")

    monkeypatch.setattr(runner, "_controller_factory", never_run)
    return runner, first


def _select(first, choice=0, **approvals):
    return study.record_reference_calibration_stage_review(
        first.study_directory, selected_candidate_id=first.candidates[choice].candidate_id,
        visual_approvals=approvals,
    )[0]


def _files(directory):
    return {p: (p.read_bytes(), p.stat().st_mtime_ns)
            for p in directory.rglob("*") if p.is_file()}


def _stop_at(patch, boundary):
    append = study._append_event

    def stop(root, kind, payload):
        if kind == boundary == "stage_prepared":
            raise OSError(errno.ENOSPC, "disk full")
        event = append(root, kind, payload)
        if kind == boundary:
            raise InterruptedError("simulated stop")
        return event

    patch.setattr(study, "_append_event", stop)


@pytest.mark.parametrize("boundary", ["stage_selected", "stage_prepared"])
def test_reopen_pending_stage_and_resume_same_choice_only(
    reviewed, monkeypatch, capsys, boundary,
):
    runner, first = reviewed
    root = first.study_directory
    selected = first.candidates[0]
    with monkeypatch.context() as patch, pytest.raises(OSError):
        _stop_at(patch, boundary)
        _select(first)
    before = _files(root)
    history = study._load_events(root)
    assert history[-1]["event"] == "stage_selected"
    pending = study.load_reference_calibration_study(root)
    assert pending.status == "preparation_pending"
    assert pending.current_stage == first.current_stage
    assert pending.selected_candidate_ids == {"attachment": selected.candidate_id}
    assert pending.candidates == first.candidates
    assert main(["reference-calibration-study-status", str(root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preparation_pending"
    with pytest.raises(study.ReferenceCalibrationStudyError, match="preparation"):
        runner.run_current_stage()
    with pytest.raises(study.ReferenceCalibrationStudyError, match="recorded"):
        _select(first, 1)
    with pytest.raises(study.ReferenceCalibrationStudyError, match="recorded"):
        _select(first, **{selected.candidate_id: False})
    assert before == _files(root)

    second = _select(first)
    assert second.current_stage == second.plan.stages[1]
    assert second.status == "ready"
    assert second.selected_candidate_ids == pending.selected_candidate_ids
    assert second.candidates[-1].status == "completed"
    kept = study.calibration_candidate_run_directory(second.candidates[-1])
    assert kept == selected.run_directory
    assert all(c.attempts == 0 for c in second.candidates)
    later = study._load_events(root)
    assert later[:len(history)] == history
    assert [e["event"] for e in later[len(history):]] == [
        "stage_prepared", "stage_retained", "candidate_completed",
    ]
    assert all((path.read_bytes(), path.stat().st_mtime_ns) == witness
               for path, witness in before.items() if path.name != study.STUDY_EVENTS)
    assert study.load_reference_calibration_study(root) == second
    assert study._load_events(root) == later


def test_seed_copy_and_partial_candidate_publication_survive_repeated_stops(
    reviewed, monkeypatch,
):
    from diffeoforge import reference_adaptive_calibration as adaptive

    _, first = reviewed
    root = first.study_directory
    directory = root / "stages" / "02-deformation"
    original = _files(root / "stages")

    def failed_copy(snapshot, identifier, destination):
        partial = destination / "adaptive-seed" / "template.vtk"
        partial.parent.mkdir(parents=True)
        partial.write_bytes(b"partial")
        raise OSError(errno.ENOSPC, "disk full copying")

    with monkeypatch.context() as patch, pytest.raises(OSError, match="disk full copying"):
        patch.setattr(adaptive, "bind_learned_seed", failed_copy)
        _select(first)
    history = study._load_events(root)
    assert history[-1]["event"] == "stage_selected"
    assert not (root / "stage-seeds").exists()
    publish = Path.rename if os.name == "nt" else os.link

    def publish_one(source, target, *args, **kwargs):
        result = publish(source, target, *args, **kwargs)
        if directory in Path(target).parents and Path(target).name == "atlas.yaml":
            raise InterruptedError("lost after one config")
        return result

    with monkeypatch.context() as patch, pytest.raises(InterruptedError, match="one config"):
        if os.name == "nt":
            patch.setattr(Path, "rename", publish_one)
        else:
            patch.setattr(os, "link", publish_one)
        _select(first)
    existing = _files(directory)
    assert len(existing) == 1
    assert study._load_events(root) == history
    second = _select(first)
    assert len([c for c in second.candidates if c.status == "pending"]) > 1
    assert _files(root / "stages" / "01-attachment") == original
    assert existing.items() <= _files(directory).items()


def test_disk_full_during_ledger_commit_preserves_choice_and_retained_evidence(
    reviewed, monkeypatch,
):
    from diffeoforge import atomic_io
    from diffeoforge.pilot_projection_worker import stage_lock

    _, first = reviewed
    root = first.study_directory
    ledger = root / study.STUDY_EVENTS
    replace = atomic_io.replace_atomically

    def refuse_commit(source, target):
        if target == ledger and b'"event":"stage_retained"' in source.read_bytes():
            raise OSError(errno.ENOSPC, "disk full publishing")
        replace(source, target)

    with monkeypatch.context() as patch, pytest.raises(OSError, match="disk full publishing"):
        patch.setattr(atomic_io, "replace_atomically", refuse_commit)
        _select(first)
    history = ledger.read_bytes()
    assert study.load_reference_calibration_study(root).status == "preparation_pending"
    retained = _files(root / "retained-fits")
    assert len(retained) == 2
    with stage_lock(root, "stage-preparation"), pytest.raises(ValueError, match="active"):
        _select(first)
    assert ledger.read_bytes() == history
    _select(first)
    assert ledger.read_bytes().startswith(history)
    assert _files(root / "retained-fits") == retained
    assert sum(e["event"] == "stage_retained" for e in study._load_events(root)) == 1


def test_retention_recovery_in_desktop_reuses_frozen_decision(reviewed, monkeypatch):
    pytest.importorskip("PySide6")

    from pilot_view_helpers import wait_pilot_view
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.reference_calibration_dialog import (
        ReferenceCalibrationDialog,
        _CalibrationStageWorker,
    )
    from diffeoforge.reference_stage_retention import keep_previous_fit

    runner, first = reviewed
    root = first.study_directory
    second = _select(first)
    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        _stop_at(patch, "stage_selected")
        keep_previous_fit(root)
    before = _files(root)
    application = QApplication.instance() or QApplication([])
    dialog = ReferenceCalibrationDialog(root)
    try:
        wait_pilot_view(dialog)
        assert before == _files(root)
        assert dialog.start_button.isHidden() and dialog.selection_combo.isHidden()
        choice = second.candidates[-1].candidate_id
        assert choice in dialog.status.text()
        assert dialog.advance_button.text() == "Resume stage preparation"
        calls = []
        monkeypatch.setattr(dialog, "_start_pilot", lambda **kwargs: calls.append(kwargs))
        dialog.advance_button.click()
        assert calls == [dict(adaptive=False, stage_selection_id=choice)]
        worker = _CalibrationStageWorker(runner, stage_selection_id=choice)
        worker.run()
        assert worker.error_message is None and worker.is_finished
        third = study.load_reference_calibration_study(root)
        assert third.current_stage.order == 3
        assert third.candidates[-1].metrics == first.candidates[0].metrics
        assert [e["selection_mode"] for e in study._load_events(root)
                if e["event"] == "stage_selected"] == [
            "researcher_manual", "researcher_retained_approved_fit",
        ]
    finally:
        dialog.close()
        application.processEvents()


def test_repeated_failure_with_old_empty_candidate_directory(reviewed, monkeypatch, capsys):
    _, first = reviewed
    root = first.study_directory
    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        _stop_at(patch, "stage_selected")
        _select(first)
    stage = first.plan.stages[1]
    directory = root / "stages" / "02-deformation" / stage.candidates[0].candidate_id
    directory.mkdir(parents=True)
    with monkeypatch.context() as patch, pytest.raises(OSError, match="disk full"):
        _stop_at(patch, "stage_prepared")
        _select(first)
    assert (directory / "atlas.yaml").is_file()
    assert main(["reference-calibration-study-status", str(root)]) == 0
    selected = first.candidates[0].candidate_id
    assert f"--select {selected}" in capsys.readouterr().out
    assert main(["reference-calibration-study-review", str(root), "--select", selected]) == 0
    assert study.load_reference_calibration_study(root).current_stage.stage_id == stage.stage_id
    assert sum(e["event"] == "stage_selected" for e in study._load_events(root)) == 1


def test_provisional_choice_survives_retry_and_does_not_skip_numerical_stage(
    tmp_path, monkeypatch,
):
    from test_reference_provisional_selection import _capped, _choose

    from diffeoforge.reference_stage_retention import keep_previous_fit

    _, first, candidate = _capped(tmp_path, monkeypatch)
    root = first.study_directory
    _approve_for_test(root, candidate.candidate_id)
    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        _stop_at(patch, "stage_selected")
        _choose(first, candidate)
    second = _select(first)
    assert second.candidates[-1].metrics["converged"] is False
    third = keep_previous_fit(root)
    with monkeypatch.context() as patch, pytest.raises(OSError, match="disk full"):
        _stop_at(patch, "stage_prepared")
        keep_previous_fit(root)
    assert study.load_reference_calibration_study(root).current_stage == third.current_stage
    fourth = keep_previous_fit(root)
    assert fourth.status == "ready" and fourth.current_stage.order == 4
    assert all(c.status == "pending" and c.attempts == 0 for c in fourth.candidates)
    selected = [e for e in study._load_events(root) if e["event"] == "stage_selected"]
    assert len(selected) == 3 and all(e.get("iteration_limit_provisional") for e in selected)
    assert not fourth.visual_reviews and not fourth.integration_tolerances


def test_malformed_or_ambiguous_decision_cannot_authorize_preparation(reviewed, monkeypatch):
    _, first = reviewed
    root = first.study_directory
    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        _stop_at(patch, "stage_selected")
        _select(first)
    ledger = root / study.STUDY_EVENTS
    events = study._load_events(root)
    last = events[-1]
    for fields in [
        {"candidate_id": "unknown"},
        {"parameter_values": {"noise_std": 0.1}},
        {"visual_approvals": []},
        {"selection_mode": "unknown"},
        {"assessment": {"fingerprint": "unbound"}},
    ]:
        altered = dict(last, **fields)
        del altered["event_hash"]
        altered["event_hash"] = study._canonical_hash(altered)
        ledger.write_bytes(b"".join((study._canonical_json(e) + "\n").encode()
                                    for e in [*events[:-1], altered]))
        before = _files(root)
        with pytest.raises(study.ReferenceCalibrationStudyError):
            _select(first)
        assert _files(root) == before
    duplicate = dict(last, sequence=len(events), previous_hash=last["event_hash"])
    del duplicate["event_hash"]
    duplicate["event_hash"] = study._canonical_hash(duplicate)
    ledger.write_bytes(b"".join((study._canonical_json(e) + "\n").encode()
                                for e in [*events, duplicate]))
    before = _files(root)
    with pytest.raises(study.ReferenceCalibrationStudyError, match="duplicate"):
        _select(first)
    assert _files(root) == before


def test_source_changed_during_copy_is_rechecked_before_publication(reviewed, monkeypatch):
    from diffeoforge import reference_adaptive_calibration as adaptive

    _, first = reviewed
    root = first.study_directory
    bind = adaptive.bind_learned_seed

    def replace_evidence(*args):
        seed = bind(*args)
        (first.candidates[0].run_directory / "result.json").write_bytes(b"changed")
        return seed

    monkeypatch.setattr(adaptive, "bind_learned_seed", replace_evidence)
    with pytest.raises(study.ReferenceCalibrationStudyError, match="evidence changed"):
        _select(first)
    assert study._load_events(root)[-1]["event"] == "stage_selected"
    assert not (root / "stage-seeds").exists()


def test_invalid_directory_does_not_create_preparation_lease(tmp_path):
    for path in (tmp_path / "missing", tmp_path):
        with pytest.raises(study.ReferenceCalibrationStudyError):
            study.record_reference_calibration_stage_review(
                path, visual_approvals={}, selected_candidate_id="attachment-01",
            )
    assert not list(tmp_path.iterdir())


def test_recovery_with_imported_retained_decisions_keeps_parent_bytes(tmp_path, monkeypatch):
    from test_reference_calibration_study import _metrics

    from diffeoforge.reference_stage_retention import keep_previous_fit

    runner, first = _review_ready_stage(tmp_path, monkeypatch)
    parent = first.study_directory
    _approve_for_test(parent, first.candidates[0].candidate_id)
    _select(first)
    keep_previous_fit(parent)
    offsets = iter(range(1, 100))

    def collect(run):
        atlas = run / "atlas.vtk"
        atlas.write_text("synthetic", encoding="utf-8")
        return _metrics(atlas, next(offsets) / 1000)

    monkeypatch.setattr(study, "collect_reference_calibration_run_metrics", collect)
    third = runner.run_current_stage()
    name = third.plan.selected_pilot_subjects[0].filename
    study.record_reference_calibration_candidate_review(
        parent, candidate_id="noise-retained", approved=False, reviewed_subjects=(name,),
        subject_decisions={name: "fail"}, display_scopes={name: "preview"},
    )
    original = _files(parent)
    child = tmp_path / "noise-successor"
    study.create_reference_calibration_search_extension_study(
        parent, child, safety_limits={"noise_std": (1e-10, 100.0)},
    )
    runner.study_directory = child
    expanded = runner.run_current_stage()
    _approve_for_test(child, expanded.candidates[0].candidate_id)
    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        _stop_at(patch, "stage_selected")
        _select(expanded)
    pending = study.load_reference_calibration_study(child)
    assert pending.selected_candidate_ids["deformation"] == "deformation-retained"
    assert pending.current_stage.order == 3 and pending.status == "preparation_pending"
    fourth = _select(expanded)
    assert fourth.current_stage.order == 4 and fourth.status == "ready"
    assert fourth.selected_candidate_ids == pending.selected_candidate_ids
    assert _files(parent) == original


def test_interrupted_adaptive_selection_still_uses_original_seed(tmp_path, monkeypatch):
    from test_reference_adaptive_calibration import setup_search

    from diffeoforge.reference_adaptive_calibration import run_adaptive_stage

    runner, _ = setup_search(tmp_path, monkeypatch)
    first = run_adaptive_stage(runner)
    choice = next(i for i, c in enumerate(first.candidates)
                  if c.candidate_id.startswith("adaptive-"))
    candidate = first.candidates[choice]
    root = first.study_directory
    _approve_for_test(root, candidate.candidate_id)
    with monkeypatch.context() as patch, pytest.raises(OSError, match="disk full"):
        _stop_at(patch, "stage_prepared")
        _select(first, choice)
    assert study.load_reference_calibration_study(root).status == "preparation_pending"
    second = _select(first, choice)
    kept = study.calibration_candidate_run_directory(second.candidates[-1])
    assert kept == candidate.run_directory
    prepared = next(e for e in study._load_events(root)
                    if e["event"] == "stage_prepared" and e["stage_id"] == "deformation")
    assert prepared["continuation_seed"]["candidate_id"] == candidate.candidate_id


@pytest.mark.parametrize("artifact", ["seed", "yaml", "run", "source", "approval", "extra"])
def test_conflicting_files_or_changed_evidence_block_reuse(reviewed, monkeypatch, artifact):
    _, first = reviewed
    root = first.study_directory
    with monkeypatch.context() as patch, pytest.raises(OSError, match="disk full"):
        _stop_at(patch, "stage_prepared")
        _select(first)
    directory = root / "stages" / "02-deformation"
    candidate = first.candidates[0]
    path = dict(
        seed=next((root / "stage-seeds").rglob("*.vtk")),
        yaml=next(directory.rglob("atlas.yaml")),
        run=candidate.run_directory / "result.json",
        source=candidate.config_path,
        extra=directory / "unknown",
        approval=root / "visual-reviews.json",
    )[artifact]
    path.write_bytes(b"tamper")
    before = _files(root)
    with pytest.raises(ValueError):
        _select(first)
    assert _files(root) == before
