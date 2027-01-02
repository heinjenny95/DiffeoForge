"""Interactive Movies panel with a real Qt event loop and no graphics hardware."""

import time
from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QSlider

from diffeoforge.desktop import axis_movie_view
from diffeoforge.desktop.visualization_panel import VisualizationPanel

HOME = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], dtype=float)


def wait_for(predicate):
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    assert predicate()


class Renderer:
    """Encode the PC, actual frame and edge choice into each rendered image."""

    def __init__(self, movie, side):
        self.pc = movie.pc

    def render(self, index, rotation, zoom, background, mesh_edges):
        image = QImage(96, 48, QImage.Format.Format_RGB888)
        image.fill(QColor(self.pc, index, int(mesh_edges)))
        return image

    def close(self):
        pass


@pytest.fixture
def movies(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    load = Mock(side_effect=lambda *args: SimpleNamespace(pc=args[-1], limit=1.0))
    monkeypatch.setattr(axis_movie_view, "read_axis_movie", load)
    monkeypatch.setattr(axis_movie_view, "AxisMovieRenderer", Renderer)
    panel = VisualizationPanel()
    monkeypatch.setattr(panel.player, "setSource", Mock())
    panel.directory = tmp_path / "view"
    native = dict.fromkeys(
        ["native-display-samples/samples.json", "rendering.json", "proxy-source-vertex-ids.npy"]
    )
    panel._axis_source = (tmp_path / "base", native)
    panel.axis_movie.set_project_rotation(HOME)
    for pc in (1, 2, 3):
        panel.video_combo.addItem(f"PC{pc}", panel.directory / f"PC{pc}-six-views.mp4")
    panel.show()
    app.processEvents()
    assert not load.called
    panel.tabs.setCurrentIndex(3)
    assert not panel.play.isEnabled() and not panel.export_current.isEnabled()
    wait_for(lambda: panel.axis_movie.ready)
    yield panel, load
    panel.clear()
    panel.close()
    panel.deleteLater()
    app.sendPostedEvents(panel, QEvent.Type.DeferredDelete)


def test_shutdown_releases_renderer_on_its_thread_before_widget_destruction(movies):
    panel, _ = movies
    view = panel.axis_movie
    owner = view._worker.submit(get_ident).result(timeout=5)
    released = []
    view._worker.renderer.close = lambda: released.append(get_ident())
    view.toggle()
    view.seek(15)
    view._shutdown()
    assert not view.playing and not view.ready
    assert released == [owner] and owner != get_ident()
    assert view._worker.pool is None
    view._worker.close()
    assert released == [owner]


def test_play_seek_pause_and_tab_retention(movies):
    panel, load = movies
    view = panel.axis_movie
    assert panel.interactive_movies.isChecked() and view.isVisible()
    assert panel.play.isEnabled() and panel.export_current.isEnabled()
    assert load.call_args.args[:2] == panel._axis_source
    panel.play.click()
    wait_for(lambda: panel.slider.value() > 0)
    assert view.playing and panel.play.text() == "Pause"
    panel.play.click()
    assert not view.playing and panel.play.text() == "Play"
    panel.slider.sliderMoved.emit(71)
    wait_for(lambda: panel.slider.value() == 71)
    panel.slider.triggerAction(QSlider.SliderAction.SliderSingleStepAdd)
    wait_for(lambda: view._image.pixelColor(0, 0).green() == 72)
    # A queued duration or seek update from the old player must not replace frame indices.
    panel.player.durationChanged.emit(10667)
    panel.video_comparison.position_changed.emit(999)
    assert (panel.slider.maximum(), panel.slider.value()) == (127, 72)
    panel.play.click()
    panel.tabs.setCurrentIndex(0)
    assert not view.playing and panel.show_mesh_edges.isHidden()
    panel.tabs.setCurrentIndex(3)
    assert not view.playing and panel.slider.value() == 72
    load.assert_called_once()


def test_paused_mesh_toggle_preserves_score_camera_and_export(movies, tmp_path, monkeypatch):
    panel, _ = movies
    view = panel.axis_movie
    assert panel.show_mesh_edges.isVisible() and panel.show_mesh_edges.isChecked()
    assert view.export_options()["mesh_edges"]
    panel.slider.sliderMoved.emit(57)
    wait_for(lambda: panel.slider.value() == 57)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=QPoint(40, 50))
    QTest.mouseMove(view, QPoint(84, 70))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=QPoint(84, 70))
    wait_for(lambda: not np.array_equal(view.export_options()["rotation"], HOME))
    camera = view.export_options()["rotation"]
    panel.show_mesh_edges.click()
    wait_for(lambda: view._image.pixelColor(0, 0) == QColor(1, 57, 0))
    panel.tabs.setCurrentIndex(0)
    panel.tabs.setCurrentIndex(3)
    assert not panel.show_mesh_edges.isChecked()
    assert not view.playing and panel.slider.value() == 57
    start = Mock()
    monkeypatch.setattr(panel, "_start_export", start)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(tmp_path / "new"), ""))
    panel.export_current.click()
    assert start.call_args.args == (tmp_path / "new.mp4",)
    assert start.call_args.kwargs["replace_existing"] is False
    options = start.call_args.kwargs["animation"]
    assert options["movie"].pc == 1 and options["mesh_edges"] is False
    np.testing.assert_array_equal(options["rotation"], camera)
    QTest.mouseDClick(view, Qt.MouseButton.LeftButton)
    wait_for(lambda: np.array_equal(view.export_options()["rotation"], HOME))


def test_rapid_selection_ignores_outdated_movie_and_error(movies):
    panel, load = movies
    started, release = Event(), Event()

    def delayed(*args):
        if args[-1] == 2:
            started.set()
            release.wait(5)
            raise ValueError("Stale PC2 error")
        return SimpleNamespace(pc=args[-1], limit=1.0)

    load.side_effect = delayed
    panel.video_combo.setCurrentIndex(1)
    try:
        wait_for(started.is_set)
        assert not panel.export_current.isEnabled()
        panel.video_combo.setCurrentIndex(2)
    finally:
        release.set()
    wait_for(lambda: panel.axis_movie.ready)
    assert panel.axis_movie._image.pixelColor(0, 0).red() == 3
    assert panel.axis_movie.export_options()["movie"].pc == 3
    assert not panel.video_notice.isVisible()


@pytest.mark.parametrize("legacy", [False, True])
def test_unavailable_movie_uses_saved_component(movies, legacy):
    panel, load = movies
    if legacy:
        panel._axis_source = None
    else:
        load.side_effect = ValueError("Changed samples")
    panel.video_combo.setCurrentIndex(1)
    wait_for(lambda: panel.video.isVisible())
    assert panel.axis_movie.isHidden() and panel.play.isEnabled()
    assert panel.show_mesh_edges.isHidden()
    source = panel.player.setSource.call_args.args[0]
    assert Path(source.toLocalFile()) == panel.video_combo.currentData()
    if legacy:
        assert panel.interactive_movies.isHidden()
        load.assert_called_once()
    else:
        assert not panel.interactive_movies.isChecked()
        assert panel.video_notice.toolTip() == "Changed samples"
