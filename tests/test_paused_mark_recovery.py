"""Later brushes on a refined surface must not replace the first comparison's areas."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_adaptive_execution_profile import _seed
from test_adaptive_first_review import _desktop
from test_adaptive_presentation import files
from test_pilot_adaptive_run import action as action
from test_pilot_error_recovery import settle

from diffeoforge import guided_strategy
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.pilot_auto_correction import MANUAL_VERSION
from diffeoforge.reconstruction_feedback import material_mask, topology_sha256
from diffeoforge.reference_finite_accepted_guard import DECLARATION as GUARD
from diffeoforge.reference_varifold import LOCAL_PROFILE


def _paused_manual_search(action, monkeypatch):
    """Use a real journal with synthetic measurements and no backend process."""
    _seed(monkeypatch)
    action.base.attachment_comparison["guided"] = dict(screen_trials_spent=6)
    action.arguments["spent"] = 6
    faces = [[0, 1, 2], [1, 2, 3], [2, 3, 4]]
    topology = topology_sha256(range(5), faces)
    action.marks[:] = [
        dict(action.marks[0], center=[i, 0, 0], reconstruction=dict(
            sha256="a"*64, topology_sha256=topology, face_ids=[i]))
        for i in range(3)
    ]
    feedback = action.arguments["feedback"]
    feedback["baseline"] = [dict(feedback["baseline"][0], region=m) for m in action.marks]
    feedback["global_baseline"] = dict(repeats=[dict(p95=1., p99=2.)]*2)
    limits = native.global_tails(feedback["global_baseline"])
    action.arguments["strategy"]["matched_manual_regions"] = dict(
        version=MANUAL_VERSION, trigger="manual_areas", local_residual=True,
        marks_sha256=policy.digest(action.marks), manual_marks_sha256="b"*64)
    baseline, stage = native.baseline_receipt, native.stage_receipt

    def measured(*args, **kwargs):
        return dict(baseline(*args, **kwargs), green_errors={}, global_tails=limits)

    def rejected(*args, **kwargs):
        return dict(stage(*args, **kwargs), green_errors={}, red_errors=dict(R0=7., R1=5., R2=6.),
                    global_tails=limits, accepted=False,
                    quality_warnings=["spatial_resolution_sufficient"])

    monkeypatch.setattr(native, "baseline_receipt", measured)
    monkeypatch.setattr(native, "stage_receipt", rejected)
    batch = guided._batch

    def local_batch(**kwargs):
        snapshot = batch(**kwargs)
        path = snapshot.candidates[0].config_path
        config = json.loads(path.read_bytes())
        config["project"]["parameter_provenance"].update(
            execution_profile=LOCAL_PROFILE, finite_accepted_guard=GUARD,
            regional_fit={"test": True})
        config["runtime"].update(device="cuda", kernel_backend="keops")
        config["model"] = dict(attachment=dict(type="varifold"))
        config["optimization"]["method"] = "lbfgs"
        path.write_text(json.dumps(config))
        return snapshot

    monkeypatch.setattr(guided, "_batch", local_batch)
    first = action.prepare_iterative(action.arguments)
    assert adaptive.run(_desktop(action, first)) is first
    first.current_stage.stage_id = "one"
    identifier = first.candidates[0].candidate_id
    # Inherit two brushes, then draw two on new faces of the refined grid.
    refined = topology_sha256(range(6), [*faces, [3, 4, 5]])
    latest = deepcopy(action.marks[:2]) + [
        dict(action.marks[2], center=[i, 1, 0], reconstruction=dict(
            sha256="c"*64, topology_sha256=refined, face_ids=[i]))
        for i in (2, 3)
    ]
    first.problem_regions[identifier] = {"target.vtk": latest}

    def state(snapshot, **kwargs):
        return dict(feedback={identifier: dict(
            selected=action.seed, choices=[dict(reference=action.seed, label="Test 6 · Varifold")],
            problem_regions=snapshot.problem_regions[identifier])})

    def proposals(snapshot, context):
        rows = context["feedback"][identifier]["problem_regions"]["target.vtk"]
        material_mask(range(5), faces, rows)
        pytest.fail("The new reconstruction brushes cannot map backwards onto the old fit")

    monkeypatch.setattr(guided_strategy, "state", state)
    monkeypatch.setattr(guided_strategy, "prepare_proposals", proposals)
    return first


@pytest.fixture(scope="module")
def calibration_ui():
    # Import before the function-scoped action fixture replaces the study
    # loader. The dialog keeps its own reference after monkeypatch teardown.
    from diffeoforge.desktop import reference_calibration_dialog

    return reference_calibration_dialog


@pytest.mark.parametrize("approved", [False, True])
def test_review_failure_keeps_only_verified_explicit_continuation(
    action, monkeypatch, approved, calibration_ui,
):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel

    from diffeoforge.desktop.pilot_view_preparation import _guidance

    ui = calibration_ui
    app = QApplication.instance() or QApplication([])
    first = _paused_manual_search(action, monkeypatch)
    first.visual_reviews[first.candidates[0].candidate_id] = approved
    review = dict(sequence=0, previous_hash=None, approved=approved,
                  problem_regions=first.problem_regions[first.candidates[0].candidate_id])
    review["event_hash"] = study._canonical_hash(review)
    journal = first.study_directory / "visual-reviews.json"
    journal.write_text(json.dumps(dict(records=[review])))
    token = adaptive.presentation(first)["next_stage"]
    assert bool(token) is not approved
    if token:
        assert token["review_head"] == review["event_hash"]
    before = files(first.study_directory.parent)
    latest = deepcopy(first.problem_regions)
    guidance = _guidance(first, {})
    assert "mark_review_failure" in guidance
    assert (guidance.get("bounded_adaptive") or {}).get("next_stage") == token
    assert "bounded_adaptive" not in _guidance(first, {}, local_worker=True)
    prepared = SimpleNamespace(snapshot=first, guidance=guidance)
    monkeypatch.setattr(ui, "prepare_pilot_view", lambda *_: prepared)
    invoked = []
    dialog = ui.ReferenceCalibrationDialog(first.study_directory)
    monkeypatch.setattr(dialog, "_start_pilot", lambda **kwargs: invoked.append(kwargs))
    dialog._pending_continue_stage = True
    dialog._pending_correction = {"stale": True}
    dialog.show()
    try:
        settle(app, dialog)
        app.processEvents()  # Present widgets added by the queued verification result.
        assert dialog._prepared_view is None
        assert not dialog._pending_continue_stage and dialog._pending_correction is None
        assert dialog.next_step_button.isVisible() and dialog.next_step_button.isEnabled()
        assert "Review marks" in dialog.next_step_button.text()
        assert not invoked and action.launches == [40]
        assert first.problem_regions == latest and files(first.study_directory.parent) == before
        note = dialog.content.findChild(QLabel, "pausedSearchAreas")
        if approved:
            assert note is None or note.isHidden()
            assert dialog.start_button.isHidden() or not dialog.start_button.isEnabled()
            return
        assert note and note.isVisible() and "3 original area" in note.text()
        assert "560" in note.text() and "remaining" in note.text()
        assert any("Test 7 · target.vtk" in label.text()
                   for label in dialog.content.findChildren(QLabel))
        assert dialog.start_button.isVisible() and dialog.start_button.isEnabled()
        assert dialog.start_button.text() == "Continue adaptive search"
        dialog.start_button.click()
        assert invoked == [dict(adaptive=False, adaptive_continuation=token)]
        dialog._view_failed(first.study_directory, "Changed evidence")
        dialog.start_button.click()
        assert len(invoked) == 1
        # A changed review cannot silently fall back to dispatching a fresh fit.
        with pytest.raises(ValueError, match="review has changed"):
            adaptive.run(_desktop(action, first, dict(token, review_head=None)))
        assert action.launches == [40] and files(first.study_directory.parent) == before
    finally:
        dialog.close()

    adaptive.run(_desktop(action, first, invoked[0]["adaptive_continuation"]))
    assert action.launches == [40, 40, 40]
    assert all(call["feedback"]["regions"] == action.marks for call in action.args_seen)
    journal_key = journal.relative_to(first.study_directory.parent).as_posix()
    assert journal.read_bytes() == before[journal_key]
    assert first.problem_regions == latest
