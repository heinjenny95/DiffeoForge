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
from diffeoforge.desktop.pilot_live_preview import PilotLivePreviewPanel
from diffeoforge.desktop.pilot_preview import load_pilot_preview
from diffeoforge.desktop.pilot_shared_steps import progress_widget, verified_controls
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.desktop.shared_live_preview import SharedApproval, test_number


def _saved_steps(directory, choice):
    from diffeoforge import pilot_common_projection as transfer

    if not directory.exists():
        return {}
    if transfer.contract(directory)["choice"] != choice:
        raise ValueError("These shared settings belong to a different check. Reopen the pilot.")
    return transfer.status(directory)


def _check_issue(retention, numerical):
    """Keep the decision short. Full measurements remain in Compare saved anatomy."""
    notes = []
    if retention.get("status") == "regression":
        worse = {row["area"] for row in retention.get("rows", ()) if row["change"] == "worse"}
        if worse:
            scope = ["the whole specimen"] if None in worse else []
            count = len(worse - {None})
            if count:
                scope.append(f"{count} saved area" + ("s" if count != 1 else ""))
            notes.append(f"Distances increased for {' and '.join(scope)} compared with "
                         "the approved fit.")
        elif retention.get("summary"):
            notes.append(retention["summary"])
    elif retention.get("status") == "unmeasured":
        notes.append("Some areas could not be verified against the approved fit.")
    if numerical.get("passed") is not True:
        count = numerical.get("new_intersection_faces")
        notes.append(f"New intersection flags on {count} face" + ("s." if count != 1 else ".")
                     if count else "The numerical checks did not pass.")
    return " ".join(notes)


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
        view = getattr(parent, "_prepared_view", None)
        guidance = (view.guidance or {}) if view and view.snapshot is snapshot else {}
        self.approved_test = test_number(guidance, choice.get("approved_reference"))
        self.approved_suffix = f" · Test {self.approved_test}" if self.approved_test else ""
        self.directory = transfer.default_directory(snapshot, choice)
        self.runner = None
        self.operation = None
        self.next_action = None
        self.successor = None
        self.stage_finished = False
        self._finished_operation = None
        # A two-step start applies only to this page and this click. Never infer
        # permission to run from a saved receipt, a retry or a recovery operation.
        self._both_on_click = False
        self._continue_check = False
        self.recovery_run = None
        self.saved_projection_check = False
        self.saved_original_check = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.stage = QLabel(objectName="sectionTitle")
        self.stage.setWordWrap(True)
        layout.addWidget(self.stage)
        from diffeoforge.desktop.compute_status import ComputeStatus

        self.compute_status = ComputeStatus()
        self.compute_status.reset(getattr(getattr(parent, "compute_status", None), "choice", None))
        layout.addWidget(self.compute_status)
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
        # A legacy run, the initial wait, or disabling snapshots must keep
        # the previous saved comparison available, with its own label.
        self.saved = QWidget()
        saved = QVBoxLayout(self.saved)
        saved.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.saved, 1)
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
        saved.addWidget(self.loading, 1)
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
        saved.addWidget(self.preview_panel, 1)
        self._live_token = None
        self.live = PilotLivePreviewPanel(
            self, active=lambda: self.runner is not None and self.cancel_run.isEnabled()
        )
        self.live.frame_visible.connect(self.saved.setHidden)
        body.addWidget(self.live)
        self.details_pane = QFrame()
        self.details_pane.setObjectName("workflowDetails")
        self.details_pane.setFixedWidth(220)
        detail = QVBoxLayout(self.details_pane)
        counts = getattr(parent, "_shared_counts", None) or ()
        detail.addWidget(progress_widget(
            "shared", *counts, controls=getattr(parent, "_shared_controls", None),
            trial_controls=verified_controls(guidance, choice.get("basis_reference")),
        ))
        count = choice.get("approved_region_count", 0)
        area_note = f" and {count} saved {'area' if count == 1 else 'areas'}" if count else ""
        detail.addWidget(QLabel("Scope", objectName="sectionTitle"))
        instruction = QLabel(f"Whole specimen{area_note}. Your approved fit stays saved.")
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
        self.finished.connect(self.live.clear)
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
        self.reconstruction.setText("Saved · " + {
            "approved": "Approved individual fit (blue)",
            "projection": "Shared starting shape (blue)",
            "original": "Shared fit (blue)",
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
        cancellable = self.runner is not None or self._continue_check
        self.cancel_run.setVisible(cancellable)
        self.cancel_run.setEnabled(cancellable)
        self.close_button.setEnabled(False)
        self.status.setText(text)
        self.setProperty("processRecordingWaiting", True)
        self.loader.request_operation(operation, fn)

    def _refresh(self):
        if self.operation:
            return
        self._start(
            "status",
            "Checking saved results…",
            partial(_saved_steps, self.directory, self.choice),
        )

    def _show_action(self, action, label, help_text, *, run_both=False):
        from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis

        self.next_action = action
        self._both_on_click = run_both
        self.primary.setText(label)
        self.primary.setEnabled(action is not None)
        self.primary.setVisible(action is not None)
        self.status.setText(help_text)
        _set_action_emphasis(self.close_button, action is None)

    def _blocked(self, value, stage):
        # A check may have finished while another page showed stale guidance.
        # Re-evaluate the next pilot action when leaving this result.
        self.stage_finished = True
        issue = _check_issue(
            value.get(stage + "_retention", {}), value.get(stage + "_numerical", {})
        )
        if stage == "projection":
            self.stage.setText("Stopped after step 1 · Your approved fit is safe")
        else:
            self.stage.setText("Shared fit needs review")
            if value.get("approved") is False:
                issue = "You rated this fit as needing improvement. " + issue
        message = (issue + " Return to the pilot to plan the next common fit.").strip()
        self._show_action(None, "", message)

    def _loaded(self, key, value):
        from diffeoforge import pilot_common_projection as transfer

        if self.operation and key != self.operation:
            return
        self._stop_live()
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
                   "Compare the shared fit with the original and record your decision.")
            self._review(value)
            return
        if key != "status":
            self._finished_operation = key
            if key in {"projection", "original", "save"}:
                self.stage_finished = True
            self._refresh()
            return
        finished, self._finished_operation = self._finished_operation, None
        follow, self._continue_check = self._continue_check, False
        projection, original = value.get("projection"), value.get("original")
        self.saved_projection_check = projection == "verify_saved"
        self.saved_original_check = value.get("original_check")
        self.recovery_run = Path(value["previous_run"]) if projection == "recovery" else None
        self.refresh_status.setVisible(self.recovery_run is not None)
        ready = projection == "completed"
        self._show_preview("original" if original == "completed" else
                           "projection" if ready else "approved")
        self.stage.setText(
            "Review the shared fit" if original == "completed" else
            "2 of 2 · Fit the original specimen" if ready and value.get("can_fit_original") else
            "1 of 2 · Match the approved individual fit" + self.approved_suffix
        )
        self.inspect.setVisible(ready)
        self.inspect.setEnabled(ready)
        fresh = (original == "pending" and not value.get("original_directory")
                 and not value.get("message") and value.get("approved") is None)
        if not value or (projection == "pending" and fresh):
            self._show_action(
                "projection" if value else "prepare",
                "Run shared check",
                "Step 2 fits the original specimen automatically only if step 1 "
                f"passes its checks. Up to {transfer.BUDGET} iterations per step.",
                run_both=True,
            )
        elif original == "completed":
            approved = value.get("approved")
            original_check = value.get("original_retention", {})
            numerical = value.get("original_numerical", {}).get("passed") is True
            if original_check.get("status") != "comparable" or not numerical or approved is False:
                self._blocked(value, "original")
            elif value.get("can_attach") is True:
                self.stage.setText("Shared fit approved")
                self._show_action(
                    "attach",
                    "Use reviewed common fit",
                    "You approved this fit. Use it to continue with the same shared settings.",
                )
            else:
                self.stage.setText("Waiting for your review")
                self._show_action(
                    "review",
                    "Review fit to original",
                    "Checks passed. Compare the shared fit with the original specimen.",
                )
        elif "running" in (projection, original):
            self.progress_bar.setRange(0, 0)
            self.progress_bar.show()
            self._show_action(
                "refresh",
                "Refresh status",
                "A shared fit is running. Refresh to see whether it has finished.",
            )
        elif self.recovery_run is not None:
            self._show_action(
                "recover",
                "Recover stopped fit",
                "The first step has no recorded outcome. If the backend is still running, "
                "wait and refresh. After a crash, confirm that its processes have stopped "
                f"before recovering the saved run.\n{self.recovery_run}",
            )
        elif projection == "verify_saved":
            self.stage.setText("1 of 2 · Check the saved fit")
            self._show_action(
                "projection",
                "Check saved shape",
                "The first fit finished. Verify the saved result before starting step 2.",
            )
        elif projection == "interrupted":
            self._show_action(
                "projection",
                f"Retry step 1 · up to {transfer.BUDGET} iterations",
                "The first fit was interrupted. Retry starts a separate run.",
            )
        elif ready and value.get("can_fit_original") is not True:
            self._blocked(value, "projection")
        elif ready and original == "verify_saved" and self.saved_original_check:
            self.stage.setText("2 of 2 · Check the saved fit")
            self._show_action(
                "original",
                "Recover saved fit and resume checks" if self.saved_original_check["recovery"]
                else "Resume checks on saved fit",
                "The fit to the original finished. Verify the saved result without fitting again.",
            )
        elif ready and original in {"unresolved", "verify_saved"}:
            self.stage.setText("2 of 2 · Fit status uncertain")
            self._show_action(
                "refresh",
                "Refresh status",
                "The second fit may still be running or its saved files could not be verified. "
                "Check the saved pilot before retrying.",
            )
        elif ready:
            self._show_action(
                "original",
                f"Run fit to original · up to {transfer.BUDGET} iterations",
                "Step 1 passed. Use its result as the starting fit for the original specimen.",
            )
        else:
            self._show_action(
                "projection",
                f"Run first step · up to {transfer.BUDGET} iterations",
                "Match the approved shape with the shared settings.",
            )
        if value.get("message"):
            self.status.setText(self.status.text() + "\n" + value["message"])
        # Consume this click once at each boundary. A fresh runner verifies the
        # receipt, provenance and numerical checks again before starting step 2.
        if follow and fresh and (
            (finished == "prepare" and projection == "pending")
            or (finished == "projection" and self.next_action == "original"
                and value.get("projection_retention", {}).get("status") == "comparable"
                and value.get("projection_numerical", {}).get("passed") is True)
        ):
            self._dispatch()
            return
        if finished in {"projection", "original", "recover"}:
            next_step = self.primary.text() if self.next_action else self.close_button.text()
            notify(self, "Common-fit step finished", f"Next step: {next_step}.")

    def _dispatch(self):
        from diffeoforge import pilot_common_projection as transfer
        from diffeoforge.reference_calibration_study import load_reference_calibration_study

        if self.operation:
            return
        action = self.next_action
        self._continue_check = self._both_on_click
        if action == "refresh":
            self._refresh()
        elif action == "recover":
            from diffeoforge.pilot_projection_worker import recover_projection

            run = self.recovery_run
            choice = QMessageBox.warning(
                self,
                "Confirm the fit has stopped",
                "Confirm that DiffeoForge, Deformetrica, WSL and container processes have "
                f"stopped writing to this run.\n\n{run}\n\nRecovery verifies and records "
                "the terminal result. A new fit requires a separate start.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if choice == QMessageBox.StandardButton.Yes:
                self._start(
                    action,
                    "Verifying the stopped fit…",
                    lambda: recover_projection(
                        self.directory,
                        run,
                        confirm_process_stopped=True,
                    ),
                )
        elif action == "prepare":
            self._start(
                action,
                "Preparing the approved fit and shared settings…",
                lambda: transfer.prepare(self.snapshot, self.choice, self.directory),
            )
        elif action in {"original", "projection"}:
            from diffeoforge.desktop.reference_execution_controller import (
                ReferenceExecutionController,
            )

            # Only an actual native launch has a preview. Saved checks, retries
            # of verification and stage transitions never claim a running fit.
            token = self._live_token = object()

            def controller(request):
                worker = ReferenceExecutionController(request)
                try:
                    run = request.destination.resolve()
                    if run.is_relative_to(self.directory.resolve()):
                        self.progress.emit(dict(event="preview_started", token=token,
                                                run=run, request_id=request.request_id))
                except (OSError, ValueError, RuntimeError):
                    pass  # The display must never prevent native dispatch.
                return worker

            self.runner = transfer.ProjectionRunner(self.directory, controller_factory=controller)
            operation = (
                self.runner.run_original if action == "original" else self.runner.run_projection
            )
            checking = (self.saved_projection_check if action == "projection"
                        else self.saved_original_check is not None)
            if checking and action == "original":
                operation = partial(operation, saved_check=self.saved_original_check)

            def event(row):
                if isinstance(row, dict) and (
                    "worker_event" in row or row.get("event") in {
                        "qualification_phase", "qualification_progress",
                    }
                ):
                    self.progress.emit(dict(row, token=token))

            self._start(
                action,
                "Checking the saved fit without refitting…" if checking else
                "Preparing the shared model…",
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
            dialog.setWindowTitle("Review shared fit against the original specimen")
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
            review["expected_revision"] = snapshot.visual_review_revisions.get(
                candidate.candidate_id
            )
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

    def _stop_live(self):
        self.compute_status.finish()
        if self._live_token is None:
            return
        self._live_token = None
        self.live.clear()

    def _progress(self, row):
        from diffeoforge.pilot_common_projection import BUDGET

        if (self.runner is None or not self.cancel_run.isEnabled()
                or "token" in row and row["token"] is not self._live_token):
            return
        if row.get("event") == "preview_started":
            self.compute_status.begin(row["request_id"])
            ref = self.choice.get("approved_reference")
            if not ref:
                return
            self.live.set_run(
                row["run"], row["request_id"],
                approved=SharedApproval(
                    ref, directory=self.directory, choice=self.choice,
                    transfer=self.operation == "projection",
                    approved_test=self.approved_test,
                ),
            )
            return
        event = row.get("worker_event") or {}
        payload = event.get("payload") or {}
        if event:
            self.compute_status.worker(event.get("request_id"), event.get("kind"), payload)
        elif row.get("event") in {"qualification_phase", "qualification_progress"}:
            self.compute_status.finish()
        iteration = payload.get("iteration")
        step = 1 if self.operation == "projection" else 2
        phase = payload.get("phase") if event.get("kind") == "phase" else None
        if row.get("event") in {"qualification_phase", "qualification_progress"}:
            from diffeoforge.desktop.reference_calibration_dialog import _qualification_labels

            self.stage.setText("1 of 2 · Checking the match to the approved fit"
                               if step == 1 else "2 of 2 · Checking the fit to the original")
            self.progress_bar.setRange(0, 0)
            if row["event"] == "qualification_progress":
                activity, detail = _qualification_labels(row)
                self.status.setText(" · ".join(filter(None, (activity, detail))))
            else:
                self.status.setText(row.get("message") or "Checking the shared fit…")
        elif phase in {"finalize", "verify_result"} or payload.get("state") == "exporting":
            self.progress_bar.setRange(0, 0)
            self.status.setText("Saving and verifying the fit before quality checks…")
        elif phase in {"verify_request", "prepare", "preflight"}:
            self.status.setText("Checking the inputs and preparing the shared model…")
        elif phase == "execute" or (event.get("kind") == "progress" and type(iteration) is int):
            if step == 1:
                self.stage.setText("1 of 2 · Matching the approved individual fit"
                                   + self.approved_suffix)
                self.status.setText(
                    "If checks pass, the fit to the original starts automatically."
                    if self._continue_check else
                    "If checks pass, you can start the fit to the original."
                )
            else:
                self.stage.setText("2 of 2 · Fitting the original specimen")
                self.status.setText("Using the result of step 1. Review the fit if checks pass.")
            if type(iteration) is int:
                # The two fits have different targets and separate iteration budgets.
                self.progress_bar.setRange(0, BUDGET)
                self.progress_bar.setValue(iteration)
                self.progress_bar.setFormat(f"Step {step} · %v of %m iterations")
        elif self.progress_bar.maximum() == 0 and payload.get("message"):
            self.status.setText(str(payload["message"]))

    def _cancel(self):
        self._continue_check = False
        self._stop_live()
        self.cancel_run.setEnabled(False)
        if self.runner:
            self.runner.request_cancel()
            self.status.setText("Cancellation requested. Waiting for the current step to finish.")
        else:
            self.status.setText("Finishing the current check. No further fit will start.")

    def _failed(self, key, message):
        self._continue_check = False
        self._stop_live()
        self.runner = self.operation = self._finished_operation = None
        self.timer.stop()
        self.elapsed.hide()
        notify(self, "Shared fit needs attention", "Open the pilot to inspect its status.",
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
    window.pilot_title.setText("Shared model calibration")
    window._pilot_body.setEnabled(False)
    window._pilot_pages.addWidget(page)
    window._pilot_pages.setCurrentWidget(page)
    window._details_toggle.toggled.connect(page.details_pane.setVisible)
    page.details_pane.setVisible(window._details_toggle.isChecked())
    window.finished.connect(page.preview.cancel)
    window.finished.connect(page.live.clear)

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
