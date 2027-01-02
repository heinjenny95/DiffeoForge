"""Exercise the camera, frame clock and transactional interactive movie export."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("imageio.v2")
import imageio.v2 as imageio
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from diffeoforge.desktop import axis_movie_data, axis_movie_render
from diffeoforge.desktop.axis_movie_export import export_axis_movie


@pytest.fixture
def scene(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    movie = SimpleNamespace(pc=2, verify=Mock())
    rotation = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], dtype=float)
    background, foreground = QColor("#222222"), QColor("white")
    renderer = Mock()

    def render(index, *_):
        image = QImage(1920, 960, QImage.Format.Format_RGB888)
        image.fill(QColor("red" if index < 64 else "blue"))
        return image

    def paint(painter, rect, image, data, index, bg, fg):
        assert data is movie and bg == background and fg == foreground
        assert (rect.width(), rect.height()) == (1920, 1080)
        painter.drawImage(0, 60, image)
        painter.fillRect(0, 0, 100, 40, fg)

    renderer.render.side_effect = render
    factory = Mock(return_value=renderer)
    monkeypatch.setattr(axis_movie_render, "AxisMovieRenderer", factory)
    monkeypatch.setattr(axis_movie_render, "paint_movie", paint)
    args = (movie, rotation, 1.75, background, foreground)
    yield args, renderer, factory
    app.processEvents()


def test_export_streams_full_hd_selected_view_on_a_worker(scene, tmp_path):
    args, renderer, factory = scene
    movie, rotation, zoom, background, _ = args
    target = tmp_path / "PC2.mp4"
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(export_axis_movie, target, *args).result(timeout=60) == target
    assert movie.verify.call_args_list == [call(), call()]
    factory.assert_called_once_with(movie, 960)
    renderer.close.assert_called_once_with()
    assert len(renderer.render.call_args_list) == 128
    for i, request in enumerate(renderer.render.call_args_list):
        index, camera, scale, bg, edges = request.args
        assert index == i and scale == zoom and bg == background and edges
        np.testing.assert_array_equal(camera, rotation)
    with imageio.get_reader(target) as reader:
        assert reader.count_frames() == 128 and reader.get_meta_data()["fps"] == 12
        first, last = reader.get_data(0), reader.get_data(127)
        assert first.shape == last.shape == (1080, 1920, 3)
        assert first[500, 300, 0] > 230 and last[500, 300, 2] > 230
        assert first[20, 50].min() > 230 and first[20, 600].max() < 60
    assert list(tmp_path.iterdir()) == [target]


def test_export_rejects_protected_or_implicit_overwrite_before_render(scene, tmp_path):
    args, _, factory = scene
    target = tmp_path / "movie.mp4"
    target.write_bytes(b"keep")
    with pytest.raises(ValueError, match="outside"):
        export_axis_movie(target, *args, protected=(None, tmp_path))
    with pytest.raises(ValueError, match="already exists"):
        export_axis_movie(target, *args, replace_existing=False)
    with pytest.raises(ValueError, match="MP4"):
        export_axis_movie(target.with_suffix(".png"), *args)
    assert target.read_bytes() == b"keep"
    factory.assert_not_called()


@pytest.mark.parametrize("failure", ["changed", "renderer", "truncated"])
def test_failed_movie_export_preserves_old_target(scene, tmp_path, monkeypatch, failure):
    args, renderer, _ = scene
    movie = args[0]
    target = tmp_path / "movie.mp4"
    target.write_bytes(b"keep")
    monkeypatch.setattr(axis_movie_data, "SCORES", [-2.0, 2.0])
    if failure == "changed":
        movie.verify.side_effect = [None, ValueError("Source changed")]
        message = "changed"
    elif failure == "renderer":
        renderer.render.side_effect = RuntimeError("Renderer stopped")
        message = "Renderer stopped"
    else:
        class EmptyReader:
            def get_meta_data(self):
                return {"fps": 12}

            def __iter__(self):
                return iter(())

        monkeypatch.setattr(imageio, "get_reader", lambda _: nullcontext(EmptyReader()))
        message = "frame count"
    with pytest.raises(ValueError, match=message):
        export_axis_movie(target, *args)
    renderer.close.assert_called_once_with()
    assert list(tmp_path.iterdir()) == [target]
    assert target.read_bytes() == b"keep"
