"""Theme changes in existing score views must preserve scores and saved figures."""

import hashlib
import threading
import time
from concurrent.futures import Future
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGraphicsEllipseItem,
    QGraphicsSimpleTextItem,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop import axis_shape_view
from diffeoforge.desktop.appearance import Appearance, AppearanceController, _contrast
from diffeoforge.desktop.axis_shape_view import AxisShapeView
from diffeoforge.desktop.mesh_view import MeshViewPreview
from diffeoforge.desktop.method_results import MethodResultsPanel
from diffeoforge.desktop.morphospace_3d import Morphospace3D
from diffeoforge.desktop.surface_rendering import SurfaceLayer, SurfaceScene, render_surface_scene


@pytest.fixture
def workspace(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    QVBoxLayout(window)
    window.resize(760, 720)
    settings = QSettings(str(tmp_path / "theme.ini"), QSettings.Format.IniFormat)
    controller = AppearanceController(window, "QWidget {color: #17252a;}", settings)
    yield app, window, controller
    window.close()
    window.deleteLater()
    app.processEvents()


def test_loaded_3d_scores_and_orientation_follow_themes_without_camera_reset(workspace):
    app, window, controller = workspace
    scores = np.array([[-1.0, 0, 2], [1.0, 0, -2]])
    names = ["Long " * 80 + "specimen", "Second specimen"]
    viewer, preview = Morphospace3D(), MeshViewPreview()
    window.layout().addWidget(viewer)
    window.layout().addWidget(preview)
    glyph = QImage(40, 40, QImage.Format.Format_ARGB32)
    glyph.fill(Qt.GlobalColor.transparent)
    glyph.setPixelColor(20, 20, QColor("teal"))
    preview.image = glyph
    viewer.canvas.set_data(
        (scores.copy(), np.zeros((2, 3, 3)), np.array([[0, 1, 2]]), [0.6, 0.3, 0.1]), names
    )
    viewer.canvas.set_images([glyph, glyph])
    viewer.specimens.addItems(names)
    viewer.canvas.yaw = 0.7
    window.show()
    for mode, surface in (("dark", "#29292e"), ("light", "#ffffff")):
        controller.apply(Appearance(mode))
        app.processEvents()
        assert preview.grab().toImage().pixelColor(0, 0).name() == surface
        assert viewer.canvas.snapshot().pixelColor(0, 0).name() == surface
        assert viewer.canvas.glyph_images == [glyph, glyph]
        assert viewer.canvas.yaw == 0.7
        np.testing.assert_array_equal(viewer.canvas.data[0], scores)
        assert window.width() == 760
        before = viewer.canvas.geometry()
        viewer.canvas.hovered.emit(viewer.canvas._label(0))
        app.processEvents()
        assert viewer.canvas.geometry() == before
        viewer.canvas.hovered.emit("")


def test_3d_framing_keeps_outer_specimens_visible_as_the_camera_turns(workspace):
    viewer = Morphospace3D()
    canvas = viewer.canvas
    canvas.resize(920, 580)
    scores = np.array([[-1.0, -1.0, -1.0], [1.0, 1.0, 1.0]])
    canvas.set_data(
        (scores, np.zeros((2, 3, 3)), np.array([[0, 1, 2]]), [0.6, 0.3, 0.1]), ["A", "B"]
    )
    glyph = QImage(40, 40, QImage.Format.Format_ARGB32)
    glyph.fill(QColor("teal"))
    canvas.set_images([glyph, glyph])
    initial = canvas._scene()[1]
    canvas.yaw, canvas.pitch = -np.pi / 4, -np.arccos(1 / np.sqrt(3))
    rotated = canvas._scene()[1]
    assert initial.zoom == rotated.zoom
    positions = canvas._project(scores, rotated)
    half_width = 2 * canvas.glyph_size * min(rotated.width, rotated.height) * rotated.zoom
    assert positions[:, 1].min() >= half_width
    assert positions[:, 1].max() <= rotated.height - half_width


def test_pc_shapes_switch_theme_without_rerendering_the_centered_row(workspace, tmp_path):
    pytest.importorskip("vtk")
    app, window, controller = workspace
    records = {}

    def store(relative, data):
        path = tmp_path / "native-display-samples" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        records[f"native-display-samples/{relative}"] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }

    store("samples.json", b'{"return_code":0,"components":[1]}')
    for index in (0, 8, 16):
        store(
            f"output/Shooting_{index}__endpoint.vtk",
            b"# vtk DataFile Version 3.0\nshape\nASCII\nDATASET POLYDATA\nPOINTS 3 double\n"
            b"0 0 0\n1 0 0\n0.5 1 0\nPOLYGONS 1 4\n3 0 1 2\n",
        )
    view = AxisShapeView()
    window.layout().addWidget(view)
    window.show()
    controller.apply(Appearance("dark"))
    view.load(tmp_path, records, 1, False)
    deadline = time.monotonic() + 5.0
    while not view.ready and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert view.ready
    counts = [frame.render_count for frame in view._frames]
    for frame in view._frames:
        scene = frame.image_scene
        assert scene.height == scene.width < view.height() // 2
        assert scene.background == "transparent"
        assert scene.layers[0].directional_shading
    for mode, surface in (("dark", "#29292e"), ("light", "#ffffff")):
        controller.apply(Appearance(mode))
        app.processEvents()
        image = view.grab().toImage()
        assert image.pixelColor(0, 0).name() == surface
        assert image.pixelColor(2, image.height() // 2).name() == surface
        assert [frame.render_count for frame in view._frames] == counts


def test_directional_lighting_keeps_displacement_face_colors_unchanged(workspace):
    vertices = np.array([[-1, -1, 1], [1, -1, -1], [0, 1, 0]])
    layer = SurfaceLayer(vertices, np.array([[0, 1, 2]]), color=(68, 161, 197, 255))

    def render(item):
        scene = SurfaceScene(200, 200, np.zeros(3), 2, np.eye(3), 1, (0, 0), (item,))
        return render_surface_scene(scene, threading.Event())

    standard = render(layer).pixelColor(100, 100)
    shaded = render(replace(layer, directional_shading=True)).pixelColor(100, 100)
    assert standard.green() - shaded.green() > 30
    assert shaded.blue() > shaded.green() > shaded.red()
    mapped = replace(layer, face_colors=np.array([[187, 20, 42, 255]]))
    assert render(mapped) == render(replace(mapped, directional_shading=True))


def test_pc_failure_callback_can_start_the_replacement_load(workspace, tmp_path, monkeypatch):
    view = AxisShapeView()
    failed, replacement = Future(), Future()
    failed.set_exception(ValueError("Changed material"))
    jobs = iter((failed, replacement))
    monkeypatch.setattr(axis_shape_view, "_LOADER", SimpleNamespace(submit=lambda *_: next(jobs)))
    view.failed.connect(lambda _: view.load(tmp_path, {}, 2, False))
    view.load(tmp_path, {}, 1, False)
    view._receive()
    assert view._future is replacement and view._timer.isActive()
    view.clear()


def test_live_method_plot_switches_palette_but_exports_the_same_figure(
    workspace, monkeypatch, tmp_path
):
    app, window, controller = workspace
    panel = MethodResultsPanel()
    window.layout().addWidget(panel)
    key = "cartesian_momenta_pca"
    values = np.array([[-1.0, 2.0], [1.0, -2.0]])
    panel.review = SimpleNamespace(run_directory=tmp_path)
    panel.result = (["One", "Two"], [{"method_id": key, "label": "PCA"}], {key: values})
    panel.methods.addItem("PCA", key)
    panel.show()
    window.show()
    images = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: ("plot.png", "PNG"))

    def capture_export(path, *, image, protected, replace_existing):
        assert path.name == "plot.png" and replace_existing is True
        assert protected == (tmp_path,)
        images.append(image)

    monkeypatch.setattr(panel.export_task, "start", capture_export)
    for mode, surface in (("dark", "#29292e"), ("light", "#ffffff")):
        controller.apply(Appearance(mode, surface))
        app.processEvents()
        background = panel.plot.backgroundBrush().color()
        assert background.name() == surface
        items = panel.plot.scene().items()
        points = [item for item in items if isinstance(item, QGraphicsEllipseItem)]
        labels = [item for item in items if isinstance(item, QGraphicsSimpleTextItem)]
        assert len(points) == 2 and labels
        assert all(_contrast(item.brush().color(), background) >= 4.5 for item in points + labels)
        panel._export()
        assert images[-1].pixelColor(0, 0) == QColor("white")
        assert panel.plot.backgroundBrush().color() == background
    assert images[0] == images[1]
