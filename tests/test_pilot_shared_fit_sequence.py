"""One explicit start, two guarded fits and a separate scientific review."""

import time

import pytest
from PySide6.QtWidgets import QApplication

from diffeoforge import pilot_common_projection as transfer
from diffeoforge.desktop import common_projection_dialog as ui

PREPARED = dict(projection="pending", original="pending")
PASSED = dict(projection="completed", original="pending", can_fit_original=True,
              projection_retention={"status": "comparable"}, projection_numerical={"passed": True})


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(transfer, "default_directory", lambda *_: tmp_path / "shared")
    monkeypatch.setattr(ui.PreviewMeshLoader, "request_operation",
                        lambda self, key, fn: calls.append(key))
    monkeypatch.setattr(ui, "notify", lambda *_, **kw: None)
    dialog = ui.CommonProjectionDialog(None, object(), {"target": "sample.vtk"})
    try:
        yield dialog, calls
    finally:
        dialog.close()
        app.processEvents()


@pytest.mark.parametrize("recovery", [None, {"writer": "old"}])
def test_reopen_saved_second_fit_only_offers_checks(shared, monkeypatch, recovery):
    page, calls = shared
    check = dict(candidate="fit", recovery=recovery)
    page._loaded("status", dict(PASSED, original="verify_saved", original_directory="saved",
                                original_check=check))
    assert calls == ["status"] and page.operation is None
    assert "Check the saved fit" in page.stage.text()
    assert "resume checks" in page.primary.text().lower()
    assert ("recover" in page.primary.text().lower()) is bool(recovery)
    assert "without fitting again" in page.status.text()
    monkeypatch.setattr(transfer.ProjectionRunner, "run_original",
                        lambda self, *, event_callback, saved_check: calls.append(saved_check))
    monkeypatch.setattr(ui.PreviewMeshLoader, "request_operation", lambda self, key, fn: fn())
    page.primary.click()
    assert calls == ["status", check]
    assert page.status.text().startswith("Checking the saved fit")
    page.cancel_run.click()
    assert "native" not in page.status.text()


def test_unverified_second_fit_never_offers_restart(shared):
    page, calls = shared
    page._loaded("status", dict(PASSED, original="unresolved", original_directory="saved"))
    assert page.next_action == "refresh"
    page.primary.click()
    assert calls == ["status", "status"]


def test_one_start_runs_only_two_steps_then_waits_for_review(shared):
    page, calls = shared
    page._loaded("status", {})
    assert calls == ["status"] and "1 of 2" in page.stage.text()
    assert "120 iterations per step" in page.status.text()
    assert "only if" in page.status.text()
    page.primary.click()
    page._loaded("prepare", None)
    page._loaded("status", PREPARED)
    assert page.operation == "projection"
    first = page.runner
    page._loaded("projection", None)
    page._loaded("status", PASSED)
    assert page.operation == "original" and page.runner is not first
    assert "2 of 2" in page.stage.text()
    # A queued duplicate status and a second click cannot start or detach a fit.
    page._loaded("status", PASSED)
    page._dispatch()
    assert page.operation == "original" and page.cancel_run.isEnabled()
    page._loaded("original", None)
    page._loaded("status", dict(PASSED, original="completed",
                                original_retention={"status": "comparable"},
                                original_numerical={"passed": True}))
    assert page.next_action == "review" and page.successor is None
    assert page.operation is None and page.runner is None
    assert calls == ["status", "prepare", "status", "projection", "status", "original", "status"]


@pytest.mark.parametrize("when", ["prepare", "before_first", "projection", "before_second"])
def test_cancel_including_between_steps_never_continues(shared, when):
    page, calls = shared
    page._loaded("status", {})
    page.primary.click()
    if when == "prepare":
        page.cancel_run.click()
    page._loaded("prepare", None)
    if when == "before_first":
        page.cancel_run.click()
    page._loaded("status", PREPARED)
    if when in ("prepare", "before_first"):
        assert page.operation is None and "projection" not in calls
        assert page.next_action == "projection"
        return
    assert page.operation == "projection"
    if when == "projection":
        page.cancel_run.click()
    page._loaded("projection", None)  # Cancellation can race with a valid saved receipt.
    if when == "before_second":
        page.cancel_run.click()
    page._loaded("status", PASSED)
    assert page.operation is None and "original" not in calls and page.next_action == "original"


@pytest.mark.parametrize("case", ["regression", "unmeasured", "numerical", "existing", "error"])
def test_no_automatic_dispatch_on_failure_or_existing_second_step(shared, case):
    page, calls = shared
    page._loaded("status", PREPARED)
    page.primary.click()
    page._loaded("projection", None)
    status = dict(PASSED)
    if case in {"regression", "unmeasured"}:
        status.update(can_fit_original=False, projection_retention={"status": case})
    elif case == "numerical":
        status.update(can_fit_original=False,
                      projection_numerical={"passed": False, "new_intersection_faces": 3})
    elif case == "error":
        status.update(original="failed", message="Previous fit failed")
    else:
        status.update(original_directory="prior")
    page._loaded("status", status)
    assert page.operation is None and "original" not in calls
    if not status["can_fit_original"]:
        assert page.next_action is None and page.close_button.objectName() == "primary"
        assert page.stage_finished and page.inspect.isEnabled()
        assert "Stopped after step 1" in page.stage.text()
    if case == "numerical":
        assert "3 faces" in page.status.text()


@pytest.mark.parametrize("state", ["verify_saved", "interrupted", "failed"])
def test_verification_and_retry_never_imply_a_second_start(shared, state):
    page, calls = shared
    page._loaded("status", dict(PREPARED, projection=state))
    page.primary.click()
    page._loaded("projection", None)
    page._loaded("status", PASSED)
    assert calls == ["status", "projection", "status"]
    assert page.next_action == "original" and page.runner is None


def test_status_error_revokes_permission_to_chain(shared):
    page, calls = shared
    page._loaded("status", PREPARED)
    page.primary.click()
    page._loaded("projection", None)
    page._failed("status", "Missing evidence")
    page.primary.click()
    page._loaded("status", PASSED)
    assert "original" not in calls and page.next_action == "original"


def test_changed_preparation_refuses_to_start(monkeypatch, tmp_path):
    monkeypatch.setattr(transfer, "contract", lambda _: {"choice": {"target": "other.vtk"}})
    with pytest.raises(ValueError, match="different check"):
        ui._saved_steps(tmp_path, {"target": "sample.vtk"})


def test_real_queued_signals_stop_on_regression_and_flag_refresh(tmp_path, monkeypatch):
    """Use the actual Qt worker queue with a synthetic failed first fit."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    root = tmp_path / "shared"
    choice = dict(target="sample.vtk")
    log = []
    saved = PREPARED.copy()
    monkeypatch.setattr(transfer, "default_directory", lambda *_: root)
    monkeypatch.setattr(transfer, "contract", lambda _: {"choice": choice})
    monkeypatch.setattr(transfer, "status", lambda _: saved.copy())
    monkeypatch.setattr(ui, "notify", lambda *_, **kw: None)

    def prepare(snapshot, selected, directory):
        assert selected == choice and directory == root
        log.append("prepare")
        root.mkdir()

    def first(self, event_callback):
        log.append("projection")
        event_callback({"event": "qualification_phase", "message": "Checking…"})
        saved.update(projection="completed", can_fit_original=False,
                     projection_retention={"status": "regression", "rows": [
                         {"area": i, "change": "worse"} for i in [None, 0, 0, 1]]},
                     projection_numerical={"passed": False, "new_intersection_faces": 5})

    def settle():
        deadline = time.monotonic() + 5
        while page.operation is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.002)
        assert page.operation is None

    monkeypatch.setattr(transfer, "prepare", prepare)
    monkeypatch.setattr(transfer.ProjectionRunner, "run_projection", first)
    monkeypatch.setattr(transfer.ProjectionRunner, "run_original",
                        lambda *_, **kw: log.append("unexpected"))
    page = ui.CommonProjectionDialog(None, object(), choice)
    try:
        settle()
        assert log == [] and page.next_action == "prepare"
        page.primary.click()
        settle()
        assert log == ["prepare", "projection"]
        assert page.stage_finished and page.next_action is None
        assert "whole specimen and 2 saved areas" in page.status.text()
        assert "5 faces" in page.status.text()
        assert page.close_button.isEnabled() and not page.timer.isActive()
    finally:
        page.close()
        app.processEvents()
