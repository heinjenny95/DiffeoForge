"""Bounded display meshes at unchanged PC1–PC3 scores; no analysis or fitting."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedLayout,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.appearance import canvas_palette, readable_accent
from diffeoforge.desktop.surface_rendering import SurfaceFrameCache, SurfaceLayer, SurfaceScene
from diffeoforge.mesh import sha256_file

_LOADERS = ThreadPoolExecutor(max_workers=1, thread_name_prefix="morphospace-display")
_DEFAULT_GLYPH_SIZE = 0.045


def load_geometry(path, expected=None, scores_expected=None):
    if expected is not None and (
        path.is_symlink()
        or path.stat().st_size != expected["bytes"]
        or sha256_file(path) != expected["sha256"]
    ):
        raise ValueError("3D display data changed since verification")
    with np.load(path, allow_pickle=False) as data:
        scores, vertices, faces = (data[k].copy() for k in ("scores", "vertices", "faces"))
        ratios = data["ratios"].copy()
    if scores.ndim != 2 or scores.shape[1] < 3 or not 1 <= len(scores) <= 2000:
        raise ValueError("The 3D view requires at least three saved principal components.")
    if vertices.ndim != 3 or vertices.shape[0] != len(scores) or vertices.shape[2] != 3:
        raise ValueError("Display meshes do not match saved PCA scores")
    if faces.ndim != 2 or faces.shape[1] != 3 or not np.issubdtype(faces.dtype, np.integer):
        raise ValueError("Invalid display topology")
    if (
        len(faces) > 160
        or vertices.shape[1] > 480
        or faces.size == 0
        or len(faces) * len(scores) > 24000
    ):
        raise ValueError("Display mesh budget exceeded")
    if faces.min() < 0 or faces.max() >= vertices.shape[1]:
        raise ValueError("Display topology escapes its vertices")
    if len(ratios) < 3 or not all(np.isfinite(a).all() for a in (scores, vertices, ratios)):
        raise ValueError("Non-finite morphospace data")
    if scores_expected is not None and not np.array_equal(scores[:, :3], scores_expected):
        raise ValueError("3D positions differ from the saved PCA gallery")
    if expected is not None and sha256_file(path) != expected["sha256"]:
        raise ValueError("3D display data changed while loading")
    return scores[:, :3], vertices, faces, ratios[:3]


class MorphospaceCanvas(QWidget):
    hovered = Signal(str)
    specimen_clicked = Signal(int)
    selection_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 300)
        self.setMouseTracking(True)
        self.cache = SurfaceFrameCache(self)
        self.cache.changed.connect(self.update)
        self.data = None
        self.glyph_images = []
        self.glyph_size = _DEFAULT_GLYPH_SIZE
        self.selected = -1
        self.labels = []
        self.axis_prefix = "PC"
        self.method_label = ""
        self.mesh_view_label = ""
        self.reset()

    def reset(self):
        self.yaw, self.pitch, self.zoom, self.pan = -0.45, 0.30, 1.0, (0.0, 0.0)
        self.last = None
        self.update()

    def set_data(self, data, labels):
        self.data, self.labels, self.selected = data, labels, -1
        self.glyph_images = []
        self.cache.clear()
        self.reset()

    def set_images(self, images):
        if self.data is None or len(images) != len(self.data[0]):
            return
        if any(image.isNull() for image in images):
            raise ValueError("A mesh view could not be decoded")
        self.glyph_images = [QImage(image) for image in images]
        self.cache.clear()
        self.update()

    def _scene(self):
        scores, vertices, faces, _ = self.data
        center = (scores.min(0) + scores.max(0)) / 2
        scale = max(float(np.ptp(scores, axis=0).max()), 1e-12)
        local_center = (vertices.min(1) + vertices.max(1)) / 2
        mesh_span = max(float(np.ptp(vertices, axis=1).max()), 1e-12)
        placed = (vertices - local_center[:, None, :]) * (scale * self.glyph_size / mesh_span)
        placed += scores[:, None, :]
        indices = faces[None] + np.arange(len(scores))[:, None, None] * vertices.shape[1]
        cy, sy, cp, sp = np.cos(self.yaw), np.sin(self.yaw), np.cos(self.pitch), np.sin(self.pitch)
        rotation = np.array([[cy, 0, sy], [sp * sy, cp, -sp * cy], [-cp * sy, sp, cp * cy]])
        layer = SurfaceLayer(placed.reshape(-1, 3), indices.reshape(-1, 3))
        # A rotated score box can extend beyond its longest unrotated axis. Fit a
        # common radius so rotating never rescales the cloud or crops an outer glyph.
        side = min(self.width(), self.height())
        radius = float(np.linalg.norm(scores - center, axis=1).max()) / scale
        extent = radius * 0.9 * max(1.0, side - SurfaceScene.margin)
        extent += 2 * _DEFAULT_GLYPH_SIZE * side
        space = max(1, side / 2 - self.fontMetrics().height() - 12)
        framing = min(1.0, space / max(1, extent))
        scene = SurfaceScene(
            self.width(),
            self.height(),
            center,
            scale,
            rotation,
            self.zoom * framing,
            self.pan,
            () if self.glyph_images else (layer,),
            background=canvas_palette(self).base().color().name(),
        )
        key = (
            id(self.data),
            scene.background,
            self.width(),
            self.height(),
            self.yaw,
            self.pitch,
            scene.zoom,
            self.pan,
            self.glyph_size,
        )
        return key, scene

    def _draw_glyphs(self, painter, scene):
        # Image glyphs face the reader. Rotating the PCA camera changes positions,
        # never the independently selected anatomical view or the saved scores.
        scores = self.data[0]
        xy = self._project(scores, scene)
        depths = ((scores - scene.center) / scene.scale) @ scene.rotation[2]
        width = self.glyph_size * min(scene.width, scene.height) * 4 * scene.zoom
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for index in np.argsort(depths):
            image = self.glyph_images[index]
            height = width * image.height() / image.width()
            x, y = xy[index]
            painter.drawImage(QRectF(x - width / 2, y - height / 2, width, height), image)
        self._decorate(painter, scene)

    @staticmethod
    def _project(points, scene):
        camera = ((points - scene.center) / scene.scale) @ scene.rotation.T
        factor = 0.9 * max(1.0, min(scene.width, scene.height) - scene.margin) * scene.zoom
        return np.column_stack(
            (
                scene.width / 2 + scene.pan[0] + camera[:, 0] * factor,
                scene.height / 2 + scene.pan[1] - camera[:, 1] * factor,
            )
        )

    def _decorate(self, painter, scene):
        scores, _, _, ratios = self.data
        palette = canvas_palette(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        metrics = painter.fontMetrics()
        text = palette.text().color()
        axis_color = palette.text().color()
        axis_color.setAlpha(110)
        painter.setPen(text)
        view_label = f"Mesh view: {self.mesh_view_label}" if self.mesh_view_label else ""
        caption = " · ".join(filter(None, (self.method_label, view_label)))
        painter.drawText(
            12, 8 + metrics.ascent(),
            metrics.elidedText(caption, Qt.TextElideMode.ElideRight, self.width() - 24),
        )
        # One common spatial scale: equal score distances have equal lengths on all axes.
        for index in range(3):
            a = scene.center.copy()
            b = scene.center.copy()
            a[index] -= scene.scale * 0.55
            b[index] += scene.scale * 0.55
            xy = self._project(np.array([a, b]), scene)
            painter.setPen(QPen(axis_color, 1))
            painter.drawLine(QPointF(*xy[0]), QPointF(*xy[1]))
            label = f"{self.axis_prefix}{index + 1}"
            if ratios is not None:
                label += f" ({ratios[index]:.1%})"
            x, y = xy[1]
            if 0 <= x < scene.width and 0 <= y < scene.height:
                width = metrics.horizontalAdvance(label)
                x += 5 if x >= xy[0, 0] else -width - 5
                x = max(6, min(x, scene.width - width - 6))
                y = max(metrics.ascent() + 6, min(y - 4, scene.height - metrics.descent() - 6))
                painter.setPen(text)
                painter.drawText(QPointF(x, y), label)
        if self.selected >= 0:
            xy = self._project(scores[self.selected : self.selected + 1], scene)[0]
            dark = palette.base().color().lightness() < 128
            accent = readable_accent(palette.highlight().color(), dark)
            painter.setPen(QPen(accent, 2))
            painter.drawEllipse(QPointF(*xy), 12, 12)
            label = metrics.elidedText(
                self._label(self.selected), Qt.TextElideMode.ElideMiddle, self.width() - 24
            )
            painter.drawText(12, self.height() - 8 - metrics.descent(), label)

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        palette = canvas_palette(self)
        painter.fillRect(self.rect(), palette.base())
        painter.setPen(palette.text().color())
        if self.data is None:
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "3D morphospace is not available yet."
            )
            return
        key, scene = self._scene()
        if self.glyph_images:
            self._draw_glyphs(painter, scene)
            return
        image = self.cache.request(key, scene)
        if image is not None and self.cache.image_scene.background == scene.background:
            painter.drawImage(0, 0, image)
            self._decorate(painter, self.cache.image_scene)
        if not self.cache.ready(key):
            painter.drawText(12, self.height() - 12, self.cache.error or "Rendering…")

    def snapshot(self):
        if self.data is None:
            raise ValueError("No 3D morphospace is available for this result.")
        key, scene = self._scene()
        if self.glyph_images:
            image = QImage(self.width(), self.height(), QImage.Format.Format_ARGB32)
            image.fill(canvas_palette(self).base().color())
            painter = QPainter(image)
            self._draw_glyphs(painter, scene)
            painter.end()
            return image
        if not self.cache.ready(key):
            raise ValueError("Wait for the current camera view to finish rendering.")
        image = QImage(self.cache.request(key, scene))
        painter = QPainter(image)
        self._decorate(painter, scene)
        painter.end()
        return image

    def _label(self, index):
        name = self.labels[index] if index < len(self.labels) else f"Mesh {index + 1}"
        return (
            name
            + " · "
            + " · ".join(
                f"{self.axis_prefix}{i + 1}: {v:.6g}" for i, v in enumerate(self.data[0][index])
            )
        )

    def _pick(self, position):
        scene = (
            self._scene()[1]
            if self.data is not None and self.glyph_images
            else self.cache.image_scene
        )
        if self.data is None or scene is None:
            return -1
        xy = self._project(self.data[0], scene)
        if self.glyph_images:
            scores = self.data[0]
            depths = ((scores - scene.center) / scene.scale) @ scene.rotation[2]
            width = self.glyph_size * min(scene.width, scene.height) * 4 * scene.zoom
            # Pick the visible, frontmost image pixel, including large/off-centre glyphs.
            for index in reversed(np.argsort(depths)):
                image = self.glyph_images[index]
                height = width * image.height() / image.width()
                dx, dy = position.x() - xy[index, 0], position.y() - xy[index, 1]
                if abs(dx) < width / 2 and abs(dy) < height / 2:
                    px = int((dx / width + 0.5) * image.width())
                    py = int((dy / height + 0.5) * image.height())
                    if image.pixelColor(px, py).alpha() > 20:
                        return int(index)
            return -1
        distances = np.linalg.norm(xy - [position.x(), position.y()], axis=1)
        index = int(distances.argmin())
        return index if distances[index] < 25 else -1

    def mousePressEvent(self, event):  # noqa: N802
        self.last = self.press = event.position()
        self.dragged = False

    def mouseMoveEvent(self, event):  # noqa: N802
        if self.last is not None and event.buttons():
            delta = event.position() - self.last
            if (event.position() - self.press).manhattanLength() >= 4:
                self.dragged = True
            if event.buttons() & Qt.MouseButton.LeftButton:
                self.yaw += delta.x() * 0.009
                self.pitch += delta.y() * 0.009
            else:
                self.pan = self.pan[0] + delta.x(), self.pan[1] + delta.y()
            self.last = event.position()
            self.update()
        else:
            index = self._pick(event.position())
            text = self._label(index) if index >= 0 else ""
            self.setToolTip(text)
            self.hovered.emit(text)
            if text:
                QToolTip.showText(event.globalPosition().toPoint(), text, self)
            else:
                QToolTip.hideText()

    def leaveEvent(self, event):  # noqa: N802
        self.hovered.emit("")
        QToolTip.hideText()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        clicked = (
            self.last is not None and not self.dragged
            and (event.position() - self.press).manhattanLength() < 4
        )
        self.last = None
        if clicked:
            self.selected = self._pick(event.position())
            self.selection_changed.emit(self.selected)
            self.update()
            if event.button() == Qt.MouseButton.LeftButton and self.selected >= 0:
                self.specimen_clicked.emit(self.selected)

    def wheelEvent(self, event):  # noqa: N802
        self.zoom = min(15.0, max(0.15, self.zoom * 1.15 ** (event.angleDelta().y() / 120)))
        self.update()
        event.accept()


class Morphospace3D(QWidget):
    ready_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        reset = QPushButton("Reset view")
        self.canvas = MorphospaceCanvas()
        reset.clicked.connect(self.canvas.reset)
        self.specimens = QComboBox()
        self.specimens.setPlaceholderText("Select a specimen")
        self.specimens.setAccessibleName("Specimen")
        self.specimens.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.specimens.setMinimumContentsLength(12)
        self.specimens.currentTextChanged.connect(self.specimens.setToolTip)
        self.specimens.currentIndexChanged.connect(self._select)
        self.canvas.selection_changed.connect(self.specimens.setCurrentIndex)
        controls.addWidget(self.specimens, 1)
        controls.addWidget(QLabel("Mesh size"))
        size = QSlider(Qt.Orientation.Horizontal)
        size.setAccessibleName("Mesh size")
        size.setMaximumWidth(160)
        size.setToolTip(
            "Display size only. Meshes are centered on their saved scores; "
            "one common size scale preserves their relative dimensions."
        )
        size.setRange(1, 20)
        size.setValue(5)
        size.valueChanged.connect(self._size)
        controls.addWidget(size)
        controls.addWidget(reset)
        layout.addLayout(controls)
        self.messages = QStackedLayout()
        self.status = QLabel("Drag to rotate · Right-drag to pan · Scroll to zoom")
        self.status.setWordWrap(True)
        self.messages.addWidget(self.status)
        # An empty QLabel can change the stack height when the first score appears.
        self.hover_label = QLabel(" ")
        self.hover_label.setTextFormat(Qt.TextFormat.PlainText)
        self.hover_label.setWordWrap(True)
        self.hover_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.canvas.hovered.connect(self._hover)
        self.messages.addWidget(self.hover_label)
        layout.addLayout(self.messages)
        layout.addWidget(self.canvas, 1)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._poll)
        self.future = None
        self._images = None

    def _hover(self, text):
        self.messages.setCurrentWidget(self.hover_label if text else self.status)
        self.hover_label.setText(
            self.hover_label.fontMetrics().elidedText(
                text or " ", Qt.TextElideMode.ElideMiddle, self.hover_label.width()
            )
        )

    def _size(self, value):
        self.canvas.glyph_size = value / 100
        self.canvas.update()

    def _select(self, index):
        self.canvas.selected = index
        self.canvas.update()

    def load(self, path, labels, *, expected=None, scores=None, images=None):
        self.clear()
        self._images = images
        if not path.is_file():
            self.status.setText("Prepare this result's media again to add the 3D view.")
            return
        self.labels = labels
        self.future = _LOADERS.submit(load_geometry, path, expected, scores)
        self.status.setText("Loading 3D display meshes…")
        self.timer.start()

    def clear(self):
        self._hover("")
        self.timer.stop()
        if self.future is not None:
            self.future.cancel()
        self.future = None
        self.canvas.data = None
        self.canvas.glyph_images = []
        self.canvas.mesh_view_label = ""
        self._images = None
        self.specimens.clear()
        self.canvas.cache.clear()
        self.canvas.update()
        self.ready_changed.emit(False)

    def set_images(self, images):
        self._images = images
        self.canvas.set_images(images)

    def _poll(self):
        if self.future is None or not self.future.done():
            return
        self.timer.stop()
        future, self.future = self.future, None
        try:
            self.canvas.set_data(future.result(), self.labels)
            if self._images is not None:
                self.canvas.set_images(self._images)
            self.specimens.addItems(
                [
                    self.labels[i] if i < len(self.labels) else f"Mesh {i + 1}"
                    for i in range(len(self.canvas.data[0]))
                ]
            )
            self.status.setText("Drag to rotate · Right-drag to pan · Scroll to zoom")
        except (OSError, ValueError, KeyError) as error:
            self.canvas.data = None
            self.canvas.glyph_images = []
            self.canvas.update()
            self.status.setText(str(error))
        self.ready_changed.emit(self.canvas.data is not None)
