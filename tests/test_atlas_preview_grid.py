"""The atlas overview and enlarged pair display the same accepted snapshot."""

from dataclasses import replace

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QPalette, QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox
from surface_frame_helpers import wait_for_frame
from test_reference_calibration_dialog import _model

from diffeoforge.desktop.atlas_preview_grid import AtlasPreviewGrid


@pytest.fixture
def preview(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    grid = AtlasPreviewGrid()
    grid.resize(920, 420)
    template = _model(tmp_path / "template.vtk")
    names = ("sample & " + "long" * 24 + ".vtk", "two.vtk", "three.vtk", "four.vtk")
    specimens = tuple(
        (name, _model(tmp_path / name), _model(tmp_path / f"fit-{i}.vtk"), np.zeros((1, 3)))
        for i, name in enumerate(names)
    )
    try:
        yield app, grid, template, specimens
    finally:
        grid.clear()
        grid.close()
        app.processEvents()


def _settle(app, grid):
    def ready():
        return grid.template._presented_key is not None and all(
            canvas.comparison_ready for canvas in grid.canvases if canvas.isVisible()
        )

    wait_for_frame(app, ready, grid)


def test_one_template_above_aligned_overlays_with_common_scale(preview):
    app, grid, template, specimens = preview
    name, target, fit, controls = specimens[-1]
    moved = replace(
        target, vertices=tuple((x + 2, y, z) for x, y, z in target.vertices),
        bounds=(1, 3, *target.bounds[2:]),
    )
    grid.set_snapshot(template, (*specimens[:-1], (name, moved, fit, controls)))
    _settle(app, grid)
    assert not grid.findChildren(QComboBox)
    assert grid.template.reconstruction_model is template
    assert len(grid.template._frames.image_scene.layers) == 1
    assert abs(grid.template.geometry().center().x() - grid.rect().center().x()) <= 1
    assert grid.template.geometry().bottom() < grid.canvases[0].y()
    assert grid.labels[0].toolTip() == specimens[0][0]
    assert "…" in grid.labels[0].text()
    for index, canvas in enumerate(grid.canvases):
        assert canvas.isVisible() and grid.enlarge[index].isVisible()
        assert grid.labels[index].geometry().bottom() < canvas.y()
        assert canvas.geometry().bottom() < grid.enlarge[index].y()
        if index:
            assert grid.canvases[index - 1].geometry().right() < canvas.x()
            assert grid.canvases[index - 1].y() == canvas.y()
        blue, orange = canvas._frames.image_scene.layers
        assert blue.color[2] > blue.color[0] and not blue.wireframe
        assert orange.color[0] > orange.color[2] and orange.wireframe
    for canvas in (grid.template, *grid.canvases):
        scene = canvas._frames.image_scene
        assert scene.scale == 4
        np.testing.assert_allclose(scene.center, (1, 0, 0.3))
        assert canvas._control_points is None


def test_meshes_share_the_grid_background_in_overview_and_enlargement(preview):
    app, grid, template, specimens = preview
    grid.setAutoFillBackground(True)
    palette = grid.palette()
    palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    grid.set_snapshot(template, specimens)

    def check_background(color, canvases):
        palette.setColor(QPalette.ColorRole.Window, color)
        grid.setPalette(palette)
        _settle(app, grid)
        for canvas in canvases:
            image = grid.grab(canvas.geometry()).toImage()
            assert image.pixelColor(2, 2) == color
            assert image.pixelColor(image.width() - 3, image.height() - 3) == color
            mesh = image.pixelColor(image.rect().center())
            assert mesh.blue() > mesh.red()

    dark, light = QColor("#352b28"), QColor("#eadcce")
    check_background(dark, (grid.template, *grid.canvases))
    check_background(light, (grid.template, *grid.canvases))
    grid.enlarge[1].click()
    check_background(light, (grid.template, grid.canvases[1]))
    check_background(dark, (grid.template, grid.canvases[1]))


def test_enlarged_pair_preserves_linked_camera_and_refreshes_hidden_fits(preview):
    app, grid, template, specimens = preview
    grid.set_snapshot(template, specimens)
    _settle(app, grid)
    chosen = grid.canvases[2]
    width, height = chosen.width(), chosen.height()
    grid.enlarge[2].click()
    _settle(app, grid)
    assert grid.back.isVisible() and grid.template.isVisible()
    assert [canvas for canvas in grid.canvases if canvas.isVisible()] == [chosen]
    assert chosen.width() > width and chosen.height() > height
    assert grid.template.geometry().right() < chosen.x()
    assert grid.labels[2].text() == specimens[2][0]

    grid.template.set_view_preset("front")
    assert chosen.camera_state() == grid.template.camera_state()
    app.sendEvent(chosen, QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False,
    ))
    _settle(app, grid)
    camera = chosen.camera_state()
    assert camera[2] > 1 and grid.template.camera_state() == camera
    grid.set_show_control_points(True)
    assert chosen._control_points is specimens[2][3]
    assert grid.template._control_points is None

    updated = tuple(
        (name, target, replace(fit, sha256="1" * 64), points + 0.1)
        for name, target, fit, points in specimens
    )
    new_template = replace(template, sha256="2" * 64)
    grid.set_snapshot(new_template, updated)
    # No previously rendered image can stand in for the pending iteration.
    for canvas in (grid.template, *grid.canvases):
        assert canvas._frames.image_scene is None
        assert canvas.camera_state() == camera
    _settle(app, grid)
    assert grid.back.isVisible() and chosen.isVisible()
    assert grid.template.reconstruction_model is new_template
    grid.back.click()
    _settle(app, grid)
    assert grid.back.isHidden()
    for canvas, (_, target, fit, points) in zip(grid.canvases, updated, strict=True):
        assert canvas.isVisible() and canvas.camera_state() == camera
        assert canvas.original_model is target and canvas.reconstruction_model is fit
        assert canvas._control_points is points
    grid.set_show_control_points(False)
    assert all(canvas._control_points is None for canvas in grid.canvases)


def test_smaller_cohort_and_clear_release_previous_tiles(preview):
    app, grid, template, specimens = preview
    grid.set_snapshot(template, specimens)
    grid.enlarge[3].click()
    for count in (3, 2, 1):
        grid.set_snapshot(template, specimens[:count])
        _settle(app, grid)
        assert grid.back.isHidden()
        assert sum(canvas.isVisible() for canvas in grid.canvases) == count
        for canvas in grid.canvases[count:]:
            assert canvas.original_model is canvas.reconstruction_model is None
    grid.clear()
    assert grid.isHidden()
    assert all(canvas.reconstruction_model is None for canvas in (grid.template, *grid.canvases))
