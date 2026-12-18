from concurrent.futures import Future
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QSystemTrayIcon, QWidget

from diffeoforge.desktop import activity, notifications, widgets


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.fixture
def signals_sent(app, monkeypatch):
    sent = []
    monkeypatch.setattr(QApplication, "alert", lambda *args: sent.append("taskbar"))
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", lambda: True)
    monkeypatch.setattr(QSystemTrayIcon, "supportsMessages", lambda: True)
    monkeypatch.setattr(QSystemTrayIcon, "show", lambda self: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda self, *args: sent.append(args[0]))
    return sent


def test_any_active_window_silences_all_system_cues(app, signals_sent):
    main = QWidget()
    pilot = QDialog(main)
    notifications.install_decision_notifications(app)
    question = QMessageBox(QMessageBox.Icon.Question, "Review", "Continue?",
                           QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, pilot)
    try:
        main.show()
        app.processEvents()
        assert app.activeWindow() is main
        notifications.notify(pilot, "Review", "Open pilot")
        pilot.open()
        app.processEvents()
        assert app.activeWindow() is pilot
        notifications.notify(main, "Failure", "Check report", warning=True)
        question.open()
        app.processEvents()
        assert app.activeWindow() is question
        assert question.isVisible() and question.clickedButton() is None
        notifications.notify(main, "Atlas finished", "Check results")
        assert not hasattr(main, "_task_notification_tray")
        assert signals_sent == []
    finally:
        question.reject()
        pilot.reject()
        main.close()
        app.processEvents()


def test_background_only_combines_repeated_notices(app, monkeypatch, signals_sent):
    main = QWidget()
    pilot = QDialog(main)
    main.show()
    app.processEvents()
    clock = [0]
    monkeypatch.setattr(notifications, "monotonic", lambda: clock[0])
    monkeypatch.setattr(QApplication, "applicationState", lambda: Qt.ApplicationInactive)
    try:
        notifications.notify(main, "Atlas finished", "Review")
        notifications.notify(pilot, "Atlas finished", "Review")
        for key in ("first", "first", "second"):
            notifications.notify(pilot, "Review", "Choose", event_key=key)
        notifications.notify(main, "Atlas finished", "Review")
        assert signals_sent == ["DiffeoForge · Atlas finished", "DiffeoForge · Review",
                                "DiffeoForge · Review"]
        clock[0] += 11
        notifications.notify(main, "Atlas finished", "Review")
        assert signals_sent[-1] == "DiffeoForge · Atlas finished" and len(signals_sent) == 4
    finally:
        main.close()


def test_taskbar_fallback_only_once_and_only_in_background(app, monkeypatch, signals_sent):
    monkeypatch.setattr(QSystemTrayIcon, "supportsMessages", lambda: False)
    main = QWidget()
    try:
        main.show()
        app.processEvents()
        notifications.notify(main, "Export finished", "Open report")
        assert not signals_sent
        main.showMinimized()
        app.processEvents()
        for _ in range(2):
            notifications.notify(main, "Export finished", "Open report")
        assert signals_sent == ["taskbar"] and main.isMinimized()
    finally:
        main.close()


@pytest.mark.parametrize("banners", [False, True])
def test_windows_marks_taskbar_owner_until_return_even_with_banner(
    app, monkeypatch, signals_sent, banners
):
    main = QWidget()
    pilot = QDialog(main)
    alerts = []
    monkeypatch.setattr(QApplication, "platformName", lambda: "windows")
    monkeypatch.setattr(QApplication, "alert", lambda w, ms: alerts.append((w, ms)))
    monkeypatch.setattr(QSystemTrayIcon, "supportsMessages", lambda: banners)
    try:
        main.show()
        pilot.open()
        app.processEvents()
        assert not notifications.notify(pilot, "Review", "Decision")
        assert not alerts and not signals_sent
        monkeypatch.setattr(QApplication, "applicationState", lambda: Qt.ApplicationInactive)
        for _ in range(2):
            assert notifications.notify(pilot, "Review", "Decision")
        assert alerts == [(main, 0)]
        assert signals_sent == (["DiffeoForge · Review"] if banners else [])
        assert pilot.isVisible()
    finally:
        pilot.close()
        main.close()
        app.processEvents()


def test_banner_keeps_window_minimized_until_clicked(app, monkeypatch):
    window = QWidget()
    window.showMaximized()
    window.showMinimized()
    banners = []
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", lambda: True)
    monkeypatch.setattr(QSystemTrayIcon, "supportsMessages", lambda: True)
    monkeypatch.setattr(QSystemTrayIcon, "show", lambda self: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda self, *args: banners.append(args))
    notifications.notify(window, "Atlas finished", "Review the result.")
    assert window.isMinimized()
    assert len(banners) == 1 and banners[0][:2] == ("DiffeoForge · Atlas finished",
                                                     "Review the result.")
    window._task_notification_tray.messageClicked.emit()
    assert window.isMaximized() and not window.isMinimized()
    window.close()


def test_modal_decision_notifies_once_and_waits_for_user(app, monkeypatch, signals_sent):
    monkeypatch.setattr(QApplication, "applicationState", lambda: Qt.ApplicationInactive)
    notifications.install_decision_notifications(app)
    notifications.install_decision_notifications(app)
    box = QMessageBox(QMessageBox.Icon.Question, "Confirm workload", "Start the selected run?",
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.open()
    app.processEvents()
    box.hide()
    box.show()
    app.processEvents()
    assert signals_sent == ["DiffeoForge · Decision needed"]
    assert box.isVisible() and box.clickedButton() is None
    box.reject()
    box.setText("Start a different run?")
    box.open()
    app.processEvents()
    assert signals_sent == ["DiffeoForge · Decision needed"] * 2
    box.reject()


@pytest.mark.parametrize(("outcome", "early", "title", "announced"), [
    ("completed", False, "Atlas finished", True),
    ("completed", False, "Atlas finished", False),
    ("interrupted", True, "Atlas review needed", True),
    ("interrupted", False, "Atlas interrupted", True),
    ("prepared_not_executed", False, "Atlas start cancelled", True),
])
def test_reference_atlas_waits_for_controller_outcome(app, monkeypatch, tmp_path,
                                                     outcome, early, title, announced):
    from diffeoforge.desktop.reference_execution_controller import (
        ReferenceExecutionControllerResult,
    )
    from diffeoforge.desktop.reference_worker_protocol import DesktopReferenceWorkerEvent
    from diffeoforge.reference_atlas_handoff import EARLY_CHECK

    notices = []
    window = widgets.DiffeoForgeWindow()

    def request_notice(_w, title, _msg, **kw):
        notices.append(title)
        return announced

    monkeypatch.setattr(widgets, "notify", request_notice)
    monkeypatch.setattr(window, "_refresh_convergence_advice", lambda _source: None)
    imports = []
    monkeypatch.setattr(window, "_review_run_result", lambda **kw: imports.append(kw))
    if early:
        (tmp_path / "output").mkdir()
        (tmp_path / "output" / EARLY_CHECK).write_text("{}")
    terminal = DesktopReferenceWorkerEvent(
        request_id="notifications", sequence=1, kind="terminal", payload={
            "outcome": outcome, "destination": str(tmp_path), "destination_exists": True,
            "result_sha256": None if outcome == "prepared_not_executed" else "e" * 64,
            "message": "Worker ended",
        },
    )
    window._reference_atlas_event(terminal)
    assert notices == []
    result = ReferenceExecutionControllerResult(
        request_id="notifications", exit_code=0, terminal_event=terminal,
        events=(terminal,), stderr="",
    )
    window._atlas_succeeded(result)
    assert notices == [title]
    assert imports == ([{"announce_result": not announced}] if outcome == "completed" else [])
    window._atlas_failed("Synthetic verification failure")
    assert notices[-1] == "Atlas needs attention"
    window.close()


def test_export_and_measurement_notify_only_when_the_task_finishes(app, monkeypatch, tmp_path):
    from diffeoforge.desktop import mesh_resolution_dialog, r_export_dialog

    notices = []
    for module in (mesh_resolution_dialog, r_export_dialog):
        monkeypatch.setattr(module, "notify", lambda _w, title, _msg, **kw: notices.append(title))
    resolution = mesh_resolution_dialog.MeshResolutionDialog()
    resolution.action = "report"
    resolution.future = Future()
    export = r_export_dialog.RExportDialog()
    export.future = Future()
    resolution._poll()
    export._finished()
    assert notices == []
    resolution.future.set_result(tmp_path)
    export.future.set_exception(OSError("Destination unavailable"))
    resolution._poll()
    export._finished()
    resolution._poll()
    export._finished()
    assert notices == ["Mesh resolution assessment finished", "R export needs attention"]
    resolution.close()
    export.close()


def test_holdout_preparation_notifies_when_next_action_is_available(app, monkeypatch, tmp_path):
    from diffeoforge.desktop import pilot_holdout_check_dialog as holdout

    notices = []
    monkeypatch.setattr(holdout, "notify", lambda _w, title, _msg: notices.append(title))
    monkeypatch.setattr(holdout.PreviewMeshLoader, "request_operation", lambda *args: None)
    window = holdout.PilotHoldoutCheckDialog(tmp_path / "atlas.yaml")
    assert notices == []
    window._prepared(None, SimpleNamespace(run_directory=tmp_path, specimens=["A", "B"],
                                           maximum_iterations=10))
    assert notices == ["Held-out check prepared"] and not window.command.isHidden()
    window.close()


def test_background_ticket_reports_outcome_once(app, monkeypatch):
    class Signals(QObject):
        succeeded = Signal(object)
        failed = Signal(str)
        finished = Signal(object)

    class _ScientificReportWorker:
        def __init__(self):
            self.signals = Signals()

    window = QWidget()
    pool = activity.ActivityPool(window, pool=SimpleNamespace(start=lambda worker: None))
    notices = []
    monkeypatch.setattr(activity, "notify", lambda *args, **kw: notices.append((args[1], kw)))
    for success in (True, False):
        worker = _ScientificReportWorker()
        pool.start(worker)
        if success:
            worker.signals.succeeded.emit(None)
        else:
            worker.signals.failed.emit("Failed")
        worker.signals.finished.emit(worker)
    assert notices == [("Task finished", {"warning": False}),
                       ("Task needs attention", {"warning": True})]
    window.close()


@pytest.mark.parametrize("name", [
    "_RunLookupWorker", "_TemplatePreviewWorker", "_ReferenceCalibrationOpenWorker",
    "_ReferencePCADeformationWorker", "_ResultReviewWorker", "_InputPreflightWorker",
    "_CalibrationStageWorker", "_ReferenceAtlasWorker", "_ProcrustesPreviewWorker",
])
def test_intermediate_tasks_still_clear_activity_silently(app, monkeypatch, name):
    class Signals(QObject):
        succeeded = Signal(object)
        failed = Signal(str)

    window = QWidget()
    pool = activity.ActivityPool(window, pool=SimpleNamespace(start=lambda worker: None))
    worker = type(name, (), {})()
    worker.signals = Signals()
    finished = []
    pool.indicator.task_finished.connect(finished.append)
    monkeypatch.setattr(activity, "notify", lambda *a, **k: pytest.fail("intermediate alert"))
    pool.start(worker)
    assert pool.indicator.tasks
    worker.signals.succeeded.emit(None)
    assert finished == [worker] and not pool.indicator.tasks
    window.close()


@pytest.mark.parametrize(("status", "auto", "expected"), [
    ("ready", False, []),
    ("awaiting_review", True, []),
    ("awaiting_review", False, ["Pilot review needed"]),
    ("completed", False, ["Pilot finished"]),
])
def test_pilot_only_announces_a_real_review(app, monkeypatch, tmp_path, status, auto, expected):
    from diffeoforge.desktop import reference_calibration_dialog as pilot

    snapshot = SimpleNamespace(
        status=status, early_screening={}, study_directory=tmp_path, candidates=(),
        current_stage=SimpleNamespace(order=2, stage_id="example"),
    )
    notices = []
    monkeypatch.setattr(pilot, "notify", lambda _w, title, _msg, **kw: notices.append(title))
    window = SimpleNamespace(
        _current_worker_signal=lambda: True, _snapshot=snapshot, _notification_keys=set(),
        _worker=SimpleNamespace(provisional_override_id="selected" if auto else None),
        _live_fit_preview=SimpleNamespace(clear=lambda: None), _render=lambda s: None,
        _fit_search_stop_text=None,
    )
    window._notify_review_ready = lambda: pilot.ReferenceCalibrationDialog._notify_review_ready(
        window
    )
    pilot.ReferenceCalibrationDialog._succeeded(window, snapshot)
    assert notices == expected


@pytest.mark.parametrize(("state", "action", "required", "expected"), [
    ("completed", None, False, "Pilot review needed"),
    ("interrupted", None, False, "Pilot needs attention"),
    ("failed", None, False, "Pilot needs attention"),
    ("pending", "adaptive_auto_correction", False, "Pilot ready"),
    ("pending", "adaptive_bounded_fit", False, "Pilot ready"),
    ("pending", "adaptive_use_completed", False, "Pilot ready"),
    ("pending", None, True, "Pilot review needed"),
    ("pending", None, False, None),
])
def test_worker_notice_waits_for_matching_usable_view(
    app, monkeypatch, tmp_path, state, action, required, expected
):
    from diffeoforge.desktop import reference_calibration_dialog as pilot

    cls = pilot.ReferenceCalibrationDialog
    snapshot = SimpleNamespace(
        status="awaiting_review" if state in {"completed", "failed"} else "ready",
        early_screening={}, study_directory=tmp_path,
        candidates=(SimpleNamespace(candidate_id="one", status=state, attempts=1),),
        current_stage=SimpleNamespace(order=1, stage_id="example"),
    )
    notices = []
    monkeypatch.setattr(pilot, "notify", lambda _w, title, _msg, **kw: notices.append(title))
    window = SimpleNamespace(
        _current_worker_signal=lambda: True, _snapshot=snapshot, _notification_keys=set(),
        _worker=SimpleNamespace(guided_action=(action, None, None), review_required=required),
        _live_fit_preview=SimpleNamespace(clear=lambda: None), _render=lambda *a, **kw: None,
        _fit_search_stop_text=None, _view_loading=True, _view_closed=False, _review_saving=False,
    )
    window._notify_review_ready = lambda **kw: cls._notify_review_ready(window, **kw)
    cls._succeeded(window, snapshot)
    assert not notices
    view = SimpleNamespace(snapshot=snapshot, guidance={})
    cls._view_loaded(window, tmp_path / "old", view)
    assert not notices
    cls._view_loaded(window, tmp_path, view)
    cls._view_loaded(window, tmp_path, view)
    assert notices == ([expected] if expected else [])


def test_shared_fit_alerts_at_review_and_skips_automatic_steps(app, monkeypatch, tmp_path):
    from diffeoforge import pilot_common_projection as transfer
    from diffeoforge.desktop import common_projection_dialog as common

    notices = []
    monkeypatch.setattr(transfer, "default_directory", lambda *_: tmp_path)
    monkeypatch.setattr(common.PreviewMeshLoader, "request_operation", lambda *_: None)
    monkeypatch.setattr(common, "notify", lambda _w, title, _msg: notices.append(title))
    dialog = common.CommonProjectionDialog(None, object(), {"target": "sample.vtk"})
    try:
        dialog._loaded("status", {})
        dialog.primary.click()
        assert dialog.operation == "prepare"
        dialog._loaded("prepare", None)
        assert not notices
        dialog._loaded("status", dict(projection="pending", original="pending"))
        assert dialog.operation == "projection" and not notices
        dialog._loaded("projection", None)
        dialog._loaded("status", dict(
            projection="completed", original="pending", can_fit_original=True,
            projection_retention={"status": "comparable"}, projection_numerical={"passed": True},
        ))
        assert dialog.operation == "original" and not notices
        dialog._loaded("original", None)
        for _ in range(2):
            dialog._loaded("status", dict(
                projection="completed", original="completed",
                original_retention={"status": "comparable"}, original_numerical={"passed": True},
            ))
        assert notices == ["Common-fit step finished"]
        assert dialog.next_action == "review"
    finally:
        dialog.close()
