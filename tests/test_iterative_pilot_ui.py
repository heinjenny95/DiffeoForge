"""Offscreen search display with interleaved red and protected marks."""

from types import SimpleNamespace

import pytest
from test_adaptive_check_resume_ui import recovery as recovery
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel


def _step(**updates):
    return {
        "iterative": True, "search": True, "purpose": "weight_probe", "round_index": 2,
        "red_weights": {"R10": 2.0, "R2": 1.0, "R4": 0.5},
        "strategy_note": "Area K still misses its target.",
        "spent": 300, "stage_iterations": 40, "total": 600, "wall_seconds": None,
    } | updates


def test_reopened_round_reports_decision_and_preserves_choice_of_run(panel):
    from PySide6.QtWidgets import QLabel

    panel.candidate.status = "pending"
    panel.candidate.metrics = None
    panel.snapshot.visual_reviews.clear()
    panel.window.layout().addWidget(panel.window.start_button)
    action = bounded() | _step(joint_status="620 control points · movement kernel width 0.2")
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={})
    panel.render()
    note = panel.window.findChild(QLabel, "adaptiveSearchStep")
    assert note.isVisible() and note.wordWrap()
    assert note.text() == ("Round 2 · Adjust red-area weights · C ×1, E ×0.5, K ×2\n"
                           "Area K still misses its target.")
    effort = panel.window.findChild(QLabel, "adaptiveEffort").text()
    assert "300 / 600" in effort and "No time limit" in effort
    assert "40 maximum" in effort and panel.window.start_button.isEnabled()
    assert not panel.invoked and not panel.snapshot.visual_reviews


def test_progress_names_round_and_weights_in_editor_order(panel):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    window._current_worker_signal = lambda: True
    label = QLabel()
    window._thread_pool = SimpleNamespace(indicator=SimpleNamespace(label=label))
    ReferenceCalibrationDialog._event(window, _step(event="bounded_adaptive_progress"))
    assert label.text() == window.status.text()
    assert "Round 2" in label.text() and "C ×1, E ×0.5, K ×2" in label.text()
    assert "300 / 600" in label.text() and "Increase weight" not in label.text()
    assert not panel.invoked


@pytest.mark.parametrize("weights", [{}, {"R2": 1.0, "R4": 4.0}])
def test_final_settings_identify_retained_fit_and_do_not_approve_attempt(panel, weights):
    from PySide6.QtWidgets import QLabel

    ref = retained_reference(panel.snapshot.study_directory)
    panel.snapshot.visual_reviews.clear()
    action = bounded(closed=True, recommendation=ref) | _step(
        strategy_note="", retained_settings=True, retained_label="Test 3",
        red_weights=weights, purpose="refine_probe", guidance="Little change. Inspect Test 3.")
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={})
    panel.render()
    note = panel.window.findChild(QLabel, "adaptiveSearchStep").text()
    expected = "Retained fit · Test 3" + (" · weights C ×1, E ×4" if weights else "")
    assert note.splitlines() == ["Round 2 · Refine red-area weights", expected]
    assert not panel.snapshot.visual_reviews and not panel.invoked


def test_resume_checks_keeps_the_round_and_explicit_recovery(recovery):
    from PySide6.QtWidgets import QLabel

    recovery.guidance["bounded_adaptive"].update(_step(
        deadline_unix=None, retained_settings=True, strategy_note="",
        red_weights={}, purpose="radius_probe"))
    recovery.render()
    note = recovery.window.findChild(QLabel, "adaptiveSearchStep").text()
    assert "Round 2 · Adjust movement width" in note and "Retained fit · Test 3" in note
    assert recovery.window.start_button.text() == "Resume checks on saved fit"
    assert not recovery.invoked


def test_warm_and_unchanged_continuation_do_not_invent_new_rounds():
    from diffeoforge.desktop.pilot_adaptive_display import adaptive_phase

    assert adaptive_phase(_step(purpose="warm", round_index=0, red_weights={"R0": 1.0})) == (
        "Initial fit")
    assert adaptive_phase(_step(purpose="continue", round_index=0, red_weights={"R2": 2.0})) == (
        "Continue retained fit · C ×2")
