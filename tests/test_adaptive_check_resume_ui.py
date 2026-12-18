"""Offscreen desktop recovery of a verified adaptive stage. No native jobs."""

from types import SimpleNamespace

import pytest
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel


@pytest.fixture
def recovery(panel, monkeypatch):
    from diffeoforge import reference_guided_pilot
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    reference = retained_reference(panel.snapshot.study_directory)
    action = bounded(closed=True, recommendation=reference)
    action.update(resume_checks=True, checks_only=False, held=40, deadline_unix=1800000000,
                  guidance="Stale review prompt", retained_label="Test 3")
    panel.snapshot.current_stage = SimpleNamespace(order=1)
    panel.snapshot.visual_reviews.clear()
    panel.candidate.status = "failed"
    panel.candidate.error = "Surface checks interrupted."
    panel.candidate.metrics = None
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={},
                          qualification_pending={panel.candidate.candidate_id: {}})
    panel.window._snapshot = panel.snapshot
    panel.window.layout().addWidget(panel.window.start_button)
    panel.window.layout().addWidget(panel.window.cancel_button)
    monkeypatch.setattr(reference_guided_pilot, "record", lambda _: panel.info)
    panel.window.start_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._start(panel.window))
    return panel


@pytest.mark.parametrize("expired", [False, True])
def test_only_explicit_verified_resume_dispatches_and_preserves_review(recovery, expired):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    panel = recovery
    window = panel.window
    panel.guidance["bounded_adaptive"]["checks_only"] = expired
    if expired:
        panel.candidate.status = "interrupted"
    panel.render()
    assert not panel.invoked and not panel.inspected and not panel.snapshot.visual_reviews
    assert window.start_button.isVisible() and window.start_button.isEnabled()
    assert window.start_button.objectName() == "primary"
    assert window.next_step_button.isHidden() and window.review_next_button.isHidden()
    assert window._guided_footer_action is None and window._guided_review_target is None
    assert "40 reserved" in window.findChild(QLabel, "adaptiveEffort").text()
    plan = window.findChild(QLabel, "adaptiveCheckPlan").text()
    assert "local time" in plan and "deadline" in plan
    if expired:
        assert window.start_button.text() == "Check saved fit only"
        assert "No further fitting" in plan and "automatically" not in plan
    else:
        assert window.start_button.text() == "Resume checks on saved fit"
        assert "planned comparisons may start automatically" in plan
        assert "600-iteration limit" in plan
    window.start_button.click()
    assert panel.invoked == [((), {"adaptive": False})]
    window._worker = object()
    panel.render()
    assert not window.start_button.isEnabled() and window.cancel_button.isVisible()
    window._worker = None
    panel.candidate.status = "completed"
    panel.candidate.metrics = {"completed": True, "converged": True}
    panel.guidance["qualification_pending"] = {}
    panel.guidance["bounded_adaptive"].update(resume_checks=False, held=0, guidance="")
    panel.render()
    assert window.start_button.isHidden() and window.review_next_button.isVisible()
    ReferenceCalibrationDialog._open_next_review(window)
    assert panel.inspected == [panel.candidate] and not panel.snapshot.visual_reviews


@pytest.mark.parametrize("missing", ["permission", "evidence"])
def test_closed_adaptive_stage_without_both_bindings_never_prompts_to_resume(recovery, missing):
    from PySide6.QtWidgets import QLabel

    if missing == "permission":
        recovery.guidance["bounded_adaptive"].pop("resume_checks")
    else:
        recovery.guidance["qualification_pending"] = {}
    recovery.render()
    window = recovery.window
    assert window.start_button.isHidden() and not window.start_button.isEnabled()
    assert window._guided_footer_action[1] == "bounded_retained"
    assert all("Resume checks" not in label.text() for label in window.findChildren(QLabel))
    assert not recovery.invoked
