"""Cancellable, exact-resolution QImage rendering outside the GUI thread.

Only the short-lived navigation frame is sampled. No mesh or analysis is changed.
Workers own QImage/QPainter instances and never access QWidget objects.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from queue import Empty, SimpleQueue

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPalette, QPen, QPolygonF

NAVIGATION_FACES = 1_500
NAVIGATION_EDGES = 6_000
_MESH_EDGE = "#6e9992"


def draw_marker_label(painter: QPainter, point: QPointF, text: str, palette: QPalette) -> None:
    """Keep annotations legible over both the mesh and the surrounding canvas."""
    rect = painter.fontMetrics().boundingRect(text).adjusted(-3, -2, 3, 2)
    rect.moveBottomLeft((point + QPointF(9, -3)).toPoint())
    painter.save()
    painter.fillRect(rect, palette.base())
    painter.setPen(palette.text().color())
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


@dataclass(frozen=True)
class SurfaceLayer:
    vertices: np.ndarray
    indices: np.ndarray
    wireframe: bool = False
    orange: bool = False
    color: tuple[int, int, int, int] | None = None
    face_colors: np.ndarray | None = None
    wire_width: float = 1.05
    directional_shading: bool = False
    mesh_edges: bool = False
    vertex_colors: np.ndarray | None = None


@dataclass(frozen=True)
class SurfaceScene:
    width: int
    height: int
    center: np.ndarray
    scale: float
    rotation: np.ndarray
    zoom: float
    pan: tuple[float, float]
    layers: tuple[SurfaceLayer, ...]
    navigation: bool = False
    margin: float = 72.0
    background: str = "#f7f9f9"
    smooth: bool = False


def _directional_shades(normals: np.ndarray, rgba: tuple[int, int, int, int]):
    """Two-sided camera lighting for solid shapes, with matching face and edge tones."""
    direction = np.array([-0.35, 0.45, 0.85])
    direction /= np.linalg.norm(direction)
    diffuse = (normals @ direction) * np.sign(normals[:, 2])
    diffuse /= np.maximum(np.linalg.norm(normals, axis=1), 1e-12)
    levels = (np.clip(diffuse, 0, 1) * 255).astype(np.uint8)
    # Reuse pens instead of creating one for every triangle in a dense surface.
    tones = []
    for level in np.linspace(0.30, 1.0, 256):
        color = QColor(*(int(channel * level) for channel in rgba[:3]), rgba[3])
        tones.append((color, QPen(color, 0.30)))
    return levels, tones


def render_surface_scene(scene: SurfaceScene, cancelled: threading.Event) -> QImage | None:
    """Rasterize immutable geometry; use every supplied face/edge in a settled view."""
    if scene.smooth:
        from diffeoforge.desktop.axis_smooth import smooth_frame

        return None if cancelled.is_set() else smooth_frame(scene)
    image = QImage(max(1, scene.width), max(1, scene.height), QImage.Format.Format_ARGB32)
    image.fill(QColor(scene.background))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    try:
        factor = 0.9 * max(1.0, min(scene.width, scene.height) - scene.margin) * scene.zoom
        for layer in scene.layers:
            if cancelled.is_set():
                return None
            indices = layer.indices
            face_colors = layer.face_colors
            if scene.navigation:
                budget = NAVIGATION_EDGES if layer.wireframe else NAVIGATION_FACES
                if len(indices) > budget:
                    selected_faces = np.linspace(0, len(indices) - 1, budget, dtype=np.int64)
                    indices = indices[selected_faces]
                    if face_colors is not None:
                        face_colors = face_colors[selected_faces]
            # Transform only referenced vertices in a navigation frame.
            if scene.navigation and indices.size:
                selected, inverse = np.unique(indices, return_inverse=True)
                vertices = layer.vertices[selected]
                indices = inverse.reshape(indices.shape)
            else:
                vertices = layer.vertices
            camera = ((vertices - scene.center) / scene.scale) @ scene.rotation.T
            screen = np.empty((len(vertices), 2), dtype=np.float64)
            screen[:, 0] = scene.width / 2 + scene.pan[0] + camera[:, 0] * factor
            screen[:, 1] = scene.height / 2 + scene.pan[1] - camera[:, 1] * factor
            if layer.wireframe:
                painter.setPen(QPen(QColor(*(layer.color or (17, 94, 163, 220))), layer.wire_width))
                # Bounded chunks allow cancellation during very dense wireframes.
                for offset in range(0, len(indices), 1024):
                    if cancelled.is_set():
                        return None
                    path = QPainterPath()
                    for start, end in indices[offset : offset + 1024]:
                        first, second = screen[start], screen[end]
                        path.moveTo(float(first[0]), float(first[1]))
                        path.lineTo(float(second[0]), float(second[1]))
                    painter.drawPath(path)
                continue
            camera_triangles = camera[indices]
            normals = np.cross(
                camera_triangles[:, 1] - camera_triangles[:, 0],
                camera_triangles[:, 2] - camera_triangles[:, 0],
            )
            order = np.argsort(np.mean(camera_triangles[:, :, 2], axis=1))
            directional = (
                layer.directional_shading and layer.color is not None and face_colors is None
            )
            if directional:
                levels, tones = _directional_shades(normals, layer.color)
                if layer.mesh_edges:
                    painter.setPen(QPen(QColor(_MESH_EDGE), 0.35))
            else:
                light = np.abs(normals[:, 2]) / np.maximum(np.linalg.norm(normals, axis=1), 1e-12)
                painter.setPen(
                    QPen(QColor(*layer.color), 0.30)
                    if layer.color is not None
                    else QPen(QColor(193, 87, 42, 105), 0.30)
                    if layer.orange
                    else QPen(QColor(_MESH_EDGE), 0.35)
                )
            for count, index in enumerate(order):
                if count % 128 == 0 and cancelled.is_set():
                    return None
                if directional:
                    brush, pen = tones[levels[index]]
                    if not layer.mesh_edges:
                        painter.setPen(pen)
                    painter.setBrush(brush)
                else:
                    shade = int(
                        (218 + 27 * light[index]) if layer.orange else (198 + 38 * light[index])
                    )
                    color = (
                        tuple(int(v) for v in face_colors[index])
                        if face_colors is not None
                        else layer.color
                    )
                    painter.setBrush(
                        QColor(
                            *(int(c * (0.82 + 0.18 * light[index])) for c in color[:3]),
                            color[3],
                        )
                        if color is not None
                        else QColor(242, max(150, shade - 42), 116, 190)
                        if layer.orange
                        else QColor(shade - 38, shade, shade - 16, 255)
                    )
                painter.drawPolygon(
                    QPolygonF([QPointF(float(x), float(y)) for x, y in screen[indices[index]]])
                )
        return None if cancelled.is_set() else image
    finally:
        painter.end()


class _FrameMailbox:
    """Python-only handoff: a pool worker never owns a GUI-thread QObject."""

    def __init__(self) -> None:
        self.results: SimpleQueue[tuple[tuple, QImage | None, str]] = SimpleQueue()
        self.cancelled: threading.Event | None = None

    def cancel(self) -> None:
        # Connected to cache.destroyed without retaining/accessing the cache.
        if self.cancelled is not None:
            self.cancelled.set()


class _FrameWorker(QRunnable):
    def __init__(self, key: tuple, scene: SurfaceScene, results: SimpleQueue) -> None:
        super().__init__()
        self.key, self.scene = key, scene
        self.cancelled = threading.Event()
        self.results = results

    @Slot()
    def run(self) -> None:
        try:
            image = render_surface_scene(self.scene, self.cancelled)
            error = ""
        except Exception as exception:  # Worker failure must never leave a frame approved.
            image, error = None, str(exception)
        # Releasing a runnable must not destroy a GUI-affine signal QObject from
        # a pool thread. The queue transfers values without that QObject lifetime coupling.
        self.results.put((self.key, image, error))


class SurfaceFrameCache(QObject):
    """One active job, one latest pending view, one cached image; no job backlog."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None, *, progressive_navigation=False) -> None:
        super().__init__(parent)
        self._progressive_navigation = progressive_navigation
        self._active: _FrameWorker | None = None
        self._pending: tuple[tuple, SurfaceScene] | None = None
        self._wanted: tuple | None = None
        self._image_key: tuple | None = None
        self._image: QImage | None = None
        self._image_scene: SurfaceScene | None = None
        self.error = ""
        self.render_count = 0
        self._mailbox = _FrameMailbox()
        self.destroyed.connect(self._mailbox.cancel)
        self._poller = QTimer(self)
        self._poller.setInterval(10)
        self._poller.timeout.connect(self._take_result)

    def clear(self) -> None:
        self._wanted = self._image_key = None
        self._image = self._pending = None
        self._image_scene = None
        self.error = ""
        if self._active is not None:
            self._active.cancelled.set()

    def ready(self, key: tuple) -> bool:
        return self._image is not None and self._image_key == key

    @property
    def image_scene(self) -> SurfaceScene | None:
        """The camera snapshot belonging to the returned image, never the pending view."""
        return self._image_scene

    def request(self, key: tuple, scene: SurfaceScene) -> QImage | None:
        if key != self._wanted:
            self._wanted = key
            self.error = ""
            self._pending = (key, scene)
            if self._active is not None and not (
                self._progressive_navigation and scene.navigation and self._active.scene.navigation
            ):
                self._active.cancelled.set()
        if self._active is None and self._pending is not None:
            pending_key, pending_scene = self._pending
            self._pending = None
            self._active = _FrameWorker(pending_key, pending_scene, self._mailbox.results)
            self._mailbox.cancelled = self._active.cancelled
            self.render_count += 1
            self._poller.start()
            QThreadPool.globalInstance().start(self._active)
        # Callers clear on specimen changes and visibly label a pending camera view.
        return self._image

    @Slot()
    def _take_result(self) -> None:
        try:
            result = self._mailbox.results.get_nowait()
        except Empty:
            return
        self._poller.stop()
        self._finished(*result)

    def _finished(self, key: tuple, image: QImage | None, error: str) -> None:
        cancelled = self._active is None or self._active.cancelled.is_set()
        scene = self._active.scene if self._active is not None else None
        self._active = None
        self._mailbox.cancelled = None
        # Fast ongoing navigation can show the last completed motion frame.
        # A settled view still requires the exact requested camera before picking.
        moving = (self._progressive_navigation and scene is not None and scene.navigation
                  and self._pending is not None and self._pending[1].navigation)
        if not cancelled and (key == self._wanted or moving) and image is not None:
            self._image_key, self._image = key, image
            self._image_scene = scene
        if not cancelled and key == self._wanted:
            self.error = error
        if self._pending is not None:
            pending_key, scene = self._pending
            self.request(pending_key, scene)
        self.changed.emit()
