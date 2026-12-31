"""Interactive original-versus-reconstruction overlay for calibration QC."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QCheckBox, QSizePolicy, QVBoxLayout, QWidget

from diffeoforge.desktop.appearance import canvas_palette
from diffeoforge.desktop.display_proxy import DEFAULT_DISPLAY_FACES
from diffeoforge.desktop.landmark_3d_widget import camera_rotation
from diffeoforge.desktop.mesh_preview import MeshPreviewModel
from diffeoforge.desktop.pilot_detected_areas import DetectedArea, draw_detected_areas
from diffeoforge.desktop.surface_rendering import (
    SurfaceFrameCache,
    SurfaceLayer,
    SurfaceScene,
    draw_marker_label,
)


class CalibrationComparisonCanvas3D(QWidget):
    """Render an original mesh and its reconstruction in one shared 3D view."""

    fullResolutionReadyChanged = Signal()
    originalDetailRequested = Signal()
    cameraChanged = Signal(object)

    def __init__(
        self, parent: QWidget | None = None, *, show_inspection_hints: bool = True,
        fit_review_viewport: bool = False, compact_preview: bool = False,
        transparent_background: bool = False,
    ) -> None:
        super().__init__(parent)
        self._show_inspection_hints = show_inspection_hints
        self._fit_review_viewport = fit_review_viewport
        self._compact_preview = compact_preview
        self._transparent_background = transparent_background or compact_preview
        self._home_view_size: tuple[float, float] | None = None
        self._original: MeshPreviewModel | None = None
        self._reconstruction: MeshPreviewModel | None = None
        self._original_vertices = np.empty((0, 3), dtype=np.float64)
        self._original_triangles = np.empty((0, 3), dtype=np.int64)
        self._reconstruction_vertices = np.empty((0, 3), dtype=np.float64)
        self._reconstruction_triangles = np.empty((0, 3), dtype=np.int64)
        self._original_edges = np.empty((0, 2), dtype=np.int64)
        self._frames = SurfaceFrameCache(self)
        self._frames.changed.connect(self.update)
        self._presented_key: tuple | None = None
        self._inspection_markers: dict[str, tuple[float, float, float]] = {}
        self._marker_colors: dict[str, str] = {}
        self._detected_areas: tuple[DetectedArea, ...] = ()
        self._control_points: np.ndarray | None = None
        self._wheel_timer = QTimer(self)
        self._wheel_timer.setSingleShot(True)
        self._wheel_timer.setInterval(160)
        self._wheel_timer.timeout.connect(self._settle_wheel)
        self._center = np.zeros(3, dtype=np.float64)
        self._scale = 1.0
        self._yaw = -0.55
        self._pitch = 0.30
        self._base_orientation: tuple | None = None
        self._zoom = 1.0
        self._pan = (0.0, 0.0)
        self._show_original = True
        self._show_reconstruction = True
        self._original_wireframe = True
        self._last_position: QPointF | None = None
        self._drag_button: Qt.MouseButton | None = None
        self._interacting = False
        self._linked_navigation = False
        self.original_detail = QCheckBox("Load original detail (optional, slower)", self)
        self.original_detail.setObjectName("comparisonOriginalDetail")
        self.original_detail.setEnabled(False)
        self.original_detail.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        controls = QVBoxLayout(self)
        controls.setContentsMargins(12, 38, 0, 0)
        controls.addWidget(self.original_detail, alignment=Qt.AlignmentFlag.AlignLeft)
        controls.addStretch()
        self.original_detail.setToolTip(
            "You can approve or reject the displayed preview. Load original detail "
            "only when you need to inspect features that simplification may hide."
        )
        self.original_detail.toggled.connect(self._resolution_changed)
        self.setMinimumHeight(420)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setObjectName("calibrationComparisonCanvas3D")
        self.setAccessibleName(
            "Interactive overlay of original pilot mesh and Deformetrica reconstruction"
        )

    @property
    def original_model(self) -> MeshPreviewModel | None:
        return self._original

    @property
    def reconstruction_model(self) -> MeshPreviewModel | None:
        return self._reconstruction

    def set_models(
        self,
        original: MeshPreviewModel,
        reconstruction: MeshPreviewModel,
        *,
        keep_viewport: bool = False,
    ) -> None:
        """Bind both immutable meshes to a shared camera and viewport."""

        retain_frame = keep_viewport and original is self._original
        self._original = original
        self._reconstruction = reconstruction
        self._inspection_markers.clear()
        self._detected_areas = ()
        self._control_points = None
        if not retain_frame:
            self._frames.clear()
        self._presented_key = None
        self.original_detail.setChecked(False)
        self.original_detail.setEnabled(True)
        self._original_vertices = np.asarray(original.vertices, dtype=np.float64)
        self._original_triangles = np.asarray(original.triangles, dtype=np.int64)
        self._reconstruction_vertices = np.asarray(
            reconstruction.vertices,
            dtype=np.float64,
        )
        self._reconstruction_triangles = np.asarray(
            reconstruction.triangles,
            dtype=np.int64,
        )
        self._original_edges = np.asarray(original.edges, dtype=np.int64)
        if not retain_frame:
            combined = np.vstack((self._original_vertices, self._reconstruction_vertices))
            minimum = np.min(combined, axis=0)
            maximum = np.max(combined, axis=0)
            self._center = (minimum + maximum) / 2.0
            self._scale = float(np.max(maximum - minimum))
            if not math.isfinite(self._scale) or self._scale <= 0:
                raise ValueError("Comparison meshes must have positive finite extent")
            self._set_home_view_size(maximum - minimum)
        self.update()

    def set_inspection_markers(self, markers: dict[str, tuple[float, float, float]], *,
                               colors: dict[str, str] | None = None) -> None:
        """Show measured positions in the shared camera without changing either layer."""
        self._inspection_markers = dict(markers)
        self._marker_colors = dict(colors or {})
        self.update()

    def set_detected_areas(self, areas: tuple[DetectedArea, ...]) -> None:
        """Show brush footprints without changing scene geometry or review readiness."""
        self._detected_areas = tuple(areas)
        self.update()

    def set_control_points(self, points: np.ndarray | None) -> None:
        """Show the fitted snapshot's control points, independent of mesh rendering."""
        self._control_points = points
        self.update()

    def clear(self) -> None:
        """Release the previous pair immediately; it cannot stand in for a new case."""
        self._original = self._reconstruction = None
        self._inspection_markers.clear()
        self._detected_areas = ()
        self._marker_colors.clear()
        self.original_detail.setEnabled(False)
        self._original_vertices = np.empty((0, 3), dtype=np.float64)
        self._original_triangles = np.empty((0, 3), dtype=np.int64)
        self._reconstruction_vertices = np.empty((0, 3), dtype=np.float64)
        self._reconstruction_triangles = np.empty((0, 3), dtype=np.int64)
        self._original_edges = np.empty((0, 2), dtype=np.int64)
        self._control_points = None
        self._frames.clear()
        self._presented_key = None
        self.update()

    def _frame_key(self) -> tuple:
        return (
            id(self._original),
            id(self._reconstruction),
            self.width(),
            self.height(),
            self._yaw,
            self._pitch,
            self._base_orientation,
            self._zoom,
            self._pan,
            self._show_original,
            self._show_reconstruction,
            self._original_wireframe,
            self.original_detail.isChecked(),
            self._interacting or self._wheel_timer.isActive() or self._linked_navigation,
        )

    @property
    def comparison_ready(self) -> bool:
        key = self._frame_key()
        return bool(
            self._original is not None
            and self._reconstruction is not None
            and self._show_original
            and self._show_reconstruction
            and not key[-1]
            and self._presented_key == key
            and self._frames.ready(key)
        )

    @property
    def full_resolution_ready(self) -> bool:
        key = self._frame_key()
        return bool(
            self._original is not None
            and self._show_original
            and self._reconstruction is not None
            and not self._original.geometry_is_proxy
            and not self._reconstruction.geometry_is_proxy
            and (
                self.original_detail.isChecked()
                or max(self._original.triangle_count, self._reconstruction.triangle_count)
                <= DEFAULT_DISPLAY_FACES
            )
            and self._show_reconstruction
            and not key[-1]
            and self._presented_key == key
            and self._frames.ready(key)
        )

    def _resolution_changed(self, _checked: bool) -> None:
        if (
            _checked
            and self._original is not None
            and (self._original.geometry_is_proxy or self._reconstruction.geometry_is_proxy)
        ):
            self.originalDetailRequested.emit()
        self._frames.clear()
        self._presented_key = None
        self.fullResolutionReadyChanged.emit()
        self.update()

    def _settle_wheel(self) -> None:
        self._emit_camera()
        self.update()

    def camera_state(self) -> tuple:
        state = (
            self._yaw,
            self._pitch,
            self._zoom,
            self._pan,
            self._interacting or self._wheel_timer.isActive(),
        )
        return state if self._base_orientation is None else (*state, self._base_orientation)

    def _emit_camera(self) -> None:
        self.cameraChanged.emit(self.camera_state())

    def set_linked_camera(self, state: tuple) -> None:
        self._yaw, self._pitch, self._zoom, self._pan, self._linked_navigation = state[:5]
        self._base_orientation = state[5] if len(state) > 5 else None
        self.update()

    def set_comparison_extent(
        self, center: np.ndarray, scale: float, *, bounds_size: np.ndarray | None = None,
        projected_span: tuple[float, float] | None = None,
    ) -> None:
        center = np.asarray(center, dtype=np.float64)
        if (
            center.shape != (3,)
            or not np.isfinite(center).all()
            or not math.isfinite(scale)
            or scale <= 0
        ):
            raise ValueError("Comparison extent must be finite and positive")
        self._center, self._scale = center.copy(), float(scale)
        if bounds_size is not None:
            self._set_home_view_size(bounds_size)
        if projected_span is not None:
            self._home_view_size = projected_span
        self._frames.clear()
        self._presented_key = None
        self.update()

    def set_show_original(self, visible: bool) -> None:
        self._show_original = bool(visible)
        self.update()

    def set_show_reconstruction(self, visible: bool) -> None:
        self._show_reconstruction = bool(visible)
        self.update()

    def set_original_wireframe(self, wireframe: bool) -> None:
        self._original_wireframe = bool(wireframe)
        self.update()

    def reset_view(self) -> None:
        self._yaw = -0.55
        self._pitch = 0.30
        self._base_orientation = None
        self._zoom = 1.0
        self._pan = (0.0, 0.0)
        self._emit_camera()
        self.update()

    def set_view_preset(self, preset: str) -> None:
        """Apply the same named orthographic orientations used by result viewers."""

        orientations = {
            "three-quarter": (-0.55, 0.30),
            "front": (0.0, 0.0),
            "back": (math.pi, 0.0),
            "left": (-math.pi / 2.0, 0.0),
            "right": (math.pi / 2.0, 0.0),
            "top": (0.0, -math.pi / 2.0),
            "bottom": (0.0, math.pi / 2.0),
        }
        if preset not in orientations:
            raise ValueError(f"Unknown comparison view preset: {preset!r}")
        self._yaw, self._pitch = orientations[preset]
        self._base_orientation = None
        self._zoom = 1.0
        self._pan = (0.0, 0.0)
        self._emit_camera()
        self.update()

    def set_base_orientation(self, orientation: tuple) -> None:
        """Set a verified camera basis, with subsequent drags in its camera frame."""
        self._base_orientation = orientation
        self._yaw = self._pitch = 0.0
        self._zoom = 1.0
        self._pan = (0.0, 0.0)
        self._emit_camera()
        self.update()

    def view_rotation(self) -> np.ndarray:
        rotation = camera_rotation(self._yaw, self._pitch)
        return rotation if self._base_orientation is None else rotation @ self._base_orientation

    def _set_home_view_size(self, bounds_size: np.ndarray) -> None:
        if self._fit_review_viewport:
            # Project the shared bounding box at the initial three-quarter view once.
            # Using that same frame at every angle preserves the user's zoom while rotating.
            span = np.abs(camera_rotation(-0.55, 0.30)[:2]) @ bounds_size / self._scale
            self._home_view_size = (float(span[0]), float(span[1]))

    def _display_zoom(self) -> float:
        if self._home_view_size is None:
            return self._zoom
        x, y = self._home_view_size
        # Atlas tiles have no in-canvas labels or detail controls to clear.
        pad_x, pad_y = (10, 10) if self._compact_preview else (24, 56)
        fit = min(max(1, self.width() - pad_x) / max(x, 1e-12),
                  max(1, self.height() - pad_y) / max(y, 1e-12))
        return self._zoom * fit / max(1, min(self.width(), self.height()) - 72)

    def _projection_factor(self) -> float:
        viewport = max(1.0, min(float(self.width()), float(self.height())) - 72.0)
        return 0.9 * viewport * self._display_zoom()

    def _project(self, vertices: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        rotation = self.view_rotation()
        camera = ((vertices - self._center) / self._scale) @ rotation.T
        factor = self._projection_factor()
        screen = np.empty((vertices.shape[0], 2), dtype=np.float64)
        screen[:, 0] = self.width() / 2.0 + self._pan[0] + camera[:, 0] * factor
        screen[:, 1] = self.height() / 2.0 + self._pan[1] - camera[:, 1] * factor
        return camera, screen

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() not in {
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.RightButton,
        }:
            super().mousePressEvent(event)
            return
        self._last_position = event.position()
        self._drag_button = event.button()
        self._interacting = True
        self._emit_camera()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._last_position is None or self._drag_button is None:
            super().mouseMoveEvent(event)
            return
        delta = event.position() - self._last_position
        self._last_position = event.position()
        if self._drag_button == Qt.MouseButton.LeftButton:
            self._yaw += delta.x() * 0.009
            self._pitch += delta.y() * 0.009
        else:
            self._pan = (self._pan[0] + delta.x(), self._pan[1] + delta.y())
        self._emit_camera()
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != self._drag_button:
            super().mouseReleaseEvent(event)
            return
        self._last_position = None
        self._drag_button = None
        self._interacting = False
        self._emit_camera()
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()
        event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta:
            self._zoom = min(8.0, max(0.25, self._zoom * math.exp(delta / 900.0)))
            self._wheel_timer.start()
            self._emit_camera()
            self.update()
            event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset_view()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        palette = canvas_palette(self)
        # The cached surface already has alpha. Let Qt supply the actual
        # parent background under atlas meshes, including after a theme change.
        if not self._transparent_background:
            painter.fillRect(self.rect(), palette.base())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._original is None or self._reconstruction is None:
            painter.setPen(palette.text().color())
            painter.drawText(
                self.rect().adjusted(20, 20, -20, -20),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Choose a comparison to load both meshes.",
            )
            painter.end()
            return
        key = self._frame_key()
        layers = []
        original_vertices = self._original_vertices
        original_indices = (
            self._original_edges if self._original_wireframe else self._original_triangles
        )
        reconstruction_vertices, reconstruction_triangles = (
            self._reconstruction_vertices,
            self._reconstruction_triangles,
        )
        if not self.original_detail.isChecked():
            original_proxy = self._original.display_proxy
            reconstruction_proxy = self._reconstruction.display_proxy
            if original_proxy is not None:
                original_vertices = original_proxy.vertices
                original_indices = (
                    original_proxy.edges if self._original_wireframe else original_proxy.triangles
                )
            elif self._original.triangle_count > DEFAULT_DISPLAY_FACES:
                original_vertices = np.empty((0, 3))
                original_indices = np.empty(
                    (0, 2 if self._original_wireframe else 3), dtype=np.int64
                )
            if reconstruction_proxy is not None:
                reconstruction_vertices, reconstruction_triangles = (
                    reconstruction_proxy.vertices,
                    reconstruction_proxy.triangles,
                )
            elif self._reconstruction.triangle_count > DEFAULT_DISPLAY_FACES:
                reconstruction_vertices = np.empty((0, 3))
                reconstruction_triangles = np.empty((0, 3), dtype=np.int64)
        if self._show_reconstruction:
            layers.append(
                SurfaceLayer(
                    reconstruction_vertices, reconstruction_triangles,
                    color=(34, 132, 204, 255) if self._compact_preview else (17, 94, 163, 255),
                    directional_shading=self._compact_preview,
                )
            )
        if self._show_original:
            # Dense wireframes can completely cover a small reconstruction.
            small = self._compact_preview and min(self.width(), self.height()) < 300
            layers.append(
                SurfaceLayer(
                    original_vertices,
                    original_indices,
                    wireframe=self._original_wireframe,
                    color=(193, 87, 42, 150 if self._original_wireframe else 255),
                    wire_width=0.48 if small else 1.05,
                )
            )
        scene = SurfaceScene(
            self.width(),
            self.height(),
            self._center,
            self._scale,
            self.view_rotation(),
            self._display_zoom(),
            self._pan,
            tuple(layers),
            navigation=key[-1],
            # Keep the settled geometry reusable when the appearance changes.
            background="transparent",
        )
        image = self._frames.request(key, scene)
        if image is not None:
            painter.drawImage(0, 0, image)
            if self._control_points is not None and self._frames.ready(key):
                _, positions = self._project(self._control_points)
                points = QPolygonF([QPointF(float(x), float(y)) for x, y in positions])
                # A light border keeps points legible on both surfaces.
                pen = QPen(QColor("#ffffff"))
                pen.setWidth(6)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawPoints(points)
                pen.setWidth(4)
                pen.setColor(QColor("#9f2d73"))
                painter.setPen(pen)
                painter.drawPoints(points)
            if (self._detected_areas and self._show_original and self._frames.ready(key)
                    and not scene.navigation):
                _, centers = self._project(np.asarray([a.center for a in self._detected_areas]))
                pixels = self._projection_factor() / self._scale
                radii = [area.radius * pixels for area in self._detected_areas]
                draw_detected_areas(painter, centers, radii)
            if self._inspection_markers:
                _, positions = self._project(np.asarray(tuple(self._inspection_markers.values())))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for label, (x, y) in zip(self._inspection_markers, positions, strict=True):
                    painter.setPen(QPen(QColor("white"), 5))
                    painter.drawEllipse(QPointF(x, y), 8, 8)
                    painter.setPen(QPen(QColor(self._marker_colors.get(label, "#aa1551")), 2))
                    painter.drawEllipse(QPointF(x, y), 8, 8)
                    draw_marker_label(painter, QPointF(x, y), label, palette)
        has_geometry = bool(layers) and all(
            len(layer.vertices) and len(layer.indices) for layer in layers
        )
        presented = (
            key if self._frames.ready(key) and not scene.navigation and has_geometry else None
        )
        if presented != self._presented_key:
            self._presented_key = presented
            self.fullResolutionReadyChanged.emit()
        if presented is None and self._transparent_background:
            if self._frames.error or not has_geometry or image is None:
                painter.setPen(palette.text().color())
                message = "Rendering…" if has_geometry else "Preview unavailable."
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                                 self._frames.error or message)
        elif presented is None:
            painter.fillRect(0, 0, self.width(), 34, palette.alternateBase())
            painter.setPen(palette.text().color())
            if scene.navigation:
                message = (
                    "Navigation preview — QC decisions are disabled during movement."
                    if self._show_inspection_hints else "Navigation preview."
                )
            elif not has_geometry:
                message = (
                    "Preview unavailable — retry or load optional full detail."
                    if self._show_inspection_hints else "Preview unavailable."
                )
            else:
                message = "Rendering selected display resolution in background…"
            painter.drawText(12, 23, self._frames.error or message)
        elif self._show_inspection_hints and not (
            self._show_original and self._show_reconstruction
        ):
            painter.setPen(palette.text().color())
            painter.drawText(12, 23, "Show both layers before confirming the QC inspection.")
        elif self._show_inspection_hints and not self.full_resolution_ready:
            painter.setPen(palette.text().color())
            size = f"{len(reconstruction_triangles):,} faces"
            hint = (f"Preview · {size}" if self._fit_review_viewport else
                    f"Display proxies: reconstruction {size}. "
                    "Preview ready — you can assess this fit. Full detail is optional.")
            painter.drawText(
                12,
                23,
                self._original.display_proxy_error
                or self._reconstruction.display_proxy_error
                or hint,
            )
        painter.end()
