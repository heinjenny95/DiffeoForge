"""Regression tests for the hand-off from local decisions to one shared trial."""
from types import SimpleNamespace

import pytest
from test_guided_suitable_dialog import panel as panel

from diffeoforge import pilot_form_progress, reference_guided_pilot
from diffeoforge.desktop.pilot_shared_steps import capacity_run, reset_steps
from diffeoforge.desktop.reference_calibration_dialog import (
    ReferenceCalibrationDialog,
    _CalibrationStageWorker,
)


def _choice():
    return dict(mode="capacity", available=True, target="second.vtk",
                additional_iterations=120, reference={"target": "second.vtk"},
                capacity_request=dict(current_controls=250, target_count=2000, bounded=True,
                                      required_controls=2350, available=True))


def test_offer_on_different_form_has_one_action_despite_local_seed_warning(panel):
    from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

    window, snapshot = panel.window, panel.snapshot
    window._snapshot = snapshot
    window._prepared_view = SimpleNamespace(snapshot=snapshot, guidance=panel.guidance)
    window.details_pane = QWidget(window)
    QVBoxLayout(window.details_pane)
    window.pilot_title = QLabel()
    window.pilot_details = QLabel()
    identifier = panel.candidate.candidate_id
    snapshot.visual_reviews[identifier] = True
    choice = _choice()
    panel.guidance["proposals"].clear()
    panel.guidance["next_forms"] = {identifier: dict(
        available=True, shapes=3, checked=0, total=3, target=choice["target"],
        label="Check shared settings", action="form_model_check", common_reuse=choice)}
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))
    panel.render()
    assert window._shared_counts == (3, 0, 3)
    assert window.pilot_title.text() == "Shared model calibration"
    assert window.findChild(QLabel, "pilotStep-shared").font().bold()
    assert "second.vtk" in window.findChild(QLabel, "pilotScope").text()
    assert "2,350" in window.findChild(QLabel, "sharedCapacityPlan").text()
    assert "2,000" in window.next_step_button.text() and "120" in window.next_step_button.text()
    assert [b for b in window.findChildren(QPushButton, "primary") if b.isVisible()] == [
        window.next_step_button]
    assert not panel.invoked
    window.next_step_button.click()
    assert panel.invoked == [((), dict(
        adaptive=False, guided_action=("adaptive_form_model_check", identifier, None),
        shared_run=capacity_run(choice)))]
    window._snapshot = None
    window.next_step_button.click()
    assert len(panel.invoked) == 1
    reset_steps(window)
    assert window._steps_widget is None


@pytest.mark.parametrize("scenario", [
    "match", "changed_target", "changed_seed", "changed_budget", "changed_controls",
    "existing", "joint", "cancel_during_prepare", "cancel_on_handoff", "prepare_only",
])
def test_dispatch_runs_only_the_original_bounded_choice(tmp_path, monkeypatch, scenario):
    choice = _choice()
    run = capacity_run(choice)
    strategy = dict(common_capacity_request=run["request"], previous=dict(directory=str(tmp_path)),
                    baseline=run["seed"])
    info = dict(strategy=strategy, phase="refine", goal="density", target=run["target"])
    record = dict(guided=info, iterations=120, controls=dict(count=2000))
    candidate = SimpleNamespace(status="pending", attempts=0)
    child = SimpleNamespace(study_directory=tmp_path / "successor", status="ready",
                            attachment_comparison=record, candidates=[candidate],
                            plan=SimpleNamespace(pilot_subject_count=1))
    if scenario == "changed_target":
        info["target"] = "other.vtk"
    if scenario == "changed_seed":
        strategy["baseline"] = None
    if scenario == "changed_budget":
        record["iterations"] += 1
    if scenario == "changed_controls":
        record["controls"]["count"] -= 1
    if scenario == "existing":
        candidate.attempts = 1
    if scenario == "joint":
        info["phase"] = "joint"

    starts, errors, results = [], [], []

    def cancel():
        runner._cancel_requested = True
        return True

    def prepare(*args, **kwargs):
        if scenario == "cancel_during_prepare":
            assert worker.request_cancel()
        return child

    def start(**kwargs):
        starts.append(runner.study_directory)
        return child

    runner = SimpleNamespace(study_directory=tmp_path, _cancel_requested=False,
                             run_current_stage=start, request_cancel=cancel)
    monkeypatch.setattr(reference_guided_pilot, "next_action", prepare)
    worker = _CalibrationStageWorker(runner, guided_action=("adaptive_form_model_check", "v", None))
    if scenario != "prepare_only":
        worker.shared_run = run
    if scenario == "cancel_on_handoff":
        worker.signals.event.connect(lambda e: worker.request_cancel())
    worker.signals.succeeded.connect(results.append)
    worker.signals.failed.connect(errors.append)
    worker.run()
    assert not errors and results == [child]
    assert starts == ([child.study_directory] if scenario == "match" else [])
    assert bool(worker.shared_notice) == (scenario not in {"prepare_only", "match"})


@pytest.mark.parametrize("cancelled,reopened", [(False, False), (True, False), (False, True)])
def test_shared_handoff_queues_one_view_and_keeps_cancellation(panel, cancelled, reopened):
    from PySide6.QtWidgets import QLabel

    window, child = panel.window, panel.snapshot
    child.attachment_comparison["guided"] = dict(
        goal="form_model_check",
        strategy=dict(common_capacity_request=_choice()["capacity_request"]))
    window._current_worker_signal = lambda: True
    window._worker = SimpleNamespace(shared_run=None if reopened else _choice(),
                                     runner=SimpleNamespace(_cancel_requested=cancelled))
    window._thread_pool = SimpleNamespace(indicator=SimpleNamespace(label=QLabel()))
    window._visually_reviewed_candidates = set()
    window._visually_approved_candidates = set()
    renders = []
    window._render = renders.append
    if not reopened:
        ReferenceCalibrationDialog._event(window, dict(event="shared_fit_prepared", snapshot=child))
    ReferenceCalibrationDialog._event(window, dict(event="attachment_comparison_started",
                                                   snapshot=child))
    assert renders == [child]
    assert ("Cancellation requested" if cancelled else "shared settings") in window.status.text()
    assert window.cancel_button.isEnabled() is not cancelled


def test_only_independent_approved_review_can_leave_local_choice_open():
    info = dict(target="first.vtk", goal="optimize")
    snapshot = SimpleNamespace(attachment_comparison=dict(guided=info), visual_reviews={"v": True})
    row = dict(target="second.vtk", available=True, action="form_model_check",
               common_reuse=_choice())
    allowed = pilot_form_progress.advances_another_specimen
    assert allowed(snapshot, "v", row)
    for change in (dict(target="first.vtk"), dict(joint=True), dict(available=False),
                   dict(common_reuse=dict(target="first.vtk")), dict(action="confirm_start")):
        assert not allowed(snapshot, "v", dict(row, **change))
    snapshot.visual_reviews["v"] = False
    assert not allowed(snapshot, "v", row)
