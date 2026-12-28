"""Anatomical identity and two-stage live display, independent of review."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_pilot_live_preview import host, wait
from test_reference_calibration_dialog import _model

from diffeoforge import guided_feedback
from diffeoforge import pilot_common_projection as transfer
from diffeoforge.desktop import shared_live_preview as shared


def test_common_approval_uses_only_this_candidates_individual_review(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from diffeoforge.desktop import reference_calibration_dialog as dialog

    target = _model(tmp_path / "target.vtk")
    approved = replace(target, path=tmp_path / "approved.vtk", sha256="1" * 64)
    row = dict(filename=target.path.name, candidate_id="individual")
    info = dict(phase="validate", goal="form_model_check", target=row["filename"],
                origin="pilot-origin", strategy={"form_progress": {"reviews": [row]}})
    live = SimpleNamespace(study_directory=tmp_path, attachment_comparison={"guided": info},
                           candidates=[SimpleNamespace(candidate_id="shared")])
    assert shared.common_approval(live, tmp_path, "wrong") is None
    assert shared.common_approval(live, tmp_path / "other", "shared") is None
    info["strategy"]["form_progress"]["reviews"] = [row, row]
    assert shared.common_approval(live, tmp_path, "shared") is None
    info["strategy"]["form_progress"]["reviews"] = [row]
    approval = shared.common_approval(live, tmp_path, "shared")
    assert approval.reference == dict(target="target.vtk", candidate_id="individual")
    assert "filename" in row
    info["phase"] = "joint"
    assert shared.common_approval(live, tmp_path, "shared") is None
    info.update(phase="screen", goal="individual")
    assert shared.common_approval(live, tmp_path, "shared") is None

    candidate = SimpleNamespace(candidate_id="individual", status="completed")
    parent = SimpleNamespace(
        study_directory=tmp_path / "individual", candidates=[candidate],
        attachment_comparison=dict(guided={"origin": "pilot-origin"}),
        plan=SimpleNamespace(pilot_subject_count=1), visual_reviews={"individual": True},
    )
    pair = SimpleNamespace(
        pair_id="subject:target.vtk", original_path=target.path, original_sha256=target.sha256,
        reconstruction_path=approved.path, reconstruction_sha256=approved.sha256,
    )
    monkeypatch.setattr(guided_feedback, "verify_reference", lambda _: parent)
    monkeypatch.setattr(dialog, "collect_calibration_qc_pairs", lambda *_: [pair])
    loaded = []

    def preview(path, *, triangle_budget):
        loaded.append((path, triangle_budget))
        return approved

    monkeypatch.setattr(shared, "load_pilot_preview", preview)
    left = shared.load_approved(approval, target, face_budget=1600)
    assert left[0] is target and left[1] is approved and loaded == [(approved.path, 1600)]
    with pytest.raises(ValueError, match="specimen"):
        shared.load_approved(approval, replace(target, path=tmp_path / "wrong.vtk"))
    with pytest.raises(ValueError, match="target"):
        shared.load_approved(approval, replace(target, sha256="2" * 64))
    with pytest.raises(ValueError, match="pilot"):
        shared.load_approved(replace(approval, origin="elsewhere"), target)
    parent.visual_reviews["individual"] = False
    with pytest.raises(ValueError, match="pilot"):
        shared.load_approved(approval, target)
    assert loaded == [(approved.path, 1600)]


@pytest.mark.parametrize("transfer_stage", [True, False])
def test_shared_overlay_verifies_each_side_of_the_transfer(tmp_path, monkeypatch, transfer_stage):
    original = _model(tmp_path / "target.vtk")
    approved = replace(original, path=tmp_path / "approved/target.vtk", sha256="1" * 64)
    ref = dict(target=original.path.name)
    choice = dict(target=ref["target"], approved_reference=ref)
    comparison = shared.SharedApproval(ref, directory=tmp_path, choice=choice,
                                       transfer=transfer_stage)
    monkeypatch.setattr(transfer, "preview_surfaces", lambda *_: (original, approved))
    expected, other = (approved, original) if transfer_stage else (original, approved)
    monkeypatch.setattr(shared, "load_pilot_preview", lambda path, **kw: other)
    assert shared.load_approved(comparison, expected) == (original, approved)
    with pytest.raises(ValueError, match="target"):
        shared.load_approved(comparison, other)
    monkeypatch.setattr(shared, "load_pilot_preview", lambda path, **kw: expected)
    with pytest.raises(ValueError, match="changed"):
        shared.load_approved(comparison, expected)


def test_two_live_views_follow_controller_requests_and_release_on_cancel(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop import common_projection_dialog as ui
    from diffeoforge.desktop import reference_execution_controller

    app = QApplication.instance() or QApplication([])
    root = tmp_path / "shared"
    original = _model(root / "original/subject.vtk")
    approved = replace(original, path=root / "approved/subject.vtk", sha256="1" * 64)
    choice = dict(target="subject.vtk", approved_reference={"target": "subject.vtk"})
    monkeypatch.setattr(transfer, "default_directory", lambda *_: root)
    monkeypatch.setattr(transfer, "preview_surfaces", lambda *_: (original, approved))
    monkeypatch.setattr(shared, "load_pilot_preview",
                        lambda path, **_: original if path == original.path else approved)
    monkeypatch.setattr(ui, "_saved_preview", lambda *_: (original, approved))
    monkeypatch.setattr(reference_execution_controller, "ReferenceExecutionController", lambda r: r)
    monkeypatch.setattr(transfer.ProjectionRunner, "request_cancel", lambda _: True)
    released = []

    def prepare(run, request, **_):
        return SimpleNamespace(target=approved if run.name == "first" else original,
                               request_id=request, run=run)

    def read(binding, _after):
        fit = replace(original, path=binding.run / "fit.vtk")
        return SimpleNamespace(iteration=4, target=binding.target, fit=fit, controls=None)

    host(monkeypatch, prepare=prepare, read_frame=read,
         release=lambda binding: released.append(binding.run.name))
    page = ui.CommonProjectionDialog(None, object(), choice)
    page.resize(1000, 670)
    page.show()
    try:
        wait(app, lambda: page.operation is None and page.canvas.isVisible())
        # Exercise the actual dispatch and panel but never start an optimizer.
        monkeypatch.setattr(page.loader, "request_operation", lambda *_: None)
        page._loaded("status", dict(projection="pending", original="pending"))
        page.primary.click()
        first = SimpleNamespace(destination=root / "first", request_id="step-1")
        old_factory = page.runner._factory
        assert old_factory(first) is first
        wait(app, lambda: page.live.reference.isVisible() and page.live.canvas.isVisible())
        assert not page.preview_panel.isVisible() and page.cancel_run.isVisible()
        assert page.live.reference.original_model is original
        assert page.live.reference.reconstruction_model is approved
        assert page.live.canvas.original_model is approved
        assert "approved fit in orange" in page.live.right_label.text()
        assert page.live.canvas.reconstruction_model.path == first.destination / "fit.vtk"
        camera = (.3, -.2, 1.6, *page.live.reference.camera_state()[3:])
        page.live.reference.cameraChanged.emit(camera)
        assert page.live.canvas.camera_state()[:3] == camera[:3]
        page.live.enabled.click()
        wait(app, lambda: released == ["first"])
        assert page.preview_panel.isVisible() and not page.live.canvas.isVisible()
        assert page.operation == "projection" and page.cancel_run.isEnabled()
        page.live.enabled.click()
        wait(app, lambda: page.live.reference.isVisible() and not page.preview_panel.isVisible())
        page._loaded("projection", None)
        wait(app, lambda: released == ["first", "first"])
        page._loaded("status", dict(projection="completed", original="pending",
                                     can_fit_original=True,
                                     projection_retention={"status": "comparable"},
                                     projection_numerical={"passed": True}))
        assert page.operation == "original" and page.live.isHidden()
        original_request = SimpleNamespace(destination=root / "second", request_id="step-2")
        page.runner._factory(original_request)
        old_factory(first)
        wait(app, lambda: page.live.reference.isVisible() and page.live.canvas.isVisible())
        assert page.live.canvas.original_model is original
        assert page.live.reference.reconstruction_model is approved
        assert "original in orange" in page.live.right_label.text()
        assert page.live.canvas.reconstruction_model.path == root / "second/fit.vtk"
        page.cancel_run.click()
        wait(app, lambda: released == ["first", "first", "second"])
        assert page.live.isHidden() and page.live.canvas.reconstruction_model is None
        assert page.successor is None and not page._continue_check
    finally:
        page.live.clear()
        page.close()
        app.processEvents()
