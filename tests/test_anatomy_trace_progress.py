"""Verify that read-only overlays can be inspected before full measurements finish."""

from threading import Event
from time import monotonic

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from diffeoforge import anatomy_retention as retention
from diffeoforge.desktop import anatomy_retention_dialog as trace
from diffeoforge.mesh import sha256_file, write_vtk_polydata


def _surface(root, name, z):
    path = write_vtk_polydata(
        root / name, [[0, 0, z], [1, 0, z], [0, 1, z]], [[0, 1, 2]]
    )
    return retention.SurfaceEvidence(path, sha256_file(path))


def _wait_for(check):
    deadline = monotonic() + 10
    while not check() and monotonic() < deadline:
        QTest.qWait(5)
    assert check()


@pytest.fixture
def application(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(trace, "notify", lambda *args, **kwargs: None)
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("action", ["automatic", "choose", "fail", "cancel"])
def test_preview_during_full_measurements(application, tmp_path, monkeypatch, action):
    original = _surface(tmp_path, "original.vtk", 0)
    stages = (
        retention.RetentionStage("approved", "Approved", original),
        retention.RetentionStage("transfer", "Transfer", _surface(tmp_path, "first.vtk", 1)),
        retention.RetentionStage("common", "Common", _surface(tmp_path, "second.vtk", 2)),
    )
    mark = dict(version="surface-region-v2", source_sha256=original.sha256,
                space="original_mesh_coordinates", center=[0.3, 0.3, 0], radius=0.6,
                purpose="problem", symptom="shape")
    release = Event()
    measuring = Event()
    stopped = Event()
    visits = []

    def distances(*args):
        visits.append(args[1])
        measuring.set()
        assert release.wait(12)
        if action == "fail":
            raise ValueError("Surface changed")
        n = len(visits)
        return {(0, "original_to_fit_p95"): (n, n)}, ()

    monkeypatch.setattr(retention, "_distances", distances)

    def prepare(**callbacks):
        try:
            return retention.assess_stages("original.vtk", original, [mark], stages, **callbacks)
        finally:
            stopped.set()

    dialog = trace.AnatomyRetentionDialog(None, "original.vtk", prepare)
    try:
        assert not dialog.progress.isHidden() and dialog.progress.maximum() == 0
        assert not dialog.stage.isEnabled() and not dialog.area.isEnabled()
        assert dialog.viewport.currentWidget() is dialog.placeholder
        dialog.show()
        _wait_for(lambda: measuring.is_set() and all(v.comparison_ready for v in dialog.canvases))
        assert dialog.report is None and dialog.progress.isVisible()
        assert dialog.table.isHidden() and "1 of 3" in dialog.summary.text()
        assert dialog.stage.currentData() == "common"
        assert dialog.area.isEnabled() and dialog.stage.isEnabled()
        assert dialog.canvases[1].reconstruction_model.sha256 == stages[2].surface.sha256
        if action == "choose":
            dialog.area.setCurrentIndex(1)
        elif action == "cancel":
            dialog.close()
            release.set()
            _wait_for(stopped.is_set)
            assert len(visits) == 1
            assert dialog.report is None and not dialog.models and dialog.progress.isHidden()
            return
        release.set()
        _wait_for(dialog.progress.isHidden)
        if action == "fail":
            assert "Surface changed" in dialog.summary.text()
            assert not dialog.models and dialog.viewport.currentWidget() is dialog.placeholder
            assert not dialog.stage.isEnabled() and not dialog.area.isEnabled()
            assert not any(c.original_model for c in dialog.canvases)
        else:
            expected = "common" if action == "choose" else "transfer"
            assert dialog.stage.currentData() == expected
            assert dialog.area.currentData() == 0
            assert dialog.table.item(0, 3).text() == "Farther"
            assert dialog.models[2].sha256 == stages[2 if action == "choose" else 1].surface.sha256
    finally:
        release.set()
        dialog.close()
        application.processEvents()


def test_no_comparable_stage_and_no_stale_messages(application, tmp_path):
    original = _surface(tmp_path, "source.vtk", 0)
    approved = retention.RetentionStage("approved", "Approved", original)
    stages = (approved, retention.RetentionStage("atlas", "Atlas", None))
    data = retention.RetentionSurfaces("source.vtk", original, (), stages)

    def prepare(*, cancelled, progress):
        progress("Measuring…", data)
        return retention.AnatomyRetentionReport(
            data.target, original, (), stages, (), "No second surface."
        )

    dialog = trace.AnatomyRetentionDialog(None, data.target, prepare)
    try:
        dialog.show()
        _wait_for(dialog.progress.isHidden)
        dialog._progressed("Stale", data)
        assert dialog.summary.text() == "No second surface."
        assert not dialog.stage.isEnabled() and not dialog.area.isEnabled()
        assert "No second" in dialog.placeholder.text()
        assert dialog.viewport.currentWidget() is dialog.placeholder
    finally:
        dialog.close()
        application.processEvents()


def test_preview_still_checks_the_saved_source_and_cancellation(tmp_path):
    source = _surface(tmp_path, "original.vtk", 0)
    source.path.write_bytes(_surface(tmp_path, "changed.vtk", 1).path.read_bytes())
    with pytest.raises(ValueError, match="changed"):
        trace._verified_previews((source,), lambda: False)
    with pytest.raises(InterruptedError):
        trace._verified_previews((source,), lambda: True)
