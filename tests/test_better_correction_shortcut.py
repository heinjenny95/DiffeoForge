"""An inspected, provisional improvement may seed a correction only by explicit choice."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_full_review_comparisons import wait
from test_guided_direction_flow import _complete_with_regions, _regional_trial
from test_guided_feedback import decision
from test_pilot_journey_invariants import _register_geometry, _synthetic_frame
from test_starting_choice_journey import narrowed_better

from diffeoforge import guided_feedback as feedback
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge import regional_evaluation, result_report
from diffeoforge.desktop.pilot_correction_shortcut import (
    prepare_selected_correction,
    reviewed_reference,
    select_reviewed_fit,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.pilot_adaptive_fit import digest


def _bind_field(trial, monkeypatch):
    """Add the synthetic endpoint missing from the receipt-only test controller."""
    reports = {}
    _register_geometry(trial, reports)
    run = trial.candidates[0].run_directory
    previous = result_report.collect_run_report
    monkeypatch.setattr(result_report, "collect_run_report",
                        lambda root: reports[run] if Path(root) == run else previous(root))
    old_endpoint = regional_evaluation.endpoint
    monkeypatch.setattr(regional_evaluation, "endpoint", lambda c, subject=None:
                        None if c.run_directory == run else old_endpoint(c, subject))
    _synthetic_frame(trial, reports, monkeypatch)
    return run / "output" / reports[run].inventory[0]["path"]


@pytest.mark.parametrize("selection", ["matched_manual_regions", "automatic_regions"])
def test_local_search_never_offers_a_standard_shortcut(selection, monkeypatch):
    info = dict(target="test.vtk", phase="refine", strategy={selection: dict(local_residual=True)})
    monkeypatch.setattr(guided, "record", lambda _: info)
    assert reviewed_reference(SimpleNamespace(), "guided-varifold") is None


def test_better_can_prepare_from_exact_inspected_field_without_reopening(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from pilot_view_helpers import wait_pilot_view
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.reference_calibration_dialog import (
        CalibrationCandidateViewerDialog,
        CalibrationQcPair,
        ReferenceCalibrationDialog,
        candidate_review_payload,
    )

    _, current, identifier = _regional_trial(tmp_path, monkeypatch, mark_count=3)
    current = _complete_with_regions(current, monkeypatch, "improved", failed_guard=True)
    monkeypatch.setattr(study.ReferenceCalibrationStudyRunner, "run_current_stage",
                        lambda *_a, **_kw: pytest.fail("Review dispatched the optimizer"))
    root = current.study_directory
    candidate = current.candidates[0]
    target = guided.record(current)["target"]
    ref = reviewed_reference(current, identifier)
    assert ref == feedback.reference(current, identifier)
    endpoint = _bind_field(current, monkeypatch)
    original = root / study._verify_manifest(root)["inputs"]["subjects"][0]["copy"]
    pair = CalibrationQcPair("subject:" + target, target, original, endpoint, True,
                             sha256_file(original), sha256_file(endpoint))
    marks = deepcopy(guided.record(current)["feedback"]["regions"][-1:])
    marks[0]["radius"] *= 1.01
    expected = digest(marks)
    app = QApplication.instance() or QApplication([])
    viewer = CalibrationCandidateViewerDialog(
        root, candidate, pairs=(pair,), compact_review=True,
        guided_feedback_context=feedback.presentation(current, identifier),
        correction_warning_reasons=feedback.correction_warning_reasons(candidate),
    )
    viewer.show()
    try:
        wait(app, lambda: viewer.canvas.comparison_ready and
             viewer.guided_feedback.outcomes["better"].isEnabled())
        viewer._set_reviewed_regions(target, marks)
        viewer._update_review_progress()
        assert not viewer.use_for_correction_button.isVisible()
        viewer.guided_feedback.outcomes["better"].click()
        wait(app, lambda: viewer.use_for_correction_button.isVisible()
             and viewer.use_for_correction_button.isEnabled())
        for blocked in (dict(marks[0], purpose="fixed"), dict(marks[0], symptom="gap")):
            viewer._set_reviewed_regions(target, [*marks, blocked])
            viewer._update_review_progress()
            assert not viewer.use_for_correction_button.isVisible()
        viewer._set_reviewed_regions(target, marks)
        viewer._update_review_progress()
        wait(app, lambda: viewer.use_for_correction_button.isEnabled())
        assert not viewer.use_for_correction
        assert feedback.correction_warning_reasons(candidate)[0] in viewer.correction_warning.text()
        viewer.use_for_correction_button.click()
        assert viewer.use_for_correction and viewer.review_recorded
        review = candidate_review_payload(viewer, identifier)
        assert review["approved"] is False
        opinion = viewer.guided_feedback_decision
        assert opinion["outcome"] == "better"
    finally:
        viewer.close()
        app.processEvents()

    feedback.save_feedback(root, identifier, opinion)
    saved = study.record_reference_calibration_candidate_review(root, **review)
    assert feedback.starting_fit_choice(saved, identifier)["latest"] == ref
    journal = root / study.STUDY_EVENTS
    before = journal.read_bytes()
    assert select_reviewed_fit(root, identifier, ref, review) is True
    assert journal.read_bytes().startswith(before)
    chosen = study.load_reference_calibration_study(root)
    assert feedback.starting_fit_choice(chosen, identifier) is None
    assert feedback.selection(chosen, identifier) == ref
    assert chosen.visual_reviews == {identifier: False}
    assert feedback.severe_regression(chosen, identifier)
    assert digest(feedback.regions(chosen, identifier, target)) == expected
    event = study._load_events(root)[-1]
    assert event["event"] == "guided_starting_fit_selected"
    assert event["anatomical_approval_created"] is event["optimizer_started"] is False
    # Exercise the actual asynchronous review handoff up to the preparation worker.
    requests = []
    window = ReferenceCalibrationDialog(root)
    monkeypatch.setattr(window, "_start_pilot", lambda **kw: requests.append(kw))
    window.show()
    try:
        wait_pilot_view(window)
        assert not requests  # Simply reopening a saved fit is never an instruction to act.
        window._review_saved((root, root, identifier, False, False, None, (ref, marks)), chosen)
        wait_pilot_view(window)
        direction = window._prepared_view.guidance["fit_direction"]
        assert direction["mode"] == "trial" and direction["explicit_start"]
        assert direction["request"]["goal"] == "regional"
        assert direction["request"]["reference"] == ref
        assert digest(direction["request"]["regions"]) == expected
        assert len(requests) == 1, (window._guided_footer_action, window.status.text())
        action, key, payload = requests[0]["guided_action"]
        assert (action, key) == ("adaptive_bounded_fit", identifier)
        assert payload["goal"]["reference"] == ref
        assert digest(payload["goal"]["regions"]) == expected
        assert window._pending_correction is None
    finally:
        window.close()
        app.processEvents()


def test_shortcut_rejects_stale_review_or_wrong_fit_without_writing(tmp_path, monkeypatch):
    base, trial, identifier, target, _, remaining = narrowed_better(tmp_path, monkeypatch)
    root = trial.study_directory
    ref = feedback.reference(trial, identifier)
    review = dict(candidate_id=identifier, approved=False, reviewed_subjects=(target,),
                  subject_decisions={target: "fail"}, display_scopes={target: "preview"},
                  problem_regions={target: [remaining]})
    payload = decision(base, trial, "better") | dict(
        problem_regions=review["problem_regions"], display_scopes=review["display_scopes"])
    feedback.save_feedback(root, identifier, payload)
    current = study.record_reference_calibration_candidate_review(root, **review)
    pending = feedback.starting_fit_choice(current, identifier)
    assert pending["latest"] == ref
    journal = root / study.STUDY_EVENTS
    before = journal.read_bytes()
    stale = deepcopy(review)
    stale["problem_regions"][target][0]["radius"] *= 1.1
    for reference, payload in ((ref, stale), (feedback.reference(base, identifier), review)):
        with pytest.raises(ValueError):
            select_reviewed_fit(root, identifier, reference, payload)
        assert journal.read_bytes() == before
        assert feedback.starting_fit_choice(current, identifier) == pending


def test_shortcut_only_dispatches_a_fresh_bounded_proposal_for_the_same_areas(tmp_path):
    identifier, name = "guided-varifold", "synthetic.vtk"
    ref = dict(candidate_id=identifier, target=name, binding="reviewed")
    marks = [dict(center=[1, 0, 0], radius=2)]
    snapshot = SimpleNamespace(study_directory=tmp_path, visual_reviews={identifier: False})
    row = dict(selected=ref, problem_regions={name: marks})
    view = SimpleNamespace(snapshot=snapshot, guidance=dict(feedback={identifier: row}))
    proposal = dict(reference=ref, regions=deepcopy(marks), bounded_fit_available=True)
    action = (tmp_path, "adaptive_bounded_fit", identifier)
    calls = []
    window = SimpleNamespace(
        _prepared_view=view, _snapshot=snapshot, _worker=None, _view_closed=False,
        _view_loading=False, _restoring_search=False, _review_saving=False,
        study_directory=tmp_path, _guided_footer_goal=dict(goal=proposal),
        _guided_footer_action=action,
        next_step_button=SimpleNamespace(isHidden=lambda: False, isEnabled=lambda: True),
        _perform_final_next_step=lambda: calls.append(window._guided_footer_action),
    )
    request = ref, marks
    assert not prepare_selected_correction(window, deepcopy(view), request)
    assert not prepare_selected_correction(window, view, (dict(ref, binding="stale"), marks))
    assert not prepare_selected_correction(window, view, (ref, [dict(marks[0], radius=1)]))
    row["starting_fit_choice"] = dict(choice_required=True)
    assert not prepare_selected_correction(window, view, request)
    row["starting_fit_choice"] = None
    proposal["bounded_fit_available"] = False
    assert not prepare_selected_correction(window, view, request)
    proposal["bounded_fit_available"] = True
    window._guided_footer_action = (tmp_path, "run", identifier)
    assert not prepare_selected_correction(window, view, request)
    assert calls == []
    window._guided_footer_action = action
    assert prepare_selected_correction(window, view, request)
    assert calls == [action]
