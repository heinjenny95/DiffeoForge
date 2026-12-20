"""Offscreen preparation choices and read-only search displays. No native fitting."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_adaptive_check_resume_ui import recovery as recovery
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel


def _choices(panel):
    from diffeoforge.desktop.pilot_adaptive_display import CorrectionTime

    return [c for c in panel.window.content.findChildren(CorrectionTime) if c.isVisible()]


def _connect(panel):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))


@pytest.mark.parametrize("minutes", [None, 1, 120, 10080])
def test_saved_marks_prepare_only_on_click_and_keep_exact_request(panel, minutes):
    identifier = panel.candidate.candidate_id
    ref = retained_reference(panel.snapshot.study_directory)
    request = dict(goal="regional", request="regional:unsure", bounded_fit_available=True,
                   regions=[dict(purpose="problem"), dict(purpose="fixed")], reference=ref)
    original = deepcopy(request)
    action = bounded(closed=True, recommendation=ref)
    action.update(guidance="Earlier comparison stopped.", retained_label="Test 3")
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={}, fit_direction=dict(
        mode="trial", explicit_start=True, title="Correct", start_label="Test 3",
        identifier=identifier, reason="Review the saved marks.", request=request,
    ))
    _connect(panel)
    panel.render()
    choice, = _choices(panel)
    assert not choice.limit.isChecked() and choice.minutes.isHidden()
    expected = dict(bounded_action="adaptive_recover_start", goal=original)
    if minutes is not None:
        choice.limit.click()
        assert choice.minutes.isVisible() and choice.minutes.value() == 120
        assert (choice.minutes.minimum(), choice.minutes.maximum()) == (1, 10080)
        choice.minutes.setValue(minutes)
        expected["wall_seconds"] = minutes * 60
    else:
        choice.limit.click()
        choice.limit.click()
    assert not panel.invoked and not panel.snapshot.visual_reviews
    panel.window.next_step_button.click()
    assert panel.invoked == [((), dict(adaptive=False,
        guided_action=("adaptive_bounded_fit", identifier, expected)))]
    assert request == original and action["wall_seconds"] == 7200
    assert "wall_seconds" not in panel.window._guided_footer_goal


def test_alternate_adjustment_passes_time_only_on_a_new_adaptive_request(panel):
    from PySide6.QtWidgets import QPushButton

    identifier = panel.candidate.candidate_id
    marks = [dict(purpose="problem", symptom="detail")]
    panel.guidance["feedback"][identifier]["problem_regions"] = {"specimen.vtk": marks}
    proposal = panel.guidance["proposals"][identifier]["regional:detail"]
    proposal.update(goal="regional", bounded_fit_available=True, regions=marks,
                    initialization_reference=retained_reference(panel.snapshot.study_directory))
    panel.render()
    choice, = _choices(panel)
    choice.limit.click()
    choice.minutes.setValue(35)
    assert not panel.invoked
    prepare, = [b for b in panel.window.content.findChildren(QPushButton)
                if b.isVisible() and b.text().startswith("Prepare adaptive")]
    prepare.click()
    action, selected, request = panel.invoked[0][1]["guided_action"]
    assert (action, selected) == ("adaptive_bounded_fit", identifier)
    assert request["bounded_action"] == "adaptive_recover" and request["wall_seconds"] == 2100
    assert "wall_seconds" not in proposal


def test_replacement_time_is_not_applied_to_other_tests(panel):
    from PySide6.QtWidgets import QComboBox

    identifier = panel.candidate.candidate_id
    ref = retained_reference(panel.snapshot.study_directory)
    offer = dict(profile="local-search-v3")
    action = bounded(closed=True, recommendation=ref)
    action.update(held=40, purpose="cp_probe", retained_label="Test 2")
    panel.candidate.status = "failed"
    panel.candidate.metrics = None
    panel.candidate.error = "Nonfinite objective"
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(
        bounded_adaptive=action, feedback={}, proposals={}, replacement_comparison=offer,
        guard_failures={identifier: dict(message="Nonfinite objective", verified=True)},
        failed_parents={identifier: dict(reference=ref, available=True, parent_label="Test 2",
                                         area_labels=["A", "B"])},
        failed_proposals={identifier: {"goal:density": dict(title="Control comparison",
                          available=True, reason="Change spacing")}},
    )
    _connect(panel)
    panel.render()
    choice, = _choices(panel)
    choice.limit.click()
    choice.minutes.setValue(45)
    selector = panel.window.findChild(QComboBox, "retainedAdjustment-" + identifier)
    selector.setCurrentIndex(1)
    assert not _choices(panel) and not panel.invoked
    panel.window.next_step_button.click()
    action, _, goal = panel.invoked.pop()[1]["guided_action"]
    assert action == "adaptive_recover_from_retained" and "wall_seconds" not in goal
    selector.setCurrentIndex(0)
    assert _choices(panel) == [choice]
    panel.window.next_step_button.click()
    assert panel.invoked == [((), dict(adaptive=False, guided_action=(
        "adaptive_replace_failed_comparison", identifier, dict(offer, wall_seconds=2700))))]
    assert "wall_seconds" not in offer and not panel.snapshot.visual_reviews


@pytest.mark.parametrize("purpose, label, seconds", [
    ("radius_probe", "movement width", None),
    ("weight_probe", "weight on red areas", 4500),
    ("refine_probe", "red-area weights", 7200),
])
def test_existing_search_shows_phase_and_immutable_budget(panel, purpose, label, seconds):
    from PySide6.QtWidgets import QLabel

    panel.candidate.status = "pending"
    panel.candidate.metrics = None
    panel.snapshot.visual_reviews.clear()
    action = dict(bounded(), purpose=purpose, search=True, wall_seconds=seconds)
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={})
    panel.render()
    effort = panel.window.findChild(QLabel, "adaptiveEffort").text()
    limits = panel.window.findChild(QLabel, "adaptiveLimits").text()
    assert {None: "No time limit", 4500: "75 min deadline", 7200: "2 h deadline"}[seconds] in limits
    assert "600" in effort
    assert any(label in item.text() for item in panel.window.content.findChildren(QLabel))
    assert not _choices(panel) and not panel.invoked


def test_untimed_saved_checks_still_use_the_original_iteration_limit(recovery):
    from PySide6.QtWidgets import QLabel

    recovery.guidance["bounded_adaptive"].update(search=True, wall_seconds=None, deadline_unix=None)
    recovery.render()
    plan = recovery.window.findChild(QLabel, "adaptiveCheckPlan").text()
    assert "No time limit" in plan and "600-iteration limit" in plan and "deadline" not in plan
    assert not _choices(recovery) and not recovery.invoked
    recovery.window.start_button.click()
    assert recovery.invoked == [((), {"adaptive": False})]


def test_live_progress_names_the_search_phase_and_current_weight(panel):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    window._current_worker_signal = lambda: True
    label = QLabel()
    window._thread_pool = SimpleNamespace(indicator=SimpleNamespace(label=label))
    ReferenceCalibrationDialog._event(window, dict(
        event="bounded_adaptive_progress", search=True, purpose="refine_probe", red_weight=0.5,
        spent=300, total=600, message="Running a regional stage.",
    ))
    assert label.text() == window.status.text()
    assert "Compare red-area weights" in label.text() and "×0.5" in label.text()
    assert "300 / 600" in label.text() and "refine_probe" not in label.text()


def test_stopped_weight_probe_is_incomplete_and_never_automatically_replaces_itself(panel):
    from PySide6.QtWidgets import QLabel

    identifier = panel.candidate.candidate_id
    ref = retained_reference(panel.snapshot.study_directory)
    action = dict(bounded(closed=True, recommendation=ref), held=40, purpose="weight_probe",
                  search=True, red_weight=2, wall_seconds=None, retained_label="Test 2")
    panel.candidate.status = "failed"
    panel.candidate.error = "Nonfinite objective"
    panel.candidate.metrics = None
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(
        bounded_adaptive=action, feedback={}, proposals={},
        guard_failures={identifier: dict(message="Nonfinite objective", verified=True)},
        failed_parents={identifier: dict(reference=ref, available=True, parent_label="Test 2",
                                         area_labels=["A", "B"])},
    )
    panel.render()
    assert "Comparison incomplete" in panel.window.findChild(QLabel, "adaptiveResult").text()
    assert not panel.invoked and not _choices(panel)
    assert not panel.window.start_button.isEnabled() and panel.window.review_next_button.isVisible()
