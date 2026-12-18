"""Read-only stage comparison of the same specimen against its approved anatomy."""

from threading import Event

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.calibration_comparison_widget import CalibrationComparisonCanvas3D
from diffeoforge.desktop.notifications import notify
from diffeoforge.desktop.pilot_preview import load_pilot_preview
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.desktop.reference_calibration_dialog import _FullscreenPilotDialog

_METRICS = {
    "p95": "Whole surface · P95",
    "p99": "Whole surface · P99",
    "original_to_fit_p95": "Original → fit · P95",
    "original_to_fit_p99": "Original → fit · P99",
    "fit_to_original_p95": "Fit → original · P95",
    "fit_to_original_p99": "Fit → original · P99",
    "fixed_material_p95": "Fixed area movement · P95",
    "fixed_material_max": "Fixed area movement · maximum",
}
_CHANGES = {
    "worse": "Farther",
    "better": "Closer",
    "unclear": "No resolved difference",
    "unavailable": "Unavailable",
}


def _interval(values):
    if values is None:
        return "Unavailable"
    low, high = values
    first, last = f"{low:.3g}", f"{high:.3g}"
    return f"{first}%" if first == last else f"{first}–{last}%"


def _verified_previews(surfaces, cancelled):
    result = []
    for surface in surfaces:
        if cancelled():
            raise InterruptedError("Anatomy comparison cancelled.")
        if surface.path.is_symlink() or not surface.sha256:
            raise ValueError("A regular source-bound mesh is required")
        mesh = load_pilot_preview(surface.path)
        if mesh.sha256 != surface.sha256:
            raise ValueError("The saved surface changed. Reopen the stage comparison.")
        result.append(mesh)
    return tuple(result)


def _latest_comparison(surfaces):
    return next(
        (s.key for s in reversed(surfaces.stages) if s.surface and s.key != "approved"), None
    )


def _first_loss(report):
    """Open the earliest measured regression, giving recorded areas visual priority."""
    for stage in report.stages:
        if not stage.surface or stage.key == "approved":
            continue
        losses = [r for r in report.rows if r.stage_key == stage.key and r.change == "worse"]
        if losses:
            row = max(losses, key=lambda r: (r.area is not None, r.observed[0] - r.approved[1]))
            return stage.key, row.area
    return _latest_comparison(report), None


class AnatomyRetentionDialog(_FullscreenPilotDialog):
    _progress = Signal(str, object)

    def __init__(self, parent, target, prepare):
        super().__init__(parent)
        self.setWindowTitle("Trace approved anatomy across stages")
        self.setProperty("processRecordingPilotReview", True)
        self.resize(1150, 795)
        self.setMinimumSize(500, 420)
        self.report = None
        self._surfaces = None
        self._interacted = False
        self._measuring = True
        self._loading = False
        self.models = ()
        self._cancel = Event()
        self._preview_cancel = Event()
        self._progress.connect(self._progressed)
        self.loader = PreviewMeshLoader(self)
        self.previews = PreviewMeshLoader(self)
        for loader in (self.loader, self.previews):
            loader.loaded.connect(self._loaded)
            loader.failed.connect(self._failed)
        self.finished.connect(self._stop)
        layout = QVBoxLayout(self)
        self.title = QLabel(target)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.setObjectName("heading")
        layout.addWidget(self.title)
        self.summary = QLabel("Verifying the saved stages…")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress.setAccessibleName("Preparing anatomy comparison")
        layout.addWidget(self.progress)
        self._show_activity()
        controls = QHBoxLayout()
        self.stage = QComboBox()
        self.stage.setAccessibleName("Comparison stage")
        self.stage.currentIndexChanged.connect(self._select_stage)
        self.area = QComboBox()
        self.area.setAccessibleName("Focus on a saved area")
        self.area.currentIndexChanged.connect(self._select_area)
        for combo in (self.stage, self.area):
            combo.setEnabled(False)
            combo.setPlaceholderText("Loading…")
        controls.addWidget(QLabel("Stage"))
        controls.addWidget(self.stage, 1)
        controls.addWidget(QLabel("Area"))
        controls.addWidget(self.area, 1)
        layout.addLayout(controls)
        self.stage_note = QLabel()
        self.stage_note.setWordWrap(True)
        layout.addWidget(self.stage_note)
        self.canvases = tuple(
            CalibrationComparisonCanvas3D(self, show_inspection_hints=False) for _ in range(2)
        )
        self.current_label = QLabel("Selected stage")
        views = QHBoxLayout()
        for label, canvas in zip(
            (QLabel("Approved individual fit"), self.current_label), self.canvases, strict=True
        ):
            column = QVBoxLayout()
            column.addWidget(label)
            canvas.original_detail.hide()
            canvas.setMinimumSize(120, 110)
            column.addWidget(canvas, 1)
            views.addLayout(column, 1)
        self.viewport = QStackedWidget()
        self.placeholder = QLabel("Checking the saved surfaces…")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.viewport.addWidget(self.placeholder)
        panels = QWidget()
        panels.setLayout(views)
        self.viewport.addWidget(panels)
        layout.addWidget(self.viewport, 1)
        left, right = self.canvases
        left.cameraChanged.connect(right.set_linked_camera)
        right.cameraChanged.connect(left.set_linked_camera)
        for canvas in self.canvases:
            canvas.cameraChanged.connect(self._camera_changed)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ("Distance", "Approved fit", "Selected stage", "Change")
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setMaximumHeight(170)
        self.table.hide()
        layout.addWidget(self.table)
        legend = QLabel(
            "Orange shows the original specimen, blue the reconstruction. "
            "Distances are percentages of the original diagonal. Ranges show the two samples."
        )
        legend.setWordWrap(True)
        layout.addWidget(legend)
        footer = QHBoxLayout()
        footer.addWidget(self.full_screen_button)
        footer.addStretch()
        close = QPushButton("Close comparison")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        layout.addLayout(footer)
        cancelled = self._cancel.is_set
        publish = self._progress.emit
        self.loader.request_operation(
            "report", lambda: prepare(cancelled=cancelled, progress=publish)
        )

    def _stop(self):
        self._cancel.set()
        self._measuring = False
        self.loader.cancel()
        self._clear_preview()
        self._show_activity()

    def _show_activity(self):
        busy = self._measuring or self._loading
        self.progress.setVisible(busy)
        self.setProperty("processRecordingWaiting", busy)

    def _camera_changed(self, state):
        if state[4]:  # A drag or wheel event, not the initial camera reset.
            self._interacted = True

    @Slot(str, object)
    def _progressed(self, text, surfaces):
        if self._cancel.is_set() or not self._measuring:
            return
        self.summary.setText(text)
        if surfaces is not None:
            self._show_surfaces(surfaces)

    def _show_surfaces(self, surfaces):
        self._surfaces = surfaces
        with QSignalBlocker(self.area), QSignalBlocker(self.stage):
            self.area.addItem("Whole shape", None)
            purpose = {"problem": "correct", "fixed": "retain in place",
                       "preserve": "retain shape"}
            for index, region in enumerate(surfaces.regions):
                label = purpose[region.get("purpose", "problem")]
                self.area.addItem(f"{chr(65 + index)} · {label}", index)
            self.area.setCurrentIndex(0)
            for stage in surfaces.stages:
                if stage.key != "approved":
                    self.stage.addItem(stage.label, stage.key)
            latest = _latest_comparison(surfaces)
            self.stage.setPlaceholderText("No comparison available")
            self.area.setPlaceholderText("No comparison available")
            self.stage.setEnabled(latest is not None)
            if latest is None:
                self.placeholder.setText("No second verified surface is available.")
                return
            self.stage.setCurrentIndex(self.stage.findData(latest))
        if self._measuring:
            self._select_stage()

    def _loaded(self, key, result):
        if self._cancel.is_set():
            return
        if key == "report":
            self._measuring = False
            self.report = result
            notify(self, "Anatomy measurements ready", "Inspect the saved areas across stages.")
            self.summary.setText(result.summary)
            had_preview = self._surfaces is not None
            if not had_preview:
                self._show_surfaces(result)
            self._surfaces = result
            self._show_activity()
            if self.stage.currentIndex() < 0:
                return
            previous = self.stage.currentData()
            if not self._interacted:
                stage_key, area_index = _first_loss(result)
                with QSignalBlocker(self.stage), QSignalBlocker(self.area):
                    self.stage.setCurrentIndex(self.stage.findData(stage_key))
                    self.area.setCurrentIndex(self.area.findData(area_index))
            if not had_preview or previous != self.stage.currentData():
                self._select_stage()
            else:
                stage = next(s for s in result.stages if s.key == previous)
                self.stage_note.setText(stage.reason)
                self._select_area(keep_view=self._interacted)
            return
        if key != self.stage.currentData():
            return
        self._loading = False
        self._show_activity()
        self.models = result
        for canvas, model in zip(self.canvases, result[1:], strict=True):
            canvas.set_models(result[0], model)
        self.viewport.setCurrentIndex(1)
        self.area.setEnabled(self.area.count() > 1)
        self._select_area()

    def _clear_preview(self):
        self._preview_cancel.set()
        self.previews.cancel()
        self._loading = False
        self.area.setEnabled(False)
        self.viewport.setCurrentIndex(0)
        self.models = ()
        for canvas in self.canvases:
            canvas.clear()

    def _select_stage(self, selection=None):
        if selection is not None:
            self._interacted = True
        self._clear_preview()
        if self._surfaces is None or self.stage.currentIndex() < 0:
            self.table.hide()
            self._show_activity()
            return
        stage = next(s for s in self._surfaces.stages if s.key == self.stage.currentData())
        approved = next(s for s in self._surfaces.stages if s.key == "approved")
        self.current_label.setText(stage.label)
        self.stage_note.setText(stage.reason)
        self._select_area()
        if approved.surface and stage.surface and self._surfaces.original:
            self._loading = True
            self.placeholder.setText(f"Loading {stage.label} and the approved fit…")
            surfaces = (self._surfaces.original, approved.surface, stage.surface)
            self._preview_cancel = Event()
            cancelled = self._preview_cancel.is_set
            self.previews.request_operation(
                stage.key, lambda: _verified_previews(surfaces, cancelled)
            )
        else:
            self.placeholder.setText("No verified surface is available for this stage.")
        self._show_activity()

    def _select_area(self, selection=None, *, keep_view=False):
        if selection is not None:
            self._interacted = True
        if self._surfaces is None:
            return
        index = self.area.currentData()
        stage = self.stage.currentData()
        rows = [] if self.report is None else [
            r for r in self.report.rows if r.area == index and r.stage_key == stage
        ]
        self.table.setVisible(bool(rows))
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            cells = (
                _METRICS[row.metric],
                _interval(row.approved),
                _interval(row.observed),
                _CHANGES[row.change],
            )
            for j, value in enumerate(cells):
                self.table.setItem(i, j, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        if not self.models or keep_view:
            return
        bounds = np.asarray([model.bounds for model in self.models])
        low, high = bounds[:, ::2].min(axis=0), bounds[:, 1::2].max(axis=0)
        center, scale = (low + high) / 2, float(max(high - low))
        markers = {}
        if index is not None:
            region = self._surfaces.regions[index]
            center = np.asarray(region["center"], dtype=float)
            width = 2 * region["radius"]
            if "bounds" in region:
                box = np.asarray(region["bounds"]).reshape(3, 2)
                width = max(box[:, 1] - box[:, 0])
            scale = max(scale * 0.12, 2.5 * width)
            markers[chr(65 + index)] = tuple(center)
        for canvas in self.canvases:
            canvas.reset_view()
            canvas.set_comparison_extent(center, scale)
            canvas.set_inspection_markers(markers)

    def _failed(self, key, message):
        if self._cancel.is_set():
            return
        if key == "report":
            self._measuring = False
            self._clear_preview()
            self._surfaces = None
            self.placeholder.setText("Anatomy comparison unavailable.")
            for combo in (self.area, self.stage):
                with QSignalBlocker(combo):
                    combo.clear()
                    combo.setPlaceholderText("Unavailable")
                    combo.setEnabled(False)
            self.stage_note.clear()
            notify(self, "Anatomy check needs attention", "Open the comparison for details.",
                   warning=True)
            self.summary.setText("The saved stages could not be verified. " + message)
        elif key == self.stage.currentData():
            self._loading = False
            self.placeholder.setText("The overlay could not be opened. " + message)
        self._show_activity()


def open_retention(parent, target, prepare):
    dialog = AnatomyRetentionDialog(parent, target, prepare)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()
