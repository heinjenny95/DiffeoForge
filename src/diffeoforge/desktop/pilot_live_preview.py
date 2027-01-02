"""Demand-driven observation of a pilot candidate or a joint atlas."""

from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Lock, Thread
from uuid import uuid4

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QVBoxLayout

from diffeoforge.desktop.calibration_comparison_widget import CalibrationComparisonCanvas3D
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader

POLL_MS = 10_000
_UNAVAILABLE = object()
_RESOLUTIONS = (("Light", 1_600), ("Balanced", 6_000), ("Detailed", 16_000))


def _release(binding):
    from diffeoforge.pilot_live_frames import release

    try:
        release(binding)
    except (OSError, ValueError):
        pass  # The short lease also expires without renewal.


@dataclass(eq=False)
class _Attempt:
    run: Path
    request_id: str
    iteration_offset: int
    face_budget: int
    subject_index: int = 0
    approved: object | None = None
    comparison: tuple | None = None
    grid: bool = False
    display_id: str = field(default_factory=lambda: uuid4().hex)
    _lock: Lock = field(default_factory=Lock)
    _closed: Event = field(default_factory=Event)
    _binding: object | None = None

    def read(self, after_iteration, after_phase=None):
        from diffeoforge.pilot_live_frames import prepare, read_frame

        with self._lock:
            if self._closed.is_set():
                return None
            if self._binding is None:
                # The manifest and engine assets are published together. Check
                # before prepare so promotion during its call can be retried.
                published = (self.run / "manifest.json").is_file()
                kwargs = {"subject_index": self.subject_index} if self.subject_index else {}
                if self.grid:
                    kwargs.update(grid=True, cancelled=self._closed.is_set)
                self._binding = prepare(
                    self.run, self.display_id, face_budget=self.face_budget, **kwargs
                )
                if self._binding is None and published:
                    return _UNAVAILABLE
                if self._binding is not None and self.approved is not None:
                    from diffeoforge.desktop.shared_live_preview import load_approved

                    try:
                        self.comparison = load_approved(
                            self.approved, self._binding.target, face_budget=self.face_budget
                        )
                    except (ValueError, OSError, KeyError, RuntimeError):
                        # A missing or mismatched approval must not become a reference.
                        self.comparison = None
            if self._binding is not None and not self._closed.is_set():
                if after_phase in {"initialization", "joint"}:
                    return read_frame(self._binding, after_iteration, after_phase=after_phase)
                return read_frame(self._binding, after_iteration)
        return None

    @property
    def binding(self):
        # Only read after the loader has returned; no UI wait on preparation.
        return self._binding

    def close(self):
        self._closed.set()
        # Let an in-flight renewal finish before removing its request.
        if self._lock.locked() or self._binding is not None:
            Thread(target=self._release_binding, daemon=True).start()

    def _release_binding(self):
        with self._lock:
            binding, self._binding = self._binding, None
        if binding is not None:
            _release(binding)


class PilotLivePreviewPanel(QFrame):
    """Only the current attempt can publish a frame to this viewport."""

    frame_visible = Signal(bool)

    def __init__(self, parent=None, *, active=lambda: True, atlas=False, prefer_grid=False):
        super().__init__(parent)
        self.setObjectName("card")
        self._active = active
        self._atlas = atlas
        # A pilot can switch between single and joint candidates in the same
        # panel. Let the verified observer on each attempt decide its capability.
        self._prefer_grid = prefer_grid
        self._joint = False
        self.grid = None
        self._attempt = None
        self._frame = None
        self._displayed_attempt = None
        self._automatic_info = None
        self._display_areas = ()
        self._busy = False
        self._preferred_budget = 6_000
        self._initial_fit = None

        body = QVBoxLayout(self)
        header = QHBoxLayout()
        self.enabled = QCheckBox("Live preview")
        self.enabled.setObjectName("livePreviewEnabled")
        self.enabled.setChecked(True)
        self.enabled.toggled.connect(self._toggle_preview)
        header.addWidget(self.enabled)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        header.addWidget(self.status, 1)
        self.control_points = QCheckBox("Show control points")
        self.control_points.setToolTip(
            "Show sampled control points at the deformation endpoint for this snapshot."
        )
        self.control_points.setEnabled(False)
        self.control_points.toggled.connect(self._show_control_points)
        header.addWidget(self.control_points)
        body.addLayout(header)

        self.options = QFrame()
        options = QHBoxLayout(self.options)
        options.setContentsMargins(0, 0, 0, 0)
        self.subject = QComboBox()
        self.subject.setAccessibleName("Specimen to preview")
        self.subject.setObjectName("livePreviewSubject")
        self.subject.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.subject.setMinimumContentsLength(12)
        self.subject.currentIndexChanged.connect(self._subject_changed)
        self.subject.hide()
        options.addWidget(self.subject, 2)
        resolution_label = QLabel("Resolution")
        self.resolution = QComboBox()
        self.resolution.setObjectName("pilotLiveResolution")
        self.resolution.setAccessibleName("Live preview resolution")
        for label, budget in _RESOLUTIONS:
            self.resolution.addItem(f"{label} · up to {budget:,} triangles / surface", budget)
        self.resolution.setCurrentIndex(1)
        self.resolution.setToolTip(
            "Display only. Higher detail uses more preview preparation, transfer and rendering "
            "work. Snapshots still update at most once every 20 seconds."
        )
        resolution_label.setBuddy(self.resolution)
        options.addWidget(resolution_label)
        options.addWidget(self.resolution)
        options.addStretch(1)
        self.show_detected_areas = QCheckBox("Show detected areas")
        self.show_detected_areas.setObjectName("showLiveDetectedAreas")
        self.show_detected_areas.setToolTip(
            "Numbered circles show the projected search areas on the original. "
            "Rotate to check their depth.")
        self.show_detected_areas.setChecked(True)
        self.show_detected_areas.hide()
        self.show_detected_areas.toggled.connect(self._toggle_detected_areas)
        options.addWidget(self.show_detected_areas)
        body.addWidget(self.options)
        self.resolution_note = QLabel("Display only. Snapshots update at most every 20 seconds.")
        self.resolution_note.setWordWrap(True)
        body.addWidget(self.resolution_note)
        self.resolution_note.hide()
        self.mark_scope = QLabel()
        self.mark_scope.setWordWrap(True)
        self.mark_scope.hide()
        body.addWidget(self.mark_scope)
        self.resolution.currentIndexChanged.connect(self._resolution_changed)

        self.canvas = CalibrationComparisonCanvas3D(
            show_inspection_hints=False, transparent_background=atlas
        )
        self.canvas.setAccessibleName("Reduced overlay of the current fit and its target")
        self.canvas.setMinimumHeight(200)
        self.canvas.original_detail.hide()
        self.canvas.fullResolutionReadyChanged.connect(self._update_iteration_label)
        self.reference = CalibrationComparisonCanvas3D(
            show_inspection_hints=False, transparent_background=atlas
        )
        self.reference.original_detail.hide()
        self.reference.setMinimumHeight(200)
        self.reference.cameraChanged.connect(self.canvas.set_linked_camera)
        self.canvas.cameraChanged.connect(self.reference.set_linked_camera)
        self.left_label, self.right_label = QLabel(), QLabel()
        self.reference_pane = QFrame()
        self.reference_pane.hide()
        self._single_view = QFrame()
        row = QHBoxLayout(self._single_view)
        row.setContentsMargins(0, 0, 0, 0)
        for label, canvas in ((self.left_label, self.reference), (self.right_label, self.canvas)):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.hide()
            canvas.hide()
            pane = self.reference_pane if canvas is self.reference else QFrame()
            column = QVBoxLayout(pane)
            column.setContentsMargins(0, 0, 0, 0)
            column.addWidget(label)
            column.addWidget(canvas, 1)
            row.addWidget(pane, 1)
        body.addWidget(self._single_view, 1)
        self._single_view.hide()

        self._loader = PreviewMeshLoader(self)
        self._loader.activity_changed.connect(self._set_busy)
        self._loader.loaded.connect(self._loaded)
        self._loader.failed.connect(self._failed)
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.poll)
        self.hide()

    def set_run(self, run, request_id, *, iteration_offset=0, automatic_info=None, approved=None):
        if (self._attempt is not None and self._attempt.run == run
                and self._attempt.request_id == request_id):
            return
        self.clear()
        self._automatic_info = automatic_info
        self._restore_resolution_choices()
        self._attempt = _Attempt(
            run, request_id, iteration_offset, self._preferred_budget, approved=approved,
            grid=self._atlas or self._prefer_grid,
        )
        self.show()
        self._toggle_preview(self.enabled.isChecked())

    def _toggle_preview(self, checked):
        self.options.setVisible(checked and not (self._atlas or self._prefer_grid))
        self.control_points.setVisible(checked)
        previous = self._attempt
        if previous is None:
            return
        if not checked:
            self._timer.stop()
            previous.close()
            self._loader.cancel()
            self._clear_models()
            self.resolution_note.hide()
            self.status.setText("Preview off")
            return
        if previous._closed.is_set():
            index = previous.subject_index
            if self._atlas:
                index = self._initial_fit[0] - 1 if self._initial_fit else 0
            self._attempt = _Attempt(
                previous.run, previous.request_id, previous.iteration_offset,
                self._preferred_budget, index, previous.approved,
                grid=(self._atlas or self._prefer_grid) and self._initial_fit is None,
            )
        self.status.setText("Waiting for the first accepted snapshot…")
        self._timer.start(2_000)
        QTimer.singleShot(0, self.poll)

    def clear(self):
        self._timer.stop()
        attempt, self._attempt = self._attempt, None
        if attempt is not None:
            attempt.close()
        self._loader.cancel()
        self._initial_fit = None
        self._joint = False
        self.subject.setEnabled(True)
        with QSignalBlocker(self.subject):
            self.subject.clear()
            self.subject.hide()
        self._automatic_info = None
        self._clear_models()
        self.hide()

    def _clear_models(self):
        self._frame = None
        self._displayed_attempt = None
        self.status.setToolTip("")
        if self.grid is not None:
            self.grid.clear()
        self._single_view.hide()
        self._display_areas = ()
        self.show_detected_areas.hide()
        self.control_points.setEnabled(False)
        self.mark_scope.clear()
        self.mark_scope.hide()
        self.canvas.clear()
        self.canvas.hide()
        self.reference.clear()
        self.reference.hide()
        self.reference_pane.hide()
        self.left_label.hide()
        self.right_label.hide()
        self.frame_visible.emit(False)

    def follow_initial_fit(self, number, total):
        """Only one specimen is being fitted before the joint estimator starts."""
        if self._atlas and self._joint:
            return  # Ignore delayed initialization reports after joint progress.
        self._initial_fit = (number, total)
        if self._atlas:
            if (self.enabled.isChecked() and self._attempt is not None and 1 <= number <= total
                    and (self._attempt.grid or self._attempt.subject_index != number - 1)):
                self._switch_view(number - 1, grid=False)
            return
        if (self.enabled.isChecked() and self.subject.count() == total
                and 1 <= number <= total):
            self.subject.setEnabled(False)
            self.subject.setCurrentIndex(number - 1)

    def joint_started(self):
        self._initial_fit = None
        self.subject.setEnabled(True)
        self._joint = True
        if (self._atlas and self._attempt is not None and not self._attempt.grid
                and self.enabled.isChecked()):
            self._switch_view(0, grid=True)

    def _subject_changed(self, index):
        attempt = self._attempt
        if index < 0 or attempt is None or index == attempt.subject_index:
            return
        self.subject.setToolTip(self.subject.currentText())
        self._switch_view(index, grid=False)

    def _switch_view(self, index, *, grid):
        attempt = self._attempt
        attempt.close()
        self._loader.cancel()
        self._clear_models()
        self._attempt = _Attempt(
            attempt.run, attempt.request_id, attempt.iteration_offset,
            self._preferred_budget, index, grid=grid,
        )
        self.status.setText("Waiting for a joint atlas snapshot…" if grid else
                            "Waiting for this specimen’s next accepted snapshot…")
        self._timer.start(2_000)
        QTimer.singleShot(0, self.poll)

    def _restore_resolution_choices(self):
        self.resolution.blockSignals(True)
        for index in range(self.resolution.count()):
            self.resolution.model().item(index).setEnabled(True)
        self.resolution.setCurrentIndex(self.resolution.findData(self._preferred_budget))
        self.resolution.blockSignals(False)
        self.resolution_note.setText(
            "Display only. Snapshots update at most every 20 seconds. "
            "Higher detail adds preview work."
        )
        self.resolution_note.hide()

    def _resolution_changed(self, _index):
        budget = self.resolution.currentData()
        self._preferred_budget = budget
        previous = self._attempt
        if previous is None:
            return
        previous.close()
        self._loader.cancel()
        self._attempt = _Attempt(
            previous.run, previous.request_id, previous.iteration_offset, budget,
            previous.subject_index, previous.approved, grid=previous.grid,
        )
        if self._frame is None:
            self.status.setText("Preparing the selected preview resolution…")
        else:
            iteration = self._displayed_attempt.iteration_offset + self._frame.iteration
            self.status.setText(
                f"Switching resolution… Last snapshot: accepted iteration {iteration}."
            )
        # Keep the last correctly labelled frame and camera until its replacement
        # arrives. A fresh display identity rejects old-resolution frames.
        self._timer.start()
        QTimer.singleShot(0, self.poll)

    def _update_resolution_support(self, attempt):
        binding = attempt.binding
        if binding is None:
            return
        subjects = getattr(binding, "subjects", ())
        overview = bool(getattr(binding, "grid_indices", ()))
        if self._atlas or overview:
            self.options.hide()
            if self._frame is None and overview and (self._joint or not self._atlas):
                self.status.setText(f"Fitting all {len(subjects)} specimens together. "
                                    "Waiting for an accepted snapshot…")
            return
        self.options.show()
        if len(subjects) > 1 and not self.subject.count():
            with QSignalBlocker(self.subject):
                self.subject.addItems(subjects)
                self.subject.setCurrentIndex(attempt.subject_index)
                self.subject.setToolTip(self.subject.currentText())
            self.subject.show()
        if getattr(binding, "legacy_runtime", False):
            self.resolution.blockSignals(True)
            self.resolution.setCurrentIndex(0)
            for index in range(1, self.resolution.count()):
                self.resolution.model().item(index).setEnabled(False)
            self.resolution.blockSignals(False)
            self.resolution_note.setText(
                "This prepared run supports Light only. Higher resolutions are available "
                "in newly prepared trials; the saved run is unchanged."
            )
            self.resolution_note.show()

    def poll(self):
        attempt = self._attempt
        if attempt is None:
            return
        if not self._active():
            self.clear()
        elif (self.enabled.isChecked() and not self._busy
              and self.isVisible() and not self.window().isMinimized()
              and not self.visibleRegion().isEmpty()):
            frame = self._frame if self._displayed_attempt is attempt else None
            after = frame.iteration if frame else -1
            phase = getattr(frame, "phase", None)
            self._loader.request_operation(attempt, lambda: attempt.read(after, phase))

    def _set_busy(self, busy):
        self._busy = busy

    def set_area_origin(self, directory, info):
        """Attach verified history if a child's view arrives after its first live frame."""
        attempt = self._attempt
        if not attempt or not attempt.run.is_relative_to(directory) or not info:
            return
        self._automatic_info = info
        self.mark_scope.hide()
        if self._displayed_attempt is attempt and self._frame is not None:
            self.canvas.set_inspection_markers({})
            binding = attempt.binding
            self._display_detected_areas(
                binding, self._frame.target, getattr(binding, "region_scope", None))

    def _toggle_detected_areas(self, checked):
        self.canvas.set_detected_areas(self._display_areas if checked else ())

    def _display_detected_areas(self, binding, target, scope):
        from diffeoforge.desktop.pilot_detected_areas import detected_areas

        self._display_areas = ()
        # Live target vertices retain the original coordinate system. Require
        # this exact frame binding AND this trial's verified regional plan.
        if scope and target is getattr(binding, "target", None):
            areas = detected_areas(
                self._automatic_info, target=target.path.name, source_sha256=target.sha256)
            if (areas and scope.get("marks_sha256")
                    == self._automatic_info["strategy"]["automatic_regions"]["marks_sha256"]):
                self._display_areas = areas
        self.show_detected_areas.setVisible(bool(self._display_areas))
        self._toggle_detected_areas(self.show_detected_areas.isChecked())

    def _loaded(self, attempt, frame):
        if attempt is not self._attempt or not self.enabled.isChecked() or not self._active():
            return
        self._update_resolution_support(attempt)
        if self._initial_fit is not None:
            self.follow_initial_fit(*self._initial_fit)
            if attempt is not self._attempt:
                return
        scope = getattr(attempt.binding, "region_scope", None)
        if scope and self._automatic_info is None:
            self.mark_scope.setText(scope["text"])
            self.mark_scope.show()
        if frame is None:
            return
        if frame is _UNAVAILABLE:
            self._timer.stop()
            self.options.hide()
            self.control_points.hide()
            self.status.setText("Live preview is unavailable for this run.")
            return
        phase = getattr(frame, "phase", None)
        if self._atlas and self._joint and phase == "initialization":
            return
        if self._displayed_attempt is attempt and self._frame is not None:
            last_phase = getattr(self._frame, "phase", None)
            if last_phase == "joint" and phase == "initialization":
                return
            if last_phase == phase and frame.iteration <= self._frame.iteration:
                return
        if phase == "joint":
            self.joint_started()
            if attempt is not self._attempt:
                return
        self._frame = frame
        self._displayed_attempt = attempt
        self._timer.setInterval(POLL_MS)
        if getattr(frame, "specimens", ()):
            self._show_grid(attempt.binding, frame)
            return
        self._single_view.show()
        self.canvas.set_models(frame.target, frame.fit, keep_viewport=True)
        self._show_comparison(attempt, frame)
        if self._automatic_info is not None:
            self._display_detected_areas(attempt.binding, frame.target, scope)
        elif scope and scope["markers"]:
            markers, colors = {}, {}
            for role, caption, color in (
                ("active", "Active", "#ac391e"), ("fixed", "Fixed", "#147162"),
                ("shape", "Retain shape", "#147162"), ("waiting", "Queued", "#535c68"),
                ("previous", "Recheck", "#4c5292"),
            ):
                for name in scope[role]:
                    if name in scope["markers"]:
                        text = f"{name} · {caption}"
                        markers[text], colors[text] = scope["markers"][name], color
            self.canvas.set_inspection_markers(markers, colors=colors)
        self.control_points.setEnabled(frame.controls is not None and len(frame.controls) > 0)
        self._show_control_points()
        self.canvas.show()
        self.frame_visible.emit(True)

    def _show_grid(self, binding, frame):
        if self.grid is None:
            from diffeoforge.desktop.atlas_preview_grid import AtlasPreviewGrid

            title = "Atlas template" if self._atlas else "Joint pilot template"
            self.grid = AtlasPreviewGrid(self, template_title=title)
            self.layout().addWidget(self.grid, 1)
        self.grid.set_snapshot(frame.template, frame.specimens)
        self.control_points.setEnabled(any(len(item[3]) for item in frame.specimens))
        self._show_control_points()
        total, shown = len(binding.subjects), len(frame.specimens)
        coverage = f"Joint fit of {total} specimens" if total > 1 else "1 specimen"
        if shown < total:
            coverage += f" · {shown} examples in the overview"
        iteration = frame.iteration + self._attempt.iteration_offset
        self.status.setText(f"Snapshot at accepted iteration {iteration} · {coverage}")
        self.status.setToolTip(
            f"{binding.selection_note}\nThe template and all reconstructions come from the "
            f"same step. The log may be ahead. Up to {binding.face_budget:,} triangles per "
            "surface for display only."
        )
        self.frame_visible.emit(True)

    def set_shared_labels(self, study_directory, approval):
        """A verified view may arrive after the worker has sent its first frame."""
        attempt = self._attempt
        if (approval is None or attempt is None or attempt.approved is None
                or not attempt.run.is_relative_to(study_directory)
                or attempt.approved.reference != approval.reference
                or attempt.approved.origin != approval.origin or attempt.approved.transfer):
            return
        attempt.approved = approval
        if self._displayed_attempt is attempt and attempt.comparison is not None:
            left, right = self._shared_labels(approval)
            self.left_label.setText(left)
            self.right_label.setText(right)
            self.reference.setAccessibleName(left)
            self.canvas.setAccessibleName(right)

    @staticmethod
    def _shared_labels(approved):
        number = approved.approved_test
        start = approved.start_test
        left = f"Approved fit · Test {number}" if number else "Approved fit"
        right = "Shared fit" + (f" from Test {start}" if start else "")
        return (left + " · original in orange",
                "Transfer · approved fit in orange" if approved.transfer
                else right + " · original in orange")

    def _show_comparison(self, attempt, frame):
        template = getattr(frame, "template", None)
        if template is not None:
            left = (template, template)
            labels = ("Fixed template" if getattr(frame, "phase", None) == "initialization"
                      else "Atlas template", "Reconstruction · original in orange")
        elif attempt.comparison is not None:
            left = attempt.comparison
            labels = self._shared_labels(attempt.approved)
        else:
            self.reference.hide()
            self.reference_pane.hide()
            self.left_label.hide()
            self.canvas.setAccessibleName("Reduced overlay of the current fit and its target")
            if attempt.approved is not None:
                self.right_label.setText(
                    self._shared_labels(attempt.approved)[1] + " · comparison unavailable"
                )
                self.right_label.show()
            return
        self.reference.set_models(*left, keep_viewport=True)
        self.reference.set_show_original(template is None)
        # A shared physical frame preserves differences in size and position.
        points = np.vstack([model.vertices for model in (*left, frame.target, frame.fit)])
        low, high = points.min(axis=0), points.max(axis=0)
        for widget, label, title in zip(
            (self.reference, self.canvas), (self.left_label, self.right_label), labels, strict=True
        ):
            widget.set_comparison_extent((low + high) / 2, max(high - low), bounds_size=high - low)
            widget.setAccessibleName(title)
            label.setText(title)
            label.show()
        self.reference.set_linked_camera(self.canvas.camera_state())
        self.reference_pane.show()
        self.reference.show()

    def _failed(self, attempt, _error):
        if attempt is self._attempt and self._frame is None:
            self.status.setText("Waiting for an available snapshot…")

    def _show_control_points(self, *_):
        if getattr(self._frame, "specimens", ()):
            self.grid.set_show_control_points(self.control_points.isChecked())
            return
        points = None
        if self._frame is not None and self.control_points.isChecked():
            points = self._frame.controls
        self.canvas.set_control_points(points)

    def _update_iteration_label(self):
        if (self._attempt is not None and self._displayed_attempt is self._attempt
                and self._frame is not None and not getattr(self._frame, "specimens", ())
                and self.canvas.comparison_ready):
            iteration = self._attempt.iteration_offset + self._frame.iteration
            prefix = ("Individual fit · " if getattr(self._frame, "phase", None)
                      == "initialization" else "")
            step = f"{prefix}Accepted iteration {iteration}"
            if self._atlas:
                # Initialization and sealed pre-grid runs can show only one endpoint.
                name = self._frame.target.path.name
                if self._frame.phase == "initialization":
                    number = self._attempt.subject_index + 1
                    total = len(self._attempt.binding.subjects)
                    step = (f"Initial fit {number} of {total} · {name} · "
                            f"Accepted iteration {iteration}")
                else:
                    step = f"Joint snapshot at iteration {iteration} · Single preview of {name}"
            if self._attempt.approved and self._attempt.iteration_offset:
                step = f"Snapshot at iteration {self._frame.iteration} · {iteration} total"
            self.status.setText(
                f"{step} · "
                f"{len(self._frame.fit.triangles):,} / {len(self._frame.target.triangles):,} "
                "triangles (fit / target)"
            )
