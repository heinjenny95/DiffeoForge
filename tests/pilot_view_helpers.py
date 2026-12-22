"""Wait for asynchronous pilot operations in offscreen desktop tests."""

import sys
import time


def close_pilot_dialog(app, dialog, *, timeout=10):
    """Drain pending work without entering a modal close prompt during teardown."""
    failure = sys.exception()
    if dialog._worker is not None:
        # Some guided actions are atomic and cannot be cancelled. Let their
        # completion signals run instead of detaching an active worker.
        dialog._worker.request_cancel()
    deadline = time.monotonic() + timeout
    while dialog._worker is not None or dialog._review_saving:
        if time.monotonic() >= deadline:
            pending = "pilot worker" if dialog._worker is not None else "review save"
            message = f"Timed out waiting for {pending} during offscreen cleanup"
            if failure is None:
                raise AssertionError(message)
            failure.add_note(message)
            return
        app.processEvents()
        time.sleep(0.002)
    dialog.close()
    app.processEvents()


def wait_pilot_view(dialog, timeout=20):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    deadline = time.monotonic() + timeout
    while dialog._view_loading and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()
    assert not dialog._view_loading, dialog.status.text()
    assert dialog._prepared_view is not None, dialog.status.text()
