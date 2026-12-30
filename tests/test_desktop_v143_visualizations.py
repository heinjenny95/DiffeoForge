import json
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage

from diffeoforge.desktop import mesh_view as mv
from diffeoforge.desktop.morphospace_3d import MorphospaceCanvas
from diffeoforge.desktop.visualization_panel import VisualizationPanel
from diffeoforge.mesh import sha256_file
from diffeoforge.pca_media import _archive_gallery, _write_gallery


@pytest.fixture
def qapp(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def wait_for(qapp, predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert predicate()


def test_export_gallery_does_not_replace_a_file_with_an_inferred_name(
    qapp, tmp_path, monkeypatch
):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    import diffeoforge.desktop.visualization_panel as ui

    gallery = tmp_path / "source"
    gallery.mkdir()
    source = gallery / "PCA-Gallery.zip"
    source.write_bytes(b"prepared")
    target = tmp_path / "My gallery.zip"
    target.write_bytes(b"existing")
    panel = VisualizationPanel()
    panel.directory = gallery
    panel._zip_record = {"bytes": source.stat().st_size, "sha256": sha256_file(source)}
    messages = []
    monkeypatch.setattr(ui, "notify", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[-1]))
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *args: (str(target.with_suffix("")), "ZIP")
    )
    try:
        panel._export()
        wait_for(qapp, lambda: panel._export_future is None)
        assert target.read_bytes() == b"existing"
        assert "already exists" in messages[0]
        assert not list(tmp_path.glob(".*.tmp"))
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), "ZIP"))
        panel._export()
        wait_for(qapp, lambda: panel._export_future is None)
        assert target.read_bytes() == source.read_bytes()
    finally:
        panel.clear()
        panel.close()


def test_warm_preview_shows_intermediate_input_without_waiting_for_drag_to_end(qapp, monkeypatch):
    from diffeoforge.analysis import pca_media_rendering as rendering

    started, release = threading.Event(), threading.Event()
    contexts, calls = [], []

    class Renderer:
        def __init__(self, size):
            contexts.append(threading.get_ident())

        def render(self, mesh, bounds, view):
            calls.append(np.array(view[1]))
            if len(calls) == 1:
                started.set()
                assert release.wait(5)
            return Image.new("RGBA", (84, 72), "teal")

        def close(self):
            contexts.append(threading.get_ident())

    monkeypatch.setattr(rendering, "SurfaceRenderer", Renderer)
    monkeypatch.setattr(rendering, "with_points", lambda *args: object())
    session = mv.PreviewSession((None, np.zeros((2, 4, 3)), None, None))
    try:
        session.request(np.eye(3), 0)
        assert started.wait(5)
        for angle in range(100):
            session.request(mv.turn_view(np.eye(3), angle), 1)
        release.set()
        wait_for(qapp, lambda: len(calls) == 2)
        frame = session.take()
        assert frame[:2] == (101, 1) and not frame[2].isNull()
        np.testing.assert_array_equal(calls[-1], mv.turn_view(np.eye(3), 99)[2])
        assert len(contexts) == 1  # Warm renderer reused, pending input is bounded.
        session.request(np.eye(3), 0)
        wait_for(qapp, lambda: len(calls) == 3)
        assert session.take()[1] == 0
    finally:
        session.close()
        session.future.result(timeout=5)
    assert len(contexts) == 2 and contexts[0] == contexts[1]


def test_dialog_coalesces_continuous_events_and_close_never_waits_for_renderer(qapp, monkeypatch):
    class Session:
        def __init__(self, data):
            self.requests, self.closed = [], False

        def request(self, rotation, index):
            self.requests.append((rotation, index))

        def take(self):
            return None

        def close(self):
            self.closed = True

    monkeypatch.setattr(mv, "PreviewSession", Session)
    controller = mv.MeshViewController()
    controller.data = (None, None, None, np.zeros((2, 3)))
    dialog = mv.MeshViewDialog(controller, ["A", "B"])
    deadline = time.monotonic() + 0.2
    while time.monotonic() < deadline:
        dialog._turn(1, 0)
        qapp.processEvents()
        time.sleep(0.003)
    assert len(dialog.session.requests) >= 3  # A restartable debounce would starve here.
    dialog.reject()
    assert dialog.session.closed and not dialog.frames.isActive()
    assert not controller.selected


def test_full_media_apply_is_atomic_and_cancel_does_not_save_view(qapp, tmp_path, monkeypatch):
    controller = mv.MeshViewController()
    controller.all_media = True
    controller.directory = tmp_path / "base"
    controller.path, controller.identity = tmp_path / "views.json", "one"
    controller.data = (None, np.zeros((2, 4, 3)), None, np.zeros((2, 3)))
    release = threading.Event()
    published = []

    def render(directory, rotation, name, cancelled, progress):
        assert release.wait(5)
        if cancelled.is_set():
            raise RuntimeError("cancelled")
        return [QImage(40, 30, QImage.Format.Format_RGB32)] * 2, tmp_path / name

    monkeypatch.setattr(mv, "render_all_media", render)
    controller.media_changed.connect(published.append)
    controller.request(np.eye(3), name="Chosen")
    assert not published and not controller.path.exists()
    release.set()
    wait_for(qapp, lambda: controller.future is None)
    assert published == [tmp_path / "Chosen"]
    saved = controller.path.read_bytes()
    controller.request(np.eye(3), name="Discard")
    controller.clear()
    qapp.processEvents()
    assert controller.path.read_bytes() == saved and len(published) == 1


def test_large_3d_glyph_hover_uses_visible_pixels_and_frontmost_specimen(qapp):
    canvas = MorphospaceCanvas()
    canvas.resize(800, 600)
    scores = np.zeros((2, 3))
    canvas.set_data(
        (scores, np.zeros((2, 3, 3)), np.array([[0, 1, 2]]), [0.6, 0.3, 0.1]),
        ["specimen-A", "specimen-B"],
    )
    canvas.glyph_size = 0.2
    image = QImage(84, 72, QImage.Format.Format_RGBA8888)
    image.fill(QColor("teal"))
    transparent = QImage(image)
    transparent.fill(Qt.GlobalColor.transparent)
    canvas.set_images([image, transparent])
    _, scene = canvas._scene()
    position = canvas._project(scores, scene)[0]
    point = QPointF(float(position[0] + 60), float(position[1]))
    assert canvas._pick(point) == 0  # Well outside the old 25px centre-only threshold.
    assert canvas._label(0).startswith("specimen-A")
    canvas.set_images([image, image])
    assert canvas._pick(point) == 1
    assert canvas._pick(QPointF(0, 0)) == -1

    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    canvas.show()
    clicked = []
    canvas.specimen_clicked.connect(clicked.append)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point.toPoint())
    assert clicked == [1]
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=point.toPoint())
    QTest.mouseMove(canvas, point.toPoint() + QPoint(25, 0))
    QTest.mouseMove(canvas, point.toPoint())
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=point.toPoint())
    assert clicked == [1]
    canvas.close()


def test_all_pca_sd_and_heatmaps_keep_individual_selection_and_hover_ids(qapp, tmp_path):
    panel = VisualizationPanel()
    panel._items = [{"id": 1, "scores": [-1.0, 2.0, 3.0]}, {"id": 2, "scores": [1.0, -2.0, -3.0]}]
    panel._specimen_labels = ["specimen-A", "specimen-B"]
    from PySide6.QtGui import QPixmap

    image = QPixmap(80, 60)
    image.fill(QColor("teal"))
    panel._thumbnails = {1: image, 2: image}
    panel.plot_combo.setCurrentIndex(3)
    glyphs = [item for item in panel.plot_view.scene().items() if item.data(0)]
    assert len(glyphs) == 6
    assert sum(item.data(0).startswith("specimen-A") for item in glyphs) == 3
    for combo, view in ((panel.sd_combo, panel.sd_view), (panel.heat_combo, panel.heat_view)):
        for i in range(3):
            path = tmp_path / f"{i}.png"
            Image.new("RGB", (420, 300), (30 * i, 100, 130)).save(path)
            combo.addItem(f"PC{i + 1}", path)
        combo.addItem("All", "all")
        combo.setCurrentIndex(3)
        assert len([item for item in view.scene().items() if hasattr(item, "pixmap")]) == 3
        combo.setCurrentIndex(1)
        assert len(view.scene().items()) == 1
    panel.all_heatmaps_button.setEnabled(True)
    panel.all_heatmaps_button.click()
    assert panel.heat_combo.currentData() == "all"
    assert len([item for item in panel.heat_view.scene().items()
                if hasattr(item, "pixmap")]) == 3
    panel.close()


def test_score_plot_opens_exact_specimen_on_click_but_not_drag(qapp, tmp_path):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPixmap
    from PySide6.QtTest import QTest

    panel = VisualizationPanel()
    panel.resize(950, 720)
    panel.show()
    qapp.processEvents()
    panel._source_run = tmp_path / "run"
    panel._items = [{"id": 1, "scores": [-1.0, 1.0]}, {"id": 2, "scores": [1.0, -1.0]}]
    panel._specimen_labels = ["first.vtk", "second.vtk"]
    pixmap = QPixmap(70, 60)
    pixmap.fill(QColor("teal"))
    panel._thumbnails = {1: pixmap, 2: pixmap}
    panel._show_plot()
    selections = []
    panel.specimen_comparison_requested.connect(
        lambda subject, source: selections.append((subject, source))
    )
    view = panel.plot_view
    glyph = next(item for item in view.scene().items() if item.data(1) == 2)
    position = view.mapFromScene(glyph.scenePos())
    viewport = view.viewport()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=position)
    assert selections == [("second.vtk", tmp_path / "run")]

    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=position)
    QTest.mouseMove(viewport, position + QPoint(40, 0))
    QTest.mouseMove(viewport, position)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=position)
    assert len(selections) == 1
    panel.close()


def test_offline_gallery_hover_embeds_specimen_labels_with_exact_scores(tmp_path):
    gallery = tmp_path / "PCA-Gallery"
    (gallery / "thumbnails").mkdir(parents=True)
    scores = np.array([[-1.0, 2.0, 3.0], [1.0, -2.0, -3.0]])
    for i in (1, 2):
        Image.new("RGBA", (84, 72), "teal").save(gallery / f"thumbnails/{i}.png")
    _write_gallery(
        gallery,
        [],
        [],
        SimpleNamespace(
            scores=scores,
            explained_variance_ratio=np.array([0.6, 0.3, 0.1]),
            sample_labels=["RATIOS", "DATA</script>"],
        ),
    )
    items = json.loads((gallery / "mesh-pca.json").read_text())
    assert [item["label"] for item in items] == ["RATIOS", "DATA</script>"]
    np.testing.assert_array_equal([item["scores"] for item in items], scores)
    assert "canvas.title=item.label" in (gallery / "mesh-pca.html").read_text()
    page = (gallery / "mesh-pca.html").read_text()
    embedded = page.split("const items=", 1)[1].split(",ratios=", 1)[0]
    assert [item["label"] for item in json.loads(embedded)] == ["RATIOS", "DATA</script>"]
    assert "DATA</script>" not in page
    _archive_gallery(gallery, tmp_path / "export.zip")


def test_method_view_images_follow_specimen_order_and_cannot_cross_runs(qapp, tmp_path):
    from diffeoforge.desktop.method_results import MethodResultsPanel

    panel = MethodResultsPanel()
    red = QImage(40, 30, QImage.Format.Format_RGB32)
    red.fill(QColor("red"))
    blue = QImage(red)
    blue.fill(QColor("blue"))
    applied = []
    viewer = SimpleNamespace(
        labels=["B", "A"], set_images=applied.append, canvas=SimpleNamespace(mesh_view_label="")
    )
    dialog = SimpleNamespace(viewer=viewer, review=SimpleNamespace(run_directory=tmp_path / "one"))
    panel.set_mesh_images(["A", "B"], [red, blue], "Chosen", tmp_path / "two")
    panel.apply_mesh_images(dialog)
    assert not applied
    panel.set_mesh_images(["A", "B"], [red, blue], "Chosen", tmp_path / "one")
    panel.apply_mesh_images(dialog)
    assert applied == [[blue, red]] and viewer.canvas.mesh_view_label == "Chosen"


def test_reopening_main_window_never_creates_audio_and_releases_video_objects(qapp):
    from conftest import _delete_closed_test_windows
    from PySide6.QtMultimedia import QAudioOutput
    from shiboken6 import isValid

    from diffeoforge.desktop.widgets import DiffeoForgeWindow

    existing = {id(w) for w in qapp.topLevelWidgets()}
    for _ in range(3):
        window = DiffeoForgeWindow()
        panel = window.visualization_panel
        objects = (window, panel, panel.player, panel.video_sink)
        try:
            assert panel.player.source().isEmpty()
            assert panel.player.audioOutput() is None
            assert not window.findChildren(QAudioOutput)
            assert panel.player.videoSink() is panel.video_sink
        finally:
            window.close()
            _delete_closed_test_windows(existing)
        assert all(not isValid(obj) for obj in objects)


def test_single_movie_plays_pauses_seeks_and_loops_without_audio(qapp, tmp_path):
    import imageio.v2 as imageio
    from PySide6.QtMultimedia import QMediaPlayer

    path = tmp_path / "PC1-six-views.mp4"
    with imageio.get_writer(path, fps=12, codec="libx264", macro_block_size=1) as writer:
        for color in ([220, 30, 20], [20, 30, 220]):
            for _ in range(6):
                writer.append_data(np.full((48, 64, 3), color, dtype=np.uint8))

    panel = VisualizationPanel()
    player = panel.player

    def frame_is_red():
        image = panel.video._source
        if image.isNull():
            return None
        color = image.pixelColor(32, 24)
        return color.red() > color.blue()

    try:
        panel.video_combo.addItem("PC1", path)
        wait_for(qapp, lambda: player.duration() > 0 and frame_is_red() is True)
        assert player.audioOutput() is None
        assert player.loops() == QMediaPlayer.Loops.Infinite.value
        panel.play.click()
        wait_for(qapp, lambda: player.position() > 0)
        panel.play.click()
        wait_for(qapp, lambda: player.playbackState() == QMediaPlayer.PlaybackState.PausedState)
        panel.slider.sliderMoved.emit(3 * player.duration() // 4)
        wait_for(qapp, lambda: frame_is_red() is False)
        panel.play.click()
        # A decoded red frame after the blue half demonstrates the loop.
        wait_for(qapp, lambda: frame_is_red() is True)
        wait_for(qapp, lambda: frame_is_red() is False)
        assert player.audioOutput() is None
    finally:
        panel.clear()
        panel.close()


def test_switch_from_playing_comparison_releases_movies_and_resets_seek(qapp, tmp_path):
    import imageio.v2 as imageio

    panel = VisualizationPanel()
    combo = panel.video_combo
    comparison = panel.video_comparison
    try:
        for i in (1, 2):
            path = tmp_path / f"PC{i}.mp4"
            with imageio.get_writer(path, fps=12, codec="libx264", macro_block_size=1) as writer:
                for _ in range(12):
                    writer.append_data(np.full((48, 64, 3), 80 * i, dtype=np.uint8))
            combo.addItem(path.stem, path)
        combo.addItem("All components", "all")
        combo.setCurrentIndex(2)
        assert len(comparison.players) == 2
        wait_for(qapp, lambda: all(player.duration() > 0 for player in comparison.players))
        panel.slider.sliderMoved.emit(500)
        wait_for(qapp, lambda: panel.slider.value() == 500)
        panel.play.click()
        assert comparison.clock.isActive()

        combo.setCurrentIndex(1)
        assert not comparison.players and not comparison.clock.isActive()
        wait_for(qapp, lambda: panel.player.duration() > 0 and not panel.video._source.isNull())
        assert panel.slider.value() == panel.player.position() == 0
        assert panel.slider.maximum() == panel.player.duration()
        assert panel.play.text() == "Play"
        (tmp_path / "PC1.mp4").rename(tmp_path / "released.mp4")
    finally:
        panel.clear()
        panel.close()


def test_combined_video_export_has_shared_frames_and_preserves_verified_sources(qapp, tmp_path):
    import imageio.v2 as imageio

    from diffeoforge.desktop.media_comparison import VideoComparison
    from diffeoforge.desktop.video_export import export_video_comparison

    entries = []
    for i, color in enumerate(([220, 30, 20], [20, 30, 220])):
        path = tmp_path / f"PC{i + 1}.mp4"
        with imageio.get_writer(path, fps=12, codec="libx264", macro_block_size=1) as writer:
            for frame in range(6):
                pixels = np.full((48, 64, 3), color, dtype=np.uint8)
                pixels[frame : frame + 4, :8] = 255
                writer.append_data(pixels)
        entries.append((path, {"bytes": path.stat().st_size, "sha256": sha256_file(path)}))
    comparison = VideoComparison()
    comparison.load([(path.stem, path) for path, _ in entries])
    assert len(comparison.players) == 2
    assert all(player.audioOutput() is None for player in comparison.players)
    wait_for(qapp, lambda: all(player.duration() > 0 for player in comparison.players))
    comparison.toggle()
    assert comparison.clock.isActive()
    wait_for(qapp, lambda: all(player.position() > 200 for player in comparison.players))
    comparison.pause()
    assert not comparison.clock.isActive()
    comparison.seek(100)
    assert [player.position() for player in comparison.players] == [100, 100]
    comparison.clear()
    assert not comparison.players and not comparison.clock.isActive()
    target = export_video_comparison(tmp_path / "all.mp4", entries)
    with imageio.get_reader(target) as reader:
        assert reader.count_frames() == 6
        frame = reader.get_data(3)
        assert frame.shape == (456, 1280, 3)
        assert frame[50, 300, 0] > frame[50, 300, 2]
        assert frame[50, 940, 2] > frame[50, 940, 0]
    before = target.read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        export_video_comparison(target, entries, replace_existing=False)
    assert target.read_bytes() == before
    entries[0][0].write_bytes(b"tampered")
    with pytest.raises(ValueError, match="changed"):
        export_video_comparison(target, entries)
    assert target.read_bytes() == before
    assert not list(tmp_path.glob(".*.mp4"))
