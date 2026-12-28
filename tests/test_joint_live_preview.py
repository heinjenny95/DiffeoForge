"""Preview requests are optional, local to the visible worker and specimen."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication
from test_pilot_live_preview import host, wait
from test_reference_calibration_dialog import _model

from diffeoforge.desktop.pilot_live_preview import PilotLivePreviewPanel


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_joint_panel_selection_camera_and_retired_demand(app, tmp_path, monkeypatch):
    subjects = ("left.vtk", "right.vtk")
    sample = _model(tmp_path / "source.vtk")
    template = replace(sample, path=tmp_path / "current-template.vtk")
    requests, released, reads = [], [], []

    def prepare(run, identifier, *, face_budget, subject_index=0):
        binding = SimpleNamespace(
            identifier=identifier, subjects=subjects, subject_index=subject_index,
            target=replace(sample, path=run / subjects[subject_index]), budget=face_budget,
        )
        requests.append(binding)
        return binding

    def frame(binding, after):
        reads.append((binding.identifier, after))
        if after >= 12:
            return None
        return SimpleNamespace(
            iteration=12, template=template, target=binding.target, controls=None, fit=sample,
        )

    host(monkeypatch, prepare=prepare, read_frame=frame,
         release=lambda binding: released.append(binding.identifier))
    panel = PilotLivePreviewPanel()
    panel.resize(900, 380)
    panel.set_run(tmp_path, "id")
    try:
        wait(app, lambda: panel.status.text().startswith("Accepted iteration 12"))
        assert panel.reference.reconstruction_model is template
        assert panel.reference.isVisible() and panel.subject.isVisible()
        assert panel.subject.currentText() == subjects[0]
        assert panel.canvas.original_model.path.name == subjects[0]
        old, stale = panel._attempt, panel._frame
        panel.reference.set_view_preset("front")
        panel.reference.cameraChanged.emit(panel.reference.camera_state())
        assert panel.canvas.camera_state() == panel.reference.camera_state()
        camera = panel.canvas.camera_state()
        panel.subject.setCurrentIndex(1)
        assert panel.canvas.original_model is None and panel.reference.isHidden()
        panel._loaded(old, stale)
        assert panel.canvas.original_model is None
        wait(app, lambda: panel._frame is not None)
        assert panel.canvas.original_model.path.name == subjects[1]
        assert panel.reference.camera_state() == panel.canvas.camera_state() == camera
        panel.resolution.setCurrentIndex(0)
        wait(app, lambda: panel._displayed_attempt is panel._attempt)
        assert requests[-1].subject_index == 1 and requests[-1].budget == 1600

        last = panel._attempt
        panel.enabled.click()
        wait(app, lambda: last.display_id in released)
        previous = list(reads)
        panel.poll()
        panel._loaded(last, stale)
        assert reads == previous and panel._frame is None
        assert not panel._timer.isActive()
        panel.enabled.click()
        wait(app, lambda: panel._frame is not None)
        assert panel.subject.currentText() == subjects[1]
        assert requests[-1].identifier != last.display_id
        assert requests[-1].target.path.name == subjects[1]
    finally:
        panel.clear()
        panel.close()
    wait(app, lambda: len(released) == len(requests))


def test_initialization_follows_active_subject_before_joint_counter_restarts(
    app, tmp_path, monkeypatch,
):
    subjects = ("one.vtk", "two.vtk")
    sample = _model(tmp_path / "source.vtk")
    available = []

    def frame(binding, after, *, after_phase=None):
        if binding.subject_index == 1 and available:
            phase, iteration = available.pop(0)
            if phase == "joint":
                assert (after_phase, after) == ("initialization", 21)
            return SimpleNamespace(
                iteration=iteration, template=sample, fit=sample, target=binding.target,
                controls=None, phase=phase,
            )

    def prepare(run, identifier, *, face_budget, subject_index=0):
        return SimpleNamespace(
            identifier=identifier, subjects=subjects, subject_index=subject_index,
            target=replace(sample, path=run / subjects[subject_index]),
        )

    host(monkeypatch, prepare=prepare, read_frame=frame, release=lambda _: None)
    panel = PilotLivePreviewPanel()
    panel.resize(900, 380)
    panel.set_run(tmp_path, "id")
    panel.follow_initial_fit(2, 2)
    try:
        available.append(("initialization", 21))
        wait(app, lambda: panel._frame is not None)
        assert panel.subject.currentText() == subjects[1] and not panel.subject.isEnabled()
        assert panel.left_label.text() == "Fixed template"
        initial = panel._frame
        available.append(("joint", 1))
        panel.poll()
        wait(app, lambda: panel._frame.phase == "joint")
        assert panel._frame.iteration == 1 and panel.subject.isEnabled()
        assert panel.left_label.text() == "Atlas template"
        panel._loaded(panel._attempt, initial)
        assert panel._frame.phase == "joint"
        panel.enabled.click()
        panel.follow_initial_fit(1, 2)
        assert panel.status.text() == "Preview off" and not panel._timer.isActive()
    finally:
        panel.clear()
        panel.close()


def test_execution_phase_owns_preview_without_export_or_stale_requests(app, tmp_path):
    from diffeoforge.desktop import widgets
    from diffeoforge.desktop.reference_worker_protocol import DesktopReferenceWorkerEvent

    window = widgets.DiffeoForgeWindow()
    window._worker = widgets._ReferenceAtlasWorker(SimpleNamespace())
    window._reference_cancel_pending = False
    request = SimpleNamespace(
        request_id="preview-test", destination=tmp_path, final_export_only=True,
    )
    window._reference_run_request = request
    panel = window.run_live_preview

    def phase(stage, request_id="preview-test"):
        window._reference_atlas_event(DesktopReferenceWorkerEvent(
            request_id=request_id, sequence=1, kind="phase",
            payload={"phase": stage, "message": "Test run"},
        ))

    try:
        phase("execute")
        assert panel._attempt is None
        request.final_export_only = False
        phase("execute", "unrelated")
        assert panel._attempt is None
        phase("prepare")
        assert panel._attempt is None
        phase("execute")
        assert panel._attempt.run == tmp_path
        assert panel._attempt.request_id == request.request_id
        current = panel._attempt
        phase("finalize", "unrelated")
        phase("verify_result", "unrelated")
        assert panel._attempt is current
        assert window.run_stage_label.text() == "Start atlas computation"
        phase("finalize")
        assert panel._attempt is None and panel.isHidden()
        window._reference_cancel_pending = True
        phase("execute")
        assert panel._attempt is None
    finally:
        panel.clear()
        window._worker = None
        window._reference_run_request = None
        window.close()
