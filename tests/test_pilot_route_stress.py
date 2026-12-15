"""Exhaustive synthetic pilot choices. Never run the optimizer or rate a fit."""

from itertools import product
from types import SimpleNamespace

import pytest
from test_guided_suitable_dialog import panel as panel
from test_pilot_action_recovery import _reviewed

from diffeoforge.desktop import pilot_assistant_context
from diffeoforge.pilot_next_step import decide, prepare
from diffeoforge.pilot_recovery import DESCRIPTIONS


def _capture_chat(window, monkeypatch):
    from diffeoforge.desktop import pilot_assistant

    chat = {}
    monkeypatch.setattr(pilot_assistant, "show", lambda *_a, **kw: chat.update(kw))
    pilot_assistant_context.open_chat(window)
    return chat["invoke"]


def _choices(panel, outcome, mode, working):
    key = panel.candidate.candidate_id
    panel.guidance["feedback"][key]["feedback"]["outcome"] = outcome
    proposals = panel.guidance["proposals"][key]
    for goal in DESCRIPTIONS:
        proposals["goal:" + goal] = dict(proposals["detail"], title="Try " + goal,
                                         reason="Reason " + goal, goal=goal,
                                         numerical_extension=False)
    window = panel.window
    window._view_closed = False
    window._prepared_view = SimpleNamespace(snapshot=panel.snapshot, guidance=panel.guidance)
    selector, _ = _reviewed(panel, mode=mode, repeated=mode in {"compare", "return"},
                            working=working)
    return selector


def test_stale_inspection_cannot_prepare_a_new_choice_on_the_same_view(panel, monkeypatch):
    window = panel.window
    selector, _ = _reviewed(panel, mode="return")
    window._view_closed = False
    window._prepared_view = SimpleNamespace(snapshot=panel.snapshot, guidance=panel.guidance)
    window._open_guided_working_fit = lambda *args: panel.inspected.append(args)
    invoke = _capture_chat(window, monkeypatch)
    assert window._guided_footer_action[1] == "fit_direction_working"
    selector.setCurrentIndex(selector.findData("motion"))
    assert window._guided_footer_action[1] == "adaptive_recover_start"
    invoke("retained")
    assert not panel.invoked and not panel.inspected
    assert "Pilot state changed" in window.status.text()
    selector.setCurrentIndex(0)
    _capture_chat(window, monkeypatch)("retained")
    assert len(panel.inspected) == 1 and not panel.invoked


@pytest.mark.parametrize("changed", ["_worker", "_review_saving", "_view_loading",
                                    "_restoring_search", "_view_closed", "_prepared_view"])
def test_saved_fit_picker_rechecks_state_after_modal_dialog(panel, monkeypatch, changed):
    from PySide6.QtWidgets import QInputDialog

    window = panel.window
    _choices(panel, "worse", "return", True)
    feedback = panel.guidance["feedback"][panel.candidate.candidate_id]
    feedback["choices"] = [dict(reference=feedback["selected"], label="Test 4", trial_index=4)]
    window._open_guided_working_fit = lambda *args: panel.inspected.append(args)

    def pick(_window, _title, _label, options, *, editable):
        setattr(window, changed, True)
        return options[0], True

    monkeypatch.setattr(QInputDialog, "getItem", pick)
    _capture_chat(window, monkeypatch)("history")
    assert not panel.inspected and not panel.invoked
    assert "Pilot state changed" in window.status.text()


@pytest.mark.parametrize("outcome,mode,working", list(product(
    ("same", "worse"), ("inputs", "compare", "return", "trial"), (False, True))))
def test_all_ordered_adjustment_pairs_follow_only_the_current_choice(panel, outcome, mode, working):
    selector = _choices(panel, outcome, mode, working)
    window = panel.window
    footer = window.next_step_button
    key = panel.candidate.candidate_id
    original = window._pilot_route, window._guided_footer_goal, footer.text(), window.status.text()
    goals = (None, *DESCRIPTIONS)
    assert selector.count() == len(goals)
    for pair in product(goals, repeat=2):
        for goal in pair:
            selector.setCurrentIndex(selector.findData(goal))
            context, callbacks = pilot_assistant_context.context_for_view(
                window, window._prepared_view)
            facts = context["facts"]
            if goal is None:
                assert original == (window._pilot_route, window._guided_footer_goal,
                                    footer.text(), window.status.text())
                if mode != "trial":
                    assert facts["next_action"] == "adjustments" and "adjustments" in callbacks
                continue
            action = "adaptive_recover_start" if working else "adaptive_recover"
            assert window._guided_footer_action == (window.study_directory, action, key)
            assert window._guided_footer_goal == "goal:" + goal
            assert footer.objectName() == "primary" and footer.isEnabled() and footer.isVisible()
            assert facts["next_label"] == footer.text() and footer.text().startswith("Try " + goal)
            assert facts["next_reason"] == window.status.text() == "Reason " + goal
            assert "next_action" not in facts and "adjustments" not in callbacks
        assert not panel.invoked and not panel.inspected
        assert panel.snapshot.visual_reviews == {key: False}
    footer.click()
    expected = ("adaptive_recover_start" if working else "adaptive_recover", key,
                "goal:" + goals[-1])
    assert panel.invoked == [((), dict(adaptive=False, guided_action=expected))]


def test_saved_field_and_mark_histories_redirect_only_identical_inspections(monkeypatch, tmp_path):
    from test_pilot_region_feedback import patch

    from diffeoforge import pilot_input_review, pilot_regions
    from diffeoforge import reference_calibration_study as study

    snapshot = SimpleNamespace(study_directory=tmp_path)
    target = "specimen.vtk"
    events = []
    monkeypatch.setattr(study, "_load_events", lambda _: events)
    monkeypatch.setattr(pilot_input_review, "status", lambda *_: None)

    def save(choice, timestamp):
        candidate, field, marks = choice
        rows = [patch("a" * 64, version=pilot_regions.EDIT_VERSION, purpose=purpose,
                      center=[x, 1, 2], radius=0.1) for purpose, x in marks]
        return dict(event="guided_starting_fit_selected", editing_candidate_id=candidate,
                    reference=dict(target=target, directory=field, candidate_id=candidate),
                    problem_regions={target: rows} if rows else {},
                    region_edit=dict(version=2, recorded_at=timestamp,
                                     cleared=[] if rows else [target]))

    marks = [(), (("problem", 0),), (("problem", 1),), (("preserve", 1),), (("fixed", 1),),
             (("problem", 0), ("preserve", 1))]
    choices = list(product(("current", "varifold"), ("fit1", "fit2"), marks))
    for previous, current in product(choices, repeat=2):
        events[:] = [save(previous, 1), save(current, 2)]
        for mode, action in (("compare", "fit_direction_compare"),
                             ("return", "fit_direction_working"),
                             ("inputs", "fit_direction_inputs")):
            guidance = dict(fit_direction=dict(mode=mode, identifier=current[0],
                                               current=events[-1]["reference"]))
            prepare(snapshot, guidance)
            repeated = guidance.get("repeated_selection") == current[0]
            assert repeated == (previous == current)
            for options, fallback in (({"next"}, "pause"), ({"next", "adjust"}, "adjust")):
                decision = decide(available=options, repeated=repeated, action=action)
                assert decision.role == (fallback if repeated else "next")
                if repeated:
                    assert "same fit" in decision.reason


@pytest.mark.parametrize("action", ["adaptive_restart_interrupted", "adaptive_defer_common",
                                    "adaptive_adopt_common_model", "adaptive_next_form",
                                    "finish_joint"])
def test_new_authorized_steps_survive_old_repeats_but_wait_for_review_and_idle(action):
    choices = {"next", "review", "adjust"}
    for running, pending, repeated, blocked in product((False, True), repeat=4):
        reason = "Edit the retained areas first." if blocked else ""
        decision = decide(available=choices, action=action, running=running, pending=pending,
                          repeated=repeated, blocked=reason)
        if running:
            assert decision.role == "waiting"
        elif pending or blocked:
            assert decision.role == "review" and decision.reason == reason
        else:
            assert decision.role == "next"


def test_exhaustion_preserves_manual_review_without_repromoting_it(panel):
    from diffeoforge.desktop import pilot_routing

    selector = _choices(panel, "same", "return", True)
    window = panel.window
    window._open_guided_working_fit = lambda *args: panel.inspected.append(args)
    for index in range(1, selector.count()):
        selector.model().item(index).setEnabled(False)
    pilot_routing.present(window, window._prepared_view, preferred_retry=False)
    context, _ = pilot_assistant_context.context_for_view(window, window._prepared_view)
    assert window._pilot_route[2].role == "pause"
    assert context["facts"]["next_reason"] == window.status.text()
    assert "next_action" not in context["facts"]
    assert window.next_step_button.objectName() != "primary"
    window.next_step_button.click()
    assert len(panel.inspected) == 1 and not panel.invoked


def test_stalled_feedback_follows_current_route_but_comparisons_stay_available(panel, monkeypatch):
    from diffeoforge import pilot_assistant, pilot_assistant_model

    monkeypatch.setattr(pilot_assistant_model, "generate", lambda *_a, **_kw: None)
    window = panel.window
    selector = _choices(panel, "worse", "compare", True)
    feedback = panel.guidance["feedback"][panel.candidate.candidate_id]
    feedback["choices"] = [dict(reference=feedback["selected"], label="Test 4", trial_index=4)]
    for goal in (None, "motion", "smooth", None):
        selector.setCurrentIndex(selector.findData(goal))
        context, _ = pilot_assistant_context.context_for_view(window, window._prepared_view)
        expected = () if goal else ("adjustments",)
        for question in ("Worse", "It got worse, what next?", "Schlechter, wie jetzt weiter?",
                         "Es wird nicht besser", "It's not getting any better",
                         "It isn't getting better"):
            result = pilot_assistant.reply(context, question)
            assert result.get("verified") and result["actions"] == expected
            assert window.status.text() in result["message"]
        for question in ("Compare the fits now", "Ist es schlechter als vorher?",
                         "Isn't it better than before?",
                         "Which one was worse?", "Schlechter, wie vergleiche ich die Fits?"):
            result = pilot_assistant.reply(context, question)
            assert result["actions"] == ("work:0",)
    assert not panel.invoked and not panel.inspected


def test_chat_comparison_opens_the_verified_pair_even_after_an_adjustment(panel, monkeypatch):
    from diffeoforge import pilot_assistant, pilot_assistant_model
    from diffeoforge.desktop import guided_fit_direction

    def forbid_model(*_a, **_kw):
        pytest.fail("A known comparison has its own verified action")

    monkeypatch.setattr(pilot_assistant_model, "generate", forbid_model)
    window = panel.window
    selector = _choices(panel, "worse", "compare", True)
    direction = panel.guidance["fit_direction"]
    direction.update(alternative=dict(directory="earlier"), target="specimen.vtk",
                     current_cp=50, alternative_cp=40)
    opened = []
    monkeypatch.setattr(guided_fit_direction, "open_comparison",
                        lambda _w, pair: opened.append(pair))
    for goal in (None, "motion", "smooth", None):
        selector.setCurrentIndex(selector.findData(goal))
        before = window._guided_footer_action, window._guided_footer_goal
        context, _ = pilot_assistant_context.context_for_view(window, window._prepared_view)
        answer = pilot_assistant.reply(context, "Compare both saved fits")
        assert answer["verified"] and answer["actions"] == ("compare",)
        _capture_chat(window, monkeypatch)("compare")
        assert opened.pop() is direction
        assert before == (window._guided_footer_action, window._guided_footer_goal)
    stale = _capture_chat(window, monkeypatch)
    selector.setCurrentIndex(selector.findData("motion"))
    stale("compare")
    assert not panel.invoked and not panel.inspected and not opened


def test_chat_keeps_comparison_and_progress_in_the_current_pilot_phase(panel, monkeypatch):
    from diffeoforge import pilot_assistant, pilot_assistant_model

    monkeypatch.setattr(pilot_assistant_model, "generate", lambda *_a, **_kw: None)
    window = panel.window
    _choices(panel, "same", "compare", True)
    window._method_comparison_view = window._prepared_view
    panel.guidance["screen_references"] = {"current": {}, "varifold": {}}
    context, _ = pilot_assistant_context.context_for_view(window, window._prepared_view)
    answer = pilot_assistant.reply(context, "Which fit is better?")
    assert "Use Current or Use Varifold" in answer["message"] and not answer["actions"]
    window._worker = object()
    context, _ = pilot_assistant_context.context_for_view(window, window._prepared_view)
    for question in ("Compare both", "What next?", "How do I review?"):
        answer = pilot_assistant.reply(context, question)
        assert "in progress" in answer["message"] and not answer["actions"]


@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("mode", ["review", "feedback"])
def test_saved_common_review_outranks_repeated_repair_and_opens_exact_fit(panel, prior, mode):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    window._snapshot = panel.snapshot
    window._open_common_saved_fit = panel.inspected.append
    window.review_next_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._open_next_review(window))
    key = panel.candidate.candidate_id
    panel.snapshot.visual_reviews[key] = prior
    ref = dict(directory="common-result", candidate_id=key, target="other.vtk")
    panel.guidance.update(repeated_selection=key, common_recovery=dict(
        mode=mode, available=True, reference=ref, target=ref["target"], test_number=7,
        label="Review saved common-model fit"))
    panel.render()
    view = SimpleNamespace(snapshot=panel.snapshot, guidance=panel.guidance)
    context, callbacks = pilot_assistant_context.context_for_view(window, view)
    assert context["facts"]["next_action"] == "review"
    assert window._pilot_route[3] is window.review_next_button
    callbacks["review"]()
    assert panel.inspected == [ref] and not panel.invoked
    assert panel.snapshot.visual_reviews == {key: prior}


@pytest.mark.parametrize("approval", [None, False, True])
def test_only_approved_joint_fit_can_offer_finish_and_never_through_chat(panel, approval):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    key = panel.candidate.candidate_id
    panel.info.update(phase="joint", target=None)
    panel.snapshot.visual_reviews = {} if approval is None else {key: approval}
    panel.snapshot.attachment_comparison["confirmation_freeze_settings"] = dict(
        freeze_template=False, freeze_control_points=False)
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))
    panel.render()
    view = SimpleNamespace(snapshot=panel.snapshot, guidance=panel.guidance)
    context, callbacks = pilot_assistant_context.context_for_view(window, view)
    assert "finish_joint" not in callbacks
    assert not panel.invoked
    if approval:
        assert window._guided_footer_action == (window.study_directory, "finish_joint", key)
        assert window._pilot_route[3] is window.next_step_button
        assert "next_action" not in context["facts"]
        window.next_step_button.click()
        assert panel.invoked == [((), dict(adaptive=False,
                                           guided_action=("finish_joint", key, None)))]
    else:
        assert not window._guided_footer_action
        assert not window.next_step_button.isVisible()
        assert context["facts"]["next_action"] == "review"
