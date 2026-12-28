"""Display fixed-state shooting endpoints on a single shared material grid."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.calibration_comparison_widget import CalibrationComparisonCanvas3D
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.time_resolution_preview import Endpoint, ResolutionSample


@dataclass(frozen=True, eq=False)
class _Sampling:
    points: int
    topology: bytes
    indices: np.ndarray
    faces: np.ndarray
    edges: np.ndarray


def _load(root, endpoint: Endpoint, sampling: _Sampling | None):
    from diffeoforge.pilot_live_frames import (
        _MESH_LIMIT,
        _bounded_file,
        _model,
        _reduced_geometry,
    )

    path = endpoint.path
    if not path.is_relative_to(root) or Endpoint.capture(path) != endpoint:
        raise ValueError("The fixed endpoint changed")
    raw = _bounded_file(path, min(_MESH_LIMIT, endpoint.identity[2]))
    source_sha = hashlib.sha256(raw).hexdigest()
    if endpoint.verified_sha256 is not None and endpoint.verified_sha256 != source_sha:
        raise ValueError("The saved endpoint differs from the verified receipt")
    vertices, triangles = _endpoint_arrays(path, raw)
    if Endpoint.capture(path) != endpoint:
        raise ValueError("The fixed endpoint changed while reading")
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.ascontiguousarray(triangles, dtype=np.int64)
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or not np.isfinite(vertices).all()
            or faces.ndim != 2 or faces.shape[1] != 3 or not len(faces)
            or faces.min() < 0 or faces.max() >= len(vertices)):
        raise ValueError("Invalid endpoint geometry")
    digest = hashlib.sha256(faces).digest()
    if sampling is None:
        sampling = _Sampling(len(vertices), digest, *_reduced_geometry(vertices, faces))
    elif sampling.points != len(vertices) or sampling.topology != digest:
        raise ValueError("Incompatible endpoint topology")
    points = vertices[sampling.indices]
    if not 0 < np.ptp(points, axis=0).max() < np.inf:
        raise ValueError("Invalid endpoint extent")
    return sampling, _model(path, source_sha, points, sampling.faces, sampling.edges, len(faces))


def _endpoint_arrays(path, raw):
    """Vectorise the fixed-shooting writer's ASCII VTK 5.1 output off the UI thread."""
    from diffeoforge.pilot_live_frames import _geometry

    if not raw.startswith(b"# vtk DataFile Version 5.1"):
        return _geometry(path, raw)
    points = re.search(rb"(?m)^POINTS (\d+) double\r?\n", raw)
    faces = re.search(rb"(?m)^POLYGONS (\d+) (\d+)\r?\nOFFSETS vtktypeint64\r?\n", raw)
    cells = re.search(rb"(?m)^CONNECTIVITY vtktypeint64\r?\n", raw)
    if not (points and faces and cells and points.end() < faces.start() < cells.start()):
        return _geometry(path, raw)
    xyz = np.fromstring(raw[points.end():faces.start()].decode("ascii"), sep=" ")
    offsets = np.fromstring(raw[faces.end():cells.start()].decode("ascii"), dtype=np.int64, sep=" ")
    ids = np.fromstring(raw[cells.end():].decode("ascii"), dtype=np.int64, sep=" ")
    if (len(xyz) != 3 * int(points[1]) or len(offsets) != int(faces[1])
            or len(ids) != int(faces[2]) or len(offsets) < 2
            or offsets[0] != 0 or offsets[-1] != len(ids) or not np.all(np.diff(offsets) == 3)):
        raise ValueError("Invalid fixed endpoint connectivity")
    return xyz.reshape(-1, 3), ids.reshape(-1, 3)


class TimeResolutionPreview(QFrame):
    """Three fixed grids, one specimen. New notices never invalidate earlier completed views."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._sample = None
        self._loading = False
        self._models = []
        self._sampling = None
        self._loader = PreviewMeshLoader(self)
        self._loader.loaded.connect(self._loaded)
        self._loader.failed.connect(self._failed)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._next)

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        self.toggle = QCheckBox("Live preview")
        self.toggle.setChecked(True)
        self.toggle.toggled.connect(self._refresh)
        header.addWidget(self.toggle)
        self.specimen = QComboBox()
        self.specimen.setAccessibleName("Specimen for time resolution comparison")
        self.specimen.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.specimen.setMinimumContentsLength(8)
        self.specimen.currentIndexChanged.connect(self._refresh)
        header.addWidget(self.specimen, 1)
        self.overlay = QCheckBox("Overlay first grid")
        self.overlay.setToolTip("Show the first grid in orange over the finer grids.")
        self.overlay.toggled.connect(self._update_overlay)
        header.addWidget(self.overlay)
        layout.addLayout(header)

        self.views = QWidget()
        grid = QGridLayout(self.views)
        grid.setContentsMargins(0, 0, 0, 0)
        self.captions, self.canvases, self.placeholders = [], [], []
        for column in range(3):
            caption = QLabel()
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(caption, 0, column)
            self.captions.append(caption)
            placeholder = QLabel()
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.setMinimumHeight(190)
            grid.addWidget(placeholder, 1, column)
            self.placeholders.append(placeholder)
            canvas = CalibrationComparisonCanvas3D(show_inspection_hints=False)
            canvas.original_detail.hide()
            canvas.setMinimumHeight(190)
            canvas.set_show_original(False)
            canvas.hide()
            grid.addWidget(canvas, 1, column)
            self.canvases.append(canvas)
            grid.setColumnStretch(column, 1)
        for canvas in self.canvases:
            for other in self.canvases:
                if canvas is not other:
                    canvas.cameraChanged.connect(other.set_linked_camera)
        grid.addWidget(QLabel("Same saved fit · linked views · display only"), 2, 0, 1, 3)
        layout.addWidget(self.views)
        self.hide()

    def present(self, sample: ResolutionSample):
        old = self._sample
        if old is not None and (
            old.root, old.candidate_id, old.counts, old.labels
        ) == (sample.root, sample.candidate_id, sample.counts, sample.labels):
            if len(sample.endpoints) <= len(old.endpoints):
                return
            if sample.endpoints[:len(old.endpoints)] == old.endpoints:
                self._sample = sample
                self._next()
                return
        self._sample = sample
        with QSignalBlocker(self.specimen):
            self.specimen.clear()
            self.specimen.addItems(sample.labels)
        for i, count in enumerate(sample.counts):
            self.captions[i].setText(f"{count} time points")
            self.canvases[i].setAccessibleName(f"Saved fit evaluated at {count} time points")
        self.show()
        self._refresh()

    def retain_for(self, root, candidate_id):
        if self._sample is not None and (
            self._sample.root != root or self._sample.candidate_id != candidate_id
        ):
            self.clear()

    def _reset(self):
        self._timer.stop()
        self._loader.cancel()
        self._loading = False
        self._models.clear()
        self._sampling = None
        for canvas, placeholder in zip(self.canvases, self.placeholders, strict=True):
            canvas.clear()
            canvas.hide()
            placeholder.setText("Waiting for grid")
            placeholder.show()

    def clear(self):
        self._sample = None
        self.hide()
        self._reset()

    def _refresh(self):
        self._reset()
        enabled = self.toggle.isChecked()
        self.views.setVisible(enabled)
        self.specimen.setEnabled(enabled)
        self.overlay.setEnabled(False)
        if enabled:
            self._timer.start(80)  # Collapse rapid specimen changes into one load.

    def _next(self):
        sample = self._sample
        pos = len(self._models)
        self._timer.stop()
        if (sample is None or self._loading or not self.toggle.isChecked()
                or pos >= len(sample.endpoints)):
            return
        if not self.isVisible() or self.window().isMinimized() or self.visibleRegion().isEmpty():
            self._timer.start(500)
            return
        endpoint = sample.endpoints[pos][self.specimen.currentIndex()]
        sampling = self._sampling
        self._loading = True
        self.placeholders[pos].setText("Loading…")
        self._loader.request_operation(pos, lambda: _load(sample.root, endpoint, sampling))

    def _failed(self, pos, _message):
        self._loading = False
        for placeholder in self.placeholders[pos:]:
            placeholder.setText("Preview unavailable")

    def _loaded(self, pos, result):
        self._loading = False
        self._sampling, model = result
        self._models.append(model)
        canvas = self.canvases[pos]
        canvas.set_models(self._models[0], model)
        self.placeholders[pos].hide()
        canvas.show()
        # Use the first grid's extent throughout. New grids cannot move the camera
        # or trigger another render of a previously settled view.
        low, high = np.asarray(self._models[0].bounds).reshape(3, 2).T
        canvas.set_comparison_extent((high + low) / 2, (high - low).max())
        canvas.set_show_original(bool(pos) and self.overlay.isChecked())
        self.overlay.setEnabled(pos > 0)
        self._next()

    def _update_overlay(self):
        for canvas in self.canvases[1:]:
            canvas.set_show_original(self.overlay.isChecked())
