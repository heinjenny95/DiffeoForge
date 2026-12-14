"""Choice priority, loop detection, and the complete reviewed-input route."""

import pytest
from test_guided_suitable_dialog import panel as panel

from diffeoforge.pilot_next_step import decide, repeated_selection


def test_repeated_search_defaults_to_inspection_without_rerunning(panel):
    from PySide6.QtWidgets import QPushButton
    from test_adaptive_desktop_flow import bounded, retained_reference

    window = panel.window
    window.layout().addWidget(window.start_button)
    window._open_guided_saved_fit = panel.inspected.append
    panel.candidate.status = "pending"
    panel.candidate.metrics = None
    panel.snapshot.visual_reviews.clear()
    ref = retained_reference(panel.snapshot.study_directory)
    panel.guidance.update(bounded_adaptive=bounded(), feedback={}, proposals={},
                          correction_history=dict(status="pending", projected_repeat=True,
                                                  starting_fit=ref))
    panel.render()
    assert "no retained improvement" in window.status.text()
    assert window.start_button.isEnabled() and window.start_button.isVisible()
    assert window.start_button.text().startswith("Repeat this search")
    assert window.start_button.objectName() != "primary"
    inspect = window.content.findChild(QPushButton, "primary")
    assert inspect.text() == "Inspect starting fit"
    inspect.click()
    assert panel.inspected == [ref]
    assert not panel.invoked and not panel.snapshot.visual_reviews


@pytest.mark.parametrize("role,action,options", [
    ("waiting", "adaptive_next_form", dict(running=True)),
    ("review", "adaptive_next_form", dict(pending=True)),
    ("next", "fit_direction_choose_start", dict(pending=True)),
    ("next", "adaptive_replace_failed_comparison", dict(pending=True)),
    ("next", "adaptive_bounded_fit", dict(pending=True, preferred_retry=True)),
    ("review", "fit_direction_inputs", dict(pending=True, input_decision="aligned")),
    ("pause", "fit_direction_inputs", dict(input_decision="needs_correction")),
    ("adjust", "fit_direction_inputs", dict(input_decision="aligned")),
    ("adjust", "fit_direction_working", dict(repeated=True)),
    ("next", "adaptive_defer_common", dict(repeated=True)),
    ("adjust", "common_retained", {}),
    ("next", "adaptive_restart_interrupted", dict(repeated=True)),
])
def test_precedence(role, action, options):
    allowed = {"next", "start", "adjust", "review", "work"}
    assert decide(available=allowed, action=action, **options).role == role


def test_only_offer_a_real_action():
    reason = "Check retained Test 7 before changing settings."
    exhausted = decide(available={"next", "adjust"}, action="common_retained",
                       common_reason=reason)
    assert exhausted.role == "adjust" and exhausted.reason == reason
    assert decide(available=set(), action="common_retained").role == "none"
    assert decide(available={"start"}, action=None, duplicate=True).role == "repeat"
    assert decide(available={"review", "work"}, action=None).role == "work"
    assert decide(available={"review", "work"}, action=None, blocked="Edit marks").role == "review"
    assert decide(available={"next"}, action="fit_direction_inputs",
                  input_decision="aligned").role == "pause"


def test_repeated_saves_require_identical_evidence():
    ref = dict(field="x", target="original")
    saved = dict(event="guided_starting_fit_selected", editing_candidate_id="id", reference=ref,
                 region_edit=dict(recorded_at=1, cleared=[]), problem_regions=[dict(center=[1, 2])])
    repeat = dict(saved, region_edit=dict(recorded_at=2, cleared=[]))
    assert repeated_selection([saved, repeat], "id", ref)
    for change in (dict(event="guided_fit_feedback"), dict(editing_candidate_id="other"),
                   dict(reference=dict(ref, field="y")), dict(problem_regions=[]),
                   dict(region_edit=dict(cleared=["original"]))):
        assert not repeated_selection([saved, dict(repeat, **change)], "id", ref)
    assert not repeated_selection([saved, {"event": "completed"}, repeat], "id", ref)


def test_alignment_review_to_changed_advice_and_actual_adjustment(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QComboBox
    from test_guided_direction_flow import _complete_with_regions, _regional_trial
    from test_guided_feedback import decision
    from test_pilot_dead_end_journeys import dialog_for
    from test_pilot_region_feedback import reject

    from diffeoforge import guided_feedback, pilot_input_review, reference_guided_pilot
    from diffeoforge.desktop.pilot_assistant_context import context_for_view
    from diffeoforge.pilot_assistant import reply

    base, trial, key = _regional_trial(tmp_path, monkeypatch)
    trial = reject(_complete_with_regions(trial, monkeypatch, "improved"), key)
    trial = guided_feedback.save_feedback(trial.study_directory, key, decision(base, trial, "same"))
    ref = guided_feedback.reference(trial, key)
    for verdict in ("aligned", "needs_correction"):
        offer = pilot_input_review.offer(trial, key, ref)
        trial = reference_guided_pilot.next_action(
            trial.study_directory, "adaptive_input_review", key,
            goal=dict(offer, decision=verdict, display_scope="preview"))
        app, dialog = dialog_for(trial, monkeypatch)
        try:
            assert dialog._prepared_view.guidance["input_review"]["decision"] == verdict
            context, callbacks = context_for_view(dialog, dialog._prepared_view)
            answer = reply(context, "What next?")
            assert dialog.next_step_button.objectName() != "primary"
            assert dialog.status.text() in answer["message"]
            if verdict == "aligned":
                assert "adjustments" in answer["actions"]
                callbacks["adjustments"]()
                app.processEvents()
                selector = dialog.content.findChild(QComboBox, "pilotAdjustment-" + key)
                assert selector.isVisible() and selector.isEnabled()
                assert "Alignment checked" in dialog.status.text()
            else:
                assert "Data & engine" in answer["message"]
                assert not answer["actions"]
            assert not dialog.start_button.isVisible()
            assert dialog.snapshot.event_count == trial.event_count
        finally:
            dialog.close()
            app.processEvents()
