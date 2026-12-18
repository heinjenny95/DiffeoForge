"""Recovery of interrupted transfers from the normal pilot window, without a backend."""

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox
from test_runs import abandon_prepared_run, write_run_config

from diffeoforge import pilot_common_projection as transfer
from diffeoforge import pilot_projection_worker as worker
from diffeoforge import reference_calibration_study as study
from diffeoforge.desktop.common_projection_dialog import CommonProjectionDialog
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.runs import prepare_run, run_status


def test_reopen_after_hard_stop_reuses_guarded_recovery(tmp_path, monkeypatch):
    config = write_run_config(tmp_path)
    run = prepare_run(
        config, run_id="projection-synthetic", output_directory=tmp_path / "projection-runs"
    )
    abandon_prepared_run(run, checkpoint=b"saved transfer checkpoint")
    study._write_json(
        tmp_path / "last-projection-attempt.json", dict(name=run.name), overwrite=False
    )
    monkeypatch.setattr(
        transfer,
        "contract",
        lambda root: {
            "choice": dict(target="subject.vtk", approved_reference={}, basis_reference={}),
        },
    )
    assert transfer.status(tmp_path)["projection"] == "recovery"
    assert transfer.status(tmp_path)["previous_run"] == str(run)
    with pytest.raises(ValueError, match="confirm-process-stopped"):
        worker.recover_projection(tmp_path, run)
    with pytest.raises(ValueError, match="changed"):
        worker.recover_projection(tmp_path, tmp_path / "another-run", confirm_process_stopped=True)
    with worker.stage_lock(tmp_path, "projection"):
        assert transfer.status(tmp_path)["projection"] == "running"
        with pytest.raises(ValueError, match="already running"):
            worker.recover_projection(tmp_path, run, confirm_process_stopped=True)
    assert run_status(run)["status"] == "started" and not (run / "result.json").exists()
    result = worker.recover_projection(tmp_path, run, confirm_process_stopped=True)
    assert result["checkpoint"]["available"] and result["status"] == "interrupted"
    assert transfer.status(tmp_path)["projection"] == "interrupted"
    assert list(run.parent.iterdir()) == [run]

    # A retained result can predate its lifecycle event after a power loss.
    events = run / "events.jsonl"
    events.write_bytes(b"".join(events.read_bytes().splitlines(keepends=True)[:-1]))
    retained = (run / "result.json").read_bytes()
    assert transfer.status(tmp_path)["projection"] == "recovery"
    with pytest.raises(ValueError, match="no terminal result"):
        worker._native_run(tmp_path, None, {}, None)
    worker.recover_projection(tmp_path, run, confirm_process_stopped=True)
    assert (run / "result.json").read_bytes() == retained
    assert transfer.status(tmp_path)["projection"] == "interrupted"


def test_running_transfer_shows_native_iterations_then_check_and_return(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(transfer, "default_directory", lambda *_: tmp_path)
    monkeypatch.setattr(PreviewMeshLoader, "request_operation", lambda *_: None)
    dialog = CommonProjectionDialog(None, object(), {"target": "subject.vtk"})
    try:
        dialog._loaded("status", {"projection": "pending"})
        dialog.primary.click()
        assert dialog.operation == "projection" and dialog.primary.isHidden()
        assert dialog.cancel_run.isEnabled() and not dialog.progress_bar.isHidden()
        assert dialog.progress_bar.maximum() == 0
        dialog._progress({"worker_event": {"kind": "progress", "payload": {"iteration": 37}}})
        assert dialog.progress_bar.maximum() == transfer.BUDGET
        assert dialog.progress_bar.value() == 37
        dialog._progress({"event": "qualification_phase", "message": "Checking saved anatomy"})
        assert dialog.status.text() == "Checking saved anatomy"
        assert dialog.progress_bar.maximum() == 0
        dialog._loaded("projection", {})
        dialog._loaded("status", {"projection": "completed", "can_fit_original": False})
        assert dialog.progress_bar.isHidden() and dialog.primary.isHidden()
        assert dialog.next_action is None and dialog.close_button.text() == "Return to pilot"
        assert dialog.close_button.isEnabled() and dialog.cancel_run.isHidden()
    finally:
        dialog.close()
        app.processEvents()


def test_transfer_recovery_requires_confirmation_and_only_refreshes(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(transfer, "default_directory", lambda *_: tmp_path)
    operations = []
    monkeypatch.setattr(
        PreviewMeshLoader,
        "request_operation",
        lambda self, key, operation: operations.append((key, operation)),
    )
    calls = []
    monkeypatch.setattr(worker, "recover_projection", lambda *args, **kw: calls.append((args, kw)))
    run = tmp_path / "projection-runs" / "projection-synthetic"
    dialog = CommonProjectionDialog(None, object(), {"target": "subject.vtk"})
    try:
        dialog._loaded(
            "status", dict(projection="recovery", original="pending", previous_run=str(run))
        )
        assert dialog.next_action == "recover" and str(run) in dialog.status.text()
        assert not dialog.refresh_status.isHidden()
        monkeypatch.setattr(QMessageBox, "warning", lambda *args: QMessageBox.StandardButton.Cancel)
        dialog.primary.click()
        assert [key for key, _ in operations] == ["status"] and not calls
        monkeypatch.setattr(QMessageBox, "warning", lambda *args: QMessageBox.StandardButton.Yes)
        dialog.primary.click()
        key, operation = operations[-1]
        assert key == "recover"
        dialog._loaded(key, operation())
        assert calls == [((tmp_path, run), {"confirm_process_stopped": True})]
        assert [key for key, _ in operations] == ["status", "recover", "status"]
        dialog._loaded("status", dict(projection="interrupted", original="pending"))
        assert dialog.next_action == "projection" and "Retry" in dialog.primary.text()
        dialog._loaded("status", dict(projection="verify_saved", original="pending"))
        assert dialog.next_action == "projection" and "Check saved" in dialog.primary.text()
    finally:
        dialog.close()
        app.processEvents()


def test_common_fit_stays_in_pilot_with_one_start_and_cancel(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from test_reference_calibration_dialog import _model

    from diffeoforge.desktop import common_projection_dialog as ui
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    snapshot = SimpleNamespace(study_directory=tmp_path, plan=SimpleNamespace(
        qc_recalibration_source=None))
    choice = dict(target="subject.vtk", approved_reference={"target": "subject.vtk"},
                  approved_region_count=2)
    operations, prepared, cancelled = [], [], []
    monkeypatch.setattr(ReferenceCalibrationDialog, "_render", lambda *_: None)
    monkeypatch.setattr(PreviewMeshLoader, "request_operation",
                        lambda self, key, fn: operations.append((key, fn)))
    monkeypatch.setattr(ui, "notify", lambda *_, **kw: None)
    monkeypatch.setattr(transfer, "prepare", lambda *args: prepared.append(args))
    monkeypatch.setattr(transfer.ProjectionRunner, "request_cancel",
                        lambda runner: cancelled.append(runner))
    pilot = ReferenceCalibrationDialog(tmp_path, verified_snapshot=snapshot)
    pilot.resize(850, 650)
    pilot.show()
    app.processEvents()
    try:
        old_title = pilot.pilot_title.text()
        pilot._shared_counts = (4, 0, 4)
        pilot._guided_footer_action = (tmp_path, "project_approved", choice)
        pilot._perform_final_next_step()
        page = pilot._projection_page
        assert page.window() is pilot and page.isVisible() and not pilot._pilot_body.isVisible()
        assert pilot.pilot_title.text() == "Shared model calibration"
        assert "4/4" in page.details_pane.findChild(QLabel, "pilotStep-individual").text()
        assert "0/4" in page.details_pane.findChild(QLabel, "pilotStep-shared").text()
        assert pilot.full_screen_button.isVisible()
        assert page.operation == "status" and page.progress_bar.isVisible()
        page._loaded("status", {})
        assert operations[-1][0] == "approved" and page.next_action == "prepare"
        assert page.preview_progress.isVisible()
        models = (_model(tmp_path / "input.vtk"), _model(tmp_path / "approved.vtk"))
        page._preview_ready("approved", models)
        assert page.canvas.isVisible() and page.canvas.original_model is models[0]
        assert not page.preview_progress.isVisible()
        assert "Approved individual" in page.reconstruction.text()
        assert page.primary.isVisible() and not prepared and not page.runner
        pilot._details_toggle.click()
        assert not page.details_pane.isVisible()
        pilot._perform_final_next_step()
        assert pilot._projection_page is page and pilot._pilot_pages.count() == 2
        page.primary.click()
        key, prepare = operations[-1]
        assert key == "prepare" and page.runner is None
        page._loaded(key, prepare())
        assert prepared == [(snapshot, choice, page.directory)]
        page._loaded("status", {"projection": "pending", "original": "pending"})
        assert page.runner is not None
        assert operations[-1][0] == "projection"
        assert page.elapsed.isVisible() and page.progress_bar.isVisible()
        pilot.reject()
        pilot.close()
        assert pilot.isVisible() and not pilot._view_closed and not page.close_button.isEnabled()
        page.cancel_run.click()
        assert cancelled == [page.runner] and not page.cancel_run.isEnabled()
        page._failed("projection", "Cancelled")
        assert not page.timer.isActive() and page.close_button.isEnabled()
        page.close_button.click()
        assert pilot._projection_page is None and pilot._pilot_pages.count() == 1
        assert pilot._pilot_body.isVisible() and pilot._pilot_body.isEnabled()
        assert pilot.pilot_title.text() == old_title and not pilot.details_pane.isVisible()

        # An existing transfer opens its saved result, never a new run or implicit approval.
        completed = []
        monkeypatch.setattr(pilot, "_succeeded", completed.append)
        monkeypatch.setattr(transfer, "attach_original", lambda *_: tmp_path / "child")
        successor = object()
        monkeypatch.setattr(study, "load_reference_calibration_study", lambda _: successor)
        pilot._perform_final_next_step()
        page = pilot._projection_page
        page._loaded("status", dict(projection="completed", can_fit_original=True))
        assert page.next_action == "original" and page.runner is None
        assert page.preview_stage == "projection" and not page.canvas.isVisible()
        page._preview_ready("projection", models)
        assert "Shared starting shape" in page.reconstruction.text()
        saved = dict(projection="completed", original="completed",
                     original_retention={"status": "comparable"},
                     original_numerical={"passed": True})
        page._loaded("status", saved)
        assert page.next_action == "review" and page.preview_stage == "original"
        assert not page.canvas.isVisible() and not completed
        page._loaded("status", dict(saved, approved=True, can_attach=True))
        assert page.next_action == "attach" and not completed
        page.primary.click()
        key, attach = operations[-1]
        assert key == "attach"
        page._loaded(key, attach())
        assert completed == [successor] and pilot._pilot_body.isVisible()
        assert pilot._projection_page is None
    finally:
        pilot.close()
        app.processEvents()


def test_projected_preview_rejects_mismatched_results_and_changed_surfaces(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from diffeoforge import anatomy_retention_sources as sources
    from diffeoforge.desktop import common_projection_dialog as ui

    ref = {"target": "subject.vtk"}
    basis = {"id": "common"}
    choice = dict(target=ref["target"], approved_reference=ref, basis_reference=basis)
    original = SimpleNamespace(path=tmp_path / "input.vtk", sha256="input")
    approved = SimpleNamespace(path=tmp_path / "approved.vtk", sha256="approved")
    monkeypatch.setattr(sources, "approved_source", lambda _: (
        original, SimpleNamespace(surface=approved), (), None))
    monkeypatch.setattr(ui, "load_pilot_preview", lambda path: SimpleNamespace(sha256=path.stem))
    saved = dict(approved_reference=ref, original_sha256="input", basis_reference=basis,
                 path=str(tmp_path / "projected.vtk"), sha256="projected")
    monkeypatch.setattr(transfer, "_receipt_endpoint", lambda *_: saved)
    monkeypatch.setattr(transfer, "contract", lambda _: dict(choice=choice, assets={
        "original": dict(copy="input.vtk", sha256="input"),
        "approved": dict(copy="approved.vtk", sha256="approved")}))
    original.path.touch()
    approved.path.touch()
    assert ui._saved_preview(tmp_path / "new", choice, "approved")[1].sha256 == "approved"
    assert ui._saved_preview(tmp_path, choice, "approved")[1].sha256 == "approved"
    assert ui._saved_preview(tmp_path, choice, "projection")[1].sha256 == "projected"
    saved["sha256"] = "changed"
    with pytest.raises(ValueError, match="surfaces changed"):
        ui._saved_preview(tmp_path, choice, "projection")
    other = dict(choice, basis_reference={"id": "other"})
    with pytest.raises(ValueError, match="different comparison"):
        ui._saved_preview(tmp_path, other, "projection")
