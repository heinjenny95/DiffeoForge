"""Verify automatic preparation and explicit manual alternatives on real Qt controls."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel


@pytest.fixture
def unmarked(panel):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    p, w = panel, panel.window
    identifier = p.candidate.candidate_id
    p.snapshot.attachment_comparison.pop("regional_objective")
    p.candidate.metrics["attachment_comparison"]["subjects"]["specimen.vtk"].clear()
    ref = dict(retained_reference(w.study_directory), directory=str(w.study_directory))
    data = p.guidance["feedback"][identifier]
    data.update(selected=ref, feedback=None)
    p.offer = dict(identifier=identifier, title="Prepare automatic correction",
                   reason="Find areas with large surface distances.",
                   reference=ref, source_sha256="b" * 64)
    p.guidance.update(automatic_correction=deepcopy(p.offer), fit_direction=dict(
        mode="inputs", identifier=identifier, current=ref, reason="Inspect the alignment."))
    w._prepared_view = SimpleNamespace(snapshot=p.snapshot, guidance=p.guidance)
    w.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(w))
    return p


@pytest.mark.parametrize("minutes", [None, 48])
def test_unmarked_preparation_preserves_the_offer_and_manual_review(unmarked, minutes):
    from PySide6.QtWidgets import QComboBox, QPushButton

    from diffeoforge import pilot_assistant
    from diffeoforge.desktop.pilot_assistant_context import context_for_view

    p, w = unmarked, unmarked.window
    p.render()
    assert w._pilot_route[3] is w.next_step_button
    assert w.next_step_button.text() == p.offer["title"]
    assert w.status.text().startswith(p.offer["reason"]) and "Choose Run" in w.status.text()
    assert w.start_button.isHidden() and w.review_next_button.isVisible()
    assert not any(c.isVisible() for c in w.content.findChildren(QComboBox))
    inspect = next(b for b in w.content.findChildren(QPushButton)
                   if b.property("pilotCandidate") == p.offer["identifier"])
    assert "mark areas" in inspect.text() and inspect.isVisible()
    inspect.click()
    assert p.inspected == [p.candidate] and not p.invoked
    context, callbacks = context_for_view(w, w._prepared_view)
    assert context["facts"]["next_reason"] == p.offer["reason"]
    assert context["facts"]["next_label"] == p.offer["title"]
    assert "review" in callbacks
    answer = pilot_assistant.reply(context, "What should I do next?")
    assert answer["verified"] and p.offer["title"] in answer["message"]
    assert not answer["actions"]  # Chat may point to preparation but never dispatch it.
    clock = w._guided_footer_time
    assert clock.isVisible() and not clock.limit.isChecked()
    expected = deepcopy(p.offer)
    if minutes:
        clock.limit.click()
        clock.minutes.setValue(minutes)
        expected["wall_seconds"] = minutes * 60
    w._review_saving = True
    w.next_step_button.click()
    assert not p.invoked
    w._review_saving = False
    w.next_step_button.click()
    assert p.invoked == [((), dict(adaptive=False, guided_action=(
        "adaptive_auto_correction", p.offer["identifier"], expected)))]
    assert p.guidance["automatic_correction"] == p.offer
    assert p.snapshot.visual_reviews == {p.offer["identifier"]: False}


@pytest.mark.parametrize("rated", [False, True])
def test_settled_pair_uses_only_the_chosen_arm_without_inventing_a_rating(unmarked, rated):
    from PySide6.QtWidgets import QComboBox

    from diffeoforge.desktop.pilot_assistant_context import context_for_view

    p, w = unmarked, unmarked.window
    other = deepcopy(p.candidate)
    other.candidate_id, other.label = "guided-current", "Current"
    p.snapshot.candidates = (other, p.candidate)
    p.snapshot.attachment_comparison["methods"][other.candidate_id] = "current"
    p.info.update(phase="screen", goal=None)
    p.guidance.update(preference=p.offer["reference"], fit_direction=None,
                      provisional_comparison=dict(eligible=True, available=False,
                                                  explanation="Both fits were inspected."))
    p.guidance["allowed"][other.candidate_id] = True
    if not rated:
        p.snapshot.visual_reviews.clear()
    original = deepcopy(p.snapshot.visual_reviews)
    p.render()
    assert w._method_comparison_view is None
    assert w._guided_review_target["candidate_id"] == p.candidate.candidate_id
    assert not w._guided_review_target["pending"]
    assert w._guided_footer_action[1:] == ("adaptive_auto_correction", p.candidate.candidate_id)
    assert w._pilot_route[3] is w.next_step_button
    selector = w.content.findChild(QComboBox, "pilotAdjustment-" + p.candidate.candidate_id)
    selector.setCurrentIndex(selector.findData("motion"))
    assert w._guided_footer_action[1:] == ("adaptive_recover", p.candidate.candidate_id)
    assert w._guided_footer_time.isHidden()
    context, _ = context_for_view(w, w._prepared_view)
    assert context["facts"]["next_label"] != p.offer["title"]
    selector.setCurrentIndex(0)
    assert w.next_step_button.text() == p.offer["title"] and w._guided_footer_time.isVisible()
    w.next_step_button.click()
    assert p.invoked == [((), dict(adaptive=False, guided_action=(
        "adaptive_auto_correction", p.candidate.candidate_id, p.offer)))]
    assert p.snapshot.visual_reviews == original


@pytest.mark.parametrize("case", ["missing", "marks", "unrated", "invalid", "running", "pending"])
def test_automatic_offer_does_not_override_existing_gates(unmarked, case):
    p, w = unmarked, unmarked.window
    identifier = p.candidate.candidate_id
    if case == "missing":
        del p.guidance["automatic_correction"]
    elif case == "marks":
        p.guidance["feedback"][identifier]["problem_regions"] = {
            "specimen.vtk": [dict(purpose="problem", symptom="detail")]}
    elif case == "unrated":
        p.snapshot.visual_reviews.clear()
        p.guidance["feedback"][identifier]["current_inspected"] = False
    elif case == "invalid":
        p.guidance["allowed"][identifier] = False
    elif case == "running":
        w._worker = object()
    elif case == "pending":
        p.candidate.status = "pending"
    p.render()
    assert not w._guided_footer_action or w._guided_footer_action[1] != "adaptive_auto_correction"
    if case in {"missing", "marks"}:
        assert w._guided_footer_action[1] == "fit_direction_inputs"
    assert not p.invoked


@pytest.mark.parametrize("issue", [
    "alignment", "topology", "view", "gap", "position", "cleared", "needs_correction",
])
def test_explicit_input_or_edit_concerns_outrank_automatic_detection(unmarked, issue):
    p = unmarked
    identifier = p.candidate.candidate_id
    data = p.guidance["feedback"][identifier]
    if issue == "cleared":
        data["cleared_region_subjects"] = [p.info["target"]]
    elif issue == "needs_correction":
        p.guidance["input_review"] = dict(identifier=identifier, reference=p.offer["reference"],
                                            decision=issue)
    else:
        data["feedback"] = dict(symptom=issue, outcome="same")
    p.render()
    assert p.window._guided_footer_action[1] == "fit_direction_inputs"
    assert not p.invoked


def test_manual_fallback_is_bound_to_the_failed_review_and_dialog(unmarked):
    p, w = unmarked, unmarked.window
    w._manual_correction = (w.study_directory, p.offer, "Check the saved fit.")
    p.render()
    assert w._guided_footer_action[1] == "manual_correction"
    assert not w._guided_footer_time
    p.guidance["automatic_correction"]["review_head"] = "0" * 64
    p.render()
    assert w._guided_footer_action[1] == "adaptive_auto_correction"
    assert not p.invoked


@pytest.mark.parametrize("status", ["pending", "completed"])
def test_prepared_and_completed_fits_identify_system_selected_areas(panel, status):
    from PySide6.QtWidgets import QLabel

    p = panel
    p.info.update(goal="regional", strategy=dict(automatic_regions=dict(version=1)))
    p.candidate.status = status
    p.snapshot.visual_reviews.clear()
    p.guidance.update(bounded_adaptive=bounded(closed=status == "completed"), feedback={},
                      proposals={}, regional_scope=dict(text="This trial: improve A, B."))
    p.render()
    note = p.window.content.findChild(QLabel, "automaticCorrectionAreas")
    assert note.isVisible() and "surface distances" in note.text()
    assert "anatomy" in note.text()
    assert not p.invoked and not p.snapshot.visual_reviews


def test_real_preference_event_reopens_the_unrated_arm_for_preparation(tmp_path, monkeypatch):
    """Exercise the saved preference through the actual view worker and review routing."""
    from PySide6.QtWidgets import QPushButton
    from test_guided_pilot import run_batch
    from test_interactive_pilot import initial
    from test_pilot_dead_end_journeys import dialog_for
    from test_pilot_route_journeys import _click_and_wait, _forbid_optimizer, _primary, _wait_for
    from test_provisional_method_compare import _bind_previews

    from diffeoforge import pilot_adaptive_native, pilot_auto_correction, pilot_auto_regions

    snapshot = run_batch(initial(tmp_path), monkeypatch)
    _bind_previews(snapshot, tmp_path, monkeypatch)
    _forbid_optimizer(monkeypatch)
    # The fixture has no native export. Only the eligibility check is supplied here.
    monkeypatch.setattr(pilot_adaptive_native, "ordinary_start", lambda *_a, **_kw: True)
    monkeypatch.setattr(pilot_auto_regions, "detect", lambda *_a, **_kw: pytest.fail(
        "Displaying a preparation offer must not run detection"))
    app, dialog = dialog_for(snapshot, monkeypatch)
    try:
        choice = next(b for b in dialog.content.findChildren(QPushButton)
                      if b.text() == "Use Varifold" and b.isVisible())
        _wait_for(app, dialog, choice.isEnabled)
        _click_and_wait(app, dialog, choice)
        assert not dialog.snapshot.visual_reviews
        assert dialog._guided_footer_action[1:] == ("adaptive_auto_correction", "guided-varifold")
        assert dialog._guided_footer_goal == dialog._prepared_view.guidance["automatic_correction"]
        answer, _ = _primary(dialog, dialog.next_step_button)
        assert "Run" in answer["message"] and not answer["actions"]
        assert not dialog._guided_review_target["pending"]

        def no_patch(_snapshot, identifier, goal):
            assert identifier == "guided-varifold" and goal == dialog._guided_footer_goal
            raise pilot_auto_correction.NoAutomaticRegions("No consistent local discrepancy.")

        monkeypatch.setattr(pilot_auto_correction, "propose", no_patch)
        monkeypatch.setattr(dialog, "_notify_review_ready", lambda **kw: None)
        dialog._guided_footer_time.limit.click()
        _click_and_wait(app, dialog, dialog.next_step_button)
        assert not dialog.operation_error.isVisible()
        assert not dialog._guided_footer_time
        assert dialog._guided_footer_action[1] == "manual_correction"
        answer, _ = _primary(dialog, dialog.next_step_button)
        assert "No consistent local discrepancy" in answer["message"]
        opened = []
        monkeypatch.setattr(dialog, "_open_guided_working_fit", lambda *args: opened.append(args))
        dialog.next_step_button.click()
        ref = dialog._prepared_view.guidance["automatic_correction"]["reference"]
        assert opened == [("guided-varifold", ref)]
        assert not dialog.snapshot.visual_reviews
    finally:
        dialog.close()
        app.processEvents()
