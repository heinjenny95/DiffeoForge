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
    assert not note.isVisible() and note.wordWrap()
    assert note.text() == ("Round 2 · Adjust red-area weights · C ×1, E ×0.5, K ×2\n"
                           "Area K still misses its target.")
    effort = panel.window.findChild(QLabel, "adaptiveEffort").text()
    assert "300 / 600" in effort and "No time limit" not in effort
    limits = panel.window.findChild(QLabel, "adaptiveLimits")
    assert not limits.isVisible() and "No time limit" in limits.text()
    assert "40 maximum" in limits.text() and panel.window.start_button.isEnabled()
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


def test_automatic_control_probe_uses_its_sealed_count_and_separates_retained_errors(panel):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.info_disclosure import InfoDisclosure

    panel.candidate.status = "running"
    panel.candidate.metrics = None
    panel.window._worker = object()
    panel.snapshot.visual_reviews.clear()
    limits = {"R0": .0119, "R1": .0119, "R2": .0119}
    panel.info.update(
        goal="regional", strategy=dict(automatic_regions=dict(local_residual=True),
                                       adaptive_fit=dict(contract=dict(red_tolerances=limits))))
    action = bounded() | _step(
        round_index=1, spent=40, purpose="cp_probe", red_weights={},
        strategy_note="Compare extra controls at the same width.",
        joint_status=("582 control points · movement kernel width 0.382\n"
                      "Retained surface error by mark · A 0.27 (goal ≤0.0119) · "
                      "B 0.28 (goal ≤0.0119) · C 0.254 (goal ≤0.0119)"))
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={}, total=4,
                          regional_scope=dict(text="This trial: improve A, B, C."))
    panel.render()
    labels = panel.window.content.findChildren(QLabel)
    visible = "\n".join(label.text() for label in labels if label.isVisible())
    assert "Automatic · 3 areas · Round 1 · 40 / 600 iterations used" in visible
    assert "specimen.vtk · Test 5" in visible
    for text in ("A, B, C", "by mark", "Marked-area", "selected pilot forms", "control points",
                 "P95", "No time limit", "width", "extra controls", "starting deformation"):
        assert text not in visible
    next(w for w in panel.window.findChildren(InfoDisclosure)
         if w.title == "Correction details").toggle_button.click()
    detail = panel.window.findChild(QLabel, "adaptiveSettings")
    assert detail.isVisible() and "Current trial · 582 control points" in detail.text()
    assert "Retained surface error by detected area · 1 = 0.27" in detail.text()
    assert "3 = 0.254" in detail.text() and "C 0.254" not in detail.text()
    step = panel.window.findChild(QLabel, "adaptiveSearchStep")
    assert step.isVisible() and "Compare extra controls at the same width." in step.text()
    assert not panel.invoked and not panel.snapshot.visual_reviews


def test_automatic_diagnostics_are_numbered_and_real_failures_stay_visible(panel):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.pilot_adaptive_display import progress_description

    panel.info.update(goal="regional", strategy=dict(automatic_regions=dict(local_residual=True)))
    panel.snapshot.attachment_comparison["guided"] = panel.info
    panel.snapshot.visual_reviews.clear()
    rows = [dict(area="A", status="Trade-off", text="A · Trade-off · P95 8 → 5. A trial "
                 "reduced the error here, but error increased at B, C.")]
    stage = _step(red_weights={"R0": 2.}, strategy_note="Compare a different width for A.",
                  area_diagnosis=rows, retained_settings=True, retained_label="Test 3")
    action = bounded(closed=True) | stage
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={})
    panel.render()
    assert progress_description(dict(stage, snapshot=panel.snapshot)) == (
        "Round 2 · Adjust area weights.")
    detail = panel.window.findChild(QLabel, "adaptiveAreaDetails")
    assert not detail.isVisible() and "1 · Trade-off" in detail.text()
    assert "A trial" in detail.text() and "increased at 2, 3." in detail.text()
    visible = "\n".join(label.text() for label in panel.window.content.findChildren(QLabel)
                        if label.isVisible())
    assert "Automatic · 1 area ·" in visible and "Numerical checks did not pass" in visible
    assert "new surface intersection flags" in visible
    assert not panel.invoked and not panel.snapshot.visual_reviews


def test_interactive_adaptive_header_keeps_the_brush_letters(panel):
    from PySide6.QtWidgets import QLabel

    panel.candidate.status = "pending"
    panel.candidate.metrics = None
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(bounded_adaptive=bounded() | _step(), feedback={}, proposals={},
                          regional_scope=dict(text="This trial: improve C, E, K."))
    panel.render()
    assert "Interactive" in panel.window.findChild(QLabel, "adaptiveEffort").text()
    scope = panel.window.findChild(QLabel, "regionalTrialScope")
    assert scope.isVisible() and "C, E, K" in scope.text()
    assert not panel.invoked
