"""One PC path per player. Each displayed image contains both views at one score."""

from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QWidget

from diffeoforge.desktop.appearance import canvas_palette
from diffeoforge.desktop.axis_movie_data import FPS, SCORES, read_axis_movie
from diffeoforge.desktop.axis_movie_render import AxisMovieRenderer, paint_movie
from diffeoforge.desktop.landmark_3d_widget import camera_rotation, screen_drag_rotation


class _Worker:
    """Keep the offscreen context on a single thread, including disposal."""

    def __init__(self):
        self.pool = None
        self.renderer = None

    def submit(self, function, *args):
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pc-movie")
        return self.pool.submit(function, *args)

    def render(self, movie, index, rotation, zoom, background, mesh_edges):
        if self.renderer is None:
            self.renderer = AxisMovieRenderer(movie, 960)
        return self.renderer.render(index, rotation, zoom, background, mesh_edges)

    def release(self):
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None

    def close(self, *, wait=False):
        pool, self.pool = self.pool, None
        if pool is not None:
            pool.submit(self.release)
            pool.shutdown(wait=wait)


class AxisMovieView(QWidget):
    failed = Signal(str)
    state_changed = Signal()
    position_changed = Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(220)
        self.setAccessibleName("PC animation from two opposite directions")
        self.setToolTip(
            "Drag to rotate. Scroll to zoom. Double-click to reset. "
            "Both views show the same score. Colours show distance from the mean."
        )
        self._worker = _Worker()
        self.destroyed.connect(self._worker.close)
        QApplication.instance().aboutToQuit.connect(self._shutdown)
        self._clock = QTimer(self)
        self._clock.setTimerType(Qt.TimerType.PreciseTimer)
        self._clock.setInterval(round(1000 / FPS))
        self._clock.timeout.connect(self._advance)
        self._poll = QTimer(self)
        self._poll.setInterval(8)
        self._poll.timeout.connect(self._receive)
        self._key = self._future = self._movie = self._image = self._drag = None
        self._home = self._rotation = camera_rotation(-0.55, 0.30)
        self._zoom = 1.0
        self._mesh_edges = True
        self._frame = self._target = 0

    def _shutdown(self):
        # A top-level window may outlive the Qt event loop and Python's executor
        # shutdown. Finalize OpenGL on its owning thread before either disappears.
        self._clock.stop()
        self._poll.stop()
        if self._future is not None:
            self._future.cancel()
        self._key = self._future = self._movie = self._image = None
        self._worker.close(wait=True)

    def set_mesh_edges(self, enabled):
        self._mesh_edges = enabled
        self._request()

    @property
    def playing(self):
        return self._clock.isActive()

    @property
    def ready(self):
        return self._image is not None

    def pause(self):
        if self.playing:
            self._clock.stop()
            self.state_changed.emit()

    def toggle(self):
        if self.playing:
            self.pause()
        elif self.ready:
            self._clock.start()
            self.state_changed.emit()

    def clear(self):
        self.pause()
        self._poll.stop()
        if self._future is not None:
            self._future.cancel()
        if self._key is not None:
            self._worker.submit(self._worker.release)
        self._key = self._future = self._movie = self._image = self._drag = None
        self._target = self._frame = 0
        self.update()

    def set_project_rotation(self, rotation):
        self.clear()
        self._home = camera_rotation(-0.55, 0.30) if rotation is None else rotation.copy()
        self._rotation, self._zoom = self._home, 1.0

    def load(self, directory, records, source_run, sources, pc):
        if (directory, pc) == self._key:
            return
        self.clear()
        self._key = directory, pc
        self._future = self._worker.submit(
            read_axis_movie, directory, records, source_run, sources, pc
        )
        self._poll.start()

    def _advance(self):
        # Slow hardware waits for the last pair. Never drop triangles or mix two scores.
        if self._future is None:
            self.seek((self._frame + 1) % len(SCORES))

    def seek(self, frame):
        self._target = max(0, min(len(SCORES) - 1, frame))
        self._request()

    def _request(self):
        if self._movie is None or self._future is not None:
            return
        self._pending = (
            self._target,
            self._rotation,
            self._zoom,
            canvas_palette(self).base().color(),
            self._mesh_edges,
        )
        self._future = self._worker.submit(self._worker.render, self._movie, *self._pending)
        self._poll.start()

    def _receive(self):
        if self._future is None or not self._future.done():
            return
        self._poll.stop()
        future, self._future = self._future, None
        try:
            if self._movie is None:
                self._movie = future.result()
                self._request()
                return
            first = not self.ready
            self._image = future.result()
        except Exception as error:
            self.clear()
            self.failed.emit(str(error))
            return
        self._frame, rotation, zoom, background, edges = self._pending
        self.update()
        if first:
            self.state_changed.emit()
        if self._frame == self._target:
            self.position_changed.emit(self._frame)
        if (
            self._frame != self._target
            or self._rotation is not rotation
            or self._zoom != zoom
            or background != canvas_palette(self).base().color()
            or edges != self._mesh_edges
        ):
            self._request()

    def export_options(self):
        if not self.ready:
            raise ValueError("Wait for the PC animation to load.")
        palette = canvas_palette(self)
        return dict(
            movie=self._movie,
            rotation=self._rotation.copy(),
            zoom=self._zoom,
            mesh_edges=self._mesh_edges,
            background=palette.base().color(),
            foreground=palette.text().color(),
        )

    def hideEvent(self, event):  # noqa: N802
        self.pause()
        super().hideEvent(event)

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and self.ready:
            self._request()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        palette = canvas_palette(self)
        if self.ready:
            paint_movie(
                painter,
                self.rect(),
                self._image,
                self._movie,
                self._frame,
                palette.base().color(),
                palette.text().color(),
            )
        else:
            painter.fillRect(self.rect(), palette.base())
            painter.setPen(palette.text().color())
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Loading PC animation…")

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.position()
            self._side = 1 if self._drag.x() < self.width() / 2 else -1

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._drag is not None:
            delta = event.position() - self._drag
            self._drag = event.position()
            self._rotation = (
                screen_drag_rotation(delta.x(), self._side * delta.y()) @ self._rotation
            )
            self._request()

    def mouseReleaseEvent(self, event):  # noqa: N802
        self._drag = None

    def wheelEvent(self, event):  # noqa: N802
        self._zoom = min(5, max(0.25, self._zoom * 1.15 ** (event.angleDelta().y() / 120)))
        self._request()
        event.accept()

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        self._rotation, self._zoom = self._home, 1.0
        self._request()
