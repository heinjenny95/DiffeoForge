"""Cancelled individual local trials can prepare a separate adaptive correction."""

from types import SimpleNamespace

import pytest
from test_guided_suitable_dialog import panel as panel


@pytest.fixture
def single(panel, monkeypatch):
    from PySide6.QtWidgets import QPushButton, QWidget

    from diffeoforge import pilot_interrupted_correction
    from diffeoforge.desktop.pilot_view_preparation import _interrupted_offer
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    window = panel.window
    window._snapshot = panel.snapshot
    panel.snapshot.current_stage = SimpleNamespace(order=1)
    panel.snapshot.visual_reviews.clear()
    panel.candidate.status = "interrupted"
    panel.candidate.error = "Candidate execution was cancelled."
    panel.candidate.run_directory = None
    panel.candidate.metrics = None
    panel.info.update(goal="regional", strategy=dict(regional_recipe=dict(
        phase="initial_warm", residual=False,
        review_checkpoint=dict(first_iterations=120, total_iterations=600),
    )))
    panel.snapshot.attachment_comparison.update(iterations=120, guided=panel.info)
    panel.guidance.update(feedback={}, proposals={}, allowed={},
                          regional_scope={"text": "This trial: improve A, B, C."})
    panel.offer = dict(kind="cancelled_initial_warm", interrupted_sha256="a" * 64,
                       seed_sha256="b" * 64, marks_sha256="c" * 64, preparation_sha256="d" * 64)
    panel.previews = []

    def preview(snapshot, identifier):
        assert snapshot is panel.snapshot and identifier == panel.candidate.candidate_id
        panel.previews.append(identifier)
        return panel.offer.copy()

    monkeypatch.setattr(pilot_interrupted_correction, "preview", preview)
    panel.check = lambda busy=False: _interrupted_offer(
        panel.snapshot, panel.info, panel.guidance, busy=busy)
    window.pilot_tools = QWidget(window)
    window.pilot_assistant_button = QPushButton(window)
    window._retry_view = lambda: None
    window.layout().addWidget(window.start_button)
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))
    window.start_button.clicked.connect(lambda: ReferenceCalibrationDialog._start(window))
    return panel


@pytest.mark.parametrize("minutes", [None, 48])
def test_cancelled_single_can_prepare_with_optional_limit_without_running(single, minutes):
    from PySide6.QtWidgets import QLabel

    p, w = single, single.window
    p.guidance["interrupted_correction"] = p.check()
    p.render()
    assert w.next_step_button.isVisible() and w.next_step_button.isEnabled()
    assert w.next_step_button.text() == "Prepare adaptive correction"
    assert w._pilot_route[3] is w.next_step_button
    assert w.start_button.isVisible() and w.start_button.isEnabled()
    assert w.start_button.text() == "Retry single local fit now · up to 120 iterations"
    assert w.start_button.objectName() != "primary"
    assert "then choose Run" in w.status.text()
    assert "Interrupted trial" in w.content.findChild(QLabel, "regionalTrialScope").text()
    timer = w._guided_footer_time
    assert timer.isVisible() and not timer.limit.isChecked()
    expected = p.offer.copy()
    if minutes:
        timer.limit.setChecked(True)
        timer.minutes.setValue(minutes)
        expected["wall_seconds"] = minutes * 60
    w._review_saving = True
    w.next_step_button.click()
    assert not p.invoked
    w._review_saving = False
    w.next_step_button.click()
    assert p.invoked == [((), dict(adaptive=False, guided_action=(
        "adaptive_restart_interrupted", p.candidate.candidate_id, expected)))]
    assert p.guidance["interrupted_correction"] == p.offer
    assert p.previews == [p.candidate.candidate_id]
    assert not p.snapshot.visual_reviews


def test_retry_keeps_the_single_trial_and_ignores_the_adaptive_timer(single):
    p, w = single, single.window
    p.guidance["interrupted_correction"] = p.check()
    p.render()
    w._guided_footer_time.limit.setChecked(True)
    w.start_button.click()
    assert p.invoked == [((), dict(adaptive=False))]


def test_view_worker_only_offers_after_the_local_worker_exits(single, monkeypatch):
    from diffeoforge import (
        guided_strategy,
        pilot_execution_recovery,
        pilot_input_topology,
        reference_guard_failure,
        reference_qualification_resume,
        regional_fit,
    )
    from diffeoforge.desktop.pilot_view_preparation import _guidance

    monkeypatch.setattr(pilot_execution_recovery, "check_offer", lambda *_: None)
    monkeypatch.setattr(reference_guard_failure, "for_candidate", lambda _: None)
    monkeypatch.setattr(reference_qualification_resume, "pending", lambda _: {})
    monkeypatch.setattr(guided_strategy, "state", lambda _: dict(single.guidance))
    monkeypatch.setattr(guided_strategy, "prepare_proposals", lambda _, context: context)
    monkeypatch.setattr(pilot_input_topology, "prepare_for_snapshot", lambda *_: None)
    monkeypatch.setattr(regional_fit, "read_plan", lambda _: dict(focus_regions=[{}]))
    assert "interrupted_correction" not in _guidance(single.snapshot, {}, local_worker=True)
    assert not single.previews
    single.guidance.update(_guidance(single.snapshot, {}))
    single.render()
    assert single.previews == [single.candidate.candidate_id]
    assert single.window._guided_footer_goal == single.offer


@pytest.mark.parametrize("reason", ["active", "locked", "pending", "guard", "blocked"])
def test_no_stale_interrupted_preparation_when_view_changes(single, reason):
    p, w = single, single.window
    p.guidance["interrupted_correction"] = p.check()
    p.render()
    identifier = p.candidate.candidate_id
    if reason == "active":
        w._worker = object()
    elif reason == "locked":
        p.guidance["unresolved_writer"] = True
    elif reason == "pending":
        p.guidance["qualification_pending"] = {identifier: True}
    elif reason == "guard":
        p.guidance["guard_failures"] = {identifier: dict(message="Numerical safety stop")}
    elif reason == "blocked":
        p.offer = dict(blocked_reason="Starting fit could not be verified.")
        p.guidance["interrupted_correction"] = p.check()
    if reason != "blocked":
        assert p.check(busy=reason in {"active", "locked"}) is None
        assert p.previews == [identifier]
    p.render()
    assert w.next_step_button.isHidden() and w._guided_footer_action is None
    assert w._guided_footer_time is None
    if reason == "pending":
        assert w.start_button.text().startswith("Resume checks on saved fit")
    elif reason == "blocked":
        assert w.status.text() == p.offer["blocked_reason"]
    else:
        assert w.start_button.isHidden() or not w.start_button.isEnabled()
    assert not p.invoked
