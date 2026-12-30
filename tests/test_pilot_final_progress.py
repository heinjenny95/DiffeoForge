"""Final-step activity must describe the active calculation even before a view reload."""

import pytest
from pilot_view_helpers import wait_pilot_view
from test_pilot_completion import _approve_preview, _checked


@pytest.fixture
def ready(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    app = QApplication.instance() or QApplication([])
    _, done, _, identifier = _checked(tmp_path, monkeypatch, capped=True)
    _approve_preview(done, identifier)
    dialog = ReferenceCalibrationDialog(done.study_directory)
    wait_pilot_view(dialog)
    dialog.selection_combo.setCurrentIndex(dialog.selection_combo.findData(identifier))
    dialog.show()
    app.processEvents()
    # Keep the actual activity pool and queued signal wiring, without starting an engine.
    class ManualPool:
        @staticmethod
        def start(worker):
            pass

    dialog._thread_pool._pool = ManualPool()
    try:
        yield dialog, identifier
    finally:
        if dialog._worker:
            dialog._worker = None
        dialog.close()
        app.processEvents()


def test_refinement_has_one_live_header_and_separate_counters(ready):
    dialog, saved = ready
    indicator = dialog._thread_pool.indicator
    bar = dialog.progress
    assert "Time resolution passed" in dialog.resolution_result.text()
    assert dialog.resolution_result.isVisible()
    dialog.status.setObjectName("statusWarning")
    bar.setFormat("Iteration limit reached")
    dialog._start_pilot(adaptive=False, continuation=(saved, 300))
    assert dialog.status.objectName() == "status"
    assert bar.isHidden() and dialog.final_check_summary.isHidden()
    assert dialog.resolution_result.isHidden()
    assert "refine" in indicator.label.text()
    send = dialog._worker.signals.event.emit
    send(dict(event="qualification_progress", phase="optimizer_continuation",
              initial_iteration=120, maximum_iterations=420, iterations=300))
    current = "continue-" + "f" * 32
    send(dict(event="candidate_started", candidate_id=current))
    assert current not in indicator.label.text() + dialog.status.text()

    def update(kind, **payload):
        send(dict(event="candidate_worker_event", candidate_id=current,
                  worker_event=dict(kind=kind, payload=payload)))
        visible = indicator.label.text() + dialog.status.text() + bar.text()
        assert "continue-" not in visible and "Iteration limit reached" not in visible

    update("progress", iteration=203, maximum_iterations=420)
    update("activity", elapsed_seconds=124)
    indicator.set_task("other", "Loading a preview")
    indicator.set_task("other", None)
    assert "203 of 420 total" in indicator.label.text()
    assert "83 of 300 additional iterations" == bar.text() and bar.isVisible()
    assert "template" in dialog.status.text()
    assert "203" not in dialog.status.text()
    update("activity", elapsed_seconds=180, state="exporting")
    assert "Saving" in indicator.label.text() and bar.isHidden()
    dialog._cancel()
    update("progress", iteration=204, maximum_iterations=420)
    assert "ancellation requested" in dialog.status.text()
    assert bar.isHidden()


def test_live_resolution_and_review_are_scoped_to_the_current_fit(ready):
    dialog, saved = ready
    previous = dialog.resolution_result.text()
    assert all(value in previous for value in ("RMS", "P95", "Maximum", "limit"))
    dialog.selection_combo.setCurrentIndex(-1)
    assert dialog.resolution_result.isHidden()
    dialog.selection_combo.setCurrentIndex(dialog.selection_combo.findData(saved))
    assert dialog.resolution_result.text() == previous
    dialog._start_pilot(adaptive=False, qualification=True, qualification_source=saved)
    assert dialog.resolution_result.isHidden()
    send = dialog._worker.signals.event.emit
    for count, expected in ((11, "11 time points"), (21, "11 → 21"), (41, "21 → 41")):
        send(dict(event="qualification_progress", phase="fixed_shooting",
                  resolution_counts=[11, 21, 41], timepoints=count,
                  total_subjects=4, completed_subjects=1))
        assert expected in dialog._thread_pool.indicator.label.text()
        assert "replaying" in dialog.status.text().lower()
        assert dialog.progress.isHidden() and dialog.status.isVisible()
    dialog._cancel()
    send(dict(event="qualification_progress", phase="fixed_shooting",
              resolution_counts=[11, 21, 41], timepoints=41))
    assert "Stopping" in dialog.status.text()
    assert dialog.resolution_result.isHidden()
