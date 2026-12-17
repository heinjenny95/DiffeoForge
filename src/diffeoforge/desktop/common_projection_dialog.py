"""A common fit uses the existing pilot window and its ordinary review workflow."""

from functools import partial
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.calibration_comparison_widget import CalibrationComparisonCanvas3D
from diffeoforge.desktop.notifications import notify
from diffeoforge.desktop.pilot_preview import load_pilot_preview
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader


def _saved_preview(directory, choice, stage):
    """Keep the saved comparison independent of live progress and approval."""
    from diffeoforge.anatomy_retention_sources import approved_source
    from diffeoforge.pilot_common_projection import preview_surfaces
    from diffeoforge.reference_calibration_study import calibration_verification_scope

    ref = choice["approved_reference"]
    if ref["target"] != choice["target"]:
        raise ValueError("The approved fit belongs to another specimen.")
    with calibration_verification_scope():
        if stage == "approved" and not directory.exists():
            original, approved, _, _ = approved_source(ref)
            fit = approved.surface
        else:
            original, fit = preview_surfaces(directory, choice, stage)
        models = load_pilot_preview(original.path), load_pilot_preview(fit.path)
        if (models[0].sha256, models[1].sha256) != (original.sha256, fit.sha256):
            raise ValueError("The saved surfaces changed. Reopen the pilot.")
        return models


class CommonProjectionDialog(QWidget):
    """Inline pilot page. The parent owns window controls and close protection."""

    finished = Signal()
    progress = Signal(object)

    def __init__(self, parent, snapshot, choice):
        super().__init__(parent)
        from diffeoforge import pilot_common_projection as transfer

        self.snapshot = snapshot
        self.choice = choice
        self.directory = transfer.default_directory(snapshot, choice)
        self.runner = None
        self.operation = None
        self.next_action = None
        self.successor = None
        self.stage_finished = False
        self._finished_operation = None
        self.recovery_run = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.progress_bar = QProgressBar()
        self.progress_bar.setAccessibleName("Common fit progress")
        layout.addWidget(self.progress_bar)
        status_row = QHBoxLayout()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        status_row.addWidget(self.status, 1)
        self.elapsed = QLabel()
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        status_row.addWidget(self.elapsed)
        layout.addLayout(status_row)

        workspace = QHBoxLayout()
        layout.addLayout(workspace, 1)
        body = QVBoxLayout()
        workspace.addLayout(body, 1)
        title = QLabel(choice["target"])
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setObjectName("pilotScope")
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        body.addWidget(title)
        self.preview = PreviewMeshLoader(self)
        self.preview.loaded.connect(self._preview_ready)
        self.preview.failed.connect(self._preview_failed)
        self.preview_stage = None
        self.loading = QWidget()
        loading = QVBoxLayout(self.loading)
        loading.addStretch()
        self.preview_message = QLabel()
        self.preview_message.setWordWrap(True)
        self.preview_message.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading.addWidget(self.preview_message)
        self.preview_progress = QProgressBar()
        self.preview_progress.setAccessibleName("Loading saved surfaces")
        self.preview_progress.setRange(0, 0)
        self.preview_progress.setMaximumWidth(150)
        self.preview_progress.setTextVisible(False)
        self.preview_progress.setFixedHeight(6)
        loading.addWidget(self.preview_progress, alignment=Qt.AlignmentFlag.AlignHCenter)
        loading.addStretch()
        self.loading.hide()
        body.addWidget(self.loading, 1)
        self.preview_panel = QWidget()
        preview_layout = QVBoxLayout(self.preview_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = CalibrationComparisonCanvas3D(
            show_inspection_hints=False, fit_review_viewport=True
        )
        self.canvas.setMinimumHeight(174)
        self.canvas.original_detail.hide()
        controls = QHBoxLayout()
        self.original = QCheckBox("Original (orange)")
        self.reconstruction = QCheckBox()
        for box, switch in ((self.original, self.canvas.set_show_original),
                            (self.reconstruction, self.canvas.set_show_reconstruction)):
            box.setChecked(True)
            box.toggled.connect(switch)
            controls.addWidget(box)
        controls.addStretch()
        reset = QPushButton("Reset view")
        reset.clicked.connect(self.canvas.reset_view)
        controls.addWidget(reset)
        preview_layout.addLayout(controls)
        preview_layout.addWidget(self.canvas, 1)
        self.preview_panel.hide()
        body.addWidget(self.preview_panel, 1)
        self.details_pane = QFrame()
        self.details_pane.setObjectName("workflowDetails")
        self.details_pane.setFixedWidth(220)
        detail = QVBoxLayout(self.details_pane)
        detail.addWidget(QLabel("Details", objectName="sectionTitle"))
        count = choice.get("approved_region_count", 0)
        area_note = f" and {count} saved {'area' if count == 1 else 'areas'}" if count else ""
        self.stage = QLabel()
        self.stage.setWordWrap(True)
        detail.addWidget(self.stage)
        instruction = QLabel(f"Check the whole specimen{area_note} against the original. "
                             "The approved individual fit stays saved.")
        instruction.setWordWrap(True)
        detail.addWidget(instruction)
        detail.addStretch()
        workspace.addWidget(self.details_pane)
        self.inspect = QPushButton("Compare saved anatomy")
        self.inspect.clicked.connect(self._inspect)
        self.inspect.hide()
        body.addWidget(self.inspect)
        footer = QHBoxLayout()
        self.cancel_run = QPushButton("Cancel safely")
        self.cancel_run.clicked.connect(self._cancel)
        footer.addWidget(self.cancel_run)
        self.refresh_status = QPushButton("Refresh status")
        self.refresh_status.clicked.connect(self._refresh)
        self.refresh_status.hide()
        footer.addWidget(self.refresh_status)
        footer.addStretch()
        self.primary = QPushButton()
        self.primary.setAutoDefault(False)
        self.primary.setObjectName("primary")
        self.primary.clicked.connect(self._dispatch)
        footer.addWidget(self.primary)
        self.close_button = QPushButton("Return to pilot")
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)
        self.loader = PreviewMeshLoader(self)
        self.loader.loaded.connect(self._loaded)
        self.loader.failed.connect(self._failed)
        self.finished.connect(self.loader.cancel)
        self.finished.connect(self.preview.cancel)
        self.progress.connect(self._progress)
        self._refresh()

    def _tick(self):
        seconds = self.clock.elapsed() // 1000
        self.elapsed.setText(f"Elapsed  {seconds // 60:02d}:{seconds % 60:02d}")

    def _show_preview(self, stage):
        if not self.choice.get("approved_reference") or self.preview_stage == stage:
            return
        self.preview_stage = stage
        self.preview_panel.hide()
        self.preview_message.setText("Verifying and loading saved surfaces…")
        self.preview_progress.show()
        self.loading.show()
        self.preview.request_operation(stage, partial(_saved_preview, self.directory,
                                                       self.choice, stage))

    def _preview_ready(self, stage, models):
        try:
            self.canvas.set_models(*models)
        except ValueError as exc:
            self._preview_failed(stage, str(exc))
            return
        self.original.setChecked(True)
        self.reconstruction.setChecked(True)
        self.reconstruction.setText({
            "approved": "Approved individual fit (blue)",
            "projection": "Saved transfer (blue)",
            "original": "Saved common fit (blue)",
        }[stage])
        self.loading.hide()
        self.preview_panel.show()

    def _preview_failed(self, _stage, message):
        self.preview_stage = None
        self.preview_progress.hide()
        self.preview_message.setText("Saved preview unavailable\n" + message)

    def _start(self, operation, text, fn):
        self.operation = operation
        self.clock.start()
        self._tick()
        self.timer.start()
        self.elapsed.show()
        self.primary.hide()
        self.primary.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.inspect.setEnabled(False)
        self.refresh_status.hide()
        self.cancel_run.setVisible(self.runner is not None)
        self.cancel_run.setEnabled(self.runner is not None)
        self.close_button.setEnabled(False)
        self.status.setText(text)
        self.setProperty("processRecordingWaiting", True)
        self.loader.request_operation(operation, fn)

    def _refresh(self):
        from diffeoforge import pilot_common_projection as transfer

        self._start(
            "status",
            "Checking saved transfer steps…",
            lambda: transfer.status(self.directory) if self.directory.exists() else {},
        )

    def _show_action(self, action, label, help_text):
        self.next_action = action
        self.primary.setText(label)
        self.primary.setEnabled(action is not None)
        self.primary.setVisible(action is not None)
        self.status.setText(help_text)

    def _loaded(self, key, value):
        from diffeoforge import pilot_common_projection as transfer

        self.operation = None
        self.runner = None
        self.timer.stop()
        self.elapsed.hide()
        self.progress_bar.hide()
        self.setProperty("processRecordingWaiting", False)
        self.cancel_run.hide()
        self.close_button.setEnabled(True)
        if key == "attach":
            self.successor = value
            self.finished.emit()
            return
        if key == "review":
            notify(self, "Fit review needed",
                   "Compare the transferred anatomy and record your decision.")
            self._review(value)
            return
        if key != "status":
            self._finished_operation = key
            if key in {"projection", "original", "save"}:
                self.stage_finished = True
            self._refresh()
            return
        previous_action = self.next_action
        projection, original = value.get("projection"), value.get("original")
        self.recovery_run = Path(value["previous_run"]) if projection == "recovery" else None
        self.refresh_status.setVisible(self.recovery_run is not None)
        ready = projection == "completed"
        self._show_preview("original" if original == "completed" else
                           "projection" if ready else "approved")
        self.stage.setText(
            "Review the common fit" if original == "completed" else
            "2 of 2 · Fit to the original" if ready and value.get("can_fit_original") else
            "1 of 2 · Transfer the approved shape"
        )
        self.inspect.setVisible(ready)
        self.inspect.setEnabled(ready)
        if not value:
            self._show_action(
                "prepare",
                "Prepare transfer",
                "Prepare the approved shape for the common model. Choose Run separately.",
            )
        elif original == "completed":
            approved = value.get("approved")
            original_check = value.get("original_retention", {})
            numerical = value.get("original_numerical", {}).get("passed") is True
            if original_check.get("status") != "comparable" or not numerical or approved is False:
                notes = [original_check.get("summary") or "Inspect the original-target fit."]
                if not numerical:
                    notes.append("The numerical checks for the original-target fit did not pass.")
                if approved is False:
                    notes.append("You rated this result as needing improvement.")
                notes.append(
                    "Return to the pilot to choose the next common fit."
                )
                self._show_action(None, "", " ".join(notes))
            elif value.get("can_attach") is True:
                self._show_action(
                    "attach",
                    "Use reviewed common fit",
                    "The original-target fit has your suitability review.",
                )
            else:
                self._show_action(
                    "review",
                    "Review fit to original",
                    "Compare the original-target "
                    "fit with the approved anatomy before using it in the pilot.",
                )
        elif "running" in (projection, original):
            self.progress_bar.setRange(0, 0)
            self.progress_bar.show()
            self._show_action(
                "refresh",
                "Refresh status",
                "A saved transfer step is active. Its recorded status is available here.",
            )
        elif self.recovery_run is not None:
            self._show_action(
                "recover",
                "Recover stopped transfer",
                "This transfer has no matching terminal result. If the backend is still running, "
                "wait and refresh. After a crash, confirm that its processes have stopped "
                f"before recovering the saved run.\n{self.recovery_run}",
            )
        elif projection == "verify_saved":
            self._show_action(
                "projection",
                "Check saved transfer",
                "The native transfer finished. Verify its saved result to continue.",
            )
        elif projection == "interrupted":
            self._show_action(
                "projection",
                f"Retry transfer · up to {transfer.BUDGET} iterations",
                "The previous transfer is recorded as interrupted. Retry starts a separate run.",
            )
        elif ready and value.get("can_fit_original") is not True:
            check = value.get("projection_retention", {})
            reason = check.get("summary") or "The transfer needs review."
            if value.get("projection_numerical", {}).get("passed") is not True:
                reason += " The numerical checks for the transferred field did not pass."
            self._show_action(
                None, "", reason + " Return to the pilot to prepare the next common fit."
            )
        elif ready:
            self._show_action(
                "original",
                f"Run fit to original · up to {transfer.BUDGET} iterations",
                "Inspect the transfer before fitting the original specimen.",
            )
        else:
            self._show_action(
                "projection",
                f"Run transfer · up to {transfer.BUDGET} iterations",
                "The transfer uses this specimen’s approved reconstruction as the target.",
            )
        if value.get("message"):
            self.status.setText(self.status.text() + "\n" + value["message"])
        finished, self._finished_operation = self._finished_operation, None
        if (finished == "prepare" and previous_action == "prepare"
                and projection == "pending" and self.next_action == "projection"):
            notify(self, "Transfer ready", "Open the pilot to start the transfer.")
        elif finished in {"projection", "original", "recover"}:
            next_step = self.primary.text() if self.next_action else self.close_button.text()
            notify(self, "Common-fit step finished", f"Next step: {next_step}.")

    def _dispatch(self):
        from diffeoforge import pilot_common_projection as transfer
        from diffeoforge.reference_calibration_study import load_reference_calibration_study

        if self.operation:
            return
        action = self.next_action
        if action == "refresh":
            self._refresh()
        elif action == "recover":
            from diffeoforge.pilot_projection_worker import recover_projection

            run = self.recovery_run
            choice = QMessageBox.warning(
                self,
                "Confirm the transfer backend has stopped",
                "Confirm that DiffeoForge, Deformetrica, WSL and container processes have "
                f"stopped writing to this run.\n\n{run}\n\nRecovery verifies and records "
                "the terminal result. A new transfer requires a separate start.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if choice == QMessageBox.StandardButton.Yes:
                self._start(
                    action,
                    "Verifying the stopped transfer…",
                    lambda: recover_projection(
                        self.directory,
                        run,
                        confirm_process_stopped=True,
                    ),
                )
        elif action == "prepare":
            self._start(
                action,
                "Preparing the transfer…",
                lambda: transfer.prepare(self.snapshot, self.choice, self.directory),
            )
        elif action in {"original", "projection"}:
            self.runner = transfer.ProjectionRunner(self.directory)
            operation = (
                self.runner.run_original if action == "original" else self.runner.run_projection
            )

            def event(row):
                if isinstance(row, dict) and ("worker_event" in row
                                              or row.get("event") == "qualification_phase"):
                    self.progress.emit(row)

            self._start(
                action,
                "Running the original-target fit…"
                if action == "original"
                else "Transferring the approved shape…",
                lambda: operation(event_callback=event),
            )
        elif action == "review":
            from diffeoforge.desktop.reference_calibration_dialog import (
                collect_calibration_qc_pairs,
            )

            def load():
                root = transfer.original_directory(self.directory)
                snapshot = load_reference_calibration_study(root)
                candidate = snapshot.candidates[0]
                pairs = collect_calibration_qc_pairs(root, candidate)
                return snapshot, candidate, pairs

            self._start(action, "Opening the saved fit to the original…", load)
        elif action == "attach":
            def attach():
                result = transfer.attach_original(self.directory, self.snapshot)
                if isinstance(result, (str, Path)):
                    return load_reference_calibration_study(result)
                return result

            self._start(
                action,
                "Verifying the reviewed fit…",
                attach,
            )

    def _review(self, data):
        from diffeoforge.desktop.reference_calibration_dialog import (
            CalibrationCandidateViewerDialog,
            candidate_review_payload,
        )
        from diffeoforge.reference_calibration_study import (
            record_reference_calibration_candidate_review,
        )

        snapshot, candidate, pairs = data
        root = snapshot.study_directory
        dialog = CalibrationCandidateViewerDialog(
            root, candidate, self, pairs=pairs, compact_review=True
        )
        try:
            dialog.setWindowTitle("Review transferred fit against the original specimen")
            dialog.exec()
            review = (
                candidate_review_payload(dialog, candidate.candidate_id)
                if dialog.review_recorded
                else None
            )
        finally:
            dialog.deleteLater()
        if review is None:
            self._refresh()
        else:
            self._start(
                "save",
                "Saving your review of the original-target fit…",
                lambda: record_reference_calibration_candidate_review(root, **review),
            )

    def _inspect(self):
        from diffeoforge.anatomy_retention import prepare_projection_retention
        from diffeoforge.desktop.anatomy_retention_dialog import open_retention

        open_retention(
            self, self.choice["target"], partial(prepare_projection_retention, self.directory)
        )

    def _progress(self, row):
        from diffeoforge.pilot_common_projection import BUDGET

        if self.runner is None or not self.cancel_run.isEnabled():
            return
        event = row.get("worker_event") or {}
        payload = event.get("payload") or {}
        iteration = payload.get("iteration")
        if event.get("kind") == "progress" and type(iteration) is int:
            self.progress_bar.setRange(0, BUDGET)
            self.progress_bar.setValue(iteration)
            self.progress_bar.setFormat("Iteration %v of up to %m")
            self.status.setText("Transferring the approved shape…" if self.operation == "projection"
                                else "Fitting the original specimen…")
        elif row.get("event") == "qualification_phase":
            self.progress_bar.setRange(0, 0)
            self.status.setText(row.get("message") or "Checking the saved common fit…")
        elif self.progress_bar.maximum() == 0 and payload.get("message"):
            self.status.setText(str(payload["message"]))

    def _cancel(self):
        if self.runner:
            self.runner.request_cancel()
            self.cancel_run.setEnabled(False)
            self.status.setText("Cancellation requested. Waiting for the native step to finish.")

    def _failed(self, key, message):
        self.runner = self.operation = self._finished_operation = None
        self.timer.stop()
        self.elapsed.hide()
        notify(self, "Common fit needs attention", "Open the transfer to inspect its status.",
               warning=True)
        self.progress_bar.hide()
        self.cancel_run.hide()
        self.setProperty("processRecordingWaiting", False)
        self.close_button.setEnabled(True)
        self._show_action("refresh", "Recheck saved steps", message)

    def reject(self):
        if self.operation is None:
            self.finished.emit()


def open_projection(window, snapshot, choice):
    """Switch views inside the pilot. Only an explicit Run dispatches a fit."""
    if (window._projection_page is not None or window._worker is not None
            or window._view_loading or window._review_saving or window._restoring_search
            or window._view_closed or snapshot is not window.snapshot):
        return
    page = CommonProjectionDialog(window, snapshot, choice)
    window._projection_page = page
    previous_title = window.pilot_title.text()
    window.pilot_title.setText("Common fit")
    window._pilot_body.setEnabled(False)
    window._pilot_pages.addWidget(page)
    window._pilot_pages.setCurrentWidget(page)
    window._details_toggle.toggled.connect(page.details_pane.setVisible)
    page.details_pane.setVisible(window._details_toggle.isChecked())
    window.finished.connect(page.preview.cancel)

    def finish():
        if window._projection_page is not page:
            return
        window._projection_page = None
        window._pilot_pages.setCurrentWidget(window._pilot_body)
        window._pilot_body.setEnabled(True)
        window._pilot_pages.removeWidget(page)
        window.pilot_title.setText(previous_title)
        page.deleteLater()
        if page.successor is not None:
            window._succeeded(page.successor)
        elif page.stage_finished:
            window._render()

    page.finished.connect(finish)
