"""Offscreen Validation Lab recovery. All attempts and controller events are synthetic."""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import pytest
from test_reference_validation_recovery import _hashes
from test_reference_validation_recovery import failed_evaluation as failed_evaluation
from test_validation_progress import pump

from diffeoforge import reference_validation_study as study


@pytest.fixture
def desktop(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent
    from PySide6.QtTest import QSignalSpy
    from PySide6.QtWidgets import QApplication, QMessageBox

    from diffeoforge.desktop import reference_validation_dialog as ui

    app = QApplication.instance() or QApplication([])
    errors, warnings, signals = [], [], []
    monkeypatch.setattr(sys, "excepthook", lambda cls, exc, tb: errors.append(exc))
    monkeypatch.setattr(ui, "notify", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: warnings.append(text))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(
        ui.ReferenceValidationDialog, "_preflight_text", lambda *args, **kwargs: "Resume?",
    )
    start = ui.ActivityPool.start

    def observe(pool, worker):
        signals.append((QSignalSpy(worker.signals.succeeded), QSignalSpy(worker.signals.failed)))
        start(pool, worker)

    def idle(dialog):
        pool = dialog._thread_pool
        pump(app, lambda: errors or (dialog._worker is None and not pool.indicator.tasks))
        assert not errors
        assert not pool._tickets and not pool.indicator.isVisible()
        assert not dialog._preparing and not dialog._cancel_requested
        assert dialog._active_mode is dialog._active_run_id is dialog._evidence_run_id is None
        assert not dialog._live_progress_fraction and not dialog._indeterminate_progress
        assert not dialog.cancel_button.isVisible()
        assert dialog.run_button.isEnabled() and dialog.close_button.isEnabled()

    def dispose(dialog):
        assert dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)

    monkeypatch.setattr(ui.ActivityPool, "start", observe)
    yield SimpleNamespace(
        ui=ui, warnings=warnings, signals=signals, idle=idle, dispose=dispose,
    )
    assert not errors


def test_submission_failure_releases_activity(desktop, monkeypatch, tmp_path):
    ui = desktop.ui

    def reject(worker):
        raise RuntimeError("Cannot queue verification")

    queue = SimpleNamespace(start=reject)
    monkeypatch.setattr(ui, "ActivityPool", partial(ui.ActivityPool, pool=queue))
    dialog = ui.ReferenceValidationDialog(tmp_path)
    dialog.show()
    desktop.idle(dialog)
    assert "Cannot queue verification" in dialog.status_label.text()
    assert [(ok.count(), failed.count()) for ok, failed in desktop.signals] == [(0, 1)]
    desktop.dispose(dialog)


def test_failed_training_stops_at_the_report_instead_of_offering_holdout(
    desktop, monkeypatch, tmp_path,
):
    from test_reference_validation import _calibrated_project
    from test_validation_decisions import _votes

    snapshot = study.create_reference_validation_study(
        _calibrated_project(tmp_path), tmp_path / "training", resample_count=2,
    )
    plan, evidence = _votes(snapshot.plan, [0, 0, 1])
    valid = study.assess_reference_validation(plan, evidence)
    evidence[-1] = replace(evidence[-1], converged=False)
    failed = study.assess_reference_validation(plan, evidence)
    assert valid.status == "sensitive" and failed.status == "failed_validity_gate"
    monkeypatch.setattr(desktop.ui.ReferenceValidationDialog, "_start_preparation",
                        lambda *_: None)
    dialog = desktop.ui.ReferenceValidationDialog(snapshot.study_directory)
    try:
        dialog._snapshot = replace(snapshot, status="completed", assessment=failed)
        dialog._render()
        assert "Holdout unavailable" in dialog.status_label.text()
        assert "remain untouched" in dialog.result_label.text()
        assert dialog.run_button.isHidden() and not dialog.run_button.isEnabled()
        monkeypatch.setattr(dialog, "_start_preparation", pytest.fail)
        dialog._run()
        dialog._snapshot = replace(snapshot, status="completed", assessment=valid)
        dialog._render()
        assert "Ready for" in dialog.result_label.text()
        assert not dialog.run_button.isHidden() and dialog.run_button.isEnabled()
    finally:
        desktop.dispose(dialog)


def test_damaged_result_on_resume_and_reopen(desktop, failed_evaluation, monkeypatch):
    """Damage after preflight must stop the runner and also block a subsequent open."""
    root, _, run, _ = failed_evaluation
    receipt = run / "result.json"
    original = receipt.read_bytes()
    ui = desktop.ui
    attempts, confirmations = [], []

    def forbidden(request):
        attempts.append(request)
        raise AssertionError("A damaged attempt must never reach the controller")

    def confirm(*args):
        receipt.write_bytes(b"[]")
        confirmations.append(_hashes(root))
        return ui.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(ui.QMessageBox, "question", confirm)
    monkeypatch.setattr(
        ui, "ReferenceValidationStudyRunner",
        partial(study.ReferenceValidationStudyRunner, controller_factory=forbidden),
    )
    dialog = ui.ReferenceValidationDialog(root)
    dialog.show()
    desktop.idle(dialog)
    assert dialog._snapshot.status == "ready_to_retry"
    for _ in range(2):
        dialog.run_button.click()
        desktop.idle(dialog)
        assert "result.json" in dialog.status_label.text()
        assert not attempts and len(confirmations) == 1
        assert _hashes(root) == confirmations[0]
    desktop.dispose(dialog)

    dialog = ui.ReferenceValidationDialog(root)
    dialog.show()
    desktop.idle(dialog)
    assert dialog._snapshot is None
    assert "result.json" in dialog.status_label.text()
    assert dialog.run_button.text() == "Retry preparation"
    assert _hashes(root) == confirmations[0]
    receipt.write_bytes(original)  # Simulate the operator restoring the original receipt.
    dialog.run_button.click()
    desktop.idle(dialog)
    assert dialog._snapshot.status == "ready_to_retry"
    assert not attempts and len(confirmations) == 1
    assert len(desktop.warnings) == 3
    desktop.dispose(dialog)


def test_dialog_failure_cycles(desktop, failed_evaluation, monkeypatch):
    """Repeat with DIFFEOFORGE_VALIDATION_DIALOG_CYCLES=120 for a longer Qt stress test."""
    root, _, _, _ = failed_evaluation
    snapshot = study.load_reference_validation_study(root)
    run_id = snapshot.runs[0].run_id
    ui = desktop.ui
    errors = (AttributeError, KeyError, IndexError, OverflowError)
    def load(directory):
        if reloading:
            raise KeyError("Cannot resume study")
        return snapshot

    monkeypatch.setattr(ui, "load_reference_validation_study", load)

    def prepare(cancelled, phase):
        if fail_open:
            raise LookupError("Cannot open study")
        return root

    class Runner:
        def __init__(self, directory):
            self.study_directory = directory

        def run_all(self, *, event_callback):
            nonlocal reloading
            event_callback({"event": "run_started", "run_id": run_id})
            for payload in (
                {}, {"iteration": []},
                {"iteration": 1, "maximum_iterations": 5, "elapsed_seconds": float("inf")},
                {"iteration": 1, "maximum_iterations": 5, "elapsed_seconds": 2},
            ):
                event_callback({
                    "event": "worker_event", "run_id": run_id,
                    "worker_event": {"kind": "progress", "payload": payload},
                })
            event_callback({"event": "backend_completed", "run_id": run_id})
            if fail_resume:
                if resume_error is not KeyError:
                    raise resume_error("Cannot resume study")
                # The worker reloads retained evidence after a terminal run event.
                reloading = True
                event_callback({"event": "run_failed", "run_id": run_id})
            return snapshot

    monkeypatch.setattr(ui, "ReferenceValidationStudyRunner", Runner)
    cycles = int(os.getenv("DIFFEOFORGE_VALIDATION_DIALOG_CYCLES", "4"))
    assert cycles > 0
    for cycle in range(cycles):
        resume_error = errors[cycle % len(errors)]
        desktop.signals.clear()
        desktop.warnings.clear()
        reloading = False
        fail_open = fail_resume = True
        dialog = ui.ReferenceValidationDialog(root, prepare=prepare)
        dialog.show()
        desktop.idle(dialog)
        assert "Cannot open study" in dialog.status_label.text()
        assert dialog.close()
        dialog.show()

        fail_open = False
        dialog.run_button.click()
        desktop.idle(dialog)
        assert dialog._snapshot is snapshot
        assert len(desktop.signals) == 2  # Retrying preparation never starts execution.
        dialog.run_button.click()
        desktop.idle(dialog)
        assert "Cannot resume study" in dialog.status_label.text()
        assert dialog.close()
        dialog.show()

        fail_resume = False
        reloading = False
        dialog.run_button.click()
        desktop.idle(dialog)
        assert "Cannot resume study" not in dialog.status_label.text()
        assert len(desktop.warnings) == 2
        assert [(ok.count(), failed.count()) for ok, failed in desktop.signals] == [
            (0, 1), (1, 0), (1, 0), (0, 1), (1, 0), (1, 0),
        ]
        desktop.dispose(dialog)
