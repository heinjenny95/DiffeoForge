"""Restoring an oriented gallery must not replace the interactive PC displays."""

import base64
import json
from unittest.mock import Mock

import numpy as np
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from diffeoforge.desktop.visualization_panel import VisualizationPanel
from diffeoforge.mesh import sha256_file
from diffeoforge.pca_media import MEDIA_VERSION, _record, verify_media

ROTATION = np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], dtype=float)
RECEIPT = "native-display-samples/samples.json"


def _gallery(directory, run, *, base=None, mismatch=None):
    """Only the original gallery owns the samples. The two readers are stubbed."""
    figures = directory / "PCA-Gallery/figures"
    figures.mkdir(parents=True)
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor("navy" if base else "teal"))
    for pc in (1, 2):
        for suffix in ("SD", "minus-displacement", "plus-normal-displacement"):
            assert image.save(str(figures / f"PC{pc}-{suffix}.png"))
    thumb = base64.b64encode((figures / "PC1-SD.png").read_bytes()).decode()
    rows = [
        {"id": i, "scores": [i, -i], "image": f"data:image/png;base64,{thumb}"}
        for i in (1, 2)
    ]
    (figures.parent / "mesh-pca.json").write_text(json.dumps(rows))
    (directory / "PCA-Gallery.zip").write_bytes(directory.name.encode())
    metadata = {
        "version": MEDIA_VERSION, "status": "complete", "pca_method": "PCA",
        "source_run": str(run), "specimen_labels": ["A", "B"],
        "sources": [_record(p) for p in sorted(run.glob("*.vtk"))],
    }
    if base is None:
        (directory / RECEIPT).parent.mkdir()
        (directory / RECEIPT).write_text('{"return_code": 0, "components": [1, 2]}')
    else:
        metadata["view_source_sha256"] = sha256_file(base / "media.json")
        metadata["mesh_view"] = {
            "rotation": ROTATION.tolist(), "name": "Side", "scope": "all visualizations",
        }
        if mismatch == "manifest":
            metadata["view_source_sha256"] = "0" * 64
        if mismatch == "sources":
            extra = run / "other.json"
            extra.write_text("{}")
            metadata["sources"].append(_record(extra))
        if mismatch == "rotation":
            metadata["mesh_view"]["rotation"] = np.diag([1, 1, -1]).tolist()
        if mismatch == "labels":
            metadata["specimen_labels"].reverse()
    proxy = np.arange(4)
    np.save(
        directory / "proxy-source-vertex-ids.npy", proxy[::-1] if mismatch == "proxy" else proxy
    )
    camera = ROTATION if base else np.eye(3)
    rendering = {
        "views": [["Front", camera[2].tolist(), camera[1].tolist()]],
        "displacement_range": [0, 2 if mismatch == "distance" else 1],
        "normal_component_range": [-2, 2] if mismatch == "signed" else [-1, 1],
    }
    (directory / "rendering.json").write_text(json.dumps(rendering))
    metadata["files"] = [
        {**_record(p), "path": p.relative_to(directory).as_posix()}
        for p in sorted(directory.rglob("*")) if p.is_file()
    ]
    manifest = directory / "media.json"
    manifest.write_text(json.dumps(metadata))
    (directory / "media.sha256").write_text(sha256_file(manifest))
    verify_media(directory, source_run=run)
    return directory


@pytest.fixture
def gallery(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    panel = VisualizationPanel()
    monkeypatch.setattr(panel.axis_shapes, "load", Mock())
    monkeypatch.setattr(panel.map_pair, "load_map", Mock())
    run = tmp_path / "run"
    run.mkdir()
    (run / "mean-momenta.vtk").write_bytes(b"mean")
    for pc in (1, 2):
        for side in ("minus", "plus"):
            (run / f"pc-{pc:04d}-{side}.vtk").write_bytes(side.encode())
    base = _gallery(tmp_path / "original", run)
    panel.base_directory = base
    panel._use_media(base)
    panel.show()
    panel.tabs.setCurrentIndex(2)
    app.processEvents()
    assert panel.map_pair.isVisible()
    yield panel, base, run
    panel.clear()
    panel.close()
    panel.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("restore_tab", [0, 2])
def test_restore_preserves_interactive_endpoints_and_home_camera(gallery, restore_tab):
    panel, base, run = gallery
    panel.sd_combo.setCurrentIndex(1)
    panel.map_pc.setCurrentIndex(1)
    panel.map_type.setCurrentIndex(1)
    panel.tabs.setCurrentIndex(restore_tab)
    view = _gallery(base.parent / "side", run, base=base)
    panel._use_media(view)
    assert panel.directory == view and RECEIPT not in panel._records
    for tab, control, widget in (
        (1, panel.interactive_shapes, panel.axis_shapes),
        (2, panel.interactive_maps, panel.map_pair),
    ):
        panel.tabs.setCurrentIndex(tab)
        assert control.isVisible() and control.isChecked() and widget.isVisible()
        np.testing.assert_array_equal(widget._rotation, ROTATION)
        widget._rotation = np.eye(3)
        panel.tabs.setCurrentIndex(0)
        panel.tabs.setCurrentIndex(tab)
        np.testing.assert_array_equal(widget._rotation, np.eye(3))
        QTest.mouseDClick(widget, Qt.MouseButton.LeftButton)
        np.testing.assert_array_equal(widget._rotation, ROTATION)
    assert panel.sd_combo.currentText() == panel.map_pc.currentText() == "PC2"
    assert panel.map_type.currentData() is True
    shapes = panel.axis_shapes.load.call_args.args
    maps = panel.map_pair.load_map.call_args.args
    assert shapes[0] == maps[0] == base and RECEIPT in shapes[1] and RECEIPT in maps[1]
    assert shapes[-2:] == (2, False) and maps[-2:] == (2, True)


def test_mesh_edges_follow_the_interactive_views_without_resetting_camera(gallery):
    panel, _, _ = gallery
    edges = panel.show_mesh_edges
    assert edges.isVisible() and edges.isChecked()
    panel.map_pair._rotation = ROTATION.copy()
    panel.map_pair._zoom = 1.5
    edges.setChecked(False)
    for widget in (panel.map_pair, panel.axis_shapes, panel.axis_movie):
        assert not widget._mesh_edges
    panel.tabs.setCurrentIndex(1)
    assert edges.isVisible() and not edges.isChecked()
    panel.interactive_shapes.setChecked(False)
    assert edges.isHidden()
    panel.tabs.setCurrentIndex(2)
    assert edges.isVisible()
    edges.setChecked(True)
    assert panel.map_pair._mesh_edges and panel.axis_movie._mesh_edges
    np.testing.assert_array_equal(panel.map_pair._rotation, ROTATION)
    assert panel.map_pair._zoom == 1.5


def test_opt_out_keeps_the_oriented_saved_plates(gallery):
    panel, base, run = gallery
    panel.interactive_shapes.setChecked(False)
    panel.interactive_maps.setChecked(False)
    view = _gallery(base.parent / "side", run, base=base)
    panel._use_media(view)
    for tab, control, combo, plates in (
        (1, panel.interactive_shapes, panel.sd_combo, panel.sd_view),
        (2, panel.interactive_maps, panel.heat_combo, panel.heat_view),
    ):
        panel.tabs.setCurrentIndex(tab)
        assert control.isVisible() and not control.isChecked()
        assert plates.isVisible() and plates.scene().items()
        assert combo.currentData().is_relative_to(view)


@pytest.mark.parametrize(
    "mismatch", ["manifest", "proxy", "distance", "signed", "sources", "labels", "rotation"]
)
def test_unrelated_view_cannot_borrow_native_samples(gallery, mismatch):
    panel, base, run = gallery
    panel.axis_shapes.load.reset_mock()
    panel.map_pair.load_map.reset_mock()
    view = _gallery(base.parent / "unrelated", run, base=base, mismatch=mismatch)
    panel._use_media(view)
    panel.tabs.setCurrentIndex(1)
    assert panel.sd_view.isVisible()
    panel.tabs.setCurrentIndex(2)
    assert panel.heat_view.isVisible()
    panel.axis_shapes.load.assert_not_called()
    panel.map_pair.load_map.assert_not_called()


def test_clear_drops_the_previous_project_binding(gallery):
    panel, base, run = gallery
    view = _gallery(base.parent / "side", run, base=base)
    panel._use_media(view)
    panel.clear()
    panel.base_directory = view
    panel._use_media(view)
    panel.tabs.setCurrentIndex(1)
    assert panel.sd_view.isVisible() and panel.interactive_shapes.isHidden()
    panel.tabs.setCurrentIndex(2)
    assert panel.heat_view.isVisible() and panel.interactive_maps.isHidden()
