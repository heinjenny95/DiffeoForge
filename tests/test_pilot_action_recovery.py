"""Selecting a different recovery test must change the pilot's actual next step."""

from types import SimpleNamespace

import pytest
from test_guided_suitable_dialog import panel as panel


def _reviewed(panel, *, mode="inputs", verdict="aligned", repeated=False, working=True):
    from PySide6.QtWidgets import QComboBox

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    identifier = panel.candidate.candidate_id
    reference = dict(target="specimen.vtk", candidate_id=identifier, method="varifold")
    panel.guidance["feedback"][identifier]["selected"] = reference
    proposals = panel.guidance["proposals"][identifier]
    for key in ("motion", "smooth"):
        proposals["goal:" + key] = dict(proposals["detail"], title="Try " + key,
                                         reason="Reason " + key, goal=key,
                                         numerical_extension=False)
    if working:
        panel.guidance["working_proposals"] = {identifier: proposals}
    direction = dict(identifier=identifier, mode=mode, current=reference,
                     reason="Review the saved inputs", start_label="Test 4")
    panel.guidance["fit_direction"] = direction
    if mode == "inputs":
        panel.guidance["input_review"] = dict(identifier=identifier, reference=reference,
                                               decision=verdict)
    elif mode == "trial":
        direction.update(title="Prepare suggested test", request=dict(
            goal="regional", request="regional:detail", bounded_fit_available=True,
            regions=[dict(purpose="problem", symptom="detail")], reference=reference))
    if repeated:
        panel.guidance["repeated_selection"] = identifier
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))
    panel.render()
    selector = window.content.findChild(QComboBox, "pilotAdjustment-" + identifier)
    assert selector is not None
    return selector, identifier


def _advice(panel):
    from diffeoforge.desktop.pilot_assistant_context import context_for_view
    from diffeoforge.pilot_assistant import reply

    view = SimpleNamespace(snapshot=panel.snapshot, guidance=panel.guidance)
    context, _ = context_for_view(panel.window, view)
    return reply(context, "What next?")


@pytest.mark.parametrize("mode,working", [("inputs", True), ("return", False)])
def test_choose_switch_reset_and_prepare_only_the_selected_test(panel, mode, working):
    selector, identifier = _reviewed(panel, mode=mode, repeated=mode == "return", working=working)
    window = panel.window
    footer = window.next_step_button
    original = window._guided_footer_action, window._guided_footer_goal, footer.text()
    assert "adjustments" in _advice(panel)["actions"]
    for key in ("motion", "smooth"):
        selector.setCurrentIndex(selector.findData(key))
        assert footer.objectName() == "primary" and footer.isEnabled() and footer.isVisible()
        answer = _advice(panel)
        assert "adjustments" not in answer["actions"]
        assert footer.text() in answer["message"] and key in footer.text()
        assert window._guided_footer_goal == "goal:" + key
    selector.setCurrentIndex(0)
    assert original == (window._guided_footer_action, window._guided_footer_goal, footer.text())
    assert "adjustments" in _advice(panel)["actions"]
    assert footer.objectName() != "primary"
    assert not panel.invoked
    selector.setCurrentIndex(selector.findData("smooth"))
    footer.click()
    kind = "adaptive_recover_start" if working else "adaptive_recover"
    assert panel.invoked == [((), dict(adaptive=False,
                                     guided_action=(kind, identifier, "goal:smooth")))]
    assert panel.snapshot.visual_reviews == {identifier: False}


def test_changing_a_suggested_adaptive_trial_cannot_dispatch_the_old_goal(panel):
    selector, identifier = _reviewed(panel, mode="trial")
    window = panel.window
    assert window._guided_footer_action[1] == "adaptive_bounded_fit"
    original_goal = window._guided_footer_goal
    time_choice = window._guided_footer_time
    time_choice.limit.setChecked(True)
    time_choice.minutes.setValue(37)
    selector.setCurrentIndex(selector.findData("smooth"))
    assert time_choice.isHidden()
    selector.setCurrentIndex(0)
    assert window._guided_footer_goal == original_goal
    assert time_choice.isVisible() and time_choice.minutes.value() == 37
    selector.setCurrentIndex(selector.findData("motion"))
    assert not panel.invoked
    window.next_step_button.click()
    assert panel.invoked[0][1]["guided_action"] == ("adaptive_recover_start", identifier,
                                                    "goal:motion")


def test_flagged_input_review_keeps_the_pause(panel):
    selector, _ = _reviewed(panel, verdict="needs_correction")
    original = panel.window._guided_footer_action
    selector.setCurrentIndex(selector.findData("motion"))
    assert panel.window._guided_footer_action == original
    assert "Data & engine" in _advice(panel)["message"]
    assert not panel.invoked


def test_alignment_to_new_prepared_plan_through_the_real_footer(tmp_path, monkeypatch):
    from pilot_view_helpers import wait_pilot_view
    from PySide6.QtWidgets import QComboBox
    from test_guided_direction_flow import _complete_with_regions, _regional_trial
    from test_guided_feedback import decision
    from test_pilot_dead_end_journeys import dialog_for
    from test_pilot_region_feedback import reject

    from diffeoforge import guided_feedback, pilot_input_review
    from diffeoforge import reference_calibration_study as study
    from diffeoforge import reference_guided_pilot as guided
    from diffeoforge.desktop.pilot_assistant_context import context_for_view

    base, trial, key = _regional_trial(tmp_path, monkeypatch)
    trial = reject(_complete_with_regions(trial, monkeypatch, "improved"), key)
    trial = guided_feedback.save_feedback(trial.study_directory, key, decision(base, trial, "same"))
    ref = guided_feedback.reference(trial, key)
    offer = pilot_input_review.offer(trial, key, ref)
    parent = guided.next_action(trial.study_directory, "adaptive_input_review", key,
                                goal=dict(offer, decision="aligned", display_scope="preview"))
    monkeypatch.setattr(study.ReferenceCalibrationStudyRunner, "run_current_stage",
                        lambda *_a, **_kw: pytest.fail("Navigation started a fit"))
    app, dialog = dialog_for(parent, monkeypatch)
    try:
        _, callbacks = context_for_view(dialog, dialog._prepared_view)
        callbacks["adjustments"]()
        app.processEvents()
        selector = dialog.content.findChild(QComboBox, "pilotAdjustment-" + key)
        assert selector.isVisible()
        choice = next(i for i in range(1, selector.count()) if selector.model().item(i).isEnabled())
        selector.setCurrentIndex(choice)
        guidance = dialog._prepared_view.guidance
        proposals = guidance["working_proposals"].get(key) or guidance["proposals"][key]
        proposal = proposals["goal:" + selector.currentData()]
        assert dialog.next_step_button.objectName() == "primary"
        assert proposal["title"] in dialog.next_step_button.text()
        queued = []
        monkeypatch.setattr(dialog._thread_pool, "start", queued.append)
        dialog.next_step_button.click()
        dialog.next_step_button.click()
        assert len(queued) == 1
        queued[0].run()
        wait_pilot_view(dialog, timeout=40)
        assert dialog.snapshot.study_directory != parent.study_directory
        assert guided.record(dialog.snapshot)["goal"] == proposal["goal"]
        assert dialog.start_button.isVisible() and dialog.start_button.isEnabled()
        assert not dialog.snapshot.visual_reviews and not dialog.snapshot.candidates[0].attempts
    finally:
        dialog._worker = None
        dialog.close()
        app.processEvents()
