"""Read-only specimen rows from the current, bound pilot plan."""

from functools import partial
from pathlib import Path
from threading import Event

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem

from diffeoforge.desktop.landmark_3d_widget import camera_rotation
from diffeoforge.desktop.mesh_preview import MeshPreviewError, load_mesh_preview
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.desktop.surface_rendering import SurfaceLayer, SurfaceScene, render_surface_scene
from diffeoforge.reference_calibration import ReferenceCalibrationPlan


def _thumbnail(roots: tuple[Path, ...], filename: str, digest: str, cancelled: Event):
    """Render a small display proxy only after checking the exact planned surface."""
    for root in roots:
        if cancelled.is_set():
            return None
        path = root / filename
        try:
            if not path.is_file():
                continue
            mesh = load_mesh_preview(path, triangle_budget=600)
        except (OSError, ValueError, MeshPreviewError):
            continue
        if mesh.sha256 != digest or cancelled.is_set():
            continue
        points = np.asarray(mesh.vertices)
        rotation = camera_rotation(-0.55, 0.30)
        rotated = points @ rotation.T
        extent = np.ptp(rotated, axis=0)
        scale = max(float(extent[0]) / 1.65, float(extent[1]), 1e-12)
        center = ((rotated.min(axis=0) + rotated.max(axis=0)) / 2) @ rotation
        layer = SurfaceLayer(points, np.asarray(mesh.triangles), color=(132, 155, 177, 255))
        scene = SurfaceScene(
            96, 56, center, scale, rotation, 1, (0, 0), (layer,), margin=4,
            background="transparent",
        )
        return render_surface_scene(scene, cancelled)
    return None


class PilotSpecimenList(QTreeWidget):
    def __init__(self) -> None:
        super().__init__()
        self._fingerprint = None
        self._roots = ()
        self._attempted = set()
        self._pending = None
        self._cancel = Event()
        self.loader = PreviewMeshLoader(self)
        self.loader.loaded.connect(self._receive)
        self.loader.failed.connect(lambda key, _error: self._receive(key, None))
        self._schedule = QTimer(self)
        self._schedule.setSingleShot(True)
        self._schedule.timeout.connect(self._next_visible)
        self.setIconSize(QSize(48, 28))
        self.setAccessibleName("Selected pilot specimens")
        self.setColumnCount(2)
        self.setHeaderLabels(["Specimen", "Selection"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.hide()

    def show_plan(self, plan: ReferenceCalibrationPlan | None, roots=()) -> None:
        roots = tuple(dict.fromkeys(Path(root) for root in roots if root))
        key = (plan.fingerprint, roots) if plan else None
        if self._fingerprint == key:
            return
        self._fingerprint = key
        self._stop_loading()
        self._roots = roots
        self._attempted.clear()
        self.clear()
        self.setVisible(plan is not None)
        if not plan:
            return
        for subject in plan.selected_pilot_subjects:
            role = subject.selection_role.replace("_", " ")
            row = QTreeWidgetItem([subject.filename, role])
            row.setToolTip(0, subject.filename)
            row.setData(0, Qt.ItemDataRole.UserRole, subject.filename)
            row.setData(1, Qt.ItemDataRole.UserRole, subject.sha256)
            row.setSizeHint(0, QSize(80, 31))
            self.addTopLevelItem(row)
        height = self.header().sizeHint().height() + 2 * self.frameWidth()
        self.setFixedHeight(
            height + min(6, self.topLevelItemCount()) * max(22, self.sizeHintForRow(0))
        )
        self._schedule.start(0)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._pending is None:
            self._schedule.start(0)

    def hideEvent(self, event):
        self._stop_loading()
        super().hideEvent(event)

    def _stop_loading(self):
        self._schedule.stop()
        self._cancel.set()
        self.loader.cancel()
        self._pending = None

    def _next_visible(self):
        if self._pending is not None or not self._roots or not self.isVisible():
            return
        region = self.viewport().visibleRegion()
        for i in range(self.topLevelItemCount()):
            item = self.topLevelItem(i)
            if i in self._attempted or not region.intersects(self.visualItemRect(item)):
                continue
            filename = item.data(0, Qt.ItemDataRole.UserRole)
            digest = item.data(1, Qt.ItemDataRole.UserRole)
            if Path(filename).name != filename or not digest:
                continue
            self._pending = self._fingerprint, i
            self._cancel = Event()
            self.loader.request_operation(
                self._pending, partial(_thumbnail, self._roots, filename, digest, self._cancel)
            )
            break

    def _receive(self, key, image):
        if key != self._pending:
            return
        self._pending = None
        index = key[1]
        self._attempted.add(index)
        if image is not None and not image.isNull():
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(2)
            self.topLevelItem(index).setIcon(0, QIcon(pixmap))
        self._schedule.start(0)
