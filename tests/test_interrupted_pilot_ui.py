"""An explicitly saved selection after interruption must leave the review loop."""

import pytest
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel


@pytest.fixture
def interrupted(panel):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    window._snapshot = panel.snapshot
    panel.snapshot.visual_reviews.clear()
    panel.candidate.status = "interrupted"
    panel.candidate.metrics = None
    panel.candidate.error = "Candidate execution was cancelled."
    panel.ref = retained_reference(panel.snapshot.study_directory)
    action = bounded(closed=True, recommendation=panel.ref)
    action.update(held=100, retained_label="Test 4", reason="Reservation remains held.")
    panel.guidance.update(bounded_adaptive=action, feedback={}, proposals={}, allowed={})
    window.layout().addWidget(window.start_button)
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))
    window.review_next_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._open_next_review(window))
    window._open_guided_working_fit = lambda *args: panel.inspected.append(args)
    return panel


@pytest.mark.parametrize("minutes", [None, 195])
def test_saved_interrupted_choice_pins_preparation_with_independent_time(interrupted, minutes):
    from PySide6.QtWidgets import QLabel

    panel = interrupted
    window = panel.window
    identifier = panel.candidate.candidate_id
    panel.render()
    window.next_step_button.click()
    assert panel.inspected == [(identifier, panel.ref)]
    assert not panel.invoked

    offer = {"previous_head": "a" * 64}
    panel.guidance["interrupted_correction"] = offer.copy()
    panel.guidance["regional_scope"] = {"text": "This trial: improve C, D."}
    panel.render()
    button = window.next_step_button
    assert button.isVisible() and button.isEnabled() and button.objectName() == "primary"
    assert button.text() == "Prepare new adaptive correction · Test 4"
    assert "then choose Run" in window.status.text()
    visible = [label.text() for label in window.findChildren(QLabel) if label.isVisible()]
    assert any("Interrupted correction" in line for line in visible)
    assert "Interrupted trial: improve C, D." in visible
    assert all("2 h deadline" not in line and "Reservation remains held" not in line
               for line in visible)
    assert window.start_button.isHidden() and not window.start_button.isEnabled()
    assert window.review_next_button.isVisible() and window.review_next_button.isEnabled()
    assert window.review_next_button.objectName() != "primary"
    window.review_next_button.click()
    assert panel.inspected == [(identifier, panel.ref)] * 2
    assert not panel.invoked
    timer = window._guided_footer_time
    assert timer.isVisible() and not timer.limit.isChecked()
    expected = offer.copy()
    if minutes:
        timer.limit.setChecked(True)
        timer.minutes.setValue(minutes)
        expected["wall_seconds"] = minutes * 60
    window._review_saving = True
    button.click()
    assert not panel.invoked
    window._review_saving = False
    button.click()
    assert panel.invoked == [((), dict(
        adaptive=False, guided_action=("adaptive_restart_interrupted", identifier, expected)))]
    assert panel.guidance["interrupted_correction"] == offer
    assert not panel.snapshot.visual_reviews


def test_blocked_interrupted_choice_explains_why_and_only_offers_editing(interrupted):
    panel = interrupted
    window = panel.window
    panel.guidance["interrupted_correction"] = {"previous_head": "a" * 64}
    panel.render()
    message = "Select at least one red area on the saved fit."
    panel.guidance["interrupted_correction"] = {"blocked_reason": message}
    panel.render()
    assert window.status.isVisible() and window.status.text() == message
    assert window.next_step_button.isHidden() and window.start_button.isHidden()
    assert not window._guided_footer_action and window._guided_footer_time is None
    assert window.review_next_button.isVisible() and window.review_next_button.isEnabled()
    window.review_next_button.click()
    assert panel.inspected == [(panel.candidate.candidate_id, panel.ref)]
    assert not panel.invoked and not panel.snapshot.visual_reviews
