"""Desktop review and execution dialog for staged Deformetrica calibration."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QObject, QRunnable, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QKeyEvent,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop import pilot_same_areas
from diffeoforge.desktop.activity import ActivityPool
from diffeoforge.desktop.calibration_comparison_widget import (
    CalibrationComparisonCanvas3D,
)
from diffeoforge.desktop.full_review_policy import FullGeometryReviewMixin
from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.desktop.notifications import notify
from diffeoforge.desktop.pilot_adaptive_display import (
    adaptive_phase,
    automatic_areas,
    local_scope,
    progress_description,
)
from diffeoforge.desktop.pilot_final_progress import FinalPilotProgress, announce, reset_status
from diffeoforge.desktop.pilot_inspection import finish_inspection, request_inspection
from diffeoforge.desktop.pilot_resolution_progress import resolution_labels
from diffeoforge.desktop.pilot_shared_progress import SharedProgress
from diffeoforge.desktop.pilot_view_preparation import prepare_pilot_view
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.desktop.reference_calibration_presentation import (
    ATLAS_HANDOFF,
    FINAL_CHECK_NOTES,
    FINISH_PILOT,
    OBJECTIVE_HELP,
    OBJECTIVE_WINDOW,
    SMALL_CHANGE_HELP,
    CalibrationTradeoffAssessment,
    afk_return_summary,
    automatic_check_summary,
    candidate_option_label,
    candidate_parameter_summary,
    candidate_tradeoff_assessments,
    completed_pilot_optimizer_details,
    continuation_progress,
    final_stage_check_summary,
    final_stage_next_step,
    stage_guidance,
    stage_options_rejected,
    technical_metric_text,
)
from diffeoforge.reference_calibration import (
    CalibrationCandidate,
)
from diffeoforge.reference_calibration_study import (
    CalibrationStudyCandidateState,
    ReferenceCalibrationStudyRunner,
    ReferenceCalibrationStudySnapshot,
    calibration_candidate_run_directory,
    load_reference_calibration_study,
    normalized_candidate_subject_fit,
    record_reference_calibration_candidate_review,
    record_reference_calibration_iteration_limit_selection,
    record_reference_calibration_provisional_override,
    record_reference_calibration_stage_review,
)
from diffeoforge.result_report import collect_run_report
from diffeoforge.runs import run_file_io_path, run_io_path

_OPTIMIZER_CHECK_PREFIXES = ("qualification-", "continue-")
MARK_IMPROVEMENT = "show where this needs improvement"

_FEASIBILITY_PARAMETER_LABELS = {
    "attachment_kernel_width": "surface-matching detail width",
    "deformation_kernel_width": "deformation spread width",
    "initial_control_point_spacing": "control-point spacing",
    "noise_std": "fit-versus-smoothness setting",
}


def _set_action_emphasis(button: QPushButton, emphasized: bool) -> None:
    """Apply the shared primary/secondary action role immediately."""

    button.setObjectName("primary" if emphasized else "secondary")
    style = button.style()
    style.unpolish(button)
    style.polish(button)
    button.updateGeometry()
    button.update()


def _set_choice_emphasis(combo: QComboBox, emphasized: bool) -> None:
    """Highlight the next required selection control."""

    combo.setObjectName("primaryChoice" if emphasized else "")
    style = combo.style()
    style.unpolish(combo)
    style.polish(combo)
    combo.update()


def _qualification_labels(event: Mapping[str, object]) -> tuple[str, str]:
    """Keep the live task separate from check counters and the cumulative clock."""
    resolution = resolution_labels(event)
    if resolution:
        return resolution
    phase = event.get("phase")
    if phase == "integration_cached":
        return "Reusing verified time-resolution check", "No computation was started."
    if phase == "optimizer_check":
        return "Checking optimizer stability", (
            f"Up to {event['iterations']} tighter-tolerance iterations. Saved model retained."
        )
    if phase == "optimizer_continuation":
        return "Continuing saved checkpoint", (
            f"{event['initial_iteration']} → {event['maximum_iterations']} total iterations "
            f"(+{event['iterations']} allowance). Same parameters and tolerance."
        )

    details = []
    current = event.get("refinement_pass")
    if current is not None:
        step = "Checking surface detail"
        maximum = event.get("refinement_maximum")
        details.append(f"Pass {current}" + (f" (max {maximum})" if maximum is not None else ""))
    elif event["event"] == "qualification_phase":
        # This also covers preflight before an optimizer has started.
        step = None
        details.append(str(event["message"]))
    else:
        step = event.get("check_step") or "Checking the saved surface"

    elapsed = event.get("qualification_elapsed_seconds")
    if elapsed is None:
        elapsed = event.get("elapsed_seconds")
        timing = "this step"
    else:
        timing = "checking"
    if elapsed is not None:
        seconds = float(elapsed)
        duration = f"{seconds / 60:.1f} min" if seconds >= 60 else f"{int(seconds)} s"
        details.append(f"{duration} {timing}")
    if "timepoints" in event:
        details.append(f"{event['timepoints']} time points")
    total = event.get("total_subjects")
    if isinstance(total, int) and total > 1 and "completed_subjects" in event:
        details.append(f"{event['completed_subjects']} / {total} specimens written")
    return (f"Fit complete · {step}" if step else "Pilot checks"), " · ".join(details)


@dataclass(frozen=True)
class CalibrationQcPair:
    """One bound original/reconstruction pair for visual calibration QC."""

    pair_id: str
    label: str
    original_path: Path
    reconstruction_path: Path
    required: bool
    original_sha256: str | None = None
    reconstruction_sha256: str | None = None
    inspection_markers: tuple[tuple[str, tuple[float, float, float]], ...] = ()
    rating_reference: dict | None = None
    fit_distance_label: str = ""


def collect_calibration_qc_pairs(
    study_directory: Path,
    candidate: CalibrationStudyCandidateState,
) -> tuple[CalibrationQcPair, ...]:
    """Collect the initial-template/atlas and subject/reconstruction comparisons."""

    if candidate.run_directory is None:
        raise ValueError("Candidate has no completed run directory")
    root = study_directory.resolve()
    subjects_directory = (root / "inputs" / "subjects").resolve()
    template_directory = (root / "inputs" / "template").resolve()
    if not subjects_directory.is_dir() or not template_directory.is_dir():
        raise ValueError("Calibration study inputs are incomplete")
    subject_paths = {
        path.name: path.resolve() for path in subjects_directory.iterdir() if path.is_file()
    }
    template_paths = tuple(
        sorted(
            (path.resolve() for path in template_directory.iterdir() if path.is_file()),
            key=lambda path: path.name.casefold(),
        )
    )
    if len(template_paths) != 1:
        raise ValueError("Calibration study must contain exactly one bound template")

    run_directory = calibration_candidate_run_directory(candidate)
    fixed_state_evaluation = (
        (candidate.metrics or {}).get("metric_version") == "fixed-state-resolution-adoption-v1"
    )
    if fixed_state_evaluation:
        from diffeoforge.reference_resolution_adoption import inventory

        output_inventory = inventory(root, candidate)
    else:
        output_inventory = collect_run_report(run_directory).inventory
    from diffeoforge.reference_calibration_study import _verify_manifest

    manifest = _verify_manifest(root)
    original_hashes = {r["filename"]: r["sha256"] for r in manifest["inputs"]["subjects"]}
    output_hashes = {str(r["path"]): str(r["sha256"]) for r in output_inventory}
    output = (run_directory / "output").resolve()
    output_io = run_io_path(output)
    atlas_path: Path | None = None
    reconstructions: dict[str, Path] = {}
    from diffeoforge.config import load_config

    object_id = load_config(candidate.config_path)["model"]["object_id"]
    for record in output_inventory:
        relative = PurePosixPath(str(record["path"]))
        name = relative.name
        resolved = output_io.joinpath(*relative.parts).resolve()
        if not resolved.is_file() or not resolved.is_relative_to(output_io):
            continue
        path = output / resolved.relative_to(output_io)
        if (f"__EstimatedParameters__Template_{object_id}__" in name
                or name.endswith(f"__EstimatedParameters__Template_{object_id}.vtk")
                or fixed_state_evaluation
                and name == "Evaluation__EstimatedParameters__Template_surface.vtk"):
            atlas_path = path
            continue
        native_name = f"__Reconstruction__{object_id}__subject_" in name
        saved_evaluation_name = (fixed_state_evaluation
                                and name.startswith("Evaluation__Reconstruction__subject_"))
        if not (native_name or saved_evaluation_name):
            continue
        encoded_source_name = name.split("__subject_", 1)[1]
        source_name = encoded_source_name.removesuffix(".vtk")
        reconstructions[source_name] = path
    if atlas_path is None:
        raise ValueError("Candidate run contains no final atlas VTK")
    missing = sorted(set(subject_paths) - set(reconstructions))
    unexpected = sorted(set(reconstructions) - set(subject_paths))
    if missing or unexpected:
        raise ValueError(
            "Original/reconstruction identity could not be matched exactly. "
            f"Missing reconstructions: {missing or 'none'}; "
            f"unexpected reconstructions: {unexpected or 'none'}"
        )

    from diffeoforge.regional_evaluation import endpoints

    evaluated = endpoints(candidate)
    if evaluated:
        if set(evaluated) != set(subject_paths):
            raise ValueError("Evaluated reconstructions do not cover the exact pilot cohort")
        reconstructions.update({name: Path(row["path"]) for name, row in evaluated.items()})

    pairs = [
        CalibrationQcPair(
            pair_id="atlas",
            label="Atlas overview — initial template vs final atlas",
            original_path=template_paths[0],
            reconstruction_path=run_file_io_path(atlas_path),
            required=False,
            original_sha256=manifest["inputs"]["template"]["sha256"],
            reconstruction_sha256=output_hashes[atlas_path.relative_to(output).as_posix()],
        )
    ]
    pairs.extend(
        CalibrationQcPair(
            pair_id=f"subject:{name}",
            label=f"Pilot specimen — {name}",
            original_path=path,
            reconstruction_path=run_file_io_path(reconstructions[name]),
            required=True,
            original_sha256=original_hashes[name],
            reconstruction_sha256=evaluated[name]["sha256"] if evaluated else output_hashes[
                reconstructions[name].relative_to(output).as_posix()
            ],
        )
        for name, path in sorted(
            subject_paths.items(),
            key=lambda item: item[0].casefold(),
        )
    )
    return tuple(pairs)


class _CalibrationSignals(QObject):
    event = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)
    finished = Signal(object)


class _CalibrationStageWorker(QRunnable):
    def __init__(
        self,
        runner: ReferenceCalibrationStudyRunner,
        *,
        complete_automatic_pilot: bool = False,
        adaptive_fit_search: bool = False,
        afk: bool = False,
        visual_approvals: Mapping[str, bool] | None = None,
        outward_safety_limits: Mapping[str, tuple[float, float]] | None = None,
        continuation: tuple[str, int] | None = None,
        specimen_fit: bool = False,
        specimen_action: tuple[str, str, int | dict] | None = None,
        retain_previous: bool = False,
        provisional_candidate_id: str | None = None,
        finish_candidate_id: str | None = None,
        early_screen: bool = False,
        screen_subjects: tuple[str, ...] | None = None,
        retry_screens: bool = False,
        screen_joint_choice: str | None = None,
        finer_resolution: bool = False,
        qualification: bool = False,
        qualification_source: str | None = None,
        qualification_iterations: int = 100,
        strict_optimizer: bool = False,
        finer_model: bool = False,
        adopt_resolution: bool = False,
        density_next: bool = False,
        stage_selection_id: str | None = None,
        provisional_override_id: str | None = None,
        integration_tolerances: Mapping[str, float] | None = None,
        guided_action: tuple[str, str | None, str | dict | None] | None = None,
    ) -> None:
        super().__init__()
        self.runner = runner
        self.previous_final_fit_ids: frozenset[str] | None = None
        self.guided_action = guided_action
        self.shared_run = None
        self.checked_screen = None
        self.shared_notice = None
        self.review_required = False
        self.continuation = continuation
        self.specimen_fit = specimen_fit
        self.specimen_action = specimen_action
        self.retain_previous = retain_previous
        self.provisional_candidate_id = provisional_candidate_id
        self.finish_candidate_id = finish_candidate_id
        self.early_screen = early_screen
        self.retry_screens = retry_screens
        self.screen_joint_choice = screen_joint_choice
        self.finer_resolution = finer_resolution
        self.qualification = qualification
        self.qualification_source = qualification_source
        self.qualification_iterations = qualification_iterations
        self.strict_optimizer = strict_optimizer
        self.finer_model = finer_model
        self.adopt_resolution = adopt_resolution
        self.density_next = density_next
        self.stage_selection_id = stage_selection_id
        self.provisional_override_id = provisional_override_id
        self.screen_subjects = screen_subjects
        self.integration_tolerances = integration_tolerances
        self.adaptive_fit_search = adaptive_fit_search
        self.complete_automatic_pilot = complete_automatic_pilot
        self.afk = afk
        self.outward_safety_limits = (
            dict(outward_safety_limits) if outward_safety_limits is not None else None
        )
        self.visual_approvals = dict(visual_approvals or {})
        self.signals = _CalibrationSignals()
        self._lock = threading.Lock()
        self._finished = False
        self.error_message = None

    @property
    def is_finished(self) -> bool:
        with self._lock:
            return self._finished

    def request_cancel(self) -> bool:
        with self._lock:
            if self._finished:
                return False
        if (self.finish_candidate_id is not None or self.stage_selection_id is not None
                or self.provisional_override_id is not None
                or (self.guided_action is not None and not self.shared_run)):
            return False  # Atomic completion verifies/saves evidence; no engine is running.
        return self.runner.request_cancel()

    @Slot()
    def run(self) -> None:
        def display_grid(sample):
            self.signals.event.emit(dict(event="time_resolution_preview", sample=sample))

        def emit(event):
            if event["event"] in {"candidate_completed", "adaptive_search_extended"}:
                snapshot = load_reference_calibration_study(self.runner.study_directory)
                for candidate in snapshot.candidates:
                    if candidate.metrics:
                        normalized_candidate_subject_fit(snapshot, candidate)
                event = dict(event, snapshot=snapshot)
            self.signals.event.emit(event)

        try:
            if self.guided_action is not None:
                from diffeoforge.reference_guided_pilot import next_action, upgrade

                action, identifier, goal = self.guided_action
                origin = self.runner.study_directory
                if self.checked_screen is not None:
                    from diffeoforge.pilot_cohort_screen import verify_decision

                    verify_decision(self.checked_screen, origin, self.guided_action)
                if action == "resume_recovered_fit_checks":
                    from diffeoforge.pilot_execution_recovery import resume_checks

                    result = resume_checks(self.runner, identifier, goal, emit)
                else:
                    result = (upgrade(self.runner.study_directory) if action == "upgrade" else
                              next_action(self.runner.study_directory, action, identifier,
                                          goal=goal))
                self.runner.study_directory = result.study_directory
                if self.shared_run:
                    from diffeoforge.desktop.pilot_shared_steps import matches_preparation

                    if self.runner._cancel_requested:
                        self.shared_notice = "Stopped before fitting. The shared fit is ready."
                    elif (action not in {"adaptive_form_model_check", "adaptive_common_continue"}
                          or not matches_preparation(result, self.shared_run, origin)):
                        self.shared_notice = ("The prepared settings changed. "
                                              "Check them before starting the fit.")
                    else:
                        emit(dict(event="shared_fit_prepared", snapshot=result))
                        if not self.runner._cancel_requested:
                            result = self.runner.run_current_stage(event_callback=emit)
                        else:
                            self.shared_notice = "Stopped before fitting. The shared fit is ready."
            elif self.stage_selection_id is not None:
                result, _assessment = record_reference_calibration_stage_review(
                    self.runner.study_directory, visual_approvals=self.visual_approvals,
                    selected_candidate_id=self.stage_selection_id,
                )
            elif self.provisional_override_id is not None:
                result, _assessment = record_reference_calibration_provisional_override(
                    self.runner.study_directory, visual_approvals=self.visual_approvals,
                    selected_candidate_id=self.provisional_override_id,
                )
            elif self.finish_candidate_id is not None:
                from diffeoforge.reference_pilot_completion import finish

                result, _assessment = finish(self.runner.study_directory, self.finish_candidate_id)
            elif self.provisional_candidate_id is not None:
                result, _assessment = record_reference_calibration_iteration_limit_selection(
                    self.runner.study_directory,
                    selected_candidate_id=self.provisional_candidate_id,
                )
            elif self.density_next:
                from diffeoforge.reference_control_density import run_next

                result = run_next(self.runner, event_callback=emit)
            elif self.adopt_resolution:
                from diffeoforge.reference_resolution_adoption import run

                result = run(
                    self.runner, candidate_id=self.qualification_source, event_callback=emit,
                    preview_callback=display_grid,
                )
            elif self.qualification:
                if self.finer_model or self.strict_optimizer:
                    from diffeoforge.reference_pilot_qualification import run

                    result = run(
                        self.runner,
                        event_callback=emit,
                        candidate_id=self.qualification_source,
                        iterations=self.qualification_iterations,
                        finer_model=self.finer_model,
                        preview_callback=display_grid,
                    )
                else:
                    from diffeoforge.reference_pilot_completion import run

                    result = run(
                        self.runner, event_callback=emit, candidate_id=self.qualification_source,
                        preview_callback=display_grid,
                    )
            elif self.finer_resolution:
                from diffeoforge.reference_integration_check import add_finer_resolution

                result = add_finer_resolution(self.runner.study_directory)
                emit(dict(event="integration_resolution_prepared", snapshot=result))
                result = self.runner.run_current_stage(event_callback=emit)
            elif self.screen_joint_choice is not None:
                from diffeoforge.reference_stage_screening import select_joint_option

                select_joint_option(self.runner.study_directory, self.screen_joint_choice)
                result = self.runner.run_current_stage(
                    event_callback=emit, candidate_ids={self.screen_joint_choice}
                )
            elif self.retry_screens:
                from diffeoforge.reference_stage_screening import retry_failed_screens

                result = retry_failed_screens(self.runner.study_directory)
            elif self.early_screen:
                from diffeoforge.reference_stage_screening import run_next_screen

                result = run_next_screen(
                    self.runner, subjects=self.screen_subjects, event_callback=emit
                )
            elif self.retain_previous:
                from diffeoforge.reference_stage_retention import keep_previous_fit

                result = keep_previous_fit(self.runner.study_directory)
            elif self.specimen_fit or self.specimen_action is not None:
                from diffeoforge.reference_sequential_fit import run_specimen_sequence

                result = run_specimen_sequence(
                    self.runner,
                    action=self.specimen_action,
                    event_callback=emit,
                )
            elif self.continuation is not None:
                current = load_reference_calibration_study(self.runner.study_directory)
                if current.current_stage and current.current_stage.order == 4:
                    from diffeoforge.reference_pilot_continuation import run

                    candidate_id, iterations = self.continuation
                    result = run(self.runner, candidate_id, iterations, event_callback=emit)
                    self.signals.succeeded.emit(result)
                    return
                from diffeoforge.reference_adaptive_calibration import create_selected_continuation
                from diffeoforge.reference_calibration_study import (
                    next_reference_calibration_search_extension_destination,
                )

                candidate_id, iterations = self.continuation
                destination = next_reference_calibration_search_extension_destination(
                    self.runner.study_directory
                )
                snapshot = create_selected_continuation(
                    self.runner.study_directory,
                    destination,
                    candidate_id=candidate_id,
                    iterations=iterations,
                )
                self.runner.study_directory = snapshot.study_directory
                emit(dict(event="selected_continuation_started", snapshot=snapshot))
                result = self.runner.run_current_stage(
                    event_callback=emit, integration_tolerances=self.integration_tolerances
                )
            elif self.adaptive_fit_search:
                from diffeoforge.reference_adaptive_calibration import run_adaptive_stage

                result = run_adaptive_stage(self.runner, event_callback=emit)
            elif self.complete_automatic_pilot:
                result = self.runner.run_complete_automatic_pilot(
                    event_callback=emit,
                    **(
                        {
                            "afk": True,
                            "visual_approvals": self.visual_approvals,
                            "afk_outward_safety_limits": self.outward_safety_limits,
                        }
                        if self.afk
                        else {}
                    ),
                )
            else:
                result = self.runner.run_current_stage(
                    event_callback=emit, integration_tolerances=self.integration_tolerances
                )
        except Exception as error:
            self.error_message = f"{type(error).__name__}: {error or 'Background task failed'}"
            self.signals.failed.emit(self.error_message)
        else:
            self.signals.succeeded.emit(result)
        finally:
            with self._lock:
                self._finished = True
            self.signals.finished.emit(self)


class _CompletedPilotRefinementWorker(QRunnable):
    def __init__(self, source, candidate_id):
        super().__init__()
        self.source, self.candidate_id = source, candidate_id
        self.signals = _CalibrationSignals()
        self.is_finished = False
        self.error_message = None

    def request_cancel(self):
        return False  # Immutable preparation only; no numerical process is running.

    @Slot()
    def run(self):
        try:
            from uuid import uuid4

            from diffeoforge.reference_adaptive_calibration import create_selected_continuation

            result = create_selected_continuation(
                self.source, self.source.parent / f"{self.source.name}-refine-{uuid4().hex[:8]}",
                candidate_id=self.candidate_id, iterations=300, reopen_completed=True,
            )
            self.signals.succeeded.emit(result)
        except Exception as error:
            self.error_message = str(error)
            self.signals.failed.emit(str(error))
        finally:
            self.is_finished = True
            self.signals.finished.emit(self)


class _FullscreenPilotDialog(QDialog):
    """Share a reversible, window-local full-screen action between pilot dialogs."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._windowed_state = None
        self.full_screen_button = QPushButton("Full screen")
        self.full_screen_button.setToolTip("Use the full screen (F11)")
        self.full_screen_button.clicked.connect(self._toggle_full_screen)
        _set_action_emphasis(self.full_screen_button, False)
        self._full_screen_shortcut = QShortcut(QKeySequence("F11"), self)
        self._full_screen_shortcut.activated.connect(self._toggle_full_screen)

    @Slot()
    def _toggle_full_screen(self) -> None:
        if self._windowed_state is not None:
            geometry, minimum, maximized = self._windowed_state
            self._windowed_state = None
            self.setMinimumSize(minimum)
            if maximized:
                self.showMaximized()
            else:
                self.showNormal()
                self.setGeometry(geometry)
            self.full_screen_button.setText("Full screen")
            self.full_screen_button.setToolTip("Use the full screen (F11)")
            return
        self._windowed_state = (self.geometry(), self.minimumSize(), self.isMaximized())
        self.setMinimumSize(0, 0)
        self.showFullScreen()
        self.full_screen_button.setText("Exit full screen")
        self.full_screen_button.setToolTip("Restore the previous window (F11 or Esc)")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._windowed_state is not None:
            self._toggle_full_screen()
            event.accept()
            return
        super().keyPressEvent(event)


def candidate_review_payload(dialog, candidate_id):
    subjects = tuple(p.original_path.name for p in dialog._pairs
                     if p.required and p.pair_id in dialog._reviewed_pair_ids)
    return dict(candidate_id=candidate_id, approved=dialog.review_passed,
                reviewed_subjects=subjects, anatomical_notes=dialog.anatomical_notes.text(),
                feature_observations=dialog.feature_observations,
                problem_regions={name: dialog.problem_regions[name] for name in subjects
                                 if dialog.problem_regions.get(name)},
                subject_decisions=dialog.subject_decisions,
                cleared_region_subjects=tuple(dialog.cleared_region_subjects),
                display_scopes={name: dialog.display_scopes[name] for name in subjects})


class _CalibrationCandidateViewerDialog(_FullscreenPilotDialog):
    """Review the atlas and all subject reconstructions from one immutable run."""

    def __init__(
        self,
        study_directory: Path,
        candidate: CalibrationStudyCandidateState,
        parent: QWidget | None = None,
        *,
        subject_fit: Mapping[str, float] | None = None,
        pairs: tuple[CalibrationQcPair, ...] | None = None,
        allow_plan_b: bool = False,
        read_only: bool = False,
        compare_preferences: bool = False,
        alternative_pairs: tuple = (),
        reviewed_fit: str | None = None,
        compact_review: bool = False,
        guided_feedback_context: dict | None = None,
        detected_area_source: dict | None = None,
        correction_warning_reasons: tuple[str, ...] | None = None,
        preview_cache: Path | None = None,
        joint_transfer: bool = False,
        common_model: bool = False,
    ) -> None:
        super().__init__(parent)
        if candidate.run_directory is None and not (read_only and pairs):
            raise ValueError("Candidate has no completed run directory")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setProperty("processRecordingPilotReview", True)
        self._pairs = (
            pairs if pairs is not None else collect_calibration_qc_pairs(study_directory, candidate)
        )
        self._preview_cache = preview_cache or study_directory / "display-cache"
        self._joint_transfer_source = (study_directory, candidate.candidate_id)
        self._marking_candidate = candidate
        self._brush_review = None
        self._check_local_brushes = (
            candidate.candidate_id == "guided-varifold" and not common_model and not joint_transfer
            and not (guided_feedback_context or {}).get("local_correction_scope")
        )
        self._mark_on_open: str | None = None
        self.display_scopes: dict[str, str] = {}
        self._fit = dict(subject_fit or {})
        self._pairs = tuple(
            sorted(
                self._pairs,
                key=lambda p: (
                    not p.required,
                    -self._fit.get(p.original_path.name, 0.0),
                    p.original_path.name,
                ),
            )
        )
        self.subject_decisions: dict[str, str] = {}
        self._reviewed_pair_ids: set[str] = set()
        self._required_pair_ids = {pair.pair_id for pair in self._pairs if pair.required}
        self._required_pair_indexes = tuple(
            index for index, pair in enumerate(self._pairs) if pair.required
        )
        self._review_decision: bool | None = None
        self._keep_as_plan_b = False
        self._allow_plan_b = allow_plan_b
        self._read_only = read_only
        self._compact_review = compact_review
        self._common_review = (guided_feedback_context or {}).get("common_review")
        self._review_prepared_seed = bool((guided_feedback_context or {}).get("prepared_seed"))
        self.fit_preferences = None
        self.guided_feedback = None
        self._guided_feedback_only = False
        self.use_for_correction = False
        self._correction_action = None
        self._valid_individual = not (compare_preferences or compact_review) or (
            candidate.status == "completed"
            and bool(candidate.metrics)
            and candidate.metrics.get("invalid_face_count") == 0
        )
        self._allow_plan_b = self._allow_plan_b and self._valid_individual
        self.feature_observations: dict[str, dict[str, object]] = {}
        self.problem_regions: dict[str, list[dict]] = {}
        self.cleared_region_subjects: set[str] = set()
        self._region_loader = PreviewMeshLoader(self)
        self._region_loader.loaded.connect(self._region_loaded)
        self._region_loader.failed.connect(
            lambda _key, message: self.review_gate.setText("Region marking unavailable: " + message)
        )
        self._region_loader.activity_changed.connect(
            lambda busy: self.setProperty("processRecordingWaiting", busy)
        )
        self.finished.connect(self._region_loader.cancel)
        self._mesh_loader = PreviewMeshLoader(self)
        self._mesh_loader.activity_changed.connect(
            lambda busy: self.setProperty("processRecordingWaiting", busy)
        )
        self._mesh_loader.loaded.connect(self._pair_loaded)
        self._mesh_loader.failed.connect(self._pair_failed)
        self.setWindowTitle(f"Visual registration check — {candidate.candidate_id}")
        # Screen geometry is in logical pixels, including on a scaled display.
        available = self.screen().availableGeometry()
        self.setMinimumSize(min(760, available.width() - 24), min(600, available.height() - 48))
        self.resize(min(1080, available.width() - 24), min(900, available.height() - 48))
        root = QVBoxLayout(self)
        body = QWidget()
        body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        root.addWidget(body, 3)
        self.body_scroll = QScrollArea()
        self.body_scroll.setAccessibleName("Fit assessment and review actions")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        feedback_body = QWidget()
        assessment = QVBoxLayout(feedback_body)
        assessment.setContentsMargins(0, 0, 0, 0)
        assessment.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.body_scroll.setWidget(feedback_body)
        root.addWidget(self.body_scroll, 1)
        title = QLabel("Does the reconstruction preserve the original anatomy?")
        if read_only:
            title.setText("Fit under review (orange) / Plan B (blue)")
        title.setObjectName("title")
        layout.addWidget(title)
        intro = QLabel(
            "Orange lines are the original pilot mesh. The blue surface is what "
            "Deformetrica reconstructed from the atlas. Where they overlap closely, "
            "the orange lines should sit on the blue surface."
        )
        intro.setWordWrap(True)
        self._comparison_intro = intro
        if read_only:
            intro.setText(
                "Compare the saved shapes. Close this view to return to your current fit."
            )
        layout.addWidget(intro)
        if self._common_review:
            seed = self._common_review["seed_label"]
            text = (f"This trial started from {seed}." if seed else
                    "This trial has no recorded starting fit to rate progress against.")
            if seed and not any(pair.rating_reference == self._common_review["numerical_seed"]
                                for _, _, pair in alternative_pairs):
                text += " Assess the anatomy against the original. Progress cannot be rated here."
            seed_info = QLabel(text)
            seed_info.setObjectName("commonNumericalSeed")
            seed_info.setWordWrap(True)
            assessment.addWidget(seed_info)
        instructions = QLabel(
            "What to check\n"
            "1. Open every pilot specimen in the list.\n"
            "2. Rotate it and inspect the anatomical features important to your study.\n"
            "3. Pass this option only if those features are preserved and you see no "
            "implausible local stretching, collapse, or warping."
        )
        instructions.setWordWrap(True)
        instructions.setObjectName("card")
        instructions_disclosure = InfoDisclosure("What to check", instructions)
        assessment.addWidget(instructions_disclosure)
        self.mesh_combo = QComboBox()
        for index, pair in enumerate(self._pairs):
            if pair.required:
                specimen_number = self._required_pair_indexes.index(index) + 1
                label = (
                    f"Specimen {specimen_number} of {len(self._required_pair_indexes)} "
                    f"— {pair.label}"
                )
            else:
                label = f"Optional overview — {pair.label}"
            self.mesh_combo.addItem(label, index)
        self.mesh_combo.currentIndexChanged.connect(self._load_selected)
        specimen_navigation = QHBoxLayout()
        self.previous_specimen_button = QPushButton("← Previous")
        self.previous_specimen_button.clicked.connect(lambda: self._navigate_required_specimen(-1))
        self.next_specimen_button = QPushButton("Show next specimen →")
        self.next_specimen_button.clicked.connect(lambda: self._navigate_required_specimen(1))
        _set_action_emphasis(self.previous_specimen_button, False)
        specimen_navigation.addWidget(self.previous_specimen_button)
        specimen_navigation.addWidget(self.mesh_combo, 1)
        specimen_navigation.addWidget(self.next_specimen_button)
        layout.addLayout(specimen_navigation)
        toggles = QHBoxLayout()
        self.show_original = QCheckBox("Show original (orange lines)")
        self.show_original.setChecked(True)
        self.show_reconstruction = QCheckBox("Show reconstruction (blue surface)")
        self.show_reconstruction.setChecked(True)
        toggles.addWidget(self.show_original)
        toggles.addWidget(self.show_reconstruction)
        self._detected_area_source = detected_area_source
        self._display_areas = ()
        self.show_detected_areas = QCheckBox("Show detected areas")
        self.show_detected_areas.setObjectName("showDetectedAreas")
        self.show_detected_areas.setToolTip(
            "Numbered circles show the projected search areas on the original. "
            "Rotate to check their depth.")
        self.show_detected_areas.setChecked(True)
        self.show_detected_areas.hide()
        self.show_original.toggled.connect(self.show_detected_areas.setEnabled)
        self.show_detected_areas.toggled.connect(self._toggle_detected_areas)
        toggles.addWidget(self.show_detected_areas)
        toggles.addStretch()
        reset = QPushButton("Reset view")
        reset.clicked.connect(lambda: self.canvas.reset_view())
        _set_action_emphasis(reset, False)
        toggles.addWidget(reset)
        self.joint_transfer_button = None
        if joint_transfer:
            self.joint_transfer_button = QPushButton("Compare with approved individual fit")
            self.joint_transfer_button.setObjectName("secondary")
            self.joint_transfer_button.clicked.connect(self._open_joint_transfer)
            self.joint_transfer_button.setEnabled(False)
            assessment.addWidget(self.joint_transfer_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addLayout(toggles)
        self.retention_button = None
        if self._common_review or joint_transfer:
            self.retention_button = QPushButton("Trace approved anatomy across stages")
            self.retention_button.clicked.connect(self._open_anatomy_retention)
            assessment.addWidget(self.retention_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.status = QLabel()
        self.status.setObjectName("statusSuccess")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.canvas = CalibrationComparisonCanvas3D(fit_review_viewport=True)
        self.canvas.setMinimumHeight(150)
        assessment.addWidget(self.canvas.original_detail, alignment=Qt.AlignmentFlag.AlignLeft)
        self.canvas.fullResolutionReadyChanged.connect(self._pair_original_presented)
        self.canvas.originalDetailRequested.connect(self._load_original_detail)
        self.show_original.toggled.connect(self.canvas.set_show_original)
        self.show_reconstruction.toggled.connect(self.canvas.set_show_reconstruction)
        if compare_preferences and not read_only and self._valid_individual:
            from diffeoforge.desktop.fit_preference_dialog import FitPreferencePanel

            self.fit_preferences = FitPreferencePanel(
                study_directory, self, current_canvas=self.canvas
            )
            title.setText("Fit inspection")
            intro.setText(
                "Orange: original specimen. Blue: reconstructed surface. "
                "Both views share camera and scale."
            )
            instructions_disclosure.hide()
            self.previous_specimen_button.hide()
            self.next_specimen_button.hide()
            self.mesh_combo.hide()
            reset.hide()
            self.status.hide()
            layout.addWidget(self.fit_preferences, 1)
            self._allow_plan_b = False  # Rejected improvements now retain the best automatically.
        else:
            layout.addWidget(self.canvas, 1)
        if alternative_pairs:
            from diffeoforge.desktop.saved_fit_comparison import SavedFitComparison

            layout.removeWidget(self.canvas)
            self.saved_comparison = SavedFitComparison(
                self.canvas, alternative_pairs, self, cache_directory=self._preview_cache,
                common_review=self._common_review, fit_review_viewport=True,
                reviewed_fit=reviewed_fit)
            toggles.insertWidget(2, self.saved_comparison.toggle)
            layout.addWidget(self.saved_comparison, 1)
            self.finished.connect(self.saved_comparison.loader.cancel)
        if compact_review and not self._common_review and guided_feedback_context:
            from diffeoforge.desktop.pilot_area_progress import add_review_progress

            add_review_progress(
                layout, guided_feedback_context, getattr(self, "saved_comparison", None))
        canvas_help = QLabel(
            "Controls: drag to rotate; right-drag to pan; use the mouse wheel to "
            "zoom; double-click to reset the view."
        )
        canvas_help.setObjectName("hint")
        canvas_help.setWordWrap(True)
        canvas_help.setVisible(self.fit_preferences is None)
        assessment.addWidget(canvas_help)
        self.specimen_decision = QComboBox()
        self.specimen_decision.setAccessibleName("Surface fit of this specimen")
        for label, value in (
            ("This specimen: not assessed", "unassessed"),
            ("Fit and anatomy preserved", "pass"),
            ("Does not fit / anatomy lost", "fail"),
            ("Uncertain — needs review", "uncertain"),
        ):
            self.specimen_decision.addItem(label, value)
        self.specimen_decision.currentIndexChanged.connect(self._store_specimen_decision)

        feature_box = QWidget()
        feature_layout = QVBoxLayout(feature_box)
        feature_layout.setContentsMargins(0, 0, 0, 0)
        tip_help = QLabel(
            "Optional study-specific feature check — name the feature or region that "
            "matters for this dataset. Record whether it is preserved. Add paired counts "
            "only when counting is meaningful. These are your observations."
        )
        tip_help.setWordWrap(True)
        feature_layout.addWidget(tip_help)
        self.mark_region_button = QPushButton("Mark a problem region on the original")
        self.mark_region_button.clicked.connect(self._mark_region)
        feature_layout.addWidget(self.mark_region_button)
        self.feature_criterion = QLineEdit()
        self.feature_criterion.setMaxLength(500)
        self.feature_criterion.setPlaceholderText("Feature or region for this dataset")
        self.feature_criterion.setAccessibleName("Study-specific anatomical criterion")
        self.feature_criterion.textChanged.connect(self._store_feature_check)
        self.feature_judgement = QComboBox()
        for label, value in (
            ("Not assessed", "unassessed"),
            ("Preserved", "preserved"),
            ("Not preserved", "not_preserved"),
            ("Uncertain", "uncertain"),
        ):
            self.feature_judgement.addItem(label, value)
        self.feature_judgement.currentIndexChanged.connect(self._store_feature_check)
        feature_controls = QHBoxLayout()
        feature_controls.addWidget(self.feature_criterion, 1)
        feature_controls.addWidget(self.feature_judgement)
        feature_layout.addLayout(feature_controls)
        tip_controls = QHBoxLayout()
        self.original_feature_count = QSpinBox()
        self.reconstruction_feature_count = QSpinBox()
        for label, spin in (
            ("Original count (optional)", self.original_feature_count),
            ("Reconstruction count (optional)", self.reconstruction_feature_count),
        ):
            spin.setRange(-1, 999)
            spin.setSpecialValueText("Not counted")
            spin.setValue(-1)
            spin.setAccessibleName(label)
            spin.valueChanged.connect(self._store_feature_check)
            tip_controls.addWidget(QLabel(label))
            tip_controls.addWidget(spin)
        feature_layout.addLayout(tip_controls)
        assessment.addWidget(InfoDisclosure("Optional anatomical checks", feature_box))

        self.decision_panel = QFrame()
        policy = self.decision_panel.sizePolicy()
        policy.setRetainSizeWhenHidden(not read_only)
        self.decision_panel.setSizePolicy(policy)
        self.decision_panel.setObjectName("card")
        decision_layout = QVBoxLayout(self.decision_panel)
        feature_layout.removeWidget(self.mark_region_button)
        self.mark_region_button.setText("Correct this fit")
        region_controls = QHBoxLayout()
        region_controls.addWidget(self.mark_region_button)
        self.clear_regions_button = QPushButton("Clear marked areas")
        self.clear_regions_button.clicked.connect(self._clear_regions)
        region_controls.addWidget(self.clear_regions_button)
        self.manage_regions_button = QPushButton("Manage marked areas")
        self.manage_regions_button.clicked.connect(self._manage_regions)
        region_controls.addWidget(self.manage_regions_button)
        decision_layout.addLayout(region_controls)
        self.region_summary = QLabel()
        self.region_summary.setWordWrap(True)
        decision_layout.addWidget(self.region_summary)
        if self.fit_preferences:
            self.fit_preferences.layout().removeWidget(self.fit_preferences.feedback_controls)
            decision_layout.addWidget(self.fit_preferences.feedback_controls)
            decision_layout.addWidget(QLabel("Accept or reject this fit"))
            self.fit_preferences.selectionChanged.connect(self._update_review_progress)
        individual_assessment = InfoDisclosure(
            "Optional individual assessment", self.specimen_decision
        )
        individual_assessment.setVisible(self.fit_preferences is None)
        assessment.addWidget(individual_assessment)
        self.review_progress = QLabel()
        self.review_progress.setWordWrap(True)
        decision_layout.addWidget(self.review_progress)
        self.review_gate = QLabel()
        self.review_gate.setObjectName("status")
        self.review_gate.setWordWrap(True)
        # Readiness depends on the exact canvas size. Hiding the ready hint must
        # not resize that canvas and invalidate the frame which hid the hint.
        gate_policy = self.review_gate.sizePolicy()
        gate_policy.setRetainSizeWhenHidden(True)
        self.review_gate.setSizePolicy(gate_policy)
        decision_layout.addWidget(self.review_gate)
        self.anatomical_notes = QLineEdit()
        self.anatomical_notes.setMaxLength(4000)
        self.anatomical_notes.setPlaceholderText(
            "Optional notes: specimen, region and observed mismatch"
        )
        self.anatomical_notes.setAccessibleName("Anatomical review notes")
        decision_layout.addWidget(self.anatomical_notes)
        if self.fit_preferences:
            decision_layout.removeWidget(self.anatomical_notes)
            feature_layout.addWidget(self.anatomical_notes)
        self.pass_check = QCheckBox(
            "Visual QC passed: I checked every pilot specimen, the important anatomy "
            "is preserved, and I see no implausible warping."
        )
        # The explicit decision button is the visible confirmation. This private
        # check remains the immutable completion predicate.
        self.pass_check.hide()
        controls = QHBoxLayout()
        self.close_button = QPushButton("Close without saving")
        self.close_button.clicked.connect(self.reject)
        _set_action_emphasis(self.close_button, False)
        self.fail_button = QPushButton("Reject option")
        self.fail_button.setObjectName("secondary" if self._common_review else "danger")
        self.fail_button.clicked.connect(self._record_visual_qc_fail)
        self.complete_button = QPushButton("Approve all specimens")
        if self.fit_preferences:
            self.complete_button.setText("Accept fit")
            self.fail_button.setText("Reject fit")
            self.fail_button.setStyleSheet(
                "QPushButton:disabled { background: #f2f5f4; "
                "border-color: #d5dfdc; color: #78918d; }"
            )
        self.maybe_button = QPushButton("Maybe / Plan B → try next")
        self.maybe_button.setVisible(self._allow_plan_b and not read_only)
        self.maybe_button.setToolTip(
            "Save this fallback and test new parameters for this specimen. "
            "This does not approve or reject it."
        )
        self.maybe_button.clicked.connect(self._record_plan_b)
        controls.addWidget(self.maybe_button)
        # Reserve the shared primary style's wider padding before its role changes.
        accept_label = ("Suitable fit" if compact_review and len(self._required_pair_indexes) == 1
                        else self.complete_button.text())
        self.complete_button.setMinimumWidth(
            self.complete_button.fontMetrics().horizontalAdvance(accept_label) + 64
        )
        self.complete_button.setToolTip("I inspected every specimen and accept all their fits.")
        if self.fit_preferences:
            self.complete_button.setToolTip(
                "The important projections are captured and the overall shape is right. "
                "Small surface differences can remain; further refinement is optional."
            )
        self.complete_button.setEnabled(False)
        self.complete_button.clicked.connect(self._record_visual_qc_pass)
        if self._common_review:
            self.complete_button.setObjectName("secondary")
            for button in (self.fail_button, self.complete_button):
                button.setAutoDefault(False)
        compact_decision = compact_review and self.fit_preferences is None
        if not compact_decision:
            controls.addStretch()
        controls.addWidget(self.fail_button)
        controls.addWidget(self.complete_button)
        if compact_decision:
            controls.addStretch()
        decision_layout.addLayout(controls)
        assessment.insertWidget(0, self.decision_panel)
        # Closing must remain possible while geometry is loading or unavailable.
        self._window_actions = QWidget()
        window_actions = QHBoxLayout(self._window_actions)
        window_actions.setContentsMargins(0, 0, 0, 0)
        window_actions.addWidget(self.full_screen_button)
        window_actions.addStretch()
        if compact_review and not read_only:
            # Keep the existing, source-checked editor reachable even when
            # comparison feedback fills the scrollable decision panel.
            region_controls.removeWidget(self.mark_region_button)
            self.mark_region_button.setText(MARK_IMPROVEMENT)
            _set_action_emphasis(self.mark_region_button, True)
            self.mark_region_button.setAutoDefault(False)
            self.mark_region_button.setToolTip(
                "Mark areas on this fit. Review and save your marks separately.")
            actions = (self.full_screen_button, self.mark_region_button, self.close_button)
            width = sum(b.sizeHint().width() for b in actions) + 4 * window_actions.spacing()
            if width > min(self.width(), self.screen().availableGeometry().width()) - (
                    root.contentsMargins().left() + root.contentsMargins().right()):
                root.addWidget(self.mark_region_button, 0, Qt.AlignmentFlag.AlignHCenter)
            else:
                window_actions.addWidget(self.mark_region_button)
                window_actions.addStretch()
        window_actions.addWidget(self.close_button)
        if read_only and not compact_review:
            close_comparison = QPushButton("Close comparison")
            close_comparison.clicked.connect(self.reject)
            window_actions.addWidget(close_comparison)
        root.addWidget(self._window_actions)
        if compact_review:
            title.setText("Review common-model fit" if common_model else "Inspect fit")
            intro.setText("Orange: original · Blue: reconstruction")
            instructions_disclosure.hide()
            canvas_help.hide()
            individual_assessment.hide()
            self.status.hide()
            if len(self._required_pair_indexes) == 1:
                self.previous_specimen_button.hide()
                self.next_specimen_button.hide()
                self.mesh_combo.hide()
                self.review_progress.hide()
            self.complete_button.setText(
                "Suitable fit" if len(self._required_pair_indexes) == 1 else "All fits suitable")
            self.fail_button.setText("Needs improvement")
            self.fail_button.setToolTip(
                "Save the concern and return to guided next steps. You can choose this method "
                "as a starting point without approving this fit. No new fit starts.")
            self.complete_button.setToolTip(
                "I inspected the required forms and their relevant shape features are "
                "represented sufficiently.")
            if reviewed_fit and len(self._required_pair_indexes) == 1:
                self.complete_button.setText("Suitable fit · " + reviewed_fit.split(" · ")[1])
                self.complete_button.setToolTip("Approve " + reviewed_fit)
                if not alternative_pairs:
                    title.setText(reviewed_fit)
            quality = QLabel(
                "Check the overall shape and relevant local details. Missing or distorted "
                "features mean Needs improvement; the method can still be a starting point.")
            advice = (guided_feedback_context or {}).get("adaptive_guidance")
            if scope := (guided_feedback_context or {}).get("local_correction_scope"):
                quality.setToolTip(scope)
                advice = "Local fit · " + (
                    advice or "Check the corrected areas and surrounding anatomy.")
            if advice:
                quality.setText(advice)
                quality.setObjectName("adaptiveReviewGuidance")
            if self._common_review:
                label = self._common_review["current_label"]
                self.setWindowTitle("Review common-model fit")
                title.setText("Review common-model fit")
                if not alternative_pairs:
                    title.setText("Review common-model fit · " + label)
                quality.setText(f"Is {label} good enough for your study? "
                                "Check the features that matter against the orange original.")
            quality.setWordWrap(True)
            decision_layout.insertWidget(0, quality)
            if self.fit_preferences is None:
                # Keep the decision directly below its question on a laptop viewport.
                decision_layout.removeItem(controls)
                decision_layout.insertLayout(1, controls)
                decision_layout.removeWidget(self.anatomical_notes)
                has_comparison = (
                    alternative_pairs if self._common_review else
                    guided_feedback_context and guided_feedback_context.get("comparison")
                )
                if has_comparison:
                    from diffeoforge.desktop.guided_feedback import GuidedFeedbackControls

                    self.guided_feedback = GuidedFeedbackControls(
                        guided_feedback_context, visible_reference=bool(self._common_review))
                    if self._common_review:
                        self.guided_feedback.setVisible(self.saved_comparison.toggle.isChecked())
                        self.saved_comparison.toggle.toggled.connect(self.guided_feedback.setVisible)
                        self.guided_feedback.buttons.buttonClicked.connect(
                            self._review_common_suitability)
                        self.guided_feedback.reviseProgressRequested.connect(
                            self._revise_common_progress)
                        recorded = guided_feedback_context.get("recorded_suitability")
                        if recorded is not None:
                            existing = "Suitable fit" if recorded else "Still needs work"
                            self.guided_feedback.save.setText(f"Save feedback · keep “{existing}”")
                    self.guided_feedback.saveRequested.connect(self._record_guided_feedback)
                    self.guided_feedback.buttons.buttonClicked.connect(self._update_review_progress)
                    if (correction_warning_reasons is not None and not self._common_review
                            and not (common_model or joint_transfer or read_only
                                     or compare_preferences or allow_plan_b)
                            and self._valid_individual and len(self._required_pair_indexes) == 1):
                        self._add_correction_action(root, correction_warning_reasons)
                    decision_layout.insertWidget(0 if self._common_review else 1,
                                                 self.guided_feedback)
                    feature_layout.addWidget(self.anatomical_notes)
                else:
                    self.anatomical_notes.setPlaceholderText("What needs work? (optional)")
                    decision_layout.insertWidget(2, self.anatomical_notes)
        if self._required_pair_indexes:
            first_required = self._required_pair_indexes[0]
            combo_index = self.mesh_combo.findData(first_required)
            if self.mesh_combo.currentIndex() == combo_index:
                self._load_selected(combo_index)
            else:
                self.mesh_combo.setCurrentIndex(combo_index)
        elif self.mesh_combo.count():
            self._load_selected(self.mesh_combo.currentIndex())
        if self._common_review and self._common_review.get("open_feedback") and alternative_pairs:
            self.saved_comparison.toggle.setChecked(True)
        self._update_review_progress()

    def _add_correction_action(self, root, warnings):
        # Keep the explicit choice outside the scrolling review controls on a laptop.
        self._correction_action = QWidget()
        layout = QHBoxLayout(self._correction_action)
        layout.setContentsMargins(0, 0, 0, 0)
        self._correction_warning_text = " ".join((*warnings,
            "Needs improvement · standard correction including the whole surface "
            "· Run separately."))
        self.correction_warning = QLabel(self._correction_warning_text)
        self.correction_warning.setObjectName("statusWarning" if warnings else "hint")
        self.correction_warning.setWordWrap(True)
        layout.addWidget(self.correction_warning, 1)
        self.use_for_correction_button = QPushButton("Use fit for areas + whole surface")
        self.use_for_correction_button.setObjectName("primary")
        self.use_for_correction_button.setAutoDefault(False)
        self.use_for_correction_button.setToolTip(
            "Use this inspected fit as the starting point. No fit is approved or started.")
        self.use_for_correction_button.clicked.connect(self._choose_correction)
        layout.addWidget(self.use_for_correction_button)
        self._correction_action.hide()
        root.insertWidget(root.indexOf(self._window_actions), self._correction_action)
        self.guided_feedback.symptom.currentIndexChanged.connect(self._update_review_progress)

    def _correction_available(self, pair):
        if (self._correction_action is None or not pair or not pair.required
                or not self.guided_feedback.outcomes["better"].isChecked()):
            return False
        target = pair.original_path.name
        rows = self.problem_regions.get(target)
        blocked = {"alignment", "topology", "view", "gap", "position"}
        return bool(rows and target not in self.cleared_region_subjects
                    and (self.guided_feedback.data.get("comparison") or {}).get("target") == target
                    and self.guided_feedback.symptom.currentData() not in blocked
                    and all(row.get("purpose", "problem") == "problem"
                            and row.get("source_sha256") == pair.original_sha256
                            and row.get("symptom") not in blocked for row in rows))

    def _correction_ready(self, pair):
        decision = self.guided_feedback_decision
        saved = getattr(self, "saved_comparison", None)
        return bool(self.canvas.comparison_ready and self._ranking_ready()
                    and decision and decision["outcome"] == "better"
                    and decision["inspected_subjects"] == [pair.original_path.name]
                    and self.display_scopes.get(pair.original_path.name) in {"preview", "original"}
                    and (not saved or not saved.toggle.isChecked()
                         or decision["comparison_displayed"])
                    and self.canvas.original_model.path == pair.original_path
                    and self.canvas.original_model.sha256 == pair.original_sha256
                    and self.canvas.reconstruction_model.path == pair.reconstruction_path
                    and self.canvas.reconstruction_model.sha256 == pair.reconstruction_sha256)

    @Slot()
    def _choose_correction(self):
        index = self.mesh_combo.currentData()
        pair = self._pairs[int(index)] if index is not None else None
        if self._correction_available(pair) and self._correction_ready(pair):
            # Only this explicit button chooses a working field. Better alone is feedback.
            self.use_for_correction = True
            self._record_visual_qc_fail()

    def done(self, result):
        self._mark_on_open = None
        if self.fit_preferences:
            self.fit_preferences.shutdown()
        self._mesh_loader.cancel()
        super().done(result)

    @property
    def preference_decision(self):
        return self.fit_preferences.decision if self.fit_preferences else None

    def _select_common_reference(self, reference):
        saved = self.saved_comparison
        for index in range(saved.choice.count()):
            if reference and saved.choice.itemData(index).rating_reference == reference:
                saved.choice.setCurrentIndex(index)
                saved.toggle.setChecked(True)
                return

    def _review_common_suitability(self, _button):
        # Capture the opinion while both exact starting-pair previews are settled.
        # Viewing the anatomical reference after this must not reinterpret the rating.
        decision = self.guided_feedback_decision
        if not decision or decision["comparison"] != self._common_review["numerical_seed"]:
            return
        self.guided_feedback.keep_progress(
            decision["outcome"], decision["comparison"], self._common_review["seed_label"])
        self._select_common_reference(self._common_review["approved_individual"])
        self._update_review_progress()
        QTimer.singleShot(0, self, lambda: self.body_scroll.ensureWidgetVisible(self.fail_button))

    def _revise_common_progress(self):
        self._select_common_reference(self._common_review["numerical_seed"])
        self.guided_feedback.edit_progress_again()
        self._bind_common_question()
        self._update_review_progress()
        QTimer.singleShot(0, self, lambda: self.body_scroll.ensureWidgetVisible(
            self.guided_feedback.title))

    def _bind_common_question(self):
        saved = self.saved_comparison
        pair = saved.choice.currentData() if saved.toggle.isChecked() else None
        self.guided_feedback.bind_displayed_reference(
            pair.rating_reference if pair else None, saved.choice.currentText() if pair else "")

    @property
    def guided_feedback_decision(self):
        if not self.guided_feedback or not self.guided_feedback.decision:
            return None
        decision = dict(self.guided_feedback.decision)
        names = [p.original_path.name for p in self._pairs
                 if p.required and p.pair_id in self._reviewed_pair_ids]
        decision.update(inspected_subjects=names, display_scopes={
            n: self.display_scopes.get(n, "original_and_reconstruction_displayed") for n in names},
            comparison_displayed=False,
            problem_regions={n: self.problem_regions[n]
                             for n in names if self.problem_regions.get(n)},
            cleared_region_subjects=sorted(self.cleared_region_subjects.intersection(names)))
        saved = getattr(self, "saved_comparison", None)
        if self._common_review:
            pair = saved.choice.currentData() if saved and saved.toggle.isChecked() else None
            if not self.guided_feedback.progress_choice and not (
                    pair and saved.full_comparison_ready
                    and pair.rating_reference == decision["comparison"]):
                return None
            decision.update(
                common_comparison_displayed=True, comparison_displayed=True,
                common_review_directory=self._common_review["context_directory"],
                common_review_references={key: self._common_review[key]
                                          for key in ("approved_individual", "numerical_seed")},
            )
            return decision
        if saved and saved.toggle.isChecked() and saved.canvas.comparison_ready:
            model = saved.canvas.reconstruction_model
            data = self.guided_feedback.data
            decision["comparison_displayed"] = bool(model
                and str(model.path) == data.get("comparison_reconstruction_path")
                and model.sha256 == data.get("comparison_reconstruction_sha256"))
        return decision

    def _record_guided_feedback(self, _decision=None):
        if self.guided_feedback and self.guided_feedback.data.get('require_fit_decision'):
            self.review_gate.setText(
                "Choose Suitable fit or Needs improvement to save the comparison and fit decision.")
            return
        if self.canvas.comparison_ready and self.guided_feedback_decision and not self._read_only:
            self._guided_feedback_only = True
            self.accept()

    def _ranking_ready(self):
        if self._common_review:
            saved = getattr(self, "saved_comparison", None)
            if not saved or not saved.toggle.isChecked():
                return True  # The anatomical decision can be made on the original and current fit.
            if self.guided_feedback and self.guided_feedback.progress_choice:
                return saved.full_comparison_ready
            ref = saved.choice.currentData().rating_reference
            if (ref is None or ref != self._common_review["numerical_seed"]
                    or saved.retry_button.isVisible()):
                return True
            return (not self.guided_feedback
                    or not self.guided_feedback.data.get("require_fit_decision")
                    or self.guided_feedback_decision is not None)
        return ((self.fit_preferences is None or self.fit_preferences.selection_ready)
            and (not self.guided_feedback
                 or not self.guided_feedback.data.get('require_fit_decision')
                 or self.guided_feedback.decision is not None))

    @property
    def review_complete(self) -> bool:
        return (
            self._review_decision is True
            and self.pass_check.isChecked()
            and self._required_pair_ids <= self._reviewed_pair_ids
        )

    @property
    def review_recorded(self) -> bool:
        return self._review_decision is not None

    @property
    def review_passed(self) -> bool:
        return self._review_decision is True

    @property
    def keep_as_plan_b(self) -> bool:
        return self._keep_as_plan_b

    @Slot()
    def _record_plan_b(self) -> None:
        if (
            self._allow_plan_b
            and not self._read_only
            and self.canvas.comparison_ready
            and self._required_pair_ids
        ):
            self._keep_as_plan_b = True
            self.accept()

    @Slot(int)
    def _load_selected(self, _index: int) -> None:
        pair_index = self.mesh_combo.currentData()
        if pair_index is None:
            return
        pair = self._pairs[int(pair_index)]
        self._show_feature_check(pair)
        self.canvas.clear()
        self._display_areas = ()
        self.show_detected_areas.hide()
        self.status.setText("Loading comparison and preparing reduced displays…")
        self._mesh_loader.request_paths(
            int(pair_index),
            (pair.original_path, pair.reconstruction_path),
            pilot_cache=self._preview_cache,
            expected=(pair.original_sha256, pair.reconstruction_sha256),
        )
        self._update_review_progress()

    def _show_feature_check(self, pair: CalibrationQcPair) -> None:
        self.specimen_decision.blockSignals(True)
        self.specimen_decision.setCurrentIndex(
            self.specimen_decision.findData(
                self.subject_decisions.get(pair.original_path.name, "unassessed")
            )
        )
        self.specimen_decision.blockSignals(False)
        self.specimen_decision.setEnabled(False)
        observation = self.feature_observations.get(pair.original_path.name, {})
        self.feature_criterion.blockSignals(True)
        self.feature_judgement.blockSignals(True)
        self.feature_criterion.setText(observation.get("criterion", ""))
        self.feature_judgement.setCurrentIndex(
            self.feature_judgement.findData(observation.get("judgement", "unassessed"))
        )
        self.feature_criterion.setEnabled(pair.required)
        self.feature_judgement.setEnabled(pair.required)
        self.feature_criterion.blockSignals(False)
        self.feature_judgement.blockSignals(False)
        for key, spin in (
            ("original", self.original_feature_count),
            ("reconstruction", self.reconstruction_feature_count),
        ):
            spin.blockSignals(True)
            value = observation.get(key)
            spin.setValue(-1 if value is None else value)
            spin.setEnabled(pair.required)
            spin.blockSignals(False)

    @Slot()
    def _store_specimen_decision(self) -> None:
        index = self.mesh_combo.currentData()
        if index is None:
            return
        pair = self._pairs[int(index)]
        if (
            not pair.required
            or pair.pair_id not in self._reviewed_pair_ids
            or not self.canvas.comparison_ready
        ):
            return
        value = self.specimen_decision.currentData()
        if value == "unassessed":
            self.subject_decisions.pop(pair.original_path.name, None)
        else:
            self.subject_decisions[pair.original_path.name] = value
        self._update_review_progress()

    @Slot()
    def _store_feature_check(self) -> None:
        index = self.mesh_combo.currentData()
        if index is None or not self._pairs[int(index)].required:
            return
        name = self._pairs[int(index)].original_path.name
        values = {
            key: None if spin.value() < 0 else spin.value()
            for key, spin in (
                ("original", self.original_feature_count),
                ("reconstruction", self.reconstruction_feature_count),
            )
        }
        values["criterion"] = self.feature_criterion.text().strip()
        values["judgement"] = self.feature_judgement.currentData()
        if (
            values["original"] is None
            and values["reconstruction"] is None
            and not values["criterion"]
            and values["judgement"] == "unassessed"
        ):
            self.feature_observations.pop(name, None)
        else:
            self.feature_observations[name] = values
        self._update_review_progress()

    @Slot()
    def _mark_when_presented(self) -> None:
        """Only the Interactive entry requests one editor on the settled comparison."""
        target = self._mark_on_open
        index = self.mesh_combo.currentData()
        if (target and index is not None and self.isVisible() and self.canvas.comparison_ready
                and self._pairs[int(index)].required
                and self._pairs[int(index)].original_path.name == target
                and self.display_scopes.get(target)):
            self._mark_region()

    def _mark_region(self) -> None:
        index = self.mesh_combo.currentData()
        if index is None or not self.canvas.comparison_ready:
            return
        self._mark_on_open = None
        from diffeoforge.desktop.region_marking_geometry import load_region_marking_mesh

        pair = self._pairs[int(index)]
        preview = self.canvas.original_model
        cache = self._preview_cache
        self.review_gate.setText("Preparing the marking view…")
        self._region_loader.request_operation(
            pair.pair_id, lambda: load_region_marking_mesh(
                pair.original_path, pair.original_sha256, preview, cache),
        )

    def _open_anatomy_retention(self) -> None:
        from functools import partial

        from diffeoforge.anatomy_retention import prepare_pilot_retention
        from diffeoforge.desktop.anatomy_retention_dialog import open_retention

        index = self.mesh_combo.currentData()
        if index is None or not self._pairs[int(index)].required:
            return
        name = self._pairs[int(index)].original_path.name
        context = (self._common_review or {}).get("context_directory")
        open_retention(self, name, partial(prepare_pilot_retention, *self._joint_transfer_source,
                                           name, context_directory=context))

    def _open_joint_transfer(self) -> None:
        from copy import deepcopy

        from diffeoforge.desktop.joint_pilot_transfer import JointPilotTransferDialog

        index = self.mesh_combo.currentData()
        if index is None:
            return
        pair = self._pairs[int(index)]
        if not pair.required:
            return
        name = pair.original_path.name
        marks = deepcopy(self.problem_regions.get(name))
        if name in self.cleared_region_subjects:
            marks = []
        dialog = JointPilotTransferDialog(self, *self._joint_transfer_source, pair, marks)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _region_loaded(self, key, marking) -> None:
        from diffeoforge.desktop.region_feedback_dialog import RegionFeedbackDialog

        index = self.mesh_combo.currentData()
        if index is None:
            return
        pair = self._pairs[int(index)]
        if key != pair.pair_id:
            return
        if (not self.canvas.comparison_ready
                or marking.model.path != pair.original_path.resolve()
                or marking.model.sha256 != pair.original_sha256):
            return
        name = pair.original_path.name
        fit_preview = self.canvas.reconstruction_model
        if (not fit_preview or fit_preview.path != pair.reconstruction_path.resolve()
                or fit_preview.sha256 != pair.reconstruction_sha256):
            fit_preview = None
        draft = []
        if (not self._common_review and not self._read_only
                and fit_preview is not None and not self.problem_regions.get(name)
                and name not in self.cleared_region_subjects):
            from diffeoforge.desktop.pilot_mark_recovery import saved_locations

            draft = saved_locations(*self._joint_transfer_source, name, pair.original_sha256)
        dialog = RegionFeedbackDialog(
            marking, self, regions=self.problem_regions.get(name, []), recovery_draft=draft,
            rotation=self.canvas.view_rotation(), fit_preview=fit_preview,
            pilot_cache=self._preview_cache, candidate=self._marking_candidate, subject=name,
            check_local_brushes=self._check_local_brushes and not self._common_review,
        )
        if self._compact_review:
            dialog.cancel.setText("Back")
            dialog.cancel.setToolTip("Return to the fit without applying these edits.")
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.regions is not None:
                self._set_reviewed_regions(name, dialog.regions)
                if dialog.coverage_confirmed or dialog.coverage_warning.text():
                    self._brush_review = name, dialog.regions, dialog.coverage_warning.text()
        finally:
            dialog.deleteLater()
        self._update_review_progress()

    def _clear_regions(self):
        index = self.mesh_combo.currentData()
        if index is not None:
            name = self._pairs[int(index)].original_path.name
            self._set_reviewed_regions(name, [])
        self._update_review_progress()

    def _set_reviewed_regions(self, name, rows):
        self._brush_review = None if rows else (name, [], "")
        changed = self.problem_regions.get(name, []) != rows
        if rows:
            self.problem_regions[name] = rows
            self.cleared_region_subjects.discard(name)
        else:
            self.problem_regions.pop(name, None)
            self.cleared_region_subjects.add(name)
        if changed and self._common_review and self.guided_feedback:
            self.guided_feedback.data["problem_regions"] = self.problem_regions
            if self.guided_feedback.progress_choice:
                self._revise_common_progress()
            else:
                self.guided_feedback.edit_progress_again()
                self._bind_common_question()

    def _manage_regions(self):
        self._mark_region()

    def _feature_conflicts(self) -> list[str]:
        return [
            name
            for name, values in self.feature_observations.items()
            if not values["criterion"]
            or values["judgement"] != "preserved"
            or values["original"] != values["reconstruction"]
        ]

    @Slot(object, str)
    def _pair_failed(self, _key: object, message: str) -> None:
        self.canvas.clear()
        self._display_areas = ()
        self.show_detected_areas.hide()
        self.status.setText(f"Comparison could not be displayed: {message}")
        if self.fit_preferences:
            self.fit_preferences._failed(_key, message)
        self._update_review_progress()

    @Slot(bool)
    def _toggle_detected_areas(self, checked: bool) -> None:
        self.canvas.set_detected_areas(self._display_areas if checked else ())

    def _display_detected_areas(self, pair, original) -> None:
        """Only the bound original carries the overlay, independent of editable marks."""
        self._display_areas = ()
        if (self._detected_area_source and pair.required and pair.original_sha256
                and original.path == pair.original_path.resolve()
                and original.sha256 == pair.original_sha256):
            from diffeoforge.desktop.pilot_detected_areas import detected_areas

            self._display_areas = detected_areas(
                self._detected_area_source, target=pair.original_path.name,
                source_sha256=pair.original_sha256)
        self.show_detected_areas.setVisible(bool(self._display_areas))
        if self._display_areas:
            self._toggle_detected_areas(self.show_detected_areas.isChecked())

    @Slot(object, object)
    def _pair_loaded(self, index: object, models: object) -> None:
        detail = isinstance(index, tuple)
        if detail:
            index = index[0]
        if index != self.mesh_combo.currentData():
            return
        pair = self._pairs[int(index)]
        original, reconstruction = models
        self.canvas.set_models(original, reconstruction)
        self._display_detected_areas(pair, original)
        if detail:
            self.canvas.original_detail.setChecked(True)
        else:
            self.canvas.reset_view()
        if pair.inspection_markers:
            self.canvas.set_inspection_markers(dict(pair.inspection_markers))
        if self.fit_preferences or self._compact_review:
            self._comparison_intro.setText(
                f"{pair.original_path.name} · Orange: original · Blue: reconstruction"
            )
        if self.fit_preferences:
            self.fit_preferences.set_current_models(pair, (original, reconstruction))
        saved = getattr(self, "saved_comparison", None)
        if saved and saved.waiting_for_current and saved.toggle.isChecked():
            saved._request()
        reconstruction_role = ("Original template" if getattr(self, "_input_alignment", False)
                               else "Reconstruction")
        self.status.setText(
            f"Original: {pair.original_path.name} ({original.triangle_count} faces)  |  "
            f"{reconstruction_role}: "
            f"{pair.reconstruction_path.name} "
            f"({reconstruction.triangle_count} faces)  |  read-only"
        )
        self._update_review_progress()

    @Slot()
    def _pair_original_presented(self) -> None:
        if self.canvas.comparison_ready:
            index = self.mesh_combo.currentData()
            if index is not None:
                pair = self._pairs[int(index)]
                self._reviewed_pair_ids.add(pair.pair_id)
                self.display_scopes[pair.original_path.name] = (
                    "original" if self.canvas.full_resolution_ready else "preview"
                )
        self._update_review_progress()

    @Slot()
    def _load_original_detail(self) -> None:
        index = self.mesh_combo.currentData()
        if index is not None:
            pair = self._pairs[int(index)]
            self.status.setText(
                "Loading optional original detail… Preview decisions remain recorded."
            )
            self._mesh_loader.request_paths(
                (index, "detail"),
                (pair.original_path, pair.reconstruction_path),
                expected=(pair.original_sha256, pair.reconstruction_sha256),
            )

    @Slot()
    def _navigate_required_specimen(self, direction: int) -> None:
        if not self._required_pair_indexes:
            return
        pair_index = self.mesh_combo.currentData()
        if direction > 0:
            try:
                current_pair_index = int(pair_index)
            except (TypeError, ValueError):
                current_pair_index = self._required_pair_indexes[0]
            unreviewed_indexes = tuple(
                index
                for index in self._required_pair_indexes
                if self._pairs[index].pair_id not in self._reviewed_pair_ids
            )
            if unreviewed_indexes:
                later_indexes = tuple(
                    index for index in unreviewed_indexes if index > current_pair_index
                )
                target_pair_index = later_indexes[0] if later_indexes else unreviewed_indexes[0]
                self.mesh_combo.setCurrentIndex(self.mesh_combo.findData(target_pair_index))
                return
        try:
            current_position = self._required_pair_indexes.index(int(pair_index))
        except (TypeError, ValueError):
            current_position = 0 if direction >= 0 else len(self._required_pair_indexes) - 1
        target_position = max(
            0,
            min(
                len(self._required_pair_indexes) - 1,
                current_position + direction,
            ),
        )
        target_pair_index = self._required_pair_indexes[target_position]
        self.mesh_combo.setCurrentIndex(self.mesh_combo.findData(target_pair_index))

    def _update_review_progress(self) -> None:
        reviewed = len(self._reviewed_pair_ids & self._required_pair_ids)
        total = len(self._required_pair_ids)
        complete = reviewed == total and total > 0
        conflicts = self._feature_conflicts()
        concerns = any(value in {"fail", "uncertain"} for value in self.subject_decisions.values())
        all_pass = complete and not concerns
        pair_index = self.mesh_combo.currentData()
        try:
            current_position = self._required_pair_indexes.index(int(pair_index))
        except (TypeError, ValueError):
            current_position = -1
        self.previous_specimen_button.setEnabled(current_position > 0)
        self.next_specimen_button.setEnabled(total > 1)
        pair = self._pairs[int(pair_index)] if pair_index is not None else None
        current_seen = bool(pair and pair.required and self.canvas.comparison_ready)
        if self.joint_transfer_button is not None:
            self.joint_transfer_button.setEnabled(bool(pair and pair.required))
        if self.retention_button is not None:
            self.retention_button.setEnabled(bool(pair and pair.required))
        if self.guided_feedback:
            self.guided_feedback.set_ready(current_seen and self._valid_individual)
        offer = False
        if self._correction_action is not None:
            offer = self._correction_available(pair)
            self._correction_action.setVisible(offer)
            ready = offer and self._correction_ready(pair)
            self.use_for_correction_button.setEnabled(ready)
            if offer:
                saved = getattr(self, "saved_comparison", None)
                wrong_pair = (not ready and saved and saved.toggle.isChecked()
                              and saved.full_comparison_ready
                              and not (self.guided_feedback_decision or {}).get(
                                  "comparison_displayed"))
                self.correction_warning.setText(
                    "Select the starting fit in the comparison or hide the comparison."
                    if wrong_pair else self._correction_warning_text)
        self.mark_region_button.setEnabled(current_seen)
        if hasattr(self, "continue_areas_button"):
            self.continue_areas_button.setEnabled(current_seen)
        if self._review_prepared_seed:
            # The successor already has sealed search areas. This review can
            # change the visual decision, never the prepared correction.
            self.mark_region_button.hide()
        count = len(self.problem_regions.get(pair.original_path.name, [])) if pair else 0
        self.clear_regions_button.setVisible(count > 0 and not self._review_prepared_seed)
        self.manage_regions_button.setVisible(count > 0 and not self._review_prepared_seed)
        self.region_summary.setVisible(count > 0)
        if self._common_review:
            area = "area" if count == 1 else "areas"
            self.region_summary.setText(f"This review keeps {count} marked {area}.")
        else:
            detected = bool(count and self._display_areas and self._detected_area_source
                            and self.problem_regions[pair.original_path.name]
                            == self._detected_area_source["feedback"]["regions"])
            source = "detected" if detected else "marked"
            self.region_summary.setText(f"{count} {source} {'area' if count == 1 else 'areas'}")
        if self._compact_review and total == 1 and not self._read_only:
            if self._review_prepared_seed:
                label = "Needs improvement"
            elif self._common_review:
                comparing = self.saved_comparison and self.saved_comparison.toggle.isChecked()
                label = "Still needs work → next step" if comparing else "Needs improvement"
            else:
                label = ("Save review only" if offer else "Save corrections → next step"
                         if count else "Needs improvement")
            self.fail_button.setText(label)
            self.fail_button.setToolTip(
                "Record a needs-improvement review with your marked corrections."
                if count else "Record this fit as needing improvement."
            )
        geometry = (id(self.canvas.original_model), id(self.canvas.reconstruction_model))
        if current_seen:
            self._decision_geometry = geometry
        self.decision_panel.setVisible(bool(
            not self._read_only and pair and pair.required
            and self.canvas.original_model is not None
            and getattr(self, "_decision_geometry", None) == geometry
        ))
        self.specimen_decision.setEnabled(current_seen)
        self.review_progress.setText(f"Inspected: {reviewed} / {total} specimens.")
        self.review_gate.setText(
            "Approve once if all inspected specimens fit. Original detail is optional."
            if all_pass
            else "Resolve the individual concern before approval, or reject this option."
            if concerns
            else f"View the remaining {total - reviewed} specimens, then approve once. "
            "You can reject now."
        )
        self.review_gate.setObjectName("statusSuccess" if complete else "status")
        if conflicts:
            self.review_gate.setText(
                "QC pass blocked: unresolved study-specific feature check for "
                + ", ".join(conflicts)
                + ". Review the named feature and any counts, or record QC failure."
            )
            self.review_gate.setObjectName("statusError")
        self.review_gate.setStyleSheet("")
        self.fail_button.setVisible(not self._read_only)
        ranking_ready = self._ranking_ready()
        self.fail_button.setEnabled(current_seen and ranking_ready)
        self.complete_button.setEnabled(
            all_pass and not conflicts and self.canvas.comparison_ready
            and ranking_ready and self._valid_individual
        )
        self.maybe_button.setEnabled(current_seen and ranking_ready)
        if self.fit_preferences and not ranking_ready:
            self.review_gate.setText(
                "First choose the relative fit assessment, then accept or reject."
            )
        elif not self._valid_individual:
            self.review_gate.setText(
                "Technically invalid fit: reject it; it cannot become the starting point."
            )
        if self._compact_review:
            self.review_gate.setVisible(not (all_pass and not conflicts and self._valid_individual))
        if self._read_only:
            self.complete_button.hide()
            self.decision_panel.hide()
            self.close_button.setText("Back" if self.property("editingStartingFit")
                                      else "Close comparison")
        _set_action_emphasis(self.next_specimen_button, not all_pass)
        if not self._common_review:
            _set_action_emphasis(
                self.complete_button, not self._compact_review and all_pass and not conflicts
            )

    @Slot()
    def _record_visual_qc_pass(self) -> None:
        required_names = {p.original_path.name for p in self._pairs if p.required}
        if (
            required_names
            and self._ranking_ready()
            and self._valid_individual
            and self._required_pair_ids <= self._reviewed_pair_ids
            and not self._feature_conflicts()
            and not any(
                self.subject_decisions.get(name) in {"fail", "uncertain"} for name in required_names
            )
            and self.canvas.comparison_ready
        ):
            self.subject_decisions.update({name: "pass" for name in required_names})
            self._review_decision = True
            self.pass_check.setChecked(True)
            self.accept()
        else:
            self._update_review_progress()
            if not self.canvas.comparison_ready:
                self.review_gate.setText("Wait for both mesh layers to finish loading.")

    @Slot()
    def _record_visual_qc_fail(self) -> None:
        index = self.mesh_combo.currentData()
        pair = self._pairs[int(index)] if index is not None else None
        if pair and pair.required and self.canvas.comparison_ready and self._ranking_ready():
            self.subject_decisions[pair.original_path.name] = "fail"
            self._review_decision = False
            self.pass_check.setChecked(False)
            self.reject()
        else:
            self.review_gate.setText(
                "Load a pilot specimen with both mesh layers to reject this option."
            )


class CalibrationCandidateViewerDialog(FullGeometryReviewMixin, _CalibrationCandidateViewerDialog):
    """Fit decisions require complete, matching display geometry."""


class ReferenceCalibrationDialog(_FullscreenPilotDialog):
    """Batch each stage and require every-specimen fit review before advancing."""

    def __init__(
        self,
        study_directory: Path,
        parent: QWidget | None = None,
        *,
        verified_snapshot: ReferenceCalibrationStudySnapshot | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.study_directory = study_directory.resolve()
        if (
            verified_snapshot is not None
            and verified_snapshot.study_directory.resolve() != self.study_directory
        ):
            raise ValueError("Verified pilot snapshot belongs to a different study")
        self._snapshot = verified_snapshot
        self._prepared_view = None
        self._view_loading = False
        self._view_closed = False
        self._mark_error_action = None
        self._mark_continuation = None
        self._manual_correction = None
        self._brush_error = None
        self._review_saving = False
        self._review_save_loader = PreviewMeshLoader(self)
        self._review_save_loader.loaded.connect(self._review_saved)
        self._review_save_loader.failed.connect(self._review_save_failed)
        self._view_loader = PreviewMeshLoader(self)
        self._view_loader.loaded.connect(self._view_loaded)
        self._view_loader.failed.connect(self._view_failed)
        self._viewer_preparation = PreviewMeshLoader(self)
        self._viewer_preparation.loaded.connect(self._candidate_prepared)
        self._viewer_preparation.failed.connect(self._candidate_prepare_failed)
        self._viewer_preparation.cancelled.connect(self._candidate_preparation_cancelled)
        self._preview_prefetch = PreviewMeshLoader(self)
        self._saved_search_loader = PreviewMeshLoader(self)
        self._saved_search_loader.loaded.connect(self._saved_search_loaded)
        self._saved_search_loader.failed.connect(self._saved_search_failed)
        self._audit_loader = PreviewMeshLoader(self)
        self._audit_loader.loaded.connect(
            lambda _key, path: self.status.setText(f"Verified pilot audit saved: {path}")
        )
        self._audit_loader.failed.connect(
            lambda _key, error: self.status.setText(f"Audit export failed: {error}")
        )
        self._restoring_search = False
        self._worker: _CalibrationStageWorker | None = None
        self._fit_search_stop_text: str | None = None
        self._notification_keys = set()
        self._notice_after_view = None
        self._progress_context = {}
        self._final_activity = None
        self._shared_progress = None
        self._assessment = None
        self._thread_pool = ActivityPool(self)
        for loader, label in (
            (self._view_loader, "Verifying saved pilot"),
            (self._review_save_loader, "Saving review"),
            (self._viewer_preparation, "Preparing comparison"),
            (self._saved_search_loader, "Verifying saved search"),
        ):
            self._thread_pool.indicator.bind_loader(loader, label)
        self._approval_checks: dict[str, QCheckBox] = {}
        self._review_buttons: dict[str, QPushButton] = {}
        self._candidate_state_labels: dict[str, QLabel] = {}
        self._continuation_buttons: dict[str, QPushButton] = {}
        self._continuation_disclosures: dict[str, InfoDisclosure] = {}
        self._final_continuation_button: QPushButton | None = None
        self._visually_reviewed_candidates: set[str] = set()
        self._visually_approved_candidates: set[str] = set()
        self.setWindowTitle("Pilot calibration")
        self.resize(1040, 820)
        self.setMinimumSize(850, 650)

        shell = QVBoxLayout(self)
        title = QLabel("Automatic staged pilot calibration")
        self.pilot_title = title
        title.setObjectName("title")
        header = QHBoxLayout()
        header.addWidget(title, 1)
        header.addWidget(self.full_screen_button)
        shell.addLayout(header)
        self._projection_page = None
        self._pilot_pages = QStackedLayout()
        shell.addLayout(self._pilot_pages, 1)
        self._pilot_body = QWidget()
        self._pilot_pages.addWidget(self._pilot_body)
        root = QVBoxLayout(self._pilot_body)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._thread_pool.indicator)
        from diffeoforge.desktop.compute_status import ComputeStatus

        self.compute_status = ComputeStatus()
        self.compute_status.reset(getattr(getattr(parent, "project_device", None), "choice", None))
        root.addWidget(self.compute_status)
        boundary = QLabel(
            "Run the options in this stage, then inspect every specimen before advancing."
        )
        boundary.setWordWrap(True)
        help_panel = InfoDisclosure("Pilot guide", boundary,
                                    accessible_name="Information about automatic pilot calibration")
        root.addWidget(help_panel)
        self.advanced_mode = QCheckBox(
            "Advanced mode: pause after each stage and select every option manually"
        )
        self.advanced_mode.setToolTip(
            "Use this only when you want to override the transparent provisional "
            "recommendation after each parameter family."
        )
        self.advanced_mode.toggled.connect(lambda _checked: self._render(self._snapshot))
        root.addWidget(self.advanced_mode)
        self.afk_mode = QCheckBox(
            "AFK / overnight: continue with eligible provisional recommendations"
        )
        self.afk_mode.setToolTip(
            "Explicit confirmation at Start. Existing pilot grid only; ambiguous or boundary "
            "choices remain provisional. No visual approval, outward search or atlas launch."
        )
        self.afk_mode.toggled.connect(self._afk_toggled)
        self.advanced_mode.toggled.connect(
            lambda checked: self.afk_mode.setChecked(False) if checked else None
        )
        root.addWidget(self.afk_mode)
        self.outward_mode = QCheckBox(
            "…and widen the search outward when the best value sits at a boundary"
        )
        self.outward_mode.setToolTip(
            "Without this, an unattended pilot accepts a boundary winner and the "
            "opportunity to widen the search is spent. With it, the pilot keeps adding "
            "outward candidates until the winner is no longer at the edge, or until it "
            "reaches the feasibility limits shown at Start."
        )
        self.outward_mode.setEnabled(False)
        if self._snapshot and self._snapshot.plan.qc_recalibration_source:
            self.advanced_mode.blockSignals(True)
            self.advanced_mode.setChecked(True)
            self.advanced_mode.blockSignals(False)
            title.setText("QC follow-up calibration")
            boundary.setText(

                    'Test nearby settings for the flagged specimens. Every new fit needs its '
                    'own review.'

            )
            self.advanced_mode.hide()
            self.afk_mode.hide()
            self.outward_mode.hide()
        self.afk_mode.toggled.connect(
            lambda checked: self.outward_mode.setChecked(False) if not checked else None
        )
        root.addWidget(self.outward_mode)
        self.adaptive_fit_search = QCheckBox(
            "Automatically improve fit (up to 12 extra runs per stage)"
        )
        self.adaptive_fit_search.setChecked(False)
        self.adaptive_fit_search.setVisible(not bool(
            self._snapshot and self._snapshot.plan.qc_recalibration_source
        ))
        self.adaptive_fit_search.setToolTip(
            "Up to 3 rounds, 300 iterations per added run. Compare every specimen, "
            "continue useful results and test relative parameter changes within recorded bounds. "
            "Stop at a plateau, trade-off or budget. Visual approval is still required."
        )
        root.addWidget(self.adaptive_fit_search)
        fit_row = QHBoxLayout()
        self.find_fit_button = QPushButton("Find fit")
        self.find_fit_button.setObjectName("primary")
        self.find_fit_button.setToolTip(

                'Review one fit at a time. Reject tries other settings; approve moves to the '
                'next specimen. Check the combined model afterwards.'

        )
        self.find_fit_button.clicked.connect(self._find_fit)
        fit_row.addWidget(self.find_fit_button)
        self.saved_searches_button = QPushButton("Saved searches")
        self.saved_searches_button.clicked.connect(self._choose_saved_search)
        fit_row.addWidget(self.saved_searches_button)
        self.plan_b_button = QPushButton("Use Plan B")
        self.plan_b_button.clicked.connect(self._restore_plan_b)
        self.plan_b_button.setToolTip("Return to your saved fallback. A fresh review is required.")
        fit_row.addWidget(self.plan_b_button)
        self.compare_plan_b_button = QPushButton("Compare Plan B")
        self.compare_plan_b_button.clicked.connect(self._compare_plan_b)
        fit_row.addWidget(self.compare_plan_b_button)
        self.denser_model_button = QPushButton("Denser model")
        self.denser_model_button.setToolTip(
            "More control points; starts with this specimen. All specimens need fresh QC "
            "on this new basis. Earlier searches and approvals stay saved."
        )
        self.denser_model_button.clicked.connect(self._test_denser_model)
        fit_row.addWidget(self.denser_model_button)
        fit_row.addStretch()
        root.addLayout(fit_row)
        self.keep_previous_button = QPushButton("Keep previously approved fit")
        self.keep_previous_button.setToolTip(
            "Use the unchanged, previously approved reconstruction. No new fit or repeated QC."
        )
        self.keep_previous_button.clicked.connect(self._keep_previous_fit)
        self.screen_controls = QWidget()
        screen_layout = QHBoxLayout(self.screen_controls)
        screen_layout.setContentsMargins(0, 0, 0, 0)
        self.screen_enabled = QCheckBox("Review one specimen before joint comparisons")
        self.screen_enabled.setChecked(True)
        self.screen_enabled.toggled.connect(lambda _checked: self._render(self._snapshot))
        screen_layout.addWidget(self.screen_enabled)
        self.screen_subject = QComboBox()
        self.screen_subject.setToolTip("First screening specimen; choose a difficult fit.")
        screen_layout.addWidget(self.screen_subject)
        self.screen_second_subject = QComboBox()
        self.screen_second_subject.setToolTip("Optional second, contrasting specimen.")
        screen_layout.addWidget(self.screen_second_subject)
        self.screen_notice = QLabel()
        self.screen_notice.setWordWrap(True)
        self.screen_notice.setObjectName("status")
        root.addWidget(self.screen_controls)
        root.addWidget(self.screen_notice)
        self.retry_screens_button = QPushButton("Retry technically failed screens")
        self.retry_screens_button.clicked.connect(
            lambda: self._start_pilot(adaptive=False, retry_screens=True)
        )
        self.retry_screens_button.hide()
        self._screen_selector_stage = None
        from diffeoforge.desktop.screening_choice import ScreeningChoicePanel

        self.screen_comparison = ScreeningChoicePanel(self)
        self.screen_comparison.choice_changed.connect(self._screen_choice_changed)
        self.screen_comparison.hide()
        from diffeoforge.reference_integration_check import DEFAULT_TOLERANCES

        numerical_panel = QWidget()
        numerical_layout = QVBoxLayout(numerical_panel)
        self.integration_fields = {}
        for key, label in (
            ("atlas_rms_relative", "Atlas RMS / reference diagonal"),
            ("objective_relative", "Relative objective difference"),
            ("residual_relative", "Worst specimen residual difference"),
        ):
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            control = QDoubleSpinBox()
            control.setRange(0.001, 100.0)
            control.setDecimals(3)
            control.setSuffix(" %")
            control.setValue(DEFAULT_TOLERANCES[key] * 100)
            row.addWidget(control)
            numerical_layout.addLayout(row)
            self.integration_fields[key] = control
        self.integration_notice = QLabel(
            "All timepoint options use every pilot specimen. Criteria are recorded before "
            "the first run; they measure numerical stability, not anatomical accuracy."
        )
        self.integration_notice.setWordWrap(True)
        numerical_layout.addWidget(self.integration_notice)
        self.integration_controls = InfoDisclosure("Numerical comparison criteria", numerical_panel)
        root.addWidget(self.integration_controls)
        self.finer_resolution_button = QPushButton("Test finer resolution")
        self.finer_resolution_button.setToolTip(
            "Adds one finer full-pilot comparison, starting from the finest saved fit. "
            "Previous results and numerical tolerances remain unchanged. New fits need visual QC."
        )
        self.finer_resolution_button.clicked.connect(
            lambda: self._start_pilot(adaptive=False, finer_resolution=True)
        )
        self.finer_resolution_button.hide()
        root.addWidget(self.finer_resolution_button)
        self.qualification_button = QPushButton("Check time resolution (no optimization)")
        _set_action_emphasis(self.qualification_button, True)
        self.qualification_button.setToolTip(
            "Fixed-state Shooting at N, 2N−1 and 4N−3 timepoints, or reuse of an existing "
            "verified check. No new optimization. This does not approve anatomy."
        )
        self.qualification_button.clicked.connect(
            lambda: self._start_pilot(adaptive=False, qualification=True)
        )
        qualification_actions = QHBoxLayout()
        qualification_actions.addWidget(self.qualification_button)
        self.finer_model_button = QPushButton("Recalculate fit with more time steps")
        _set_action_emphasis(self.finer_model_button, False)
        self.finer_model_button.setToolTip(
            "New warm fit at 2N−1 timepoints. Retains the old fit; then review and qualify it."
        )
        self.finer_model_button.clicked.connect(self._refit_selected_time_grid)
        qualification_actions.addWidget(self.finer_model_button)
        root.addLayout(qualification_actions)
        self.refit_notice = QLabel(
            "Time check: verifies the saved fit. More time steps: calculates a new fit."
        )
        self.refit_notice.setWordWrap(True)
        root.addWidget(self.refit_notice)
        self.density_button = QPushButton("Test more control points")
        self.density_button.setToolTip(
            "Open a separate matched-reference and two-finer-grid comparison for the "
            "chosen joint fit only. Existing fits and approvals stay saved."
        )
        self.density_button.clicked.connect(self._open_density_comparison)
        root.addWidget(self.density_button)
        self.density_notice = QLabel(
            "Compares new fits on denser control-point grids. Each fit needs your review."
        )
        self.density_notice.setWordWrap(True)
        root.addWidget(self.density_notice)
        self.density_return_button = QPushButton("Return to original approved fit")
        self.density_return_button.clicked.connect(self._return_density_source)
        root.addWidget(self.density_return_button)
        self.audit_button = QPushButton("Save pilot report")
        self.audit_button.setToolTip("Export settings, checks and decisions. No fit is calculated.")
        _set_action_emphasis(self.audit_button, False)
        self.audit_button.clicked.connect(self._export_audit)
        root.addWidget(self.audit_button)
        continuation_controls = QWidget()
        continuation_layout = QHBoxLayout(continuation_controls)
        continuation_layout.setContentsMargins(0, 0, 0, 0)
        continuation_layout.addWidget(QLabel(
            "Extra iterations when you continue or refit an option"
        ))
        self.continuation_iterations = QSpinBox()
        self.continuation_iterations.setRange(1, 20_000)
        self.continuation_iterations.setValue(300)
        self.continuation_iterations.valueChanged.connect(self._update_continuation_labels)
        continuation_layout.addWidget(self.continuation_iterations)
        continuation_layout.addStretch()
        self.continuation_disclosure = InfoDisclosure("Continuation budget", continuation_controls)
        root.addWidget(self.continuation_disclosure)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setFormat("Ready")
        root.addWidget(self.progress)
        from diffeoforge.desktop.pilot_live_review import PilotLiveReviewPanel

        self._pilot_review_panel = PilotLiveReviewPanel(
            self, active=lambda: self._worker is not None
            and not getattr(getattr(self._worker, "runner", None), "_cancel_requested", False)
        )
        root.addWidget(self._pilot_review_panel)
        self.status = QLabel()
        self.status.setObjectName("statusSuccess")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.resolution_result = QLabel()
        self.resolution_result.setTextFormat(Qt.TextFormat.PlainText)
        self.resolution_result.setWordWrap(True)
        self.resolution_result.setAccessibleName("Time resolution of the selected joint fit")
        self.resolution_result.hide()
        root.addWidget(self.resolution_result)
        self.operation_error = QLabel()
        self.operation_error.setObjectName("statusError")
        self.operation_error.setTextFormat(Qt.TextFormat.PlainText)
        self.operation_error.setWordWrap(True)
        self.operation_error.hide()
        root.addWidget(self.operation_error)
        self.retry_view_button = QPushButton("Retry saved pilot verification")
        self.retry_view_button.clicked.connect(self._retry_view)
        self.retry_view_button.hide()
        root.addWidget(self.retry_view_button, alignment=Qt.AlignmentFlag.AlignLeft)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setObjectName("content")
        self.content.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        self.content_layout = QVBoxLayout(self.content)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

        footer = QVBoxLayout()
        self.footer = footer
        # The safe way forward must remain visible with the optional tools closed
        # and independently of the candidate-list scroll position.
        self.retained_fit_panel = QFrame()
        self.retained_fit_panel.setObjectName("card")
        retained_layout = QVBoxLayout(self.retained_fit_panel)
        retained_layout.setContentsMargins(10, 6, 10, 6)
        retained_layout.setSpacing(4)
        self.retained_fit_notice = QLabel()
        self.retained_fit_notice.setWordWrap(True)
        self.retained_fit_notice.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred,
        )
        retained_layout.addWidget(self.retained_fit_notice)
        retained_layout.addWidget(self.keep_previous_button, alignment=Qt.AlignmentFlag.AlignLeft)
        footer.addWidget(self.retained_fit_panel)
        self.retained_fit_panel.hide()
        self.final_check_summary = QLabel()
        self.final_check_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.final_check_summary.setWordWrap(True)
        self.final_check_summary.setMargin(8)
        self.final_check_summary.setObjectName("card")
        self.final_check_summary.setAccessibleName("Checks for the selected saved fit")
        self.final_check_summary.setToolTip(
            f"{OBJECTIVE_HELP}\n\n"
            "Surface P95 is the 95th percentile of the sampled surface distances. "
            "The summary shows the median across specimens as a percentage of each "
            "specimen's bounding-box diagonal. The optimizer cost estimate adds the magnitudes "
            "of the logged attachment and regularity terms. Values in parentheses are relative "
            f"changes. {SMALL_CHANGE_HELP}"
        )
        self.final_check_summary.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred,
        )
        footer.addWidget(self.final_check_summary)
        self.final_check_summary.hide()
        self.cancel_button = QPushButton("Cancel safely")
        self.cancel_button.clicked.connect(self._cancel)
        self.review_next_button = QPushButton("Review next option")
        self.review_next_button.clicked.connect(self._open_next_review)
        self.review_next_button.hide()
        self.selection_combo = QComboBox()
        self.selection_combo.setMaximumWidth(360)
        self.selection_combo.currentIndexChanged.connect(self._update_stage_review_action)
        self.selection_combo.hide()
        self.start_button = QPushButton("Run all candidates in this stage")
        self.start_button.clicked.connect(self._start)
        self.use_provisional_button = QPushButton("Use provisional recommendation")
        self.use_provisional_button.clicked.connect(self._use_provisional)
        self.use_provisional_button.hide()
        self.compare_options_button = QPushButton("Compare options")
        self.compare_options_button.clicked.connect(self._compare_options)
        self.compare_options_button.hide()
        self.collect_evidence_button = QPushButton("Collect more evidence")
        self.collect_evidence_button.clicked.connect(self._collect_more_evidence)
        self.collect_evidence_button.hide()
        self.advance_button = QPushButton("Prepare next stage")
        self.advance_button.clicked.connect(self._advance)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        self.close_button = close
        self.pilot_assistant_button = QPushButton("Pilot chat")
        self.pilot_assistant_button.hide()

        def open_pilot_chat():
            from diffeoforge.desktop.pilot_assistant_context import open_chat

            open_chat(self)

        self.pilot_assistant_button.clicked.connect(open_pilot_chat)
        from diffeoforge.desktop.guided_pilot import interactive_button

        self.next_step_button = QPushButton()
        self.interactive_button = interactive_button(self)
        self.correction_back_button = interactive_button(self, back=True)
        self._guided_footer_action = None
        self._guided_footer_goal = None
        self._guided_review_target = None
        self.final_finish_button = QPushButton(FINISH_PILOT)
        self.final_finish_button.setAutoDefault(False)
        self.final_finish_button.clicked.connect(self._advance)
        self.final_finish_button.hide()
        self.final_retry_button = QPushButton("Retry failed continuation")
        self.final_retry_button.setAutoDefault(False)
        self.final_retry_button.clicked.connect(self._start)
        self.final_retry_button.setToolTip("Retry with the original saved fit and settings.")
        self.final_retry_button.hide()
        self.next_step_button.clicked.connect(self._perform_final_next_step)
        self.next_step_button.hide()
        _set_action_emphasis(self.next_step_button, True)
        _set_action_emphasis(self.final_finish_button, True)
        _set_action_emphasis(self.final_retry_button, False)
        _set_action_emphasis(self.cancel_button, False)
        _set_action_emphasis(self.review_next_button, False)
        _set_action_emphasis(self.start_button, True)
        _set_action_emphasis(self.use_provisional_button, True)
        _set_action_emphasis(self.compare_options_button, False)
        _set_action_emphasis(self.collect_evidence_button, False)
        _set_action_emphasis(self.advance_button, False)
        _set_action_emphasis(self.close_button, False)
        review_actions = QHBoxLayout()
        review_actions.addWidget(self.selection_combo, 1)
        review_actions.addWidget(self.review_next_button)
        review_actions.addWidget(self.compare_options_button)
        footer.addLayout(review_actions)
        extra_actions = QHBoxLayout()
        extra_actions.addWidget(self.retry_screens_button)
        extra_actions.addWidget(self.collect_evidence_button)
        extra_actions.addWidget(self.use_provisional_button)
        extra_actions.addStretch()
        footer.addLayout(extra_actions)
        main_actions = QHBoxLayout()
        main_actions.addWidget(self.cancel_button)
        main_actions.addWidget(self.pilot_assistant_button)
        main_actions.addStretch()
        main_actions.addWidget(self.next_step_button)
        main_actions.addWidget(self.correction_back_button)
        main_actions.addWidget(self.interactive_button)
        main_actions.addWidget(self.final_finish_button)
        main_actions.addWidget(self.final_retry_button)
        main_actions.addWidget(self.start_button)
        main_actions.addWidget(self.advance_button)
        main_actions.addWidget(close)
        footer.addLayout(main_actions)
        root.addLayout(footer)
        self._presentation_initialized = False
        self.advanced_mode.hide()
        self.afk_mode.hide()
        self.outward_mode.hide()
        boundary.setText(
            'Fit one specimen, review it, then continue. The combined fit is checked afterwards.'
        )
        # Keep optional controls inside the scroll area. They previously consumed
        # most of the window before its content, especially at high DPI.
        options = QWidget()
        options_layout = QVBoxLayout(options)
        options_layout.setContentsMargins(0, 0, 0, 0)

        def child_widgets(item):
            if item.widget() is not None:
                yield item.widget()
            elif item.layout() is not None:
                for index in range(item.layout().count()):
                    yield from child_widgets(item.layout().itemAt(index))

        while root.indexOf(self.progress) > 2:
            item = root.takeAt(2)
            visibility = [(widget, widget.isHidden()) for widget in child_widgets(item)]
            if item.widget() is not None:
                options_layout.addWidget(item.widget())
            elif item.layout() is not None:
                item.layout().setParent(None)
                options_layout.addLayout(item.layout())
            else:
                options_layout.addItem(item)
            for widget, was_hidden in visibility:
                widget.setVisible(not was_hidden)
        self.scroll.takeWidget()
        scroll_body = QWidget()
        scroll_layout = QVBoxLayout(scroll_body)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        self.pilot_tools = InfoDisclosure("Fit tools and saved searches", options)
        from diffeoforge.desktop.pilot_live_preview import PilotLivePreviewPanel

        self._live_fit_preview = PilotLivePreviewPanel(
            self, prefer_grid=True,
            active=lambda: self._worker is not None and not self._view_closed
            and not getattr(getattr(self._worker, "runner", None), "_cancel_requested", False),
        )
        scroll_layout.addWidget(self._live_fit_preview, 1)
        self._time_preview = None
        scroll_layout.addWidget(self.content)
        scroll_layout.addWidget(self.pilot_tools)
        scroll_layout.addStretch()
        self.scroll.setWidget(scroll_body)
        content_index = root.indexOf(self.scroll)
        root.takeAt(content_index)
        workspace = QHBoxLayout()
        workspace.addWidget(self.scroll, 1)
        self.details_pane = QFrame()
        self.details_pane.setObjectName("workflowDetails")
        self.details_pane.setFixedWidth(220)
        detail = QVBoxLayout(self.details_pane)
        detail.addWidget(QLabel("Details", objectName="sectionTitle"))
        self.pilot_details = QLabel()
        self.pilot_details.setTextFormat(Qt.TextFormat.PlainText)
        self.pilot_details.setWordWrap(True)
        detail.addWidget(self.pilot_details)
        detail.addWidget(help_panel)
        detail.addStretch()
        workspace.addWidget(self.details_pane)
        # Moving the guide out of the main layout changes the scroll insertion index.
        root.insertLayout(content_index - 1, workspace, 1)
        details_toggle = QPushButton("Details")
        self._details_toggle = details_toggle
        details_toggle.setCheckable(True)
        details_toggle.setChecked(True)
        details_toggle.toggled.connect(self.details_pane.setVisible)
        header.insertWidget(1, details_toggle)
        title.setText("Pilot")
        self._render(self._snapshot)
        self.finished.connect(self._dispose_readers)

    @property
    def snapshot(self) -> ReferenceCalibrationStudySnapshot:
        return self._snapshot

    def _clear_content(self) -> None:
        # Reuse the choice widget without letting a redraw delete the saved UI choice.
        self.content_layout.removeWidget(self.screen_comparison)
        self.screen_comparison.setParent(self)
        self.screen_comparison.hide()
        def clear(layout):
            while layout.count():
                item = layout.takeAt(0)
                if item.widget() is not None:
                    widget = item.widget()
                    # deleteLater alone leaves visible children until the next event
                    # turn; nested layout widgets otherwise survive every refresh.
                    widget.hide()
                    widget.setParent(None)
                    widget.deleteLater()
                elif item.layout() is not None:
                    clear(item.layout())
                    item.layout().deleteLater()

        clear(self.content_layout)
        self._approval_checks = {}
        self._review_buttons = {}
        self._candidate_state_labels = {}
        self._continuation_buttons = {}
        self._continuation_disclosures = {}
        self._final_continuation_button = None

    def _label_final_continuation(self, button: QPushButton) -> CalibrationStudyCandidateState:
        from diffeoforge.reference_pilot_continuation import latest

        source = latest(self._snapshot, button.property("continuationCandidateId"))
        button.setProperty("checkpointId", source.candidate_id)
        total = (source.metrics or {}).get("final_iteration")
        button.setProperty("checkpointIteration", total)
        button.setText(
            f"Continue saved fit: +300 iterations ({total} → {total + 300} total)"
            if type(total) is int else "Continue saved fit: +300 iterations"
        )
        return source

    def _update_continuation_labels(self) -> None:
        for letter, button in self._continuation_buttons.items():
            prefix = "Continue saved fit" if self._individual_checkpoint() else f"Continue {letter}"
            if self._snapshot.current_stage and self._snapshot.current_stage.order == 4:
                self._label_final_continuation(button)
                continue
            from diffeoforge.pilot_iteration_accounting import total

            source = next(c for c in self._snapshot.candidates
                          if c.candidate_id == button.property("continuationCandidateId"))
            count = total(source.metrics or {})
            extra = self.continuation_iterations.value()
            button.setText(f"{prefix}: +{extra} iterations"
                           + (f" ({count} → {count + extra} total)"
                              if type(count) is int else ""))

    def _render(self, snapshot: ReferenceCalibrationStudySnapshot | None = None,
                *, prepared=None) -> None:
        if self._view_closed:
            return
        self._mark_continuation = None
        self.resolution_result.hide()
        if prepared is None:
            if (snapshot is not None and self._prepared_view is not None
                    and self._prepared_view.snapshot is snapshot):
                prepared = self._prepared_view
            else:
                if snapshot is not None:
                    self._snapshot = snapshot
                self._view_loading = True
                self.retry_view_button.hide()
                if self._worker is None:
                    self.cancel_button.hide()
                    self.cancel_button.setEnabled(False)
                self.content.setEnabled(False)
                self.pilot_tools.setEnabled(False)
                for control in (self.start_button, self.advance_button,
                                self.review_next_button, self.keep_previous_button,
                                self.next_step_button, self.interactive_button,
                                self.correction_back_button,
                                self.final_finish_button,
                                self.final_retry_button, self.pilot_assistant_button,
                                self.selection_combo, self.find_fit_button,
                                self.collect_evidence_button,
                                self.advanced_mode, self.afk_mode):
                    control.setEnabled(False)
                self.status.hide()  # The loader already displays the verification activity.
                root = self.study_directory
                local_worker = self._worker is not None
                self._view_loader.request_operation(
                    root, (lambda: prepare_pilot_view(root, snapshot, local_worker=True))
                    if local_worker else (lambda: prepare_pilot_view(root, snapshot)),
                )
                return
        self._view_loading = False
        self.retry_view_button.hide()
        self._prepared_view = prepared
        for control, visible in getattr(self, "_guided_hidden_visibility", {}).items():
            control.setVisible(visible)
        self._guided_hidden_visibility = {}
        self.progress.show()
        self.content.setEnabled(True)
        self.pilot_tools.setEnabled(True)
        for control, visible in getattr(self, "_density_hidden_visibility", {}).items():
            control.setVisible(visible)
        self._density_hidden_visibility = {}
        self.finer_resolution_button.hide()
        self.next_step_button.hide()
        self.interactive_button.hide()
        self.correction_back_button.hide()
        self.final_finish_button.hide()
        self.final_retry_button.hide()
        self.final_check_summary.hide()
        self._guided_footer_action = None
        self._guided_footer_goal = None
        self._guided_review_target = None
        self.status.show()
        self._assessment = None
        self._snapshot = prepared.snapshot
        from diffeoforge.pilot_adaptive_run import marker as adaptive_marker

        if not adaptive_marker(self._snapshot.attachment_comparison):
            self._bounded_adaptive_progress = None
        if not self._presentation_initialized:
            self.advanced_mode.blockSignals(True)
            self.advanced_mode.setChecked(bool(
                self._snapshot.plan.qc_recalibration_source
                or (any(c.status == "completed" for c in self._snapshot.candidates)
                    and not prepared.sequence_info)
            ))
            self.advanced_mode.blockSignals(False)
            self._presentation_initialized = True
        self._density_record = prepared.manifest.get("control_density")
        self.screen_controls.hide()
        self.screen_notice.hide()
        stage = self._snapshot.current_stage
        checkpoint_budget = bool(stage and stage.order == 4)
        self.continuation_iterations.setEnabled(not checkpoint_budget)
        if checkpoint_budget:
            self.continuation_iterations.blockSignals(True)
            self.continuation_iterations.setValue(300)
            self.continuation_iterations.blockSignals(False)
        self.continuation_iterations.setToolTip(
            "Checkpoint continuation adds exactly 300 to the latest total cap."
            if checkpoint_budget else
            "Additional optimization budget on the selected saved-fit branch."
        )
        self.selection_combo.setMaximumWidth(16_777_215 if stage and stage.order == 4 else 360)
        self.density_button.setVisible(
            not self._density_record
            and bool(self._snapshot.status == "completed" or stage and stage.order == 4)
        )
        self.density_button.setEnabled(self._worker is None and not self._restoring_search)
        self.density_notice.setVisible(not self._density_record and bool(
            self._snapshot.status == "completed" or stage and stage.order == 4
        ))
        self.density_return_button.setVisible(bool(self._density_record))
        self.density_return_button.setEnabled(self._worker is None and not self._restoring_search)
        self.qualification_button.setVisible(bool(stage and stage.order == 4))
        self.finer_model_button.setVisible(bool(stage and stage.order == 4))
        self.refit_notice.setVisible(bool(stage and stage.order == 4))
        self.finer_model_button.setEnabled(
            self._worker is None
            and not self._restoring_search
            and any(c.metrics for c in self._snapshot.candidates)
        )
        self.qualification_button.setEnabled(self._worker is None and not self._restoring_search)
        self.integration_controls.setVisible(
            False
        )  # Historical refit criteria remain in the saved report.
        for key, field in self.integration_fields.items():
            if self._snapshot.integration_tolerances:
                field.setValue(self._snapshot.integration_tolerances[key] * 100)
            field.setEnabled(
                not self._worker
                and not self._restoring_search
                and not self._snapshot.integration_tolerances
                and not any(c.attempts for c in self._snapshot.candidates)
            )
        self._sequence_info = prepared.sequence_info
        self._sequence_progress = prepared.sequence_progress
        stage = self._snapshot.current_stage
        baseline = next((c for c in self._snapshot.candidates
                         if stage and c.candidate_id == stage.stage_id + "-retained"), None)
        can_keep = bool(
            stage
            and stage.order in (2, 3)
            and len(self._snapshot.selected_candidate_ids) == stage.order - 1
            and not self._snapshot.plan.qc_recalibration_source
            and not self._individual_checkpoint()
            and (baseline is None or (
                baseline.status == "completed"
                and self._snapshot.visual_reviews.get(baseline.candidate_id) is True
            ))
        )
        self.retained_fit_panel.setVisible(can_keep)
        self.keep_previous_button.setVisible(can_keep)
        self.keep_previous_button.setEnabled(
            can_keep and self._worker is None and not self._restoring_search
            and self._snapshot.status != "running"
            and not any(c.status == "orphaned" for c in self._snapshot.candidates)
        )
        if can_keep:
            provisional_baseline = stage.stage_id + "-retained" in prepared.provisional_ids
            prefix = ("Verify and keep saved" if baseline is None
                      else "Keep provisional" if provisional_baseline else "Keep approved")
            self.keep_previous_button.setText(
                f"{prefix} stage {stage.order - 1} fit → stage {stage.order + 1}"
            )
            exhausted = stage_options_rejected(self._snapshot)
            self.retained_fit_notice.setText(
                (f"All stage {stage.order} options were rejected. " if exhausted else "")
                + f"Your {'provisional' if provisional_baseline else 'approved'} "
                f"stage {stage.order - 1} fit is saved. "
                + (f"Keep it unchanged and continue to stage {stage.order + 1}. "
                   if exhausted else "You can keep it if these options do not help. ")
                + ("Convergence remains unconfirmed. " if provisional_baseline else "")
                + ("Time resolution still needs checking." if stage.order == 3 else "")
            )
            if baseline is None:
                self.retained_fit_notice.setText(
                    f"Stage {stage.order - 1} has a saved selection. Reuse verifies its approval "
                    "and preserves any convergence warning."
                )
            _set_action_emphasis(self.keep_previous_button, exhausted)
        for candidate_id, approved in self._snapshot.visual_reviews.items():
            self._visually_reviewed_candidates.add(candidate_id)
            if approved:
                self._visually_approved_candidates.add(candidate_id)
            else:
                self._visually_approved_candidates.discard(candidate_id)
        self._clear_content()
        running = self._worker is not None or self._restoring_search
        self.pilot_title.setText("Pilot")
        from diffeoforge.desktop.pilot_shared_steps import reset_steps

        reset_steps(self)
        width = self._snapshot.width_refinement
        if width:
            notice = QLabel(width["summary"])
            notice.setWordWrap(True)
            self.content_layout.addWidget(notice)
        if self._snapshot.status == "preparation_pending":
            choice = self._snapshot.selected_candidate_ids[stage.stage_id]
            for control in (
                self.pilot_tools, self.selection_combo, self.start_button, self.review_next_button,
                self.collect_evidence_button, self.use_provisional_button,
                self.compare_options_button,
                self.retry_screens_button, self.pilot_assistant_button, self.progress,
            ):
                self._guided_hidden_visibility[control] = not control.isHidden()
                control.hide()
            self.pilot_details.setText(f"Stage {stage.order}\nSaved choice\n{choice}")
            self.status.setText(
                f"Preparation stopped after stage {stage.order}. Resume with the saved choice "
                f"{choice}. This verifies the completed work and prepares stage {stage.order + 1} "
                "without starting a fit."
            )
            self.advance_button.setText("Resume stage preparation")
            self.advance_button.setToolTip("Only the recorded choice can be used.")
            self.advance_button.setEnabled(not running)
            self.advance_button.show()
            _set_action_emphasis(self.advance_button, True)
            return
        from diffeoforge.reference_guided_pilot import record as guided_record

        stages_completed = sum(c.status == "completed" for c in self._snapshot.candidates)
        info = guided_record(self._snapshot)
        guided_view = bool(info and stage and stage.order == 1)
        correction_scope = local_scope(info) if running and guided_view else None
        trial_summary = f"{stages_completed} of {len(self._snapshot.candidates)} trials complete"
        if stage and stage.order == 4 and not self._density_record:
            # The list can contain a legacy grid which is never run, and optional retries.
            trial_summary = "Final pilot review"
        self.pilot_details.setText(
            f"{self._snapshot.plan.pilot_subject_count} pilot specimens\n"
            f"{trial_summary}"
            + ("\n\n" + correction_scope if correction_scope else "")
        )
        self.pilot_assistant_button.setVisible(guided_view)
        self.pilot_assistant_button.setEnabled(guided_view)
        if guided_view:
            from diffeoforge.desktop.guided_pilot import render

            inherited = (prepared.guidance or {}).get("automatic_area_origin")
            if running and inherited:
                self._live_fit_preview.set_area_origin(self._snapshot.study_directory, inherited)
                progress = getattr(self, "_bounded_adaptive_progress", None)
                if (progress and getattr(progress.get("snapshot"), "study_directory", None)
                        == self._snapshot.study_directory):
                    progress["inherited_detection"] = True
            render(self, prepared)
            shared = self._shared_progress
            if (running and shared and shared.directory == self.study_directory
                    and not self._pilot_review_panel.waiting):
                from diffeoforge.desktop.shared_live_preview import common_approval

                self._live_fit_preview.set_shared_labels(
                    self.study_directory, common_approval(
                        self._snapshot, self.study_directory, shared.candidate, prepared.guidance))
                shared.display(self)
            stopped = getattr(self, "_shared_stop", None)
            if stopped and stopped[0] is self._snapshot:
                self.status.setText(stopped[1])
                self.status.show()
            if self._mark_error_action:
                self._offer_mark_recovery()
            if running and getattr(
                    getattr(self._worker, "runner", None), "_cancel_requested", False):
                self.cancel_button.setEnabled(False)
                self.status.setText("Cancellation requested. Stopping the pilot safely.")
            return
        context = prepared.manifest
        directory = context["inputs"].get("full_cohort", {}).get("directory")
        if directory:
            data = Path(directory)
            label = " / ".join(data.parts[-4:])
            if (data.name == "aligned-vtk" and data.parent.name.startswith("aligned-")
                    and data.parent.parent.name == "preprocessing"):
                label = f"{data.parents[2].name} · aligned meshes"
            dataset = QLabel("Pilot data: " + label)
            dataset.setTextFormat(Qt.TextFormat.PlainText)
            dataset.setWordWrap(True)
            dataset.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            dataset.setToolTip(
                str(directory)
                + " — Opening completed results does not change the Data & Alignment inputs."
            )
            self.content_layout.addWidget(dataset)
        fallback = bool(self._sequence_progress and self._sequence_progress["fallback"])
        for button in (self.plan_b_button, self.compare_plan_b_button):
            button.setVisible(fallback and self._individual_checkpoint())
            button.setEnabled(not running)
        self.adaptive_fit_search.setVisible(
            not self._sequence_info and not bool(self._snapshot.plan.qc_recalibration_source)
        )
        if self._sequence_progress:
            progress = self._sequence_progress
            caption = (
                f"{progress['approved']} of {progress['total']} approved · "
                f"{progress['remaining']} still to review"
            )
            if self._individual_checkpoint():
                caption += (
                    f" · Specimen {self._sequence_info['index'] + 1} of "
                    f"{progress['total']}: {self._sequence_info['filename']}"
                )
            else:
                caption = (
                    f"Individual fits: {progress['approved']} of {progress['total']} approved · "
                    + (
                        "Combined pilot complete"
                        if self._snapshot.status == "completed"
                        else f"Joint stage {stage.order}: "
                        + (
                            "running — see live progress above"
                            if running
                            else "ready to run"
                            if self._snapshot.status == "ready"
                            else "review joint results"
                        )
                    )
                )
            notice = QLabel(caption)
            notice.setObjectName("statusSuccess")
            notice.setWordWrap(True)
            self.content_layout.addWidget(notice)
        self.afk_mode.setEnabled(not running and self._snapshot.status != "completed")
        if self._snapshot.status == "completed":
            path = self._snapshot.final_config_path
            report = None
            if self._snapshot.report_json_path is not None:
                report = prepared.report
            recommendation = QFrame()
            recommendation.setObjectName("card")
            recommendation_layout = QVBoxLayout(recommendation)
            completion = report.get("final_pilot_completion") if report else None
            self.status.setText(
                f"Pilot complete. {ATLAS_HANDOFF} Review the full cohort's reconstructions."
                if completion else
                "Pilot complete. Review the recommended settings and confirm the fit "
                "in the full cohort before scientific use."
            )
            recommendation_title = QLabel(
                "Selected parameter set" if completion else "Recommended parameter set"
            )
            recommendation_title.setObjectName("title")
            recommendation_layout.addWidget(recommendation_title)
            if report is not None:
                afk_summary = afk_return_summary(report)
                if afk_summary:
                    notice = QLabel(afk_summary)
                    notice.setTextFormat(Qt.TextFormat.PlainText)
                    notice.setWordWrap(True)
                    notice.setObjectName("statusWarning")
                    recommendation_layout.addWidget(notice)
                unit = str(report["coordinate_unit"])
                for parameter in report["recommended_parameters"]:
                    value = parameter["value"]
                    rendered = (
                        str(value) if parameter["unit"] is None else f"{float(value):.8g} {unit}"
                    )
                    line = QLabel(f"<b>{parameter['title']}:</b> {rendered}")
                    line.setTextFormat(Qt.TextFormat.RichText)
                    line.setWordWrap(True)
                    recommendation_layout.addWidget(line)
                meaning = QWidget()
                meaning_layout = QVBoxLayout(meaning)
                meaning_layout.setContentsMargins(0, 0, 0, 0)
                for parameter in report["recommended_parameters"]:
                    explanation = QLabel(f"<b>{parameter['title']}</b><br>{parameter['meaning']}")
                    explanation.setTextFormat(Qt.TextFormat.RichText)
                    explanation.setWordWrap(True)
                    meaning_layout.addWidget(explanation)
                recommendation_layout.addWidget(
                    InfoDisclosure(
                        "What these parameters mean",
                        meaning,
                        accessible_name="Explanation of recommended parameters",
                    )
                )
                method = QLabel(
                    "Shape approved. Time resolution passed.\n"
                    + completed_pilot_optimizer_details(report)
                    + "\nThe report preserves the original checks and drift measurements."
                    if completion
                    else (
                        'Nearby settings were tested around the previous model. Review the '
                        'selected fit before applying it.'
                    )
                    if self._snapshot.plan.qc_recalibration_source
                    else (
                        'The pilot compared matching, deformation and numerical resolution. '
                        'Review the final combined fit before using these settings.'
                    )
                )
                method.setWordWrap(True)
                recommendation_layout.addWidget(
                    InfoDisclosure(
                        "Pilot checks and optimizer details" if completion
                        else "How this recommendation was calculated",
                        method,
                    )
                )
            else:
                legacy = QLabel(
                    "This study predates the integrated recommendation report. Its "
                    "selected configuration remains available below."
                )
                legacy.setWordWrap(True)
                recommendation_layout.addWidget(legacy)
            self.content_layout.addWidget(recommendation)
            if self._density_record:
                from diffeoforge.desktop.control_density import render_density

                render_density(self)

            actions = QHBoxLayout()
            refine = QPushButton("Reopen and refine saved pilot")
            refine.setEnabled(not running)
            refine.setToolTip(
                "Prepare a linked +300-iteration fit at the saved time grid. "
                "The original pilot is retained; computation starts only on your next action."
            )
            refine.clicked.connect(self._refine_completed_pilot)
            actions.addWidget(refine)
            if self._snapshot.report_html_path is not None:
                report_button = QPushButton("Open full recommendation report")
                _set_action_emphasis(report_button, True)
                report_button.clicked.connect(
                    lambda: QDesktopServices.openUrl(
                        QUrl.fromLocalFile(str(self._snapshot.report_html_path))
                    )
                )
                actions.addWidget(report_button)
            if path is not None:
                open_button = QPushButton("Open recommended atlas configuration")
                _set_action_emphasis(
                    open_button,
                    self._snapshot.report_html_path is None,
                )
                open_button.clicked.connect(
                    lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
                )
                actions.addWidget(open_button)
            actions.addStretch()
            self.content_layout.addLayout(actions)
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            self.progress.setFormat("Calibration complete")
            self.start_button.hide()
            self.advance_button.setText("Return to full atlas setup")
            self.advance_button.setEnabled(not running)
            self.advance_button.setToolTip("Apply the saved parameters. No atlas starts now.")
            self.advance_button.show()
            _set_action_emphasis(self.advance_button, not running)
            self.review_next_button.hide()
            self.selection_combo.hide()
            self.cancel_button.hide()
            self.advanced_mode.setEnabled(True)
            self.content_layout.addStretch()
            return
        stage = self._snapshot.current_stage
        assert stage is not None
        from diffeoforge.config import load_config
        from diffeoforge.reference_attachment_comparison import pending

        auto_pending = pending(load_config(
            self.study_directory / prepared.manifest["source_config"]["copy"]
        ))
        automatic_mode = False
        fresh_guided = (
            stage.order == 1 and not self._sequence_info
            and not width
            and not self._snapshot.attachment_comparison
            and not self.advanced_mode.isChecked()
            and not self._snapshot.plan.qc_recalibration_source
            and all(c.status == "pending" and c.attempts == 0 for c in self._snapshot.candidates)
        )
        self.advanced_mode.setEnabled(
            not running and not self._snapshot.plan.qc_recalibration_source
        )
        heading = QLabel(
            "Individual fit — inspect, approve, reject or keep as Plan B"
            if self._individual_checkpoint()
            else ("Combined pilot — " if self._sequence_info else "")
            + f"Stage {stage.order} of {len(self._snapshot.plan.stages)} — {stage.title}"
        )
        heading.setObjectName("sectionTitle")
        if fresh_guided:
            heading.setText("1 · Find an individual fit")
        self.content_layout.addWidget(heading)
        guidance = stage_guidance(stage)
        method_comparison = bool(self._snapshot.attachment_comparison and stage.order == 1)
        if method_comparison or auto_pending:
            heading.setText("1 · Compare matching methods")
            guidance = replace(
                guidance, question="Which method follows all pilot surfaces more closely?",
                explanation="The pilot tests both methods on your selected specimens: "
                "six trials, using the same originals.",
                action="Inspect the recommended fit. If there is no clear advantage, compare "
                "the alternatives before choosing.",
                caution="Regional distances and shrinkage checks guide review; "
                "anatomy needs your approval.",
            )
            upgrade = QPushButton("Prepare new guided pilot · keep this pilot's results")
            upgrade.setEnabled(not running and not self._snapshot.selected_candidate_ids)
            upgrade.setToolTip("Recommends a smaller diverse cohort and prepares two trials "
                               "on one specimen. No fits start; saved results remain unchanged.")
            upgrade.clicked.connect(lambda: self._start_pilot(
                adaptive=False, guided_action=("upgrade", None, None)))
            self.content_layout.addWidget(upgrade)
        if stage.order == 4:
            heading.setText("Stage 4 of 4 — Check time resolution and finish")
            guidance = replace(
                guidance,
                question="Is this saved fit ready for the full-cohort atlas?",
                explanation="Check the unchanged saved state on three time grids. "
                "No optimization runs. Existing verified integration checks are reused.",
                action="Review the joint fit and check its time resolution. Once the checks "
                "pass, finish the pilot. Refine only if you see an anatomical problem.",
                caution="Engineering checks do not establish "
                "biological validity or a global optimum.",
            )
            if self._density_record:
                heading.setText("Additional pilot check — Control-point density of chosen fit")
                guidance = replace(
                    guidance,
                    question="Does a denser common basis improve the chosen fit?",
                    explanation="Only the common control-point basis changes. Kernel widths, "
                    "noise, time resolution, targets and optimizer settings stay fixed. "
                    "The original approved fit remains available separately.",
                    action="Run the matched reference and two finer grids, one fit at a time. "
                    "Review every new reconstruction, compare the measurements, then check "
                    "the selected fit's time resolution before finishing.",
                    caution="These comparisons do not establish a universal optimal point count. "
                    "New fits require their own anatomical approval.",
                )
        if self._snapshot.plan.qc_recalibration_source:
            guidance = replace(
                guidance,
                action="Run this bounded stage, choose an eligible option, and inspect all "
                "of its pilot reconstructions before advancing. No automatic selection.",
            )
            if stage.stage_id == "attachment":
                guidance = replace(
                    guidance,
                    question="Which matching-detail width preserves the anatomy?",
                    explanation="Compare half, unchanged and double the previous attachment "
                    "width. Deformation settings stay fixed in this stage. This local "
                    "follow-up does not test every interaction between parameters.",
                )
        question = QLabel(guidance.question)
        if self._individual_checkpoint():
            question.setText("Does this fit preserve the original shape?")
        if fresh_guided:
            question.setText("Fit → review → continue")
        question.setObjectName("sectionTitle")
        question.setWordWrap(True)
        self.content_layout.addWidget(question)
        if stage.order == 4 and not self._density_record:
            next_steps = QLabel(
                "1 Review fit  →  2 Check time resolution  →  3 Finish pilot"
            )
            next_steps.setObjectName("stageNextSteps")
            next_steps.setWordWrap(True)
            self.content_layout.addWidget(next_steps)
        if fresh_guided:
            steps = QLabel(

                    'Fit → inspect → approve or try again. Continue when each specimen has an '
                    'acceptable fit.'

            )
            steps.setWordWrap(True)
            steps.setObjectName("card")
            self.content_layout.addWidget(steps)
        stage_help = QWidget()
        stage_help_layout = QVBoxLayout(stage_help)
        stage_help_layout.setContentsMargins(0, 0, 0, 0)
        explanation = QLabel(guidance.explanation)
        explanation.setWordWrap(True)
        stage_help_layout.addWidget(explanation)
        task_title = QLabel("What you need to do")
        task_title.setObjectName("sectionTitle")
        stage_help_layout.addWidget(task_title)
        task_text = QLabel(guidance.action)
        task_text.setWordWrap(True)
        stage_help_layout.addWidget(task_text)
        caution = QLabel("Important: " + guidance.caution)
        caution.setWordWrap(True)
        stage_help_layout.addWidget(caution)
        self.content_layout.addWidget(
            InfoDisclosure(
                "Decision guidance for this stage",
                stage_help,
                accessible_name=f"Information about {stage.title}",
            )
        )
        if stage.order != 4 and any(
            candidate.metrics is not None for candidate in self._snapshot.candidates
        ):
            comparison_legend = QLabel(
                "How to read candidate colors: Green = favorable automatic signal · "
                "Grey = context only · Yellow = trade-off · Red = unfavorable relative "
                "signal. Colors describe one measurement at a time; they do not select "
                "the anatomically best option."
            )
            comparison_legend.setObjectName("tradeoffLegend")
            comparison_legend.setWordWrap(True)
            self.content_layout.addWidget(
                InfoDisclosure(
                    "How to interpret the comparison colors",
                    comparison_legend,
                )
            )
        if self._snapshot.status == "awaiting_review":
            assessment = prepared.assessment
            self._assessment = assessment
            recommended_option = self._recommended_option_text(assessment)
            summary = QLabel(
                f"Review first: {recommended_option}. "
                + (
                    "Smallest worst-specimen distance; anatomy still needs approval."
                    if self._snapshot.current_stage.kind != "integration_accuracy"
                    else "Numerical integration comparison; anatomy still needs approval."
                )
                if recommended_option
                else "No option qualifies yet. The reason and next action appear on each result."
            )
            summary.setWordWrap(True)
            summary.setObjectName("statusWarning")
            if method_comparison:
                from diffeoforge.reference_attachment_comparison import recommendation

                comparison = recommendation(self._snapshot)
                method = comparison["recommended_method"]
                summary.setText(
                    f"Two methods compared · {method.title()} recommended. Inspect every specimen."
                    if method else (
                        "No recommendation · Some trials lack usable evidence. Inspect the results."
                        if comparison["status"] == "review_required"
                        else "Two methods compared · No clear advantage. Compare the fits."
                    )
                )
            if stage.order == 4:
                summary.hide()  # One contextual next step replaces generic ranking advice.
            if can_keep and stage_options_rejected(self._snapshot):
                summary.hide()  # The visible saved-fit action supplies the next step.
            if self._individual_checkpoint():
                summary.setText("Inspect this specimen and choose the best surface fit.")
                summary.setObjectName("status")
            self.content_layout.addWidget(summary)
            details = QLabel("\n".join(assessment.cautions))
            if self._individual_checkpoint():
                details.setText(
                    "Individual probes need your visual decision. Combined convergence and "
                    "all-specimen QC follow after the last specimen."
                )
            details.setWordWrap(True)
            if stage.order != 4:
                self.content_layout.addWidget(InfoDisclosure("How options are ranked", details))
        completed = sum(candidate.status == "completed" for candidate in self._snapshot.candidates)
        if automatic_mode:
            completed_before = sum(
                len(planned_stage.candidates)
                for planned_stage in self._snapshot.plan.stages
                if planned_stage.stage_id in self._snapshot.selected_candidate_ids
            )
            total_candidates = sum(
                len(planned_stage.candidates) for planned_stage in self._snapshot.plan.stages
            )
            total_completed = completed_before + completed
            self.progress.setRange(0, total_candidates)
            self.progress.setValue(total_completed)
            self.progress.setFormat(f"{total_completed} of {total_candidates} pilot runs completed")
        elif self._snapshot.early_screening:
            screen = self._snapshot.early_screening
            selected_joint = screen.get("joint_selection")
            if selected_joint:
                done = next(c.status == "completed" for c in self._snapshot.candidates
                            if c.candidate_id == selected_joint)
                self.progress.setRange(0, 1)
                self.progress.setValue(int(done))
                self.progress.setFormat(f"{int(done)} of 1 selected joint tests completed")
            else:
                decided = screen["reviewed"] + len(screen["technical_failures"])
                total = len(screen["candidate_ids"])
                self.progress.setRange(0, total)
                self.progress.setValue(decided)
                self.progress.setFormat(f"{decided} of {total} screening options decided")
        elif stage.order == 4:
            checks = [
                c for c in self._snapshot.candidates
                if c.candidate_id.startswith(_OPTIMIZER_CHECK_PREFIXES)
            ]
            self.progress.setRange(0, max(1, len(checks)))
            self.progress.setValue(sum(c.status == "completed" for c in checks))
            self.progress.setFormat(
                f"{sum(c.status == 'completed' for c in checks)} of {len(checks)} "
                "saved-model checks completed"
                if checks
                else "Saved model ready to check"
            )
        else:
            self.progress.setRange(0, len(self._snapshot.candidates))
            self.progress.setValue(completed)
            self.progress.setFormat(
                f"{completed} of {len(self._snapshot.candidates)} candidates completed"
            )
        planned_by_id = {candidate.candidate_id: candidate for candidate in stage.candidates}
        tradeoffs = candidate_tradeoff_assessments(self._snapshot.candidates)
        candidate_container = QWidget()
        candidate_layout = QVBoxLayout(candidate_container)
        candidate_layout.setContentsMargins(0, 0, 0, 0)
        extra_container = QWidget()
        extra_layout = QVBoxLayout(extra_container)
        extra_layout.setContentsMargins(0, 0, 0, 0)
        shortlist = set()
        if method_comparison:
            from diffeoforge.reference_attachment_comparison import recommendation

            method_result = recommendation(self._snapshot)
            shortlist = set(method_result["best_candidates"].values())
        indexed_candidates = list(enumerate(self._snapshot.candidates, start=1))
        if method_comparison:
            indexed_candidates.sort(key=lambda pair: (
                pair[1].candidate_id != method_result["recommended_candidate_id"], pair[0]
            ))
        for index, candidate in indexed_candidates:
            if fresh_guided:
                continue
            if (
                stage.order == 4
                and candidate.status == "pending"
                and not candidate.candidate_id.startswith(_OPTIMIZER_CHECK_PREFIXES)
            ):
                continue  # Historical refit grid is not part of the new check.
            target_layout = (
                extra_layout if shortlist and candidate.candidate_id not in shortlist
                else candidate_layout
            )
            target_layout.addWidget(
                self._candidate_card(
                    candidate,
                    planned_by_id[candidate.candidate_id],
                    option_index=index,
                    tradeoffs=() if method_comparison else tradeoffs[candidate.candidate_id],
                )
            )
        if extra_layout.count():
            candidate_layout.addWidget(InfoDisclosure("Other tested settings", extra_container))
        else:
            extra_container.deleteLater()
        if fresh_guided:
            candidate_container.hide()
            candidate_container.deleteLater()
            self.progress.setRange(0, 1)
            self.progress.setFormat("Ready for the first specimen")
            if auto_pending:
                self.progress.setFormat("Ready to compare two methods · 6 trials")
        elif automatic_mode:
            self.content_layout.addWidget(
                InfoDisclosure(
                    f"See all {len(self._snapshot.candidates)} pilot candidates",
                    candidate_container,
                    accessible_name="Detailed pilot candidate list",
                )
            )
        else:
            self.content_layout.addWidget(candidate_container)
        self.content_layout.addStretch()
        awaiting = self._snapshot.status == "awaiting_review"
        retryable = any(
            candidate.status in {"failed", "interrupted", "orphaned"}
            for candidate in self._snapshot.candidates
        )
        if automatic_mode:
            self.start_button.setText(
                "Continue complete four-stage pilot"
                if self._snapshot.selected_candidate_ids or awaiting
                else "Run complete four-stage pilot"
            )
            self.start_button.setVisible(True)
        else:
            self.start_button.setText(
                "Retry failed candidates"
                if awaiting and retryable
                else "Run all candidates in this stage"
            )
            self.start_button.setVisible(not awaiting or retryable)
        self.start_button.setEnabled(not running)
        if (
            not self._snapshot.selected_candidate_ids
            and not self.advanced_mode.isChecked()
            and not self._snapshot.plan.qc_recalibration_source
        ):
            self.start_button.setText("Find fit")
        self.adaptive_fit_search.setEnabled(not running)
        self.find_fit_button.setEnabled(
            not running
            and not self._snapshot.selected_candidate_ids
            and not self._snapshot.plan.qc_recalibration_source
        )
        self.find_fit_button.setText(
            "Improve this specimen"
            if self._individual_checkpoint()
            else "New fit search"
            if self._sequence_info
            else "Find fit"
        )
        if method_comparison:
            self.find_fit_button.setVisible(False)
            self.collect_evidence_button.setVisible(False)
            self.start_button.setText("Compare both methods · 6 trials")
        else:
            self.find_fit_button.setVisible(True)
            if auto_pending:
                self.find_fit_button.setText("Compare both methods · 6 trials")
                self.start_button.setText("Compare both methods · 6 trials")
        self.saved_searches_button.setEnabled(not running)
        self.denser_model_button.setVisible(self._individual_checkpoint())
        self.denser_model_button.setEnabled(not running)
        if self._individual_checkpoint():
            self.find_fit_button.setToolTip(
                "Try the next coarse-to-fine attempt for this specimen. Saved deformations "
                "can initialize finer matching; previous approvals remain in this sequence."
            )
        elif self._sequence_info:
            self.find_fit_button.setToolTip(
                "Starts a separate sequence at specimen 1 around the selected settings. "
                "All previous results are retained."
            )
        self.cancel_button.setEnabled(running)
        self.cancel_button.setVisible(running)
        self.review_next_button.hide()
        _set_action_emphasis(self.review_next_button, False)
        self.selection_combo.hide()
        _set_choice_emphasis(self.selection_combo, False)
        self.advance_button.hide()
        self.advance_button.setEnabled(False)
        self.use_provisional_button.hide()
        self.compare_options_button.hide()
        self.collect_evidence_button.hide()
        _set_action_emphasis(
            self.start_button,
            automatic_mode or not awaiting or retryable,
        )
        _set_action_emphasis(self.advance_button, False)
        if awaiting or stage.order == 4:
            # A newly entered final stage is still "ready": only its retained
            # saved fit is complete. Never dispatch the hidden previous-stage
            # combo value as the source of a fixed-state integration check.
            assessment = self._assessment
            previous_selection = self.selection_combo.currentData()
            self.selection_combo.blockSignals(True)
            self.selection_combo.clear()
            self.selection_combo.addItem(
                "Choose an option",
                None,
            )
            for index, candidate in enumerate(
                self._snapshot.candidates,
                start=1,
            ):
                if candidate.status == "completed" and candidate.metrics is not None:
                    review_suffix = (
                        " · visual QC passed"
                        if candidate.candidate_id in self._visually_approved_candidates
                        else " · fit rejected"
                        if candidate.candidate_id in self._visually_reviewed_candidates
                        else " · fit not reviewed"
                    )
                    recommendation_suffix = (
                        " · converged, integration checked, approved"
                        if stage.order == 4
                        and assessment is not None
                        and candidate.candidate_id == assessment.balanced_candidate_id
                        else " · lowest measured distance"
                        if assessment is not None
                        and candidate.candidate_id == assessment.balanced_candidate_id
                        else ""
                    )
                    self.selection_combo.addItem(
                        self._candidate_option_text(candidate, index)
                        + f"{recommendation_suffix}{review_suffix}",
                        candidate.candidate_id,
                    )
            previous_index = self.selection_combo.findData(previous_selection)
            if stage.order == 4 and previous_index <= 0:
                previous_index = next(
                    (
                        self.selection_combo.findData(c.candidate_id)
                        for c in reversed(self._snapshot.candidates)
                        if c.status == "completed"
                        and self._snapshot.visual_reviews.get(c.candidate_id) is not False
                    ),
                    0,
                )
            if self._individual_checkpoint() and self.selection_combo.count() == 2:
                previous_index = 1
            if previous_index >= 0:
                self.selection_combo.setCurrentIndex(previous_index)
            self.selection_combo.blockSignals(False)
            if awaiting:
                self.collect_evidence_button.show()
            self._update_stage_review_action()
            if stage.order == 4 and not awaiting:
                self.selection_combo.show()
                self.selection_combo.setEnabled(not running)
        elif running:
            self.status.setText(
                "Running. Inspect any completed option while the next option computes."
            )
        else:
            self.status.setText(f"Next: {self.start_button.text()}.")
        if stage and stage.order == 4:
            pending = any(
                c.candidate_id.startswith(_OPTIMIZER_CHECK_PREFIXES)
                and c.status not in {"completed", "superseded"}
                for c in self._snapshot.candidates
            )
            label = (
                "Resume previously declared optimizer check"
                if pending
                else "Check time resolution (no optimization)"
            )
            for button in (self.start_button, self.qualification_button):
                button.setText(label)
                button.setToolTip(
                    "This unfinished check retains its original declared optimizer settings."
                    if pending
                    else "Reuse verified checks or shoot the unchanged saved state on nested "
                    "time grids. This action does not optimize the atlas."
                )
            if self._worker is None and (
                self._snapshot.status == "ready" or self.selection_combo.currentData() is None
            ):
                self.status.setText(
                    "An older optimizer check is unfinished. Resume keeps its original settings."
                    if pending
                    else "Choose a saved joint fit and review it. Check time resolution reuses "
                    "verified evidence or shoots the unchanged state; no optimization runs."
                )
        self._render_screening()
        self._update_retained_fit_action()
        self._update_final_next_step()
        if running and self._final_activity is not None:
            self._final_activity.display(self)
        if method_comparison:
            self.collect_evidence_button.hide()
            if not running and awaiting:
                self.status.setText("Ready for visual review.")
        if self._density_record:
            from diffeoforge.desktop.control_density import render_density

            render_density(self)

    @Slot(object, object)
    def _view_loaded(self, root, prepared) -> None:
        if self._view_closed or self._review_saving or root != self.study_directory:
            return
        guidance = prepared.guidance or {}
        if "mark_review_failure" in guidance:
            resumable = guidance.get("bounded_adaptive") and self._worker is None
            if resumable:
                self._reset_view_actions()
            else:
                self._view_failed(root, guidance["mark_review_failure"])
                self.operation_error.setToolTip(guidance["mark_review_failure"])
                self.operation_error.setText("The pilot could not prepare a correction with the "
                                            "saved reconstruction marks.")
            self._snapshot = prepared.snapshot
            self._clear_content()
            self.content.setEnabled(True)
            self.review_next_button.hide()
            self.start_button.hide()
            choices = guidance["editable_mark_sources"]
            if len(choices) == 1:
                identifier, reference, _ = choices[0]
                self._mark_error_action = root, identifier, reference
                self._offer_mark_recovery()
            else:
                for identifier, reference, label in choices:
                    button = QPushButton(f"Review marks on {label}")
                    button.clicked.connect(
                        lambda _=False, i=identifier, r=reference:
                        self._open_guided_working_fit(i, r, require_selected=True))
                    self.content_layout.addWidget(button)
            if resumable:
                self._offer_original_search(prepared)
                notice, self._notice_after_view = self._notice_after_view, None
                if notice and notice[0] is prepared.snapshot:
                    self._notify_review_ready(**notice[1])
            return
        correction = getattr(self, "_pending_correction", None)
        self._pending_correction = None
        notice, self._notice_after_view = self._notice_after_view, None
        self._render(prepared=prepared)
        if correction:
            from diffeoforge.desktop.pilot_correction_shortcut import prepare_selected_correction

            if not prepare_selected_correction(self, prepared, correction):
                self.status.setText("Fit saved. Check the available corrections before continuing.")
                self.status.show()
            return
        selected = getattr(self, "_pending_view_selection", None)
        self._pending_view_selection = None
        if selected is not None:
            self.selection_combo.setCurrentIndex(self.selection_combo.findData(selected))
        if getattr(self, "_time_preview", None) is not None and self._worker is None:
            self._time_preview.retain_for(root, self.selection_combo.currentData())
        screen = getattr(self, "_pending_screen_review", False)
        self._pending_screen_review = False
        if screen and not self._snapshot.early_screening["complete"]:
            self._start_pilot(adaptive=False, early_screen=True)
            return
        pending = getattr(self, "_pending_specimen_review", None)
        if pending and self._worker is None:
            self._pending_specimen_review = None
            self._continue_specimen_review(*pending)
        if getattr(self, "_pending_continue_stage", False) and self._worker is None:
            self._pending_continue_stage = False
            self._start()
        elif notice and notice[0] is prepared.snapshot and self._worker is None:
            self._notify_review_ready(**notice[1])

    def _reset_view_actions(self):
        self._view_loading = False
        self._prepared_view = None
        self._mark_continuation = None
        self.start_button.setEnabled(False)
        self._pending_correction = None
        self._mark_error_action = None
        self._guided_footer_action = None
        self._guided_review_target = None
        self._pending_specimen_review = None
        self._pending_screen_review = False
        self._pending_continue_stage = False
        self.status.hide()

    @Slot(object, str)
    def _view_failed(self, root, error) -> None:
        if self._view_closed or root != self.study_directory:
            return
        if self._time_preview is not None:
            self._time_preview.clear()
        self._reset_view_actions()
        self.operation_error.setText(f"Could not verify the saved pilot. {error}")
        self.operation_error.setToolTip("")
        self.operation_error.show()
        self.retry_view_button.show()
        if self._notice_after_view is not None:
            self._notice_after_view = None
            notify(self, "Pilot needs attention", "Open the pilot to retry verification.",
                   warning=True)

    def _retry_view(self):
        if self._view_closed or self._view_loading or self._review_saving or self._worker:
            return
        self.operation_error.hide()
        self.operation_error.setToolTip("")
        self._mark_error_action = None
        self._render()

    def _offer_mark_recovery(self):
        origin, identifier, reference = self._mark_error_action
        if origin != self.study_directory:
            self._mark_error_action = None
            return
        self.status.hide()
        self._guided_footer_action = origin, "review_failed_marks", (identifier, reference)
        self._guided_footer_goal = None
        self.next_step_button.setText("Review marks on the selected starting fit")
        self.next_step_button.setToolTip(
            "Open the saved reconstruction and its marked areas for editing.")
        self.next_step_button.setVisible(True)
        self.next_step_button.setEnabled(True)
        _set_action_emphasis(self.next_step_button, True)

    def _offer_original_search(self, prepared):
        """Keep a verified first-stage pause independent of a failed new proposal."""
        snapshot, guidance = prepared.snapshot, prepared.guidance
        paused = guidance["bounded_adaptive"]
        count = guidance["original_area_count"]
        remaining = paused["total"] - paused["spent"] - paused["held"]
        self._mark_continuation = (snapshot, paused["next_stage"])
        self._visually_reviewed_candidates = set(snapshot.visual_reviews)
        self._visually_approved_candidates = {
            key for key, approved in snapshot.visual_reviews.items() if approved
        }
        # A fresh open can still have the ordinary stage controls. Do not expose
        # those or any stale review action while only the saved search is ready.
        for control in (self.advance_button, self.selection_combo, self.compare_options_button,
                        self.retry_screens_button, self.collect_evidence_button,
                        self.use_provisional_button, self.interactive_button,
                        self.correction_back_button,
                        self.final_finish_button, self.final_retry_button):
            control.hide()
        self.progress.hide()
        self.retry_view_button.hide()
        self.operation_error.hide()
        info = snapshot.attachment_comparison["guided"]
        self.pilot_details.setText(
            f"{paused['spent']} of {paused['total']} iterations used\n"
            f"Next comparison · up to {paused['next_stage']['iterations']} iterations")
        title = QLabel(f"Test {info['screen_trials_spent']} · {info['target']}")
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        self.content_layout.addWidget(title)
        note = QLabel(
            f"Continue with the {count} original area{'s' if count != 1 else ''} · "
            f"{remaining} iterations remaining.\n"
            "Some later marks do not map to the starting fit. Your edits stay with "
            "this review and will not change the search."
        )
        note.setObjectName("pausedSearchAreas")
        note.setWordWrap(True)
        self.content_layout.addWidget(note)
        self.start_button.setText("Continue adaptive search")
        self.start_button.setToolTip(
            f"Next comparison: up to {paused['next_stage']['iterations']} iterations. "
            "Further comparisons may run automatically within the remaining budget.")
        self.start_button.setEnabled(True)
        self.start_button.show()
        _set_action_emphasis(self.next_step_button, False)
        _set_action_emphasis(self.start_button, True)

    def _current_worker_signal(self):
        sender = self.sender()
        return not self._view_closed and (not isinstance(sender, _CalibrationSignals)
                                          or sender is getattr(self._worker, "signals", None))

    def _update_final_next_step(self) -> None:
        if self._view_loading:
            return
        stage = self._snapshot.current_stage
        if not stage or stage.order != 4 or self._density_record:
            return
        selected = self.selection_combo.currentData()
        candidate = next((c for c in self._snapshot.candidates if c.candidate_id == selected), None)
        row = next((r for r in self._assessment.candidates if r.candidate_id == selected), None) \
            if self._assessment else None
        pending_checks = [c for c in self._snapshot.candidates
                          if c.candidate_id.startswith(_OPTIMIZER_CHECK_PREFIXES)
                          and c.status not in {"completed", "superseded"}]
        pending = bool(pending_checks)
        # The assessment already verified the receipt and provisional gates.
        # Reusing that result avoids hashing the entire check again on combo changes.
        provisional = bool(row and any(r in FINAL_CHECK_NOTES for r in row.rejection_reasons))
        planned = next((c for c in stage.candidates if c.candidate_id == selected), None)
        timepoints = int(planned.values["timepoints"]) if planned else None
        reasons = row.rejection_reasons if row else ("Check time resolution",)
        finer_evaluation = next((int(r.split(": ", 1)[1]) for r in reasons
                                 if r.startswith("Finer saved evaluation available: ")), None)
        if finer_evaluation and all(c.status == "pending" and c.attempts == 0
                                    for c in pending_checks):
            pending = False  # Explicit adoption retires this unstarted queued refit.
        approved = self._snapshot.visual_reviews.get(selected) is True
        eligible = bool(row and row.eligible)
        can_finish_prior_fit = (
            pending and self._snapshot.status == "awaiting_review"
            and candidate is not None and candidate.status == "completed"
            and approved and (provisional or eligible)
            and all(c.status in {"failed", "interrupted"} and c.candidate_id.startswith("continue-")
                    for c in pending_checks)
        )
        step = final_stage_next_step(
            selected=candidate is not None, approved=approved,
            reasons=reasons, timepoints=timepoints,
            pending=pending and not can_finish_prior_fit,
            provisional=provisional, eligible=eligible,
            finer_evaluation=finer_evaluation,
            fixed_state=bool(candidate and (candidate.metrics or {}).get("metric_version")
                             == "fixed-state-resolution-adoption-v1"),
        )
        if not any(c.metrics for c in self._snapshot.candidates) and not pending:
            # Older ready stages register their verified preceding fit on this
            # explicit action. Do not demand a chooser entry that does not exist.
            step = final_stage_next_step(selected=True, approved=True,
                                         reasons=("Check time resolution",))
        self._final_next_step = step
        running = self._worker is not None or self._restoring_search
        continuation = next(
            (button for button in self._continuation_buttons.values()
             if button.property("continuationCandidateId") == selected and button.isEnabled()),
            None,
        )
        can_retry = not running and can_finish_prior_fit and step.action == "finish"
        failed = can_retry and any(c.status == "failed" for c in pending_checks)
        self.final_retry_button.setText(
            "Retry failed continuation" if failed else "Refine fit (optional)"
        )
        self.final_retry_button.setVisible(can_retry)
        self.final_retry_button.setEnabled(can_retry)
        offer_choice = (
            not running and not can_retry and step.action == "finish"
            and provisional and continuation is not None
        )
        same_checkpoint = offer_choice and continuation.property("checkpointId") == selected
        trend = self._prepared_view.objective_trends.get(selected) if candidate else None
        self.final_check_summary.setVisible(candidate is not None and not running)
        if candidate is not None:
            summary = final_stage_check_summary(
                approved=self._snapshot.visual_reviews.get(selected), reasons=reasons,
                metrics=candidate.metrics or {}, timepoints=timepoints,
                eligible=eligible, provisional=provisional,
            )
            if trend is not None:
                summary += f"\n{trend.summary()}"
            elif offer_choice:
                summary += (
                    f"\nObjective · no verified comparison over {OBJECTIVE_WINDOW} iterations"
                )
            progress = continuation_progress(
                self._snapshot, candidate, self._prepared_view.fits,
                offer_choice=same_checkpoint and trend is None,
            )
            self.final_check_summary.setText(f"{summary}\n\n{progress}" if progress else summary)
        self._final_continuation_button = continuation if offer_choice else None
        for identifier, disclosure in self._continuation_disclosures.items():
            disclosure.setVisible(
                not ((offer_choice or can_retry) and identifier == selected)
            )
        self.final_finish_button.setVisible(offer_choice)
        self.final_finish_button.setEnabled(offer_choice)
        self.final_finish_button.setText(step.label)
        self.final_finish_button.setToolTip(self.advance_button.toolTip())
        self.next_step_button.setText("Refine fit (optional)" if offer_choice else step.label)
        self.next_step_button.setToolTip(
            continuation.toolTip() if offer_choice else
            self.advance_button.toolTip() if step.action == "finish" else ""
        )
        self.next_step_button.setAutoDefault(not offer_choice)
        if offer_choice:
            self.next_step_button.setDefault(False)
        self.next_step_button.show()
        self.next_step_button.setEnabled(not running and step.action != "choose")
        _set_action_emphasis(
            self.next_step_button, self.next_step_button.isEnabled() and not offer_choice
        )
        for button in (self.start_button, self.advance_button, self.review_next_button,
                       self.use_provisional_button, self.qualification_button):
            button.hide()
        self.finer_model_button.setEnabled(not running and candidate is not None)
        if not running:
            self.progress.setFormat({
                "choose": "Choose saved fit", "review": "Review saved fit",
                "check": "Ready to check time resolution",
                "finer": "Time resolution needs refinement",
                "adopt": "Ready to use finer saved evaluation",
                "finish": "Pilot ready to finish", "details": "Check needs attention",
            }[step.action])
            message = step.message
            if can_retry:
                reason = "failed" if failed else "was interrupted"
                message = (
                    f"Refinement {reason}. You can finish with the approved fit. {step.message} "
                    "Retry only for an anatomical problem, using the original 300-iteration budget."
                )
            elif offer_choice:
                count = continuation.property("checkpointIteration")
                source = "" if same_checkpoint else " from the newer checkpoint"
                total = f" ({count} → {count + 300} total)" if type(count) is int else ""
                message += (
                    " Refine only for an anatomical problem, such as a missing tip. "
                    f"Refinement runs up to 300 more iterations{source}{total}."
                )
            self.status.setText(message)
            self.status.setObjectName("statusWarning" if step.warning or failed else "status")
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)

    def _perform_final_next_step(self) -> None:
        if (self._worker is not None or self._restoring_search
                or self._view_loading or self._review_saving
                or getattr(self, "_projection_page", None) is not None):
            return
        guided_action = getattr(self, "_guided_footer_action", None)
        if guided_action is not None:
            root, action, identifier = guided_action
            if root == self.study_directory:
                if action == "common_review":
                    self._open_common_saved_fit(identifier)
                elif action == "project_approved":
                    from diffeoforge.desktop.common_projection_dialog import open_projection

                    open_projection(self, self.snapshot, identifier)
                elif action == "common_retained":
                    self._open_guided_saved_fit(identifier)
                elif action == "bounded_retained":
                    self._open_guided_working_fit(*identifier)
                elif action == "review_failed_marks":
                    self._open_guided_working_fit(*identifier, require_selected=True)
                elif action == "inspect_failed_template":
                    from diffeoforge.desktop.guided_diagnosis import inspect_template

                    inspect_template(self, identifier)
                elif action == "choose_method":
                    from diffeoforge.desktop.guided_pilot import choose_method

                    choose_method(self)
                elif action == "fit_direction_compare":
                    from diffeoforge.desktop.guided_fit_direction import open_comparison

                    open_comparison(self, identifier)
                elif action == "fit_direction_inputs":
                    from diffeoforge.desktop.guided_diagnosis import inspect_inputs

                    inspect_inputs(self, identifier)
                elif action in {"fit_direction_working", "manual_correction"}:
                    if self._guided_footer_goal:
                        self._open_guided_working_fit(*identifier, restore_partial=True)
                    else:
                        self._open_guided_working_fit(*identifier)
                elif action == "fit_direction_choose_start":
                    from diffeoforge.desktop.guided_feedback import choose_starting_fit

                    choose_starting_fit(self, identifier)
                elif action == "show_adjustments":
                    from diffeoforge.desktop.guided_pilot import show_adjustments

                    show_adjustments(self, identifier)
                else:
                    goal = getattr(self, "_guided_footer_goal", None)
                    if action == "adaptive_auto_correction":
                        from diffeoforge.desktop.guided_pilot import current_correction_choice

                        if current_correction_choice(self) is None:
                            return
                    if action in {"adaptive_bounded_fit", "adaptive_replace_failed_comparison",
                                  "adaptive_restart_interrupted", "adaptive_auto_correction"}:
                        choice = getattr(self, "_guided_footer_time", None)
                        if choice is not None:
                            goal = choice.request(goal)
                    shared_run = getattr(self, "_shared_run", None)
                    if shared_run and shared_run[1] is guided_action:
                        view = self._prepared_view
                        if (not view or view.snapshot is not shared_run[0]
                                or self._snapshot is not view.snapshot
                                or self._pilot_route[3] is not self.next_step_button
                                or not self.next_step_button.isEnabled()):
                            return
                        self._start_pilot(adaptive=False, guided_action=(action, identifier, goal),
                                          shared_run=shared_run[2])
                    else:
                        self._start_pilot(adaptive=False, guided_action=(action, identifier, goal))
            return
        continuation = getattr(self, "_final_continuation_button", None)
        if continuation is not None:
            continuation.click()
            return
        step = getattr(self, "_final_next_step", None)
        if step is None:
            return
        if step.action == "check":
            self._start()
        elif step.action == "review":
            self._open_next_review()
        elif step.action == "finer":
            self._refit_selected_time_grid()
        elif step.action == "adopt":
            self._start_pilot(adaptive=False, adopt_resolution=True,
                              qualification_source=self.selection_combo.currentData())
        elif step.action == "finish":
            self._advance()
        elif step.action == "details":
            selected = self.selection_combo.currentData()
            row = next((r for r in self._assessment.candidates if r.candidate_id == selected), None)
            QMessageBox.information(self, "Saved-fit check details", "\n".join(
                dict.fromkeys(row.rejection_reasons if row else (step.message,))
            ))

    def _refit_selected_time_grid(self) -> None:
        if self._worker is not None or self._restoring_search:
            return
        selected = self.selection_combo.currentData()
        if selected is None:
            self.status.setText("Choose a saved fit before recalculating it.")
            return
        self._start_pilot(
            adaptive=False, qualification=True, qualification_source=selected,
            finer_model=True, qualification_iterations=self.continuation_iterations.value(),
        )

    def _update_retained_fit_action(self) -> None:
        """Offer the existing explicit retention action after rejected alternatives."""
        if (
            not self.retained_fit_panel.isHidden()
            and stage_options_rejected(self._snapshot)
            and self._worker is None
            and not self._restoring_search
        ):
            self.status.setText(self.retained_fit_notice.text())
            self.status.hide()  # The fixed footer already explains this next step.
            self.start_button.hide()
            self.advance_button.hide()
            self.use_provisional_button.hide()

    def _render_screening(self) -> None:
        self.screen_comparison.hide()
        stage = self._snapshot.current_stage
        active = bool(
            stage
            and stage.order in (2, 3)
            and not self._snapshot.plan.qc_recalibration_source
            and not self._individual_checkpoint()
        )
        self.screen_controls.setVisible(active)
        self.screen_notice.setVisible(active)
        self.retry_screens_button.hide()
        if not active:
            return
        state = self._snapshot.early_screening
        running = self._worker is not None or self._restoring_search
        if state and state["technical_failures"]:
            self.retry_screens_button.show()
            self.retry_screens_button.setEnabled(not running and not state.get("joint_selection"))
            self.retry_screens_button.setText(
                f"Retry technically failed screens ({len(state['technical_failures'])})"
            )
        pending = any(c.status != "completed" for c in self._snapshot.candidates)
        if self._screen_selector_stage != (self.study_directory, stage.stage_id):
            self._screen_selector_stage = (self.study_directory, stage.stage_id)
            self.screen_subject.clear()
            self.screen_second_subject.clear()
            self.screen_second_subject.addItem("No second specimen", None)
            names = [s.filename for s in self._snapshot.plan.selected_pilot_subjects]
            for name in names:
                self.screen_subject.addItem(name, name)
                self.screen_second_subject.addItem(name, name)
            # Use measured prior mismatch when available, without hardcoded species.
            baseline = next(
                (c for c in self._snapshot.candidates if c.candidate_id.endswith("-retained")), None
            )
            fit = (baseline.metrics or {}).get("original_surface_fit", {}) if baseline else {}
            if fit:
                worst = max(fit, key=lambda n: float(fit[n]["p95"]) / float(fit[n]["diagonal"]))
                self.screen_subject.setCurrentIndex(self.screen_subject.findData(worst))
        configurable = not state and pending and not running
        self.screen_enabled.setEnabled(configurable)
        self.screen_subject.setEnabled(configurable and self.screen_enabled.isChecked())
        self.screen_second_subject.setEnabled(configurable and self.screen_enabled.isChecked())
        if not state:
            self.screen_notice.setText(
                "One option, one specimen, then your decision. Joint fits need separate review."
                if pending
                else "Existing joint results are preserved; no screening rerun needed."
            )
            if pending and self.screen_enabled.isChecked():
                self.start_button.setText("Start early specimen review")
                self.start_button.setVisible(True)
                self.start_button.setEnabled(not running)
            return
        self.screen_subject.setCurrentIndex(self.screen_subject.findData(state["subjects"][0]))
        if len(state["subjects"]) == 2:
            self.screen_second_subject.setCurrentIndex(
                self.screen_second_subject.findData(state["subjects"][1])
            )
        self.screen_notice.setText(
            f"Early review: {state['reviewed']} of {len(state['candidate_ids'])} options decided · "
            f"{len(state['kept'])} kept · {len(state['rejected'])} discarded"
            + f" · {len(state['technical_failures'])} technical failures"
            + (
                " · Joint fits still need all-specimen QC."
                if state["complete"]
                else f" · {state['next_subject']}"
            )
        )
        if state["complete"] and state.get("joint_selection"):
            self.screen_comparison.present(self._snapshot, running=running)
            self.content_layout.insertWidget(0, self.screen_comparison)
            self.screen_comparison.show()
        if not state["complete"]:
            self.selection_combo.hide()
            self.advance_button.hide()
            self.review_next_button.hide()
            self.collect_evidence_button.hide()
            self.start_button.setVisible(True)
            self.start_button.setText(
                "Review this specimen"
                if state["current_status"] == "completed"
                else "Test next option"
                if state["current_child"] is None
                else "Retry this screen"
            )
            self.start_button.setEnabled(not running)
            if not running:
                self.status.setText("Review this screen; keeping an option permits its joint test.")
        elif any(
            c.status not in {"completed", "screened_out", "screen_failed", "screen_deferred"}
            for c in self._snapshot.candidates
        ):
            if state.get("joint_selection") or not any(
                c.attempts for c in self._snapshot.candidates
            ):
                self.screen_comparison.present(self._snapshot, running=running)
                if self.content_layout.indexOf(self.screen_comparison) < 0:
                    self.content_layout.insertWidget(0, self.screen_comparison)
                self.screen_comparison.show()
                self._screen_choice_changed()
            else:
                # A legacy joint comparison already started; preserve its saved scope.
                self.start_button.setText("Continue existing joint comparison")
                self.start_button.setVisible(True)
                self.start_button.setEnabled(not running)
        elif state["technical_failures"]:
            self.start_button.hide()
            if not running:
                self.status.setText(
                    "Technical screens failed. Retry them; existing fits are preserved."
                )
        self.adaptive_fit_search.setEnabled(False)

    def _screen_choice_changed(self) -> None:
        chosen = self.screen_comparison.selected_candidate_id
        self.start_button.setText(
            f"Test selected option with all {self._snapshot.plan.pilot_subject_count} specimens"
            if chosen else "Choose one option for the joint test"
        )
        self.start_button.setVisible(True)
        self.start_button.setEnabled(chosen is not None and self._worker is None)
        _set_action_emphasis(self.start_button, chosen is not None)
        if self._worker is None and not self._restoring_search:
            self.status.setText(
                f"Only {self.screen_comparison.choice.currentText()} will be tested with all "
                f"{self._snapshot.plan.pilot_subject_count} specimens; other approvals stay saved."
                if chosen else "Compare the screening numbers, then choose one kept option."
            )

    def _candidate_card(
        self,
        candidate: CalibrationStudyCandidateState,
        planned: CalibrationCandidate,
        *,
        option_index: int,
        tradeoffs: tuple[CalibrationTradeoffAssessment, ...],
    ) -> QWidget:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        option_letter = candidate_option_label(option_index)
        title = QLabel(self._candidate_option_text(candidate, option_index))
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        if self._assessment:
            row = next(
                (
                    r
                    for r in self._assessment.candidates
                    if r.candidate_id == candidate.candidate_id
                ),
                None,
            )
            if row and row.rejection_reasons and candidate.metrics:
                reasons = tuple(dict.fromkeys(row.rejection_reasons))
                blockers = QLabel("\n".join(FINAL_CHECK_NOTES.get(r, r) for r in reasons))
                blockers.setWordWrap(True)
                blockers.setObjectName(
                    "status" if all(r in FINAL_CHECK_NOTES for r in reasons) else "statusWarning"
                )
                if self._snapshot.current_stage.order == 4:
                    layout.addWidget(InfoDisclosure("Check details", blockers))
                else:
                    blockers.setText("Next: " + "; ".join(row.rejection_reasons))
                    layout.addWidget(blockers)
        parameter, meaning = candidate_parameter_summary(
            self._snapshot.current_stage,
            planned.values,
            coordinate_unit=self._snapshot.plan.coordinate_unit,
        )
        parameter_label = QLabel(parameter)
        parameter_label.setObjectName("sectionTitle")
        parameter_label.setWordWrap(True)
        option_help = QWidget()
        option_help_layout = QVBoxLayout(option_help)
        option_help_layout.setContentsMargins(0, 0, 0, 0)
        option_help_layout.addWidget(parameter_label)
        meaning_label = QLabel(meaning)
        meaning_label.setWordWrap(True)
        option_help_layout.addWidget(meaning_label)
        rationale = QLabel('Reason: ' + planned.rationale)
        rationale.setWordWrap(True)
        option_help_layout.addWidget(rationale)
        layout.addWidget(
            InfoDisclosure(
                "About this option",
                option_help,
                accessible_name=f"Information about option {option_letter}",
            )
        )
        if candidate.metrics is not None:
            metrics = candidate.metrics
            fit = self._prepared_view.fits.get(candidate.candidate_id, {})
            if fit:
                fit_label = QLabel(
                    "Anatomical review approved."
                    if self._snapshot.visual_reviews.get(candidate.candidate_id) is True
                    else "Anatomical review rejected."
                    if self._snapshot.visual_reviews.get(candidate.candidate_id) is False
                    else "Anatomical review needed — inspect the overlays."
                )
                fit_label.setWordWrap(True)
                # Recorded review is shown once below the review action.
                fit_label.deleteLater()
                detail = QLabel(
                    'Sampled p95 distance / original bounding-box diagonal. Lower is closer. '
                    + (
                        "Area-sampled point-to-triangle distances; anatomy needs visual review.\n\n"
                        if metrics.get("original_surface_fit")
                        else "This is a sampled nearest-vertex proxy, not an anatomical pass.\n\n"
                    )
                    + "\n".join(
                        f"{value:.4g} bbox diagonals — {name}"
                        for name, value in sorted(fit.items(), key=lambda item: -item[1])
                    )
                )
                detail.setWordWrap(True)
                layout.addWidget(
                    InfoDisclosure('Surface distances', detail)
                )
            passed, check_text = automatic_check_summary(metrics)
            check = QLabel(("✓ " if passed else "⚠ ") + check_text)
            check.setWordWrap(True)
            option_help_layout.addWidget(check)
            comparison_title = QLabel('Measurements')
            comparison_title.setObjectName("sectionTitle")
            option_help_layout.addWidget(comparison_title)
            if tradeoffs:
                comparison_details_title = QLabel(
                    'Comparison'
                )
                comparison_details_title.setObjectName("sectionTitle")
                option_help_layout.addWidget(comparison_details_title)
                for tradeoff in tradeoffs:
                    comparison = QLabel(self._tradeoff_assessment_summary_html(tradeoff))
                    comparison.setObjectName(
                        {
                            "favorable": "tradeoffFavorable",
                            "caution": "tradeoffCaution",
                            "unfavorable": "tradeoffUnfavorable",
                            "neutral": "tradeoffNeutral",
                        }[tradeoff.tone]
                    )
                    comparison.setTextFormat(Qt.TextFormat.RichText)
                    comparison.setWordWrap(True)
                    option_help_layout.addWidget(comparison)
            else:
                comparison = QLabel(
                    "No standout relative signal was detected for this option; "
                    "that is a neutral comparison result, not missing evidence."
                    if all(
                        item.status == "completed" and item.metrics is not None
                        for item in self._snapshot.candidates
                    )
                    else "Relative comparison appears after all candidates finish."
                )
                if metrics.get("attachment_comparison"):
                    comparison.setText(
                        "Method comparison uses original-surface and regional distances. "
                        "Native objective values are context only."
                    )
                comparison.setObjectName("status")
                comparison.setWordWrap(True)
                option_help_layout.addWidget(comparison)
            technical_button = QPushButton("ⓘ Technical measurements")
            technical_button.setCheckable(True)
            technical_button.setSizePolicy(
                QSizePolicy.Policy.Maximum,
                QSizePolicy.Policy.Fixed,
            )
            _set_action_emphasis(technical_button, False)
            technical = QLabel(technical_metric_text(metrics))
            technical.setWordWrap(True)
            technical.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            technical.setVisible(False)
            technical_button.toggled.connect(technical.setVisible)
            technical_button.toggled.connect(
                lambda visible, button=technical_button: button.setText(
                    "ⓘ Hide technical measurements" if visible else "ⓘ Technical measurements"
                )
            )
            technical_row = QHBoxLayout()
            technical_row.addWidget(technical_button)
            technical_row.addStretch()
            layout.addLayout(technical_row)
            layout.addWidget(technical)
            reviewed = candidate.candidate_id in self._visually_reviewed_candidates
            approved = candidate.candidate_id in self._visually_approved_candidates
            if self._sequence_progress and self._sequence_progress["fresh_review_required"]:
                approved = False
            viewer = QPushButton("Review fit again" if reviewed else "Inspect surface fit")
            viewer.clicked.connect(
                lambda _checked=False, value=candidate: self._open_candidate(value)
            )
            _set_action_emphasis(viewer, False)
            self._review_buttons[candidate.candidate_id] = viewer
            viewer.setEnabled(candidate.status == "completed")
            approval = QCheckBox("Visual QC passed")
            approval.setVisible(False)
            approval.setChecked(approved)
            approval.setEnabled(False)
            approval.setToolTip("Review this option again to change the recorded decision.")
            visual_status = QLabel(
                "Your review: approved."
                if approved
                else ("Your review: rejected." if reviewed else "Awaiting your review.")
            )
            visual_status.setObjectName(
                "statusSuccess" if approved else ("statusError" if reviewed else "status")
            )
            visual_status.setWordWrap(True)
            self._approval_checks[candidate.candidate_id] = approval
            review_controls = QHBoxLayout()
            review_controls.addWidget(viewer)
            continuation = QPushButton(
                f"Continue {option_letter}: +{self.continuation_iterations.value()} iterations"
            )
            self._continuation_buttons[option_letter] = continuation
            continuation.setProperty("continuationCandidateId", candidate.candidate_id)
            from diffeoforge.pilot_iteration_accounting import total

            count = total(metrics)
            extra = self.continuation_iterations.value()
            if type(count) is int:
                continuation.setText(continuation.text() + f" ({count} → {count + extra} total)")
            _set_action_emphasis(continuation, False)
            continuation.setToolTip(
                "Same parameters and saved field; additional optimization budget. "
                "The native optimizer history restarts; cumulative and local counts are separate."
            )
            if self._snapshot.current_stage.order == 4:
                source = self._label_final_continuation(continuation)
                continuation.setToolTip(
                    "Restores the latest completed checkpoint on this continuation branch. "
                    "Adds 300 to its total cap; parameters, precision and tolerance stay the same. "
                    "Native gradient/step-size history restarts. Earlier convergence can stop it. "
                    "Earlier fits and approvals remain saved."
                )
            if self._individual_checkpoint():
                continuation.setText(
                    f"Continue saved fit: +{self.continuation_iterations.value()} iterations"
                    + (f" ({count} → {count + extra} total)" if type(count) is int else "")
                )
                continuation.setToolTip(
                    "Continues this specimen from its verified saved momentum field. "
                    "Same template, control points and parameters; optimizer history restarts. "
                    "Earlier approvals remain unchanged."
                )
            continuation.setEnabled(
                self._worker is None
                and self._snapshot.status == "awaiting_review"
                and metrics.get("invalid_face_count") == 0
                and metrics.get("optimizer_stop_signal")
                in {"maximum_iterations", "tolerance_threshold"}
            )
            if self._snapshot.current_stage.order == 4:
                continuation.setEnabled(
                    continuation.isEnabled()
                    and (source.metrics or {}).get("optimizer_stop_signal") == "maximum_iterations"
                    and (source.metrics or {}).get("metric_version")
                    != "fixed-state-resolution-adoption-v1"
                )
            continuation.clicked.connect(
                lambda _checked=False, value=candidate: self._start_selected_continuation(value)
            )
            continuation.setVisible(
                not bool(getattr(self, "_density_record", None))
                and not (self._snapshot.attachment_comparison
                         and self._snapshot.current_stage.order == 1)
            )
            if self._snapshot.current_stage.order == 4:
                disclosure = InfoDisclosure("Optional optimizer continuation", continuation)
                self._continuation_disclosures[candidate.candidate_id] = disclosure
                layout.addWidget(disclosure)
            else:
                review_controls.addWidget(continuation)
            review_controls.addWidget(approval)
            review_controls.addStretch()
            layout.addLayout(review_controls)
            layout.addWidget(visual_status)
            notes = getattr(self._snapshot, "visual_review_notes", {}).get(candidate.candidate_id)
            if notes:
                note_label = QLabel("Recorded anatomical notes: " + notes)
                note_label.setTextFormat(Qt.TextFormat.PlainText)
                note_label.setWordWrap(True)
                layout.addWidget(note_label)
        elif candidate.error:
            error = QLabel(candidate.error)
            error.setTextFormat(Qt.TextFormat.PlainText)
            if (candidate.candidate_id.startswith("continue-")
                    and candidate.status == "interrupted"):
                error.setText("Refinement stopped. The previous fit is still available.")
                error.setToolTip(candidate.error)
            error.setWordWrap(True)
            layout.addWidget(error)
            reason = self._snapshot.early_screening.get("failure_reasons", {}).get(
                candidate.candidate_id
            )
            if reason:
                details = QLabel(reason)
                details.setTextFormat(Qt.TextFormat.PlainText)
                details.setWordWrap(True)
                details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                layout.addWidget(InfoDisclosure("Technical failure details", details))
        else:
            detail = QLabel(
                "Screening approval preserved; not selected for this joint test."
                if candidate.status == "screen_deferred"
                else "Queued refit replaced by saved-field evaluation; no optimizer was started."
                if candidate.status == "superseded"
                else "Ready to run." if candidate.status == "pending"
                else "Ready for a new attempt."
            )
            self._candidate_state_labels[candidate.candidate_id] = detail
            detail.setWordWrap(True)
            layout.addWidget(detail)
        return card

    @staticmethod
    def _tradeoff_assessment_html(
        assessment: CalibrationTradeoffAssessment,
    ) -> str:
        prefix = {
            "favorable": "✓ Favorable signal",
            "caution": "↔ Context-dependent trade-off",
            "unfavorable": "⚠ Unfavorable signal",
            "neutral": "○ Context only",
        }[assessment.tone]
        return f"<b>{prefix}: {assessment.label}</b><br>{assessment.interpretation}"

    @staticmethod
    def _tradeoff_assessment_summary_html(
        assessment: CalibrationTradeoffAssessment,
    ) -> str:
        prefix = {
            "favorable": "✓ Favorable",
            "caution": "↔ Trade-off",
            "unfavorable": "⚠ Unfavorable",
            "neutral": "○ Context only",
        }[assessment.tone]
        return f"<b>{prefix}:</b> {assessment.label}"

    def _selectable_candidate_ids(self) -> set[str]:
        if self._snapshot.current_stage and self._snapshot.current_stage.order == 4:
            return (
                {c.candidate_id for c in self._assessment.candidates if c.eligible}
                if self._assessment
                else set()
            )
        explicitly_failed = self._visually_reviewed_candidates - self._visually_approved_candidates
        selectable: set[str] = set()
        for candidate in self._snapshot.candidates:
            if (
                candidate.status != "completed"
                or candidate.metrics is None
                or candidate.candidate_id in explicitly_failed
            ):
                continue
            passed, _summary = automatic_check_summary(candidate.metrics)
            if passed:
                selectable.add(candidate.candidate_id)
        return selectable

    def _candidate_option_text(
        self, candidate: CalibrationStudyCandidateState, index: int,
    ) -> str:
        if getattr(self, "_density_record", None):
            return candidate.label
        stage = self._snapshot.current_stage
        if stage and stage.order == 4 and candidate.candidate_id == stage.stage_id + "-retained":
            return "Saved fit from stage 3"
        if stage and stage.order == 4 and candidate.candidate_id.startswith("continue-"):
            if candidate.status == "interrupted":
                return "Interrupted refinement"
            if candidate.status == "failed":
                return "Failed refinement"
            if candidate.status == "completed":
                end = (candidate.metrics or {}).get("final_iteration")
                if type(end) is int:
                    option = candidate_option_label(index)
                    return f"Option {option} — Refined fit · {end} iterations"
        return f"Option {candidate_option_label(index)} — {candidate.label}"

    def _recommended_option_text(self, assessment: object) -> str | None:
        """Return the human-facing option name for the balanced pilot candidate."""

        candidate_id = getattr(assessment, "balanced_candidate_id", None)
        if candidate_id is None:
            return None
        for index, candidate in enumerate(self._snapshot.candidates, start=1):
            if candidate.candidate_id == candidate_id:
                return self._candidate_option_text(candidate, index)
        return None

    @Slot()
    def _update_stage_review_action(self) -> None:
        if self._view_loading:
            return
        result = ""
        if self._worker is None and self._prepared_view is not None:
            result = self._prepared_view.resolution_summaries.get(
                self.selection_combo.currentData(), ""
            )
        self.resolution_result.setText(result)
        self.resolution_result.setVisible(bool(result))
        if self._time_preview is not None and self.sender() is self.selection_combo:
            self._time_preview.retain_for(self.study_directory, self.selection_combo.currentData())
        if self._snapshot.status != "awaiting_review":
            self._update_final_next_step()
            return
        retryable = any(
            c.status in {"failed", "interrupted", "orphaned"} for c in self._snapshot.candidates
        )
        selected = self.selection_combo.currentData()
        if self._individual_checkpoint():
            candidate = next(
                (c for c in self._snapshot.candidates if c.candidate_id == selected), None
            )
            eligible = bool(
                candidate
                and candidate.status == "completed"
                and candidate.metrics
                and candidate.metrics.get("invalid_face_count") == 0
            )
            approved = self._snapshot.visual_reviews.get(selected) is True
            if self._sequence_progress and self._sequence_progress["fresh_review_required"]:
                approved = False
            info = self._sequence_info
            last = info["index"] + 1 == info["total"]
            self.selection_combo.show()
            self.selection_combo.setEnabled(self._worker is None)
            self.advance_button.setText(
                "Run combined confirmation" if last else "Fit next specimen →"
            )
            self.advance_button.show()
            self.advance_button.setEnabled(eligible and approved and self._worker is None)
            _set_action_emphasis(self.advance_button, self.advance_button.isEnabled())
            self.review_next_button.setText("Review this specimen")
            self.review_next_button.show()
            self.review_next_button.setEnabled(selected is not None)
            self.collect_evidence_button.hide()
            self.use_provisional_button.hide()
            self.afk_mode.setEnabled(False)
            self.outward_mode.setEnabled(False)
            self.adaptive_fit_search.setEnabled(False)
            self.find_fit_button.setEnabled(self._worker is None and not self._restoring_search)
            self.status.setText(
                f"Specimen {info['index'] + 1} of {info['total']}: {info['filename']}. "
                + (
                    "Approved. Run combined confirmation."
                    if last and approved
                    else "Approved. Fit the next specimen."
                    if approved
                    else "Review this attempt. Reject tries new parameters; "
                    "approve fits the next specimen."
                )
            )
            return
        eligible = selected in self._selectable_candidate_ids()
        stage = self._snapshot.current_stage
        provisional = selected in self._prepared_view.provisional_ids
        final_provisional = False
        if stage.order == 4:
            row = next((r for r in self._assessment.candidates
                        if r.candidate_id == selected), None) if self._assessment else None
            final_provisional = bool(row and any(
                reason in FINAL_CHECK_NOTES for reason in row.rejection_reasons
            ))
        last = stage.order == len(self._snapshot.plan.stages)
        self.advance_button.setText(
            FINISH_PILOT
            if last
            else f"Use approved fit provisionally → stage {stage.order + 1}"
            if provisional
            else f"Use approved option → stage {stage.order + 1}"
        )
        self.advance_button.setToolTip(
            "Verifies the saved fit and returns to full atlas setup. No atlas starts now."
            if last
            else "Keeps this exact saved fit for parameter exploration. Convergence is not "
            "established; stage 4 still requires numerical qualification. No fit starts now."
            if provisional
            else "Records this selection and prepares the next stage."
        )
        approved = self._snapshot.visual_reviews.get(selected) is True
        self.selection_combo.show()
        self.advance_button.show()
        can_advance = (
            (eligible or provisional or final_provisional)
            and approved
            and self._worker is None
            and not self._restoring_search
        )
        self.advance_button.setEnabled(can_advance)
        _set_action_emphasis(self.advance_button, can_advance)
        self.review_next_button.setText("Review selected option")
        self.review_next_button.show()
        self.review_next_button.setEnabled(selected is not None)
        self.collect_evidence_button.setText("Improve fit automatically")
        self.collect_evidence_button.setVisible(
            not self._snapshot.plan.qc_recalibration_source
            and self._snapshot.current_stage.kind != "integration_accuracy"
        )
        stopped = self._snapshot.adaptive_search_status.get("stop_reason")
        self.collect_evidence_button.setEnabled(
            not retryable and self._worker is None and not stopped
        )
        self.collect_evidence_button.setToolTip(
            "Chooses the search center from all measured fits and runs up to 12 new comparisons."
        )
        self.status.setText(
            "Retry incomplete options first."
            if retryable
            else "Review an option, or let the pilot improve the fit automatically."
            if selected is None
            else "Approved. Use this option to continue."
            if approved and eligible
            else "Visually approved; iteration limit reached. Keep this fit provisionally "
            "to explore stage " + str(stage.order + 1) + ". Convergence is not established."
            if approved and provisional
            else "Iteration limit reached. Review all specimens before choosing this fit "
            "provisionally; convergence is not established."
            if provisional
            else "Review this option before continuing."
        )
        if final_provisional:
            self.status.setText(
                ATLAS_HANDOFF if approved else "Time resolution passed. Review this fit to finish."
            )
        if (
            approved
            and not eligible
            and not provisional
            and not final_provisional
            and not retryable
        ):
            row = (
                next((r for r in self._assessment.candidates if r.candidate_id == selected), None)
                if self._assessment
                else None
            )
            self.status.setText(
                "Visually approved. " + "; ".join(row.rejection_reasons)
                if row
                else "Visually approved; run the saved-model qualification."
            )
        if stopped and not (approved and provisional):
            messages = {
                "budget_reached": "Automatic search budget reached.",
                "fit_plateau": "Automatic search stopped: fit no longer improved enough.",
                "specimen_tradeoff": "Search stopped: improving one fit worsened another.",
                "no_new_trial_within_bounds": "Search stopped at the declared parameter limits.",
                "no_valid_fit_evidence": "Search needs complete, valid fit measurements.",
            }
            self.status.setText(
                messages.get(stopped, "Automatic search stopped.")
                + " Choose an option for visual review; this is not a fit approval."
            )
        if self._worker is not None:
            self.advance_button.setEnabled(False)
            self.review_next_button.setEnabled(False)
            self.selection_combo.setEnabled(False)
        else:
            self.selection_combo.setEnabled(True)
        self._update_retained_fit_action()
        self._update_final_next_step()

    @Slot()
    def _open_next_review(self) -> None:
        if self._view_loading or self._snapshot is None:
            return
        target = getattr(self, "_guided_review_target", None)
        if target:
            if target["root"] != self.study_directory:
                return
            if target["kind"] == "guard_stop":
                if self._worker is not None or self._restoring_search or self._review_saving:
                    return
                identifier = target["candidate_id"]
                if target["reference"]:
                    self._open_guided_saved_fit(target["reference"], failed_for=identifier)
                else:
                    details = self.content.findChild(InfoDisclosure, "attemptDetails-" + identifier)
                    if details is not None:
                        details.toggle_button.setChecked(True)
                        self.scroll.ensureWidgetVisible(details)
            elif target["kind"] == "bounded_retained":
                if self._worker is None and not self._restoring_search and not self._review_saving:
                    self._open_guided_working_fit(target["candidate_id"], target["reference"])
            elif target["kind"] == "completed_stage":
                self._open_completed_stage(target)
            elif target["kind"] == "common":
                self._open_common_saved_fit(target["reference"])
            else:
                candidate = next((c for c in self._snapshot.candidates
                    if c.candidate_id == target["candidate_id"] and c.status == "completed"), None)
                if candidate is not None:
                    self._open_candidate(candidate)
            return
        completed = tuple(
            candidate for candidate in self._snapshot.candidates if candidate.status == "completed"
        )
        if self.selection_combo.currentData() is not None:
            selected = self.selection_combo.currentData()
            chosen = next((item for item in completed if item.candidate_id == selected), None)
            if chosen is not None:
                self._open_candidate(chosen)
                return
        candidate = next(
            (
                item
                for item in completed
                if item.candidate_id not in self._visually_reviewed_candidates
            ),
            completed[0] if completed else None,
        )
        if candidate is not None:
            self._open_candidate(candidate)

    @Slot(bool)
    def _afk_toggled(self, checked: bool) -> None:
        if checked:
            self.advanced_mode.setChecked(False)
        self.outward_mode.setEnabled(checked)

    @Slot()
    def _start(self) -> None:
        if self._worker is not None or self._view_loading:
            return
        if getattr(self, "_mark_continuation", None) is not None:
            snapshot, token = self._mark_continuation
            if (self._snapshot is snapshot and snapshot.study_directory == self.study_directory
                    and self.start_button.isEnabled() and not self.start_button.isHidden()):
                self._start_pilot(adaptive=False, adaptive_continuation=token)
            return
        from diffeoforge.reference_guided_pilot import record as guided_record

        if (guided_record(self._snapshot) and self._snapshot.current_stage
                and self._snapshot.current_stage.order == 1):
            view = getattr(self, "_prepared_view", None)
            guidance = view.guidance if view and view.snapshot is self._snapshot else None
            bounded = (guidance or {}).get("bounded_adaptive") or {}
            if bounded.get("review_pause"):
                if self.start_button.isEnabled() and not self.start_button.isHidden():
                    self._start_pilot(adaptive=False, adaptive_continuation=bounded["next_stage"])
                return
            self._start_pilot(adaptive=False)
            return
        if getattr(self, "_density_record", None) and any(
            c.status != "completed" for c in self._snapshot.candidates
        ):
            self._start_pilot(adaptive=False, density_next=True)
            return
        stage = self._snapshot.current_stage
        state = self._snapshot.early_screening
        if (
            stage
            and stage.order in (2, 3)
            and not self._individual_checkpoint()
            and not self._snapshot.plan.qc_recalibration_source
        ):
            if state and not state["complete"]:
                if state["current_status"] == "completed":
                    self._review_early_screen()
                else:
                    self._start_pilot(adaptive=False, early_screen=True)
                return
            if (
                not state
                and self.screen_enabled.isChecked()
                and any(c.status != "completed" for c in self._snapshot.candidates)
            ):
                subjects = [self.screen_subject.currentData()]
                second = self.screen_second_subject.currentData()
                if second:
                    subjects.append(second)
                if len(set(subjects)) != len(subjects):
                    self.status.setText("Choose a different second screening specimen.")
                    return
                self._start_pilot(
                    adaptive=False, early_screen=True, screen_subjects=tuple(subjects)
                )
                return
            if state and state["complete"]:
                if state.get("joint_selection") or not any(
                    c.attempts for c in self._snapshot.candidates
                ):
                    chosen = self.screen_comparison.selected_candidate_id
                    if chosen is None:
                        self.status.setText("Choose one kept option before starting a joint test.")
                        return
                    self._start_pilot(adaptive=False, screen_joint_choice=chosen)
                else:
                    self._start_pilot(adaptive=False)
                return
        if (
            not self._snapshot.selected_candidate_ids
            and not self.advanced_mode.isChecked()
            and not self.adaptive_fit_search.isChecked()
            and not self._snapshot.plan.qc_recalibration_source
        ):
            if self._sequence_info:
                self._start_pilot(adaptive=False, specimen_fit=True)
            else:
                self._find_fit()
            return
        try:
            self._start_pilot()
        except Exception as error:
            # Qt reports uncaught slot exceptions only to stderr, which the
            # windowed executable hides. Keep startup failures visible and
            # retryable without bypassing consent or starting a second worker.
            self._worker = None
            self.advanced_mode.setEnabled(True)
            self.afk_mode.setEnabled(True)
            self.outward_mode.setEnabled(self.afk_mode.isChecked())
            self.start_button.setEnabled(True)
            _set_action_emphasis(self.start_button, True)
            self.cancel_button.setEnabled(False)
            self.cancel_button.hide()
            message = f"Pilot start failed: {type(error).__name__}: {error}"
            self.status.setText(message)
            self.status.hide()
            self.operation_error.setText(message)
            self.operation_error.show()
            QMessageBox.critical(self, "Pilot could not start", message)

    def _start_selected_continuation(self, candidate: CalibrationStudyCandidateState) -> None:
        if self._worker is not None or self._restoring_search:
            return
        if getattr(self, "_density_record", None):
            self.status.setText(
                "Density comparisons keep the same optimizer budget across variants."
            )
            return
        if self._snapshot.current_stage and self._snapshot.current_stage.order == 4:
            self._start_pilot(
                adaptive=False,
                continuation=(candidate.candidate_id, 300),
            )
            return
        if self._individual_checkpoint():
            self._start_pilot(
                adaptive=False,
                specimen_action=(
                    "retry",
                    candidate.candidate_id,
                    self.continuation_iterations.value(),
                ),
            )
            return
        self._start_pilot(
            adaptive=False,
            continuation=(candidate.candidate_id, self.continuation_iterations.value()),
        )

    def _start_pilot(self, **kwargs) -> None:
        if (self._worker is not None or self._review_saving or self._view_loading
                or getattr(self, "_projection_page", None) is not None):
            return  # Repeated clicks must not replace a still-active worker.
        try:
            from diffeoforge.desktop.pilot_shared_steps import compare_before_change

            if "checked_screen" not in kwargs and compare_before_change(self, kwargs):
                return
            self._dispatch_pilot(**kwargs)
        except Exception as error:
            self._worker = None
            self._render()
            self.start_button.setEnabled(True)
            self.cancel_button.setEnabled(False)
            self.cancel_button.hide()
            message = f"Pilot start failed: {type(error).__name__}: {error}"
            self.status.setText(message)
            self.status.hide()
            self.operation_error.setText(message)
            self.operation_error.show()
            QMessageBox.critical(self, "Pilot could not start", message)

    def _dispatch_pilot(
        self,
        *,
        adaptive: bool | None = None,
        adaptive_continuation: dict | None = None,
        continuation: tuple[str, int] | None = None,
        specimen_fit: bool = False,
        specimen_action: tuple[str, str, int | dict] | None = None,
        retain_previous: bool = False,
        provisional_candidate_id: str | None = None,
        finish_candidate_id: str | None = None,
        early_screen: bool = False,
        screen_subjects: tuple[str, ...] | None = None,
        retry_screens: bool = False,
        screen_joint_choice: str | None = None,
        finer_resolution: bool = False,
        qualification: bool = False,
        qualification_source: str | None = None,
        qualification_iterations: int = 100,
        strict_optimizer: bool = False,
        finer_model: bool = False,
        adopt_resolution: bool = False,
        density_next: bool = False,
        stage_selection_id: str | None = None,
        provisional_override_id: str | None = None,
        guided_action: tuple[str, str | None, str | dict | None] | None = None,
        shared_run: dict | None = None,
        checked_screen: dict | None = None,
    ) -> None:
        if self._restoring_search or self._view_loading or self._review_saving:
            raise ValueError("Wait until the saved search has finished loading")
        resuming = self._snapshot.status == "preparation_pending"
        if resuming and stage_selection_id != self._snapshot.selected_candidate_ids[
            self._snapshot.current_stage.stage_id
        ]:
            raise ValueError("Resume the recorded stage preparation before starting a fit")
        runner = ReferenceCalibrationStudyRunner(self.study_directory)
        runner.pause_after_first_adaptive_stage = True
        runner.adaptive_continuation = adaptive_continuation
        qualification = qualification or bool(
            self._snapshot.current_stage
            and self._snapshot.current_stage.order == 4
            and not finer_resolution
            and not continuation
            and not density_next
        )
        if qualification:
            qualification_source = qualification_source or self.selection_combo.currentData()
            if qualification_source is not None and not any(
                c.candidate_id == qualification_source and c.status == "completed"
                for c in self._snapshot.candidates
            ):
                raise ValueError("Choose a saved fit from the current stage before checking it")
        worker = _CalibrationStageWorker(
            runner,
            guided_action=guided_action,
            continuation=continuation,
            specimen_fit=specimen_fit,
            specimen_action=specimen_action,
            retain_previous=retain_previous,
            provisional_candidate_id=provisional_candidate_id,
            finish_candidate_id=finish_candidate_id,
            early_screen=early_screen,
            screen_subjects=screen_subjects,
            retry_screens=retry_screens,
            screen_joint_choice=screen_joint_choice,
            finer_resolution=finer_resolution,
            qualification=qualification,
            qualification_source=qualification_source,
            qualification_iterations=qualification_iterations,
            strict_optimizer=strict_optimizer,
            finer_model=finer_model,
            adopt_resolution=adopt_resolution,
            density_next=density_next,
            stage_selection_id=stage_selection_id,
            provisional_override_id=provisional_override_id,
            integration_tolerances=(
                {k: f.value() / 100 for k, f in self.integration_fields.items()}
                if self._snapshot.current_stage
                and self._snapshot.current_stage.order == 4
                and not self._snapshot.integration_tolerances
                and not any(c.attempts for c in self._snapshot.candidates)
                else None
            ),
            complete_automatic_pilot=False,
            adaptive_fit_search=(
                False
                if self._snapshot.current_stage and self._snapshot.current_stage.order == 4
                else self.adaptive_fit_search.isChecked()
                if adaptive is None
                else adaptive
            ),
            visual_approvals={} if resuming else {
                key: value
                for key, value in self._visual_approvals().items()
                if key in {c.candidate_id for c in self._snapshot.candidates}
            },
        )
        if self._snapshot.current_stage and self._snapshot.current_stage.order == 4:
            worker.previous_final_fit_ids = frozenset(
                candidate.candidate_id for candidate in self._snapshot.candidates
                if candidate.status == "completed"
            )
        worker.shared_run = shared_run
        worker.checked_screen = checked_screen
        self._shared_stop = None
        worker.signals.event.connect(self._event)
        worker.signals.succeeded.connect(self._succeeded)
        worker.signals.failed.connect(self._failed)
        worker.signals.finished.connect(self._worker_finished)
        self._worker = worker
        self._shared_progress = None
        self._final_activity = None
        self._progress_context = {}
        self.resolution_result.hide()
        reset_status(self.status)
        if self._time_preview is not None:
            self._time_preview.clear()
        self.content.setEnabled(False)
        self._fit_search_stop_text = None
        self._mark_error_action = None
        self._mark_continuation = None
        self._brush_error = None
        self.operation_error.clear()
        self.operation_error.setToolTip("")
        self.operation_error.hide()
        self.advanced_mode.setEnabled(False)
        self.afk_mode.setEnabled(False)
        self.adaptive_fit_search.setEnabled(False)
        self.find_fit_button.setEnabled(False)
        self.collect_evidence_button.setEnabled(False)
        self.review_next_button.setEnabled(False)
        self.advance_button.setEnabled(False)
        self.keep_previous_button.setEnabled(False)
        self.finer_resolution_button.setEnabled(False)
        self.qualification_button.setEnabled(False)
        self.finer_model_button.setEnabled(False)
        self.next_step_button.setEnabled(False)
        self.interactive_button.hide()
        self.correction_back_button.hide()
        self.final_finish_button.setEnabled(False)
        self.final_retry_button.setEnabled(False)
        self.status.show()
        self.selection_combo.setEnabled(False)
        self.start_button.setEnabled(False)
        _set_action_emphasis(self.start_button, False)
        cancellable = (not resuming and finish_candidate_id is None
                       and (guided_action is None or bool(shared_run)))
        self.cancel_button.setEnabled(cancellable)
        self.cancel_button.setVisible(cancellable)
        self.cancel_button.setObjectName("danger")
        self.cancel_button.style().unpolish(self.cancel_button)
        self.cancel_button.style().polish(self.cancel_button)
        self.status.setText(
            "Verifying the recorded choice and preparing the next stage… No fit starts."
            if resuming
            else "Verifying saved pilot and preparing full atlas setup… No atlas starts now."
            if finish_candidate_id
            else "Preparing to refine the saved joint fit…"
            if continuation and worker.previous_final_fit_ids is not None
            else "Verifying the saved fit for the time-resolution check…"
            if qualification and not strict_optimizer and not finer_model
            else f"Preparing {shared_run['request']['target_count']:,} shared controls…"
            if shared_run
            else "Recording provisional selection and preserving the saved fit… No fit is running."
            if provisional_candidate_id
            else "Verifying the saved fit and preparing the +300 continuation…"
            if guided_action and guided_action[0] == "adaptive_extend_bounded"
            else "Checking the retained fit and preparing a new correction with its saved areas…"
            if guided_action and guided_action[0] == "adaptive_replace_failed_comparison"
            else "Checking your saved marks… Choose Run to start fitting."
            if guided_action and guided_action[0] == "adaptive_auto_correction"
            and (guided_action[2] or {}).get("manual_marks_sha256")
            else "Finding areas to improve on the saved fit… Choose Run to start fitting."
            if guided_action and guided_action[0] == "adaptive_auto_correction"
            else "Preparing the marked-area search… Choose Run to start fitting."
            if guided_action and guided_action[0] in {
                "adaptive_bounded_fit", "adaptive_edit_prepared", "adaptive_restart_interrupted"}
            else "Saving your starting method…"
            if guided_action and guided_action[0] == "adaptive_prefer"
            else "Preparing Current and Varifold on the next specimen…"
            if guided_action and guided_action[0] == "adaptive_compare_unresolved"
            else "Verifying the saved fit for surface checks…"
            if not guided_action and self._prepared_view
            and ((self._prepared_view.guidance or {}).get("bounded_adaptive") or {}).get(
                "resume_checks")
            else "Preparing the next attempt…"
        )
        self._notification_keys.clear()
        self._notice_after_view = None
        self._thread_pool.start(worker)
        if worker.previous_final_fit_ids is not None and not self._density_record:
            self._final_activity = FinalPilotProgress(self.status.text())
            self._final_activity.display(self)
        elif finish_candidate_id or shared_run:
            announce(self, self.status.text())
            self.status.hide()

    @Slot()
    def _keep_previous_fit(self) -> None:
        if self._worker is not None or self._restoring_search:
            return
        self._start_pilot(adaptive=False, retain_previous=True)

    @Slot(object)
    def _event(self, event: Mapping[str, object]) -> None:
        if not self._current_worker_signal():
            return
        if getattr(self, "compute_status", None) is not None:
            self.compute_status.pilot(event)
        if event["event"] == "time_resolution_preview":
            if self._worker is None or getattr(
                getattr(self._worker, "runner", None), "_cancel_requested", False
            ):
                return
            if self._time_preview is None:
                from diffeoforge.desktop.time_resolution_preview import TimeResolutionPreview

                self._time_preview = TimeResolutionPreview(self)
                self.scroll.widget().layout().insertWidget(0, self._time_preview, 1)
            self._live_fit_preview.clear()
            starting = self._time_preview.isHidden()
            self._time_preview.present(event["sample"])
            if starting:
                self.scroll.verticalScrollBar().setValue(0)
            return
        if event["event"] in {"shared_fit_prepared", "attachment_comparison_started"}:
            from diffeoforge.pilot_form_progress import is_common_check

            snapshot = event["snapshot"]
            info = (snapshot.attachment_comparison or {}).get("guided") or {}
            prepared = event["event"] == "shared_fit_prepared"
            if prepared or (len(snapshot.candidates) == 1 and is_common_check(info)):
                # The runner also announces this single fit as an attachment comparison.
                # Do not reload its evidence or replace the live progress a second time.
                if (not prepared and getattr(self._worker, "shared_run", None)
                        and self.study_directory == snapshot.study_directory):
                    return
                self.study_directory = snapshot.study_directory
                if prepared:
                    self._visually_reviewed_candidates.clear()
                    self._visually_approved_candidates.clear()
                self._render(snapshot)
                if getattr(getattr(self._worker, "runner", None), "_cancel_requested", False):
                    self.cancel_button.setEnabled(False)
                    self.status.setText("Cancellation requested. Stopping the pilot safely.")
                elif prepared or (info.get("strategy") or {}).get("common_capacity_request"):
                    self.status.setText("Fitting the original with shared settings…")
                else:
                    self.status.setText("Running the shared fit…")
                announce(self, self.status.text())
                self.status.hide()
                return
        if event["event"] == "bounded_adaptive_progress":
            self._bounded_adaptive_progress = dict(event)
            if event.get("snapshot") is not None:
                self.study_directory = event["snapshot"].study_directory
                self._render(event["snapshot"])
            message = None if event.get("search") else event.get("message")
            self.status.setText(str(message or (
                f"Adaptive correction: {event['spent']} / {event['total']} iterations "
                f"used · {progress_description(event)}")))
            announce(self, self.status.text())
            self.status.hide()
            return
        if event["event"] == "adaptive_fit_finished":
            if self._worker is not None:
                self._worker.review_required = event.get("requires_review") is True
            self._bounded_adaptive_progress = None
            self.study_directory = event["snapshot"].study_directory
            self._render(event["snapshot"])
            self.status.setText(
                f"Adaptive correction stopped: {event['spent']} / {event['total']} "
                f"iterations used. {event['reason']} Review the retained fit.")
            self._thread_pool.indicator.label.setText(self.status.text())
            return
        if event["event"] == "attachment_comparison_started":
            self.study_directory = event["snapshot"].study_directory
            self._render(event["snapshot"])
            if getattr(self, "_bounded_adaptive_progress", None):
                progress = self._bounded_adaptive_progress
                self.status.setText(
                    f"Adaptive correction: {progress['spent']} / {progress['total']} "
                    f"iterations used · {progress_description(progress)}")
            else:
                self.status.setText(
                    "Comparing two matching methods · 3 settings each. Review follows.")
            return
        if (
            self._worker is not None
            and getattr(getattr(self._worker, "runner", None), "_cancel_requested", False)
            and str(event["event"]) in {
                "qualification_progress", "qualification_phase", "screen_progress",
                "candidate_progress",
                "candidate_activity", "candidate_phase", "candidate_worker_event",
                "progress", "activity",
            }
        ):
            if str(event["event"]).startswith("qualification_"):
                self._thread_pool.indicator.label.setText("Cancellation requested")
                self.status.setText("Stopping the current surface check. Saved fits are preserved.")
            else:
                self.status.setText("Cancellation requested — waiting for backend shutdown.")
            return
        if event["event"] in {"qualification_phase", "qualification_progress"}:
            activity, detail = _qualification_labels(event)
            final = getattr(self, "_final_activity", None)
            if final is not None:
                final.check(event, activity, detail)
                final.display(self)
                return
            shared = getattr(self, "_shared_progress", None)
            if (shared and shared.directory == self.study_directory
                    and event.get("candidate_id", shared.candidate) == shared.candidate):
                shared.qualify(activity, detail)
                shared.display(self)
                return
            announce(self, activity)
            self.status.setText(detail)
            self.status.show()
            return
        if event["event"] == "integration_resolution_prepared":
            self._render(event["snapshot"])
            count = self._snapshot.current_stage.candidates[-1].values["timepoints"]
            self.status.setText(
                f"Testing {int(count)} time points with all "
                f"{self._snapshot.plan.pilot_subject_count} pilot specimens."
            )
            return
        if event["event"] == "screen_progress":
            state = self._snapshot.early_screening
            label = self._candidate_state_labels.get(state.get("next_candidate"))
            if label is not None:
                label.setText("Early specimen screening is running — see live progress above.")
            probe = event.get("probe_event", {})
            if probe.get("event") == "candidate_worker_event":
                worker = probe["worker_event"]
                payload = worker["payload"]
                if worker["kind"] == "progress":
                    self._progress_context.update(
                        iteration=payload["iteration"], cap=payload["maximum_iterations"]
                    )
                suffix = (
                    f" · iteration {self._progress_context['iteration']} "
                    f"/ {self._progress_context['cap']}"
                    if self._progress_context.get("iteration") is not None
                    else ""
                )
                if worker["kind"] == "activity":
                    suffix += f" · {payload['elapsed_seconds'] / 60:.1f} min"
            else:
                suffix = ""
                self._progress_context = {}
            self.status.setText(
                f"Early screen · {state.get('next_subject', 'one specimen')}"
                f" · {state.get('next_candidate', '')}{suffix}. Review follows."
            )
            announce(self, self.status.text())
            self.status.hide()
            return
        if event["event"] == "specimen_sequence_preparing":
            self.status.setText(str(event["message"]))
            return
        kind = str(event["event"])
        candidate_id = str(event.get("candidate_id", ""))
        if kind == "specimen_sequence_changed":
            self.study_directory = event["snapshot"].study_directory
            self._visually_reviewed_candidates.clear()
            self._visually_approved_candidates.clear()
            self._render(event["snapshot"])
        elif kind == "specimen_sequence_paused":
            info = event["sequence"]
            finished = all(c.status == "completed" for c in event["snapshot"].candidates)
            phase_label = {
                "capture": "broad shape capture",
                "refine": "surface refinement",
                "continue": "saved fit continuation",
                "guided": "refinement from your best fit",
            }.get(info.get("fit_phase"), "initial probe")
            self._fit_search_stop_text = (
                "Stopped before this step finished. Saved results remain available."
                if not finished
                else (
                    f"Specimen {info['index'] + 1} of {info['total']} ready "
                    f"({phase_label}). "
                    "Review this attempt. Reject tries new parameters; approve continues."
                    if info["phase"] == "individual"
                    else "Combined fit finished. Review all specimens before the next stage."
                )
            )
            self.status.setText(self._fit_search_stop_text)
        elif kind in {"fit_search_started", "fit_search_extended"}:
            snapshot = event["snapshot"]
            self.study_directory = snapshot.study_directory
            self._render(snapshot)
            self.status.setText(
                "Fitting full target detail — review follows."
                if event.get("confirmation")
                else "Fit search — completed options can already be reviewed."
            )
        elif kind == "fit_search_stopped":
            self._fit_search_stop_text = (
                "Fit search stopped. Saved results remain available for review."
                if event["reason"] == "cancelled"
                else (
                    "Fit search finished. Inspect the full-target option before continuing."
                    if event.get("full_target_completed")
                    else "No full-target confirmation completed. Review saved screening results."
                )
            )
            self.status.setText(self._fit_search_stop_text)
        elif kind == "selected_continuation_started":
            snapshot = event["snapshot"]
            self.study_directory = snapshot.study_directory
            self._render(snapshot)
            self.status.setText(
                "Continuing only the selected option. Previous results are preserved."
            )
        elif kind == "adaptive_search_extended":
            self.study_directory = Path(str(event["study_directory"])).resolve()
            self._render(event.get("snapshot"))
            self.status.setText(
                f"Automatic fit search, round {event['round_index']}: "
                f"{event['new_runs']} new comparisons. Existing fits are preserved."
            )
        elif kind == "adaptive_search_decision":
            self.status.setText(str(event["rationale"]))
        elif kind == "candidate_started":
            self._live_fit_preview.clear()
            if event.get("run_directory"):
                review_run = (self.study_directory / str(event["run_directory"])).resolve()
                if review_run.is_relative_to(self.study_directory.resolve()):
                    self._pilot_review_panel.set_run(review_run)
                    request = event.get("request_id")
                    if (self._worker is not None and isinstance(request, str) and request
                            and not event.get("qualification_only")):
                        from diffeoforge.desktop.pilot_detected_areas import live_area_info

                        info = live_area_info(
                            self.study_directory, candidate_id,
                            getattr(self, "_bounded_adaptive_progress", None),
                            getattr(self, "_snapshot", None),
                        )
                        view = getattr(self, "_prepared_view", None)
                        if (not info and view
                                and view.snapshot.study_directory == self.study_directory
                                and len(view.snapshot.candidates) == 1
                                and view.snapshot.candidates[0].candidate_id == candidate_id):
                            info = (view.guidance or {}).get("automatic_area_origin")
                        from diffeoforge.desktop.shared_live_preview import common_approval

                        progress = getattr(self, "_bounded_adaptive_progress", None) or {}
                        approved = common_approval(
                            progress.get("snapshot") or getattr(self, "_snapshot", None),
                            self.study_directory, candidate_id,
                            view.guidance if view and view.snapshot is self._snapshot else None,
                        )
                        self._live_fit_preview.set_run(
                            review_run, request, iteration_offset=event.get("iteration_offset", 0),
                            automatic_info=info, approved=approved,
                        )
            phase = ("Checking saved fit" if event.get("qualification_only")
                     else "Preparing reference fit")
            self._progress_context = dict(
                candidate=candidate_id, phase=phase, iteration=None, cap=None,
                iteration_offset=event.get("iteration_offset", 0),
            )
            self.status.setText(f"{self._progress_label(candidate_id)}: {phase.lower()}.")
            label = self._candidate_state_labels.get(candidate_id)
            if label is not None:
                label.setText("Running — see live progress above.")
            self._shared_progress = SharedProgress.begin(getattr(self, "_snapshot", None), event)
            if self._shared_progress:
                self._shared_progress.display(self)
            elif getattr(self, "_final_activity", None) is not None:
                self._final_activity.begin(candidate_id, event.get("qualification_only"))
                self._final_activity.display(self)
            else:
                announce(self, self.status.text())
                self.status.hide()
        elif kind == "candidate_worker_event":
            worker = event["worker_event"]
            payload = worker["payload"]
            if (getattr(self, "_final_activity", None) is not None
                    and not self._pilot_review_panel.waiting
                    and worker["kind"] in {"progress", "phase", "activity"}):
                self._final_activity.update(worker["kind"], payload)
                self._final_activity.display(self)
                return
            shared = getattr(self, "_shared_progress", None)
            if (shared and shared.directory == self.study_directory
                    and shared.candidate == candidate_id and not self._pilot_review_panel.waiting
                    and worker["kind"] in {"progress", "phase", "activity"}):
                shared.update(worker["kind"], payload)
                shared.display(self)
                return
            if worker["kind"] == "progress":
                offset = self._progress_context.get("iteration_offset", 0)
                self._progress_context.update(
                    candidate=candidate_id,
                    phase="Optimizing",
                    iteration=offset + payload["iteration"],
                    cap=offset + payload["maximum_iterations"],
                )
                self.status.setText(
                    f"{self._progress_label(candidate_id)}: Deformetrica iteration "
                    f"{offset + payload['iteration']} of "
                    f"{offset + payload['maximum_iterations']} total."
                    + (f" New optimizer: {payload['iteration']} of "
                       f"{payload['maximum_iterations']}; saved field retained." if offset else "")
                )
                bounded = getattr(self, "_bounded_adaptive_progress", None)
                if bounded:
                    used = int(bounded["spent"]) + int(payload["iteration"])
                    self.status.setText(
                        f"Adaptive correction: {used} / {bounded['total']} total iterations "
                        f"· {adaptive_phase(bounded)} "
                        f"({payload['iteration']} / {payload['maximum_iterations']}).")
            elif worker["kind"] == "phase":
                self._progress_context.update(
                    candidate=candidate_id, phase=payload["message"], iteration=None
                )
                self.status.setText(f"{self._progress_label(candidate_id)}: {payload['message']}")
            elif worker["kind"] == "activity":
                if payload.get("state") == "exporting":
                    self._progress_context.update(phase="Exporting and checking · no more fitting")
                self.status.setText(
                    "Paused for your intermediate review; optimizer kept in memory."
                    if self._pilot_review_panel.waiting else
                    f"{self._progress_label(candidate_id)}: "
                    f"{self._progress_context.get('phase', 'Engine active')}"
                    + (
                        f" · iteration {self._progress_context['iteration']} "
                        f"/ {self._progress_context['cap']}"
                        if self._progress_context.get("iteration") is not None
                        else ""
                    )
                    + f" · {float(payload['elapsed_seconds']) / 60:.1f} min."
                )
            announce(self, self.status.text())
            self.status.hide()
        elif kind == "candidate_completed":
            self._shared_progress = None
            self._pilot_review_panel.clear()
            self._live_fit_preview.clear()
            self._render(event.get("snapshot"))
            candidate = next(c for c in self._snapshot.candidates if c.candidate_id == candidate_id)
            root = self.study_directory

            def prefetch():
                from diffeoforge.desktop.pilot_preview import load_study_preview

                pair = next((p for p in collect_calibration_qc_pairs(root, candidate)
                             if p.required), None)
                if pair is not None:
                    for path in (pair.original_path, pair.reconstruction_path):
                        load_study_preview(path, root / "display-cache")

            self._preview_prefetch.request_operation(candidate_id, prefetch)
            subjects = ((candidate.metrics or {}).get('attachment_comparison', {})
                        .get('subjects', {}))
            rejected = any((r.get(kind) or {}).get('numerical_selection_suitable') is False
                for r in subjects.values() for kind in
                ('regional_quality', 'ordinary_quality', 'cohort_quality'))
            self.status.setText(
                f'{self._progress_label(candidate_id)}: numerical checks did not pass. '
                'The retained starting fit stays available.' if rejected else
                f'{self._progress_label(candidate_id)}: fit and checks saved. '
                'Review the shape before continuing.')
            if getattr(self, "_final_activity", None) is not None:
                self._final_activity = FinalPilotProgress("Verifying the saved joint fit…")
                self._final_activity.display(self)
        elif kind == "automatic_stage_selected":
            self._render()
            self.status.setText(
                f"Stage {event['completed_stage_count']} of {event['stage_count']} "
                f"completed. Provisional selection: {candidate_id}. Continuing "
                "automatically with the next parameter family."
            )
        elif kind == "automatic_search_extended":
            self.study_directory = Path(str(event["study_directory"])).resolve()
            self._render()
            self.status.setText(
                f"Search extension {event['extension_round']} created from verified "
                "evidence. Running only the new outward candidates now."
            )
        elif kind in {"candidate_failed", "candidate_interrupted"}:
            self._shared_progress = None
            self._live_fit_preview.clear()
            self.status.setText(
                f"{self._progress_label(candidate_id)}: fit saved; checks incomplete. "
                "Resume checks without fitting again."
                if event.get("phase") == "qualification"
                and event.get("completed_native_fit", {}).get("optimizer_restart") is False
                else f"{self._progress_label(candidate_id)}: {event['error']}"
            )
            self.status.show()

    @Slot(object)
    def _succeeded(self, snapshot: ReferenceCalibrationStudySnapshot) -> None:
        if not self._current_worker_signal():
            return
        if getattr(self, "compute_status", None) is not None:
            self.compute_status.finish()
        finishing = getattr(self._worker, "finish_candidate_id", None) is not None
        action = getattr(self._worker, "guided_action", None)
        if getattr(self._worker, "shared_notice", None):
            self._shared_stop = (snapshot, self._worker.shared_notice)
        notice = {}
        if getattr(self._worker, "review_required", False):
            notice["review_required"] = True
        if action and action[0] in {
            "adaptive_auto_correction", "adaptive_bounded_fit", "adaptive_restart_interrupted",
            "adaptive_replace_failed_comparison", "adaptive_extend_bounded",
            "adaptive_use_completed", "adaptive_edit_prepared",
        }:
            notice["prepared_correction"] = True
        previous_final_fit_ids = getattr(self._worker, "previous_final_fit_ids", None)
        self._final_activity = None
        self._pending_continue_stage = bool(
            getattr(self._worker, "provisional_override_id", None)
            and snapshot.status != "completed"
        )
        self._worker = None
        self._shared_progress = None
        self._live_fit_preview.clear()
        self.study_directory = snapshot.study_directory
        if snapshot.status == "completed":
            notify(self, "Pilot finished", "The selected settings are ready for atlas setup.")
            if finishing:
                self._snapshot = snapshot
                # Parent's existing finished handler applies parameters, never runs an atlas.
                self.accept()
                return
        if (previous_final_fit_ids is not None
                and snapshot.current_stage and snapshot.current_stage.order == 4):
            self._pending_view_selection = next(
                (candidate.candidate_id for candidate in reversed(snapshot.candidates)
                 if candidate.status == "completed"
                 and candidate.candidate_id not in previous_final_fit_ids
                 and candidate.candidate_id.startswith(
                     (*_OPTIMIZER_CHECK_PREFIXES, "resolution-")
                 )),
                None,
            )
        self._render(snapshot)
        if not (
            snapshot.status == "completed" or self._pending_continue_stage
            or getattr(self, "_pending_screen_review", False)
            or getattr(self, "_pending_specimen_review", None)
        ):
            # Only announce this worker's result once its verified controls are usable.
            # Opening an existing study or refreshing a preview never queues a notice.
            if getattr(self, "_view_loading", False):
                self._notice_after_view = snapshot, notice
            else:
                self._notify_review_ready(**notice)
        if self._fit_search_stop_text:
            self.status.setText(self._fit_search_stop_text)
        pending = getattr(self, "_pending_specimen_review", None)
        self._pending_specimen_review = None
        if pending:
            self._continue_specimen_review(*pending)

    def _continue_specimen_review(self, root, candidate_id, approved) -> None:
        """Dispatch only a persisted decision for the currently displayed checkpoint."""
        if (
            Path(root).resolve() != self.study_directory.resolve()
            or not self._individual_checkpoint()
        ):
            return
        if self._worker is not None or self._view_loading:
            self._pending_specimen_review = (root, candidate_id, approved)
            return
        self._start_pilot(
            adaptive=False,
            specimen_action=("advance" if approved else "reject", candidate_id, 0),
        )

    @Slot(str)
    def _failed(self, message: str) -> None:
        if not self._current_worker_signal():
            return
        if getattr(self, "compute_status", None) is not None:
            self.compute_status.finish()
        action = getattr(self._worker, "guided_action", None)
        if getattr(self, "_time_preview", None) is not None:
            self._time_preview.clear()
        self._final_activity = None
        self._worker = None
        self._shared_progress = None
        self._live_fit_preview.clear()
        self._pending_specimen_review = None
        self._pending_screen_review = False
        self._pending_continue_stage = False
        recovery = None
        if (action and action[0] == "adaptive_auto_correction" and isinstance(action[2], dict)
                and message.startswith("NoAutomaticRegions:")):
            # The worker forwards the exception type. Only this verified detection outcome
            # retires an offer, and only for this dialog and the unchanged review.
            offer = dict(action[2])
            offer.pop("wall_seconds", None)
            reason = message.partition(":")[2].strip()
            self._manual_correction = (self.study_directory, offer, reason)
            self._render()
            self._notify_review_ready(failure=reason)
            return
        if (action and message.startswith("ReconstructionMaterialUnavailable:")
                and self._prepared_view and self._prepared_view.snapshot is self._snapshot):
            _, identifier, request = action
            if isinstance(request, dict):
                request = request.get("goal") if "bounded_action" in request else request
            reference = request.get("reference") if isinstance(request, dict) else None
            guidance = self._prepared_view.guidance or {}
            feedback = (guidance.get("feedback") or {}).get(identifier) or {}
            if reference and feedback.get("selected") == reference:
                recovery = self.study_directory, identifier, reference
        self._mark_error_action = recovery
        self._brush_error = None
        if (action and action[0] == "adaptive_auto_correction" and isinstance(action[2], dict)
                and "manual_marks_sha256" in action[2]
                and message.startswith("BrushCoverageError:")):
            ref = action[2]["reference"]
            hint = message.partition(":")[2].strip()
            self._brush_error = Path(ref["directory"]), ref["candidate_id"], ref["target"], hint
            self.operation_error.setText(hint)
        elif recovery:
            self.operation_error.setText(
                "The correction could not use a marked area on the reconstruction. "
                "Review its position on the selected starting fit and replace the affected mark.")
        else:
            self.operation_error.setText(f"Calibration stage could not continue: {message}")
        self.operation_error.setToolTip(message)
        self.operation_error.show()
        # A rejected guided preparation did not run an optimizer. The mark editor
        # independently reloads this exact source and its current working marks.
        self._render(self._snapshot if recovery else None)
        self._notify_review_ready(failure=message)

    def _progress_label(self, candidate_id):
        if candidate_id.startswith("continue-"):
            return "Joint fit refinement"
        if candidate_id.startswith("qualification-"):
            return "Joint fit check"
        index = next(
            (
                i
                for i, c in enumerate(self._snapshot.candidates, 1)
                if c.candidate_id == candidate_id
            ),
            None,
        )
        stage = self._snapshot.current_stage
        return (
            f"Stage {stage.order} · Option {candidate_option_label(index)}"
            if stage and index
            else "Pilot fit"
        )

    def _notify_review_ready(self, *, failure=None, review_required=False,
                             prepared_correction=False):
        early = self._snapshot.early_screening
        early_ready = early.get("current_status") == "completed" and not early.get("complete")
        states = {c.status for c in self._snapshot.candidates}
        stopped = (self._snapshot.status in {"ready", "awaiting_review"}
                   and bool(states & {"interrupted", "failed"}) and "completed" not in states)
        prepared = (prepared_correction and self._snapshot.status == "ready"
                    and "pending" in states and not review_required)
        if not (failure or early_ready or stopped or prepared or review_required
                or self._snapshot.status == "awaiting_review"):
            return False
        key = (
            str(self.study_directory),
            self._snapshot.current_stage.stage_id if self._snapshot.current_stage else "complete",
            failure
            or (early.get("current_child") if early_ready else None)
            or tuple(
                (c.candidate_id, c.attempts)
                for c in self._snapshot.candidates
                if c.status == "completed"
            ),
        )
        if key in self._notification_keys:
            return True
        self._notification_keys.add(key)
        title = "Pilot review needed"
        if failure or stopped:
            title = "Pilot needs attention"
            message = "Open the pilot to check why the step stopped."
        elif prepared:
            title = "Pilot ready"
            message = "Review the prepared settings before starting the next fit."
        elif review_required:
            message = "The correction has stopped. Review the saved fit."
        elif early_ready:
            message = "Open the pilot to review the next specimen."
        else:
            message = f"Stage {self._snapshot.current_stage.order} is ready for review."
        notify(self, title, message, warning=bool(failure or stopped), event_key=key)
        return True

    def _export_audit(self):
        from uuid import uuid4

        from diffeoforge.reference_pilot_qualification import export_audit

        root = self.study_directory
        destination = root / "audit" / ("pilot-audit-" + uuid4().hex + ".json")
        self.status.setText("Verifying and exporting the pilot history…")
        self._audit_loader.request_operation(str(root), lambda: export_audit(root, destination))

    @Slot(object)
    def _worker_finished(self, worker: _CalibrationStageWorker) -> None:
        # A prior completion may already have dispatched a new specimen worker.
        if self._worker is worker:
            self._failed(worker.error_message or "The background task ended before completion.")

    def _release_finished_worker(self) -> None:
        if self._worker is not None and getattr(self._worker, "is_finished", False):
            self._worker_finished(self._worker)

    def _visual_approvals(self) -> dict[str, bool]:
        current_ids = {candidate.candidate_id for candidate in self._snapshot.candidates}
        return {
            candidate_id: candidate_id in self._visually_approved_candidates
            for candidate_id in self._visually_reviewed_candidates
            if candidate_id in current_ids
        }

    @Slot()
    def _use_provisional(self) -> None:
        if self._view_loading or self._review_saving or self._worker is not None:
            return
        assessment = self._assessment
        if assessment is None:
            return
        candidate_id = assessment.balanced_candidate_id
        if candidate_id is None:
            QMessageBox.warning(
                self,
                "No eligible provisional option",
                "Every candidate failed an automatic or recorded plausibility gate.",
            )
            return
        self._start_pilot(adaptive=False, provisional_override_id=candidate_id)

    @Slot()
    def _compare_options(self) -> None:
        self.advanced_mode.setChecked(True)

    @Slot()
    def _collect_more_evidence(self) -> None:
        if self._worker is not None:
            return
        if not self._snapshot.selected_candidate_ids and not self.advanced_mode.isChecked():
            self._find_fit()
            return
        self.adaptive_fit_search.setChecked(True)
        self._start()

    @Slot()
    def _find_fit(self) -> None:
        if self._worker is None and not self._restoring_search:
            if self._sequence_info:
                selected = self.selection_combo.currentData()
                if not selected and self._individual_checkpoint():
                    completed = [c for c in self._snapshot.candidates if c.status == "completed"]
                    if len(completed) != 1:
                        self.status.setText(
                            "Choose a completed fit before improving this specimen."
                        )
                        return
                    selected = completed[0].candidate_id
                self._start_pilot(
                    adaptive=False,
                    specimen_action=(
                        "improve" if self._individual_checkpoint() else "restart",
                        str(selected or ""),
                        0,
                    ),
                )
                return
            self._start_pilot(adaptive=False, specimen_fit=True)

    @Slot()
    def _open_density_comparison(self) -> None:
        if self._worker is not None or self._restoring_search:
            return
        from diffeoforge.reference_control_density import prepare

        origin = self.study_directory
        self._restoring_search = True
        self.status.setText(
            "Verifying the chosen fit and preparing its separate density comparison…"
        )
        self.density_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.advance_button.setEnabled(False)
        self._saved_search_loader.request_operation(("density", origin), lambda: prepare(origin))

    @Slot()
    def _return_density_source(self) -> None:
        if self._worker is not None or self._restoring_search or not self._density_record:
            return
        source = Path(self._density_record["source_directory"])
        origin = self.study_directory
        self._restoring_search = True
        self.status.setText("Reopening the original approved fit; density results remain saved…")
        self._saved_search_loader.request_operation(
            ("restore", origin), lambda: load_reference_calibration_study(source),
        )

    @Slot()
    def _test_denser_model(self) -> None:
        if self._worker is not None or self._restoring_search or not self._individual_checkpoint():
            return
        response = QMessageBox.question(
            self,
            "New common control basis",
            "Test more control points, starting with this specimen? All specimens need "
            "new approval on this model. Your earlier searches and approvals stay saved.",
        )
        if response == QMessageBox.StandardButton.Yes:
            self._start_pilot(adaptive=False, specimen_action=("denser", "", 0))

    @Slot()
    def _choose_saved_search(self) -> None:
        if self._worker is not None or self._restoring_search:
            return
        from diffeoforge.reference_sequential_fit import saved_sequences

        origin = self.study_directory
        self._restoring_search = True
        self._render(self._snapshot)
        self.status.setText("Loading saved searches…")
        self._saved_search_loader.request_operation(
            ("list", origin), lambda: saved_sequences(origin)
        )

    @Slot(object, str)
    def _saved_search_failed(self, _key: object, message: str) -> None:
        self._restoring_search = False
        self._render(self._snapshot)
        self.status.setText("Saved search unavailable: " + message)

    @Slot(object, object)
    def _saved_search_loaded(self, key: object, result: object) -> None:
        kind, origin = key
        if self._worker is not None or self.study_directory != origin:
            self._restoring_search = False
            return
        if kind == "list":
            rows = result
            if not rows:
                self._saved_search_failed(key, "No compatible saved specimen search found.")
                return
            from diffeoforge.reference_sequential_fit import saved_sequence_label

            labels = [saved_sequence_label(r) for r in rows]
            current_index = next((i for i, r in enumerate(rows) if r["is_current"]), 0)
            label, accepted = QInputDialog.getItem(
                self,
                "Saved fit searches",
                "Resume the current checkpoint of a search:",
                labels,
                current_index,
                False,
            )
            if not accepted:
                self._restoring_search = False
                self._render(self._snapshot)
                return
            from diffeoforge.reference_sequential_fit import restore_saved_sequence

            selected = Path(rows[labels.index(label)]["directory"])
            self.status.setText("Verifying saved fits and approvals…")
            self._saved_search_loader.request_operation(
                ("restore", origin), lambda: restore_saved_sequence(origin, selected)
            )
            return
        self._restoring_search = False
        self.study_directory = result.study_directory
        self._visually_reviewed_candidates.clear()
        self._visually_approved_candidates.clear()
        self._fit_search_stop_text = None
        self._render(result)

    def _individual_checkpoint(self) -> bool:
        return bool(
            getattr(self, "_sequence_info", None) and self._sequence_info["phase"] == "individual"
        )

    @Slot()
    def _refine_completed_pilot(self):
        if self._worker is not None or self._snapshot.status != "completed":
            return
        identifier = self._snapshot.selected_candidate_ids.get("timepoints")
        if identifier is None:
            return
        worker = _CompletedPilotRefinementWorker(self.study_directory, identifier)
        worker.signals.succeeded.connect(self._succeeded)
        worker.signals.failed.connect(self._failed)
        worker.signals.finished.connect(self._worker_finished)
        self._worker = worker
        self.status.setText("Preparing a linked refinement; the saved pilot remains unchanged…")
        self._thread_pool.start(worker)

    @Slot()
    def _cancel(self) -> None:
        self._release_finished_worker()
        if self._worker is None:
            return
        if self._worker.request_cancel():
            if self._final_activity is not None:
                self._final_activity = FinalPilotProgress("Stopping safely…")
                self._final_activity.display(self)
            self._live_fit_preview.clear()
            if self._time_preview is not None:
                self._time_preview.clear()
            self.cancel_button.setEnabled(False)
            self.status.show()
            self.status.setText(
                "Cancellation requested. The current candidate is being stopped "
                "safely; completed candidates remain available."
            )

    @Slot()
    def _advance(self) -> None:
        if (self._worker is not None or self._restoring_search
                or self._view_loading or self._review_saving):
            return
        if self._snapshot.status == "completed":
            self.accept()
            return
        if self._snapshot.status == "preparation_pending":
            choice = self._snapshot.selected_candidate_ids[self._snapshot.current_stage.stage_id]
            self._start_pilot(adaptive=False, stage_selection_id=choice)
            return
        selected = self.selection_combo.currentData()
        if selected is None:
            QMessageBox.warning(
                self,
                "Select a candidate",
                "Choose one automatically valid candidate before continuing.",
            )
            return
        if self._individual_checkpoint():
            self._start_pilot(adaptive=False, specimen_action=("advance", str(selected), 0))
            return
        if self._snapshot.current_stage.order == 4:
            from diffeoforge.reference_pilot_completion import capped

            candidate = next(c for c in self._snapshot.candidates if c.candidate_id == selected)
            fixed = (candidate.metrics or {}).get("metric_version") == (
                "fixed-state-resolution-adoption-v1"
            )
            if capped(candidate) or fixed:
                answer = QMessageBox.question(
                    self,
                    "Finish pilot and open atlas setup?",
                    "Shape approved. Time resolution passed.\n\n"
                    + ("The saved field was evaluated at finer time steps without "
                       "a new fit. Convergence on this grid is unconfirmed.\n\n"
                       if fixed else
                       "The optimizer reached its iteration limit. Convergence is "
                       "unconfirmed.\n\n")
                    + "Open atlas setup with this fit? No additional iterations or atlas "
                    "runs will start.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self._start_pilot(adaptive=False, finish_candidate_id=str(selected))
            return
        if selected in self._prepared_view.provisional_ids:
            self._start_pilot(adaptive=False, provisional_candidate_id=str(selected))
            return
        self._start_pilot(adaptive=False, stage_selection_id=str(selected))

    def _open_interactive_correction(self, identifier, reference) -> None:
        """Open the exact working field. Only a current candidate can receive a new review."""
        from copy import deepcopy

        view = self._prepared_view
        if (not view or view.snapshot is not self._snapshot or self._view_loading
                or self._review_saving or self._view_closed or self._restoring_search
                or self._worker is not None or getattr(self, "_projection_page", None) is not None
                or view.snapshot.study_directory != self.study_directory or not reference):
            return
        guidance = view.guidance or {}
        selected = (guidance.get("feedback", {}).get(identifier) or {}).get("selected")
        if selected is None:
            offer = (guidance.get("automatic_correction")
                     or guidance.get("matched_manual_correction"))
            if offer and offer["identifier"] == identifier:
                selected = offer["reference"]
        if reference != selected:
            return
        if reference["directory"] != str(self.study_directory):
            self._open_guided_working_fit(identifier, deepcopy(reference), require_selected=True)
            return
        candidate = next((c for c in view.snapshot.candidates
                          if c.candidate_id == identifier), None)
        if candidate and reference["candidate_id"] == identifier:
            self._open_candidate(candidate, interactive_reference=deepcopy(reference))

    def _open_candidate(self, candidate: CalibrationStudyCandidateState, *,
                        interactive_reference=None) -> None:
        if self._view_loading or self._view_closed or self._review_saving:
            return
        if candidate.status != "completed":
            self.status.setText("This option is still computing. Inspect a completed option.")
            return
        root = self.study_directory
        self.status.show()
        self.status.setText("Preparing comparison in background… The pilot can continue.")
        view = getattr(self, "_prepared_view", None)
        bounded = ((view.guidance or {}).get("bounded_adaptive") or {}
                   if view and view.snapshot.study_directory == root else {})

        def prepare():
            from diffeoforge.desktop.guided_feedback import prepare_context
            from diffeoforge.desktop.saved_fit_comparison import alternatives
            from diffeoforge.reference_calibration_study import calibration_verification_scope

            with calibration_verification_scope():
                snapshot = load_reference_calibration_study(root)
                current = next((c for c in snapshot.candidates
                                if c.candidate_id == candidate.candidate_id), None)
                if current != candidate:
                    raise ValueError("Saved comparison identity changed; reopen the option")
                context = prepare_context(snapshot, current.candidate_id)
                if (context and context.get("comparison") and not context.get("common_review")
                        and not context.get("retention_context") and not bounded.get("extension")):
                    from diffeoforge.desktop.pilot_correction_shortcut import reviewed_reference

                    context["correction_reference"] = reviewed_reference(
                        snapshot, current.candidate_id)
                if interactive_reference is not None:
                    from diffeoforge.guided_feedback import reference

                    selected = (context or {}).get("selected")
                    if (not context or context.get("starting_fit_choice")
                            or any(snapshot.visual_reviews.values())
                            or (selected is not None and selected != interactive_reference)
                            or (selected is None
                                and snapshot.visual_reviews.get(current.candidate_id) is not False)
                            or reference(snapshot, current.candidate_id) != interactive_reference):
                        raise ValueError("The starting fit changed. Recheck the saved pilot.")
                if (context and bounded.get("closed") and bounded.get("guidance")
                        and not snapshot.visual_reviews.get(current.candidate_id)):
                    context["adaptive_guidance"] = bounded["guidance"]
                return (
                    snapshot, collect_calibration_qc_pairs(root, current),
                    normalized_candidate_subject_fit(snapshot, current),
                    alternatives(snapshot, current.candidate_id, context),
                    context,
                    pilot_same_areas.prepare(snapshot, bounded, context)
                    if interactive_reference is None else None,
                )

        key = ((root, candidate, interactive_reference) if interactive_reference is not None
               else (root, candidate))
        request_inspection(self, key, prepare)

    def _open_guided_working_fit(self, identifier, reference, *, view_hint=None,
                                 restore_partial=False, expected_starting_choice=None,
                                 require_selected=False):
        self._open_guided_saved_fit(reference, working_for=identifier, view_hint=view_hint,
                                    restore_partial=restore_partial,
                                    expected_starting_choice=expected_starting_choice,
                                    require_selected=require_selected)

    def _open_common_saved_fit(self, reference):
        if self._view_loading or self._view_closed or self._review_saving or self._worker:
            return
        origin = self.study_directory

        def prepare():
            from diffeoforge.desktop.guided_feedback import prepare_context
            from diffeoforge.desktop.saved_fit_comparison import alternatives
            from diffeoforge.guided_feedback import reference as saved_reference
            from diffeoforge.pilot_common_model import preview
            from diffeoforge.reference_calibration_study import calibration_verification_scope

            with calibration_verification_scope():
                current = load_reference_calibration_study(origin)
                choice = preview(current, {}, reference["target"])
                destination = ((choice or {}).get("review_reference")
                               or (choice or {}).get("reference"))
                if (not choice or destination != reference or choice["mode"] != "review"
                        and not choice.get("review_reference")):
                    raise ValueError("Reopen the current missing common-model check")
                parent = load_reference_calibration_study(Path(reference["directory"]))
                if saved_reference(parent, reference["candidate_id"]) != reference:
                    raise ValueError("Saved common-model result changed")
                candidate = next(c for c in parent.candidates
                                 if c.candidate_id == reference["candidate_id"])
                context = prepare_context(parent, candidate.candidate_id, common_origin=current)
                requested = choice.get("requested_comparison")
                if choice["mode"] == "feedback" and context and context.get("common_review"):
                    context["common_review"]["open_feedback"] = True
                if requested and context and context.get("common_review"):
                    if requested != context["common_review"]["numerical_seed"]:
                        raise ValueError("The requested starting fit changed; reopen this check")
                    context["common_review"]["requested_comparison"] = requested
                return (parent, collect_calibration_qc_pairs(parent.study_directory, candidate),
                        normalized_candidate_subject_fit(parent, candidate),
                        alternatives(parent, candidate.candidate_id, context),
                        context)

        request_inspection(self, ("guided-common", origin, reference), prepare)

    def _open_completed_stage(self, target, *, edit=False):
        if (self._view_loading or self._view_closed or self._review_saving or self._worker
                or self._restoring_search or self.study_directory != target["root"]):
            return
        origin, reference = self.study_directory, target["reference"]

        def prepare():
            from diffeoforge.pilot_completed_review import load
            from diffeoforge.reference_calibration_study import calibration_verification_scope

            with calibration_verification_scope():
                if edit:
                    from diffeoforge.pilot_completed_review import edit_context

                    parent, candidate, context = edit_context(origin, reference)
                    return (parent, collect_calibration_qc_pairs(parent.study_directory, candidate),
                            normalized_candidate_subject_fit(parent, candidate), candidate, context)
                parent, candidate = load(origin, reference)
                pairs = collect_calibration_qc_pairs(parent.study_directory, candidate)
                return parent, pairs, normalized_candidate_subject_fit(parent, candidate)

        if edit:
            request_inspection(self, ("guided-working", origin, reference,
                                      reference["candidate_id"]), prepare)
            return
        request_inspection(self, ("completed-stage", origin, reference, target["trial_index"],
                                  tuple(target["warnings"]), target["initial_source"]), prepare)

    def _open_guided_saved_fit(self, reference, *, working_for=None, view_hint=None,
                               restore_partial=False, expected_starting_choice=None,
                               require_selected=False, failed_for=None):
        if self._view_loading or self._view_closed or self._review_saving or self._worker:
            return
        origin = self.study_directory

        def prepare():
            from diffeoforge.guided_feedback import verify_reference
            from diffeoforge.reference_calibration_study import calibration_verification_scope

            with calibration_verification_scope():
                parent = verify_reference(reference)
                candidate = next(c for c in parent.candidates
                                 if c.candidate_id == reference["candidate_id"])
                if working_for is not None:
                    from diffeoforge.guided_feedback import presentation

                    current = load_reference_calibration_study(origin)
                    if expected_starting_choice is not None:
                        from diffeoforge.guided_feedback import starting_fit_choice

                        if starting_fit_choice(current, working_for) != expected_starting_choice:
                            raise ValueError(
                                "The starting-fit decision changed; reopen the current choice."
                            )
                    context = presentation(current, working_for)
                    if require_selected and context["selected"] != reference:
                        raise ValueError("The starting fit changed. Recheck the saved pilot.")
                    choice = next(r for r in context["choices"] if r["reference"] == reference)
                    context.update(reference=reference, label=choice["label"],
                                   target=reference["target"], view_hint=view_hint,
                                   open_editor=require_selected)
                    if expected_starting_choice is not None:
                        context["expected_starting_choice"] = expected_starting_choice
                    if restore_partial:
                        from diffeoforge.guided_fit_direction import partial_mark_draft

                        draft = partial_mark_draft(parent, reference)
                        if draft is not None:
                            context.update(problem_regions={reference["target"]: draft["marks"]},
                                           cleared_region_subjects=[], partial_draft=draft)
                    return (parent, collect_calibration_qc_pairs(parent.study_directory, candidate),
                            normalized_candidate_subject_fit(parent, candidate), candidate, context)
                pairs = collect_calibration_qc_pairs(parent.study_directory, candidate)
                inspected = None
                if failed_for is not None:
                    from diffeoforge.desktop.guided_failed_parent import inspection

                    pairs, inspected = inspection(load_reference_calibration_study(origin),
                                                  failed_for, reference, pairs)
                return (parent, pairs, normalized_candidate_subject_fit(parent, candidate),
                        (), None, inspected)

        key = (("guided-working", origin, reference, working_for) if working_for is not None
               else ("guided-saved", origin, reference))
        request_inspection(
            self, key, prepare, view_hint=view_hint,
            options=(restore_partial, expected_starting_choice, require_selected, failed_for),
        )

    def _review_early_screen(self) -> None:
        state = self._snapshot.early_screening
        if not state or not state["current_child"] or self._worker is not None:
            return
        origin = self.study_directory
        child = origin / state["current_child"]

        def prepare():
            snapshot = load_reference_calibration_study(child)
            candidate = snapshot.candidates[0]
            if candidate.status != "completed":
                raise ValueError("The current screen has not completed")
            return (
                snapshot,
                collect_calibration_qc_pairs(child, candidate),
                normalized_candidate_subject_fit(snapshot, candidate),
            )

        self.status.setText("Loading this specimen's screening fit…")
        request_inspection(self, ("early-screen", origin, child), prepare)

    @Slot(object, str)
    def _candidate_prepare_failed(self, key: object, message: str) -> None:
        current = finish_inspection(self)
        if key[0] == "guided-fit-direction":
            from diffeoforge.desktop.guided_fit_direction import preparation_failed

            preparation_failed(self, key, message)
            return
        from diffeoforge.desktop.guided_fit_direction import preparation_replaced

        preparation_replaced(self)
        origin = key[1] if key[0] in {
            "guided-working", "guided-saved", "guided-common", "guided-inputs",
            "early-screen", "compare-plan-b", "completed-stage",
        } else key[0]
        if (not current or self._view_closed or self._review_saving or self._worker
                or origin != self.study_directory):
            return
        if key[0] == "guided-working" and self._mark_error_action:
            self.operation_error.setText("Could not open the marked fit. " + message)
            self.operation_error.show()
            self.retry_view_button.show()
            self.status.hide()
            return
        self.status.show()
        self.status.setText("Comparison unavailable: " + message)

    @Slot()
    def _candidate_preparation_cancelled(self) -> None:
        from diffeoforge.desktop.guided_fit_direction import preparation_cancelled

        self._pilot_inspection = None
        preparation_cancelled(self)

    @Slot(object, object)
    def _candidate_prepared(self, key: object, prepared: object) -> None:
        current = finish_inspection(self)
        if key[0] == "guided-fit-direction":
            from diffeoforge.desktop.guided_fit_direction import show_comparison

            show_comparison(self, key[2], prepared, request_key=key)
            return
        from diffeoforge.desktop.guided_fit_direction import preparation_replaced

        preparation_replaced(self)
        if not current or self._view_closed or self._review_saving:
            return
        if key[0] == "guided-working":
            if key[1] == self.study_directory and not self._worker:
                from diffeoforge.desktop.guided_working_fit import show

                show(self, key, prepared)
            return
        if key[0] == "guided-inputs":
            if key[1] != self.study_directory or self._worker:
                return
            parent, candidate, pairs = prepared
            dialog = CalibrationCandidateViewerDialog(parent.study_directory, candidate, self,
                pairs=pairs, read_only=True, preview_cache=key[1] / "display-cache")
            dialog._input_alignment = True
            dialog.setWindowTitle("Original inputs — template alignment (no fit)")
            dialog.findChild(QLabel, "title").setText(
                "Original template alignment — before fitting")
            from diffeoforge.desktop.pilot_input_review import ask

            dialog._comparison_intro.setText(
                "Orange: original specimen. Blue: starting template. "
                "Check orientation and coverage. This does not approve a fit.")
            dialog.show_reconstruction.setText("Show original template (blue surface)")
            try:
                decision = ask(dialog, pairs[0])
            finally:
                dialog.deleteLater()
            view = getattr(self, "_prepared_view", None)
            if (key[1] == self.study_directory and view and not self._view_closed
                    and not self._view_loading and self._worker is None):
                if decision:
                    self._start_pilot(adaptive=False, guided_action=(
                        "adaptive_input_review", decision["binding"]["candidate_id"], decision))
                    return
                direction = (view.guidance or {}).get("fit_direction") or {}
                if direction.get("mode") == "inputs" and direction["current"] == key[2]:
                    from diffeoforge.desktop.guided_pilot import show_adjustments

                    show_adjustments(self, direction["identifier"])
            return
        if key[0] == "compare-plan-b":
            if key[1] != self.study_directory or self._worker is not None:
                return
            root, candidate, pairs = prepared
            dialog = CalibrationCandidateViewerDialog(
                root, candidate, self, pairs=pairs, read_only=True
            )
            dialog.setWindowTitle("Plan B comparison — fit under review (orange) / Plan B (blue)")
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
            return
        screen_parent = None
        mark_target = None
        if key[0] in {"guided-saved", "guided-common", "completed-stage"}:
            if key[1] != self.study_directory or self._worker:
                return
            reviewed_snapshot, pairs, fit = prepared[:3]
            root, candidate = reviewed_snapshot.study_directory, reviewed_snapshot.candidates[0]
            candidate = next(c for c in reviewed_snapshot.candidates
                             if c.candidate_id == key[2]["candidate_id"])
        elif key[0] == "early-screen":
            screen_parent = key[1]
            if screen_parent != self.study_directory or self._worker is not None:
                return
            reviewed_snapshot, pairs, fit = prepared[:3]
            root, candidate = reviewed_snapshot.study_directory, reviewed_snapshot.candidates[0]
        else:
            root, candidate = key[:2]
            if self._view_closed or root != self.study_directory:
                return
            if len(key) == 3:
                if self._worker is not None or self._view_loading or self._restoring_search:
                    return
                mark_target = key[2]["target"]
            reviewed_snapshot, pairs, fit = prepared[:3]
        dialog = None
        try:
            from diffeoforge.reference_guided_pilot import record as guided_record

            guided_info = guided_record(reviewed_snapshot) or {}
            context = prepared[4] if len(prepared) >= 5 else None
            reviewed_fit = None
            if (guided_info.get("target") and not (context or {}).get("common_review")
                    and key[0] not in {"guided-common", "guided-saved"}):
                from diffeoforge.desktop.saved_fit_comparison import trial_label

                role = ("Saved fit" if key[0] == "completed-stage" else
                        "Latest fit" if len(reviewed_snapshot.candidates) == 1 else "Fit")
                reviewed_fit = role + " · " + trial_label(reviewed_snapshot, candidate)
            if key[0] == "completed-stage":
                context = {"adaptive_guidance": " ".join(key[4]),
                           "prepared_seed": key[5]}
            correction_ref = (context or {}).get("correction_reference")
            warnings = None
            if (correction_ref and key[0] == self.study_directory
                    and not self._individual_checkpoint() and self._worker is None):
                from diffeoforge.guided_feedback import correction_warning_reasons

                warnings = correction_warning_reasons(candidate)
            dialog = CalibrationCandidateViewerDialog(
                root,
                candidate,
                self,
                subject_fit=fit,
                read_only=key[0] == "guided-saved",
                common_model=key[0] == "guided-common",
                pairs=pairs,
                alternative_pairs=prepared[3] if len(prepared) >= 4 else (),
                reviewed_fit=reviewed_fit,
                guided_feedback_context=context,
                correction_warning_reasons=warnings,
                detected_area_source=(guided_info if automatic_areas(guided_info)
                                      else (context or {}).get("automatic_area_origin")),
                compact_review=bool(guided_info),
                joint_transfer=bool(
                    guided_info.get("phase") == "joint"
                    and (guided_info.get("strategy") or {}).get("form_progress")
                    and candidate.status == "completed"
                ),
                allow_plan_b=self._individual_checkpoint()
                and Path(root).resolve() == self.study_directory.resolve(),
                compare_preferences=self._individual_checkpoint()
                and Path(root).resolve() == self.study_directory.resolve(),
            )
            if key[0] == "completed-stage":
                title = f"Review completed fit · Test {key[3]}"
                dialog.setWindowTitle(title)
                dialog.findChild(QLabel, "title").setText(title)
            elif key[0] == "guided-saved":
                dialog.setWindowTitle("Saved starting fit — comparison only")
                dialog.findChild(QLabel, "title").setText("Saved starting fit")
                dialog._comparison_intro.setText(
                    "Orange: original · Blue: saved reconstruction. Close this comparison "
                    "and choose Work from this starting fit to edit its areas or prepare "
                    "another test. This view does not change the saved fit or its review.")
            elif key[0] == "guided-common" and not dialog._common_review:
                dialog.setWindowTitle("Saved common-model fit — review without refitting")
                dialog.findChild(QLabel, "title").setText("Review saved common-model fit")
                dialog._comparison_intro.setText(
                    "This matching result is already computed. Review its shape here; "
                    "no new fitting is required. Your suitable individual reference stays saved.")
            dialog.anatomical_notes.setText(
                reviewed_snapshot.visual_review_notes.get(candidate.candidate_id, "")
            )
            dialog.feature_observations = {
                name: dict(values)
                for name, values in reviewed_snapshot.feature_observations.get(
                    candidate.candidate_id, {}
                ).items()
            }
            dialog.problem_regions = {
                name: [dict(row) for row in rows]
                for name, rows in reviewed_snapshot.problem_regions.get(
                    candidate.candidate_id, {}).items()
            }
            feedback = (guided_record(reviewed_snapshot) or {}).get("feedback")
            if (feedback and feedback["regions"]
                    and candidate.candidate_id not in reviewed_snapshot.problem_regions):
                dialog.problem_regions[feedback["target"]] = [
                    dict(row) for row in feedback["regions"]]
            if len(prepared) >= 5 and prepared[4]:
                # Includes latest feedback-only edits and an explicit Clear; do not
                # replace them with older review patches when reopening the viewer.
                dialog.problem_regions = {
                    name: [dict(row) for row in rows]
                    for name, rows in prepared[4].get("problem_regions", {}).items()}
                dialog.cleared_region_subjects = set(prepared[4].get("cleared_region_subjects", []))
            if key[0] == "guided-saved" and len(prepared) >= 6 and prepared[5]:
                inspected = prepared[5]
                dialog.setWindowTitle(inspected["title"])
                dialog.findChild(QLabel, "title").setText(inspected["title"])
                dialog.problem_regions = {inspected["target"]: inspected["marks"]}
                dialog.cleared_region_subjects = (
                    {inspected["target"]} if inspected["cleared"] else set())
                dialog._comparison_intro.setText(
                    "Orange: original · Blue: retained reconstruction. "
                    "Close to return to the stopped attempt.")
            # Re-review is a new human decision. Previous decisions remain in the
            # journal but must not silently pre-pass specimens or lock bulk approval.
            dialog.subject_decisions = {}
            dialog._reviewed_pair_ids.update(
                p.pair_id for p in dialog._pairs if p.original_path.name in dialog.subject_decisions
            )
            dialog.display_scopes.update(
                reviewed_snapshot.visual_display_scopes.get(candidate.candidate_id, {})
            )
            from diffeoforge.reference_sequential_fit import sequence_info

            checkpoint = sequence_info(root)
            if screen_parent:
                dialog.setWindowTitle("Early specimen review — joint fit not yet calculated")
                dialog.fail_button.setText("Discard option → next screen")
                dialog.complete_button.setText("Keep option → next screen")
                dialog.complete_button.setToolTip(
                    "Keeps this option for joint testing. This is not joint-fit approval."
                )
            elif checkpoint and checkpoint["phase"] == "individual":
                dialog.fail_button.setText("Reject → next attempt")
                dialog.fail_button.setToolTip(
                    "Keeps this result and starts a new attempt for the same specimen."
                )
                dialog.complete_button.setText(
                    "Accept → combined confirmation"
                    if checkpoint["index"] + 1 == checkpoint["total"]
                    else "Accept → next specimen"
                )
            index = dialog.mesh_combo.currentData()
            if index is not None:
                dialog._show_feature_check(dialog._pairs[int(index)])
            dialog._update_review_progress()
            if mark_target:
                dialog.close_button.setText("Back")
                dialog.close_button.setToolTip("Return to the pilot without changing this fit.")
                dialog._mark_on_open = mark_target
                # Canvas readiness is emitted while painting. Let the displayed pair
                # settle and its inspection scope be recorded before loading the editor.
                dialog.canvas.fullResolutionReadyChanged.connect(
                    dialog._mark_when_presented, Qt.ConnectionType.QueuedConnection)
            offer = (prepared[5] if key[0] == self.study_directory and len(key) == 2
                     and len(prepared) >= 6 else None)
            scope = pilot_same_areas.show(self, dialog, key, offer) if offer else None
            dialog.exec()
            if scope is not None and dialog.result() == pilot_same_areas.CONTINUE_SEARCH:
                if pilot_same_areas.available(self, scope, key, offer):
                    self._start_pilot(adaptive=False, adaptive_continuation=offer.token)
                return
            if key[0] == "guided-saved" and len(prepared) >= 6 and prepared[5]:
                if key[1] == self.study_directory and not self._view_closed:
                    selector = self.content.findChild(
                        QComboBox, "retainedAdjustment-" + prepared[5]["failed_for"])
                    if selector is not None and selector.isEnabled():
                        self.scroll.ensureWidgetVisible(selector)
                        selector.setFocus()
                return
            preference = None
            if dialog.review_recorded and dialog.fit_preferences:
                if not dialog.preference_decision:
                    raise ValueError("Choose relative fit feedback before the final decision")
                preference = dialog.preference_decision
            guided_decision = (dialog.guided_feedback_decision if dialog.review_recorded
                               or dialog._guided_feedback_only else None)
            record_review = dialog.review_recorded
            if not record_review and not dialog.keep_as_plan_b and guided_decision is None:
                return
            review = candidate_review_payload(dialog, candidate.candidate_id)
            if record_review:
                # The inspected fit may belong to a saved parent or a screening child.
                # Do not use the foreground study or a fresh read from the save worker.
                review["expected_revision"] = reviewed_snapshot.visual_review_revisions.get(
                    candidate.candidate_id
                )
            keep = dialog.keep_as_plan_b
            origin = self.study_directory
            correction = None
            if (warnings is not None and dialog.use_for_correction and record_review
                    and guided_decision and guided_decision["outcome"] == "better"
                    and not review["approved"] and not keep and not screen_parent):
                correction = (correction_ref, review["problem_regions"][correction_ref["target"]])

            def save_feedback_and_preference():
                if guided_decision is not None:
                    from diffeoforge.guided_feedback import save_feedback

                    save_feedback(root, candidate.candidate_id, guided_decision)
                if preference is not None:
                    from diffeoforge.reference_fit_preferences import save_inspection_preference

                    save_inspection_preference(root, preference)

            def save():
                if key[0] == "completed-stage":
                    from diffeoforge.pilot_completed_review import save as save_completed

                    if not record_review or guided_decision or preference or keep:
                        raise ValueError("Choose a visual decision for the completed fit.")
                    return save_completed(origin, key[2], review)
                if keep or not record_review:
                    save_feedback_and_preference()
                    if keep:
                        return None
                    saved = load_reference_calibration_study(root)
                else:
                    # Check the displayed revision under the writer lock before
                    # recording any feedback associated with this decision.
                    before_publish = (save_feedback_and_preference
                                      if guided_decision is not None or preference is not None
                                      else None)
                    saved = record_reference_calibration_candidate_review(
                        root, before_publish=before_publish, **review
                    )
                if correction:
                    from diffeoforge.desktop.pilot_correction_shortcut import select_reviewed_fit

                    select_reviewed_fit(root, candidate.candidate_id, correction[0], review)
                    return load_reference_calibration_study(root)
                if screen_parent:
                    from diffeoforge.reference_stage_screening import record_screen_review

                    record_screen_review(screen_parent, root)
                    saved = load_reference_calibration_study(screen_parent)
                return (saved if root == origin or screen_parent
                        else load_reference_calibration_study(origin))

            self._review_saving = True
            self.content.setEnabled(False)
            self.pilot_tools.setEnabled(False)
            self.next_step_button.setEnabled(False)
            self.interactive_button.setEnabled(False)
            self.correction_back_button.setEnabled(False)
            self.advance_button.setEnabled(False)
            self.selection_combo.setEnabled(False)
            self.status.setText("Saving your review in background…")
            self._review_save_loader.request_operation(
                (origin, root, candidate.candidate_id,
                 review["approved"] if record_review else None, keep, screen_parent, correction,
                 dialog._brush_review if self._brush_error else None),
                save,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.status.setText("Comparison unavailable: " + str(error))
            QMessageBox.warning(self, "Candidate viewer unavailable", str(error))
        finally:
            if dialog is not None:
                dialog.deleteLater()

    def _refresh_brush_error(self, root, candidate_id, edit, snapshot):
        # A draft, an unrelated review or a failed save must not dismiss a warning.
        target, rows, message = edit
        if (self._brush_error != (root, candidate_id, target, self.operation_error.text())
                or snapshot.study_directory != root
                or snapshot.problem_regions.get(candidate_id, {}).get(target, []) != rows
                or not rows and target not in snapshot.region_edits.get(
                    candidate_id, {}).get("cleared", ())):
            return
        self.operation_error.setToolTip(message)
        if message:
            self._brush_error = (root, candidate_id, target, message)
            self.operation_error.setText(message)
        else:
            self._brush_error = None
            self.operation_error.clear()
            self.operation_error.hide()

    @Slot(object, object)
    def _review_saved(self, key, snapshot) -> None:
        self._review_saving = False
        origin, root, candidate_id, approved, keep, screen_parent, *extra = key
        if self._view_closed or self.study_directory != origin:
            return
        if self._brush_error and len(extra) > 1 and extra[1] and not keep and approved is not None:
            self._refresh_brush_error(root, candidate_id, extra[1], snapshot)
        if self._mark_error_action:
            self._mark_error_action = None
            self.operation_error.hide()
            self.retry_view_button.hide()
        if keep:
            self._render(self._snapshot)
            if root == self.study_directory and self._worker is None:
                self._start_pilot(adaptive=False, specimen_action=("maybe", candidate_id, 0))
            return
        if extra and extra[0] and root == origin and approved is False:
            self._pending_correction = extra[0]
        elif screen_parent:
            self._pending_screen_review = True
        elif root == origin and approved is not None:
            self._pending_specimen_review = (root, candidate_id, approved)
        self._render(snapshot)

    @Slot(object, str)
    def _review_save_failed(self, key, error) -> None:
        self._review_saving = False
        if self._view_closed or self.study_directory != key[0]:
            return
        self._render()
        notify(self, "Pilot needs attention", "The review could not be saved.", warning=True)
        QMessageBox.warning(self, "Review could not be saved", error)

    @Slot(int)
    def _dispose_readers(self, _result=0) -> None:
        self._view_closed = True
        self._live_fit_preview.clear()
        if self._time_preview is not None:
            self._time_preview.clear()
        for loader in (self._view_loader, self._viewer_preparation,
                       self._preview_prefetch, self._saved_search_loader):
            loader.cancel()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._projection_page is not None and self._projection_page.operation is not None:
            event.ignore()
            return
        if self._review_saving:
            QMessageBox.information(self, "Saving review", "Wait until your review is saved.")
            event.ignore()
            return
        self._release_finished_worker()
        if self._worker is None:
            self._dispose_readers()
            super().closeEvent(event)
            return
        QMessageBox.information(
            self,
            "Pilot completion in progress"
            if getattr(self._worker, "finish_candidate_id", None) is not None
            else "Calibration still running",
            "Wait until saved evidence is verified. The atlas setup will open automatically."
            if getattr(self._worker, "finish_candidate_id", None) is not None
            else "Cancel safely first and wait until the current candidate reaches a "
            "terminal state before closing this window.",
        )
        event.ignore()

    def reject(self) -> None:
        """Escape must not hide/destroy a running pilot or lose its controller."""
        if self._projection_page is not None and not self._view_closed:
            self._projection_page.reject()
            return
        if self._review_saving:
            return
        self._release_finished_worker()
        if self._worker is None:
            self._dispose_readers()
            super().reject()

    def _restore_plan_b(self) -> None:
        if self._worker is None and not self._restoring_search:
            self._start_pilot(adaptive=False, specimen_action=("restore", "", 0))

    def _compare_plan_b(self) -> None:
        if self._worker is not None or self._restoring_search:
            return
        root, current_snapshot = self.study_directory, self._snapshot

        def prepare():
            from diffeoforge.mesh import sha256_file
            from diffeoforge.reference_sequential_fit import (
                _fallback_snapshot,
                _read,
                sequence_info,
            )

            info = sequence_info(root)
            series = Path(info["root"])
            state = _read(series)
            record = state.get("fallbacks", {}).get(str(len(state["approved"])))
            if record is None:
                raise ValueError("No Plan B is saved for this specimen")
            fallback = _fallback_snapshot(series, state, record)
            saved = next(c for c in fallback.candidates if c.candidate_id == record["candidate_id"])
            current = next(c for c in current_snapshot.candidates if c.status == "completed")
            current_pair = next(
                p for p in collect_calibration_qc_pairs(root, current) if p.required
            )
            saved_pair = next(
                p
                for p in collect_calibration_qc_pairs(fallback.study_directory, saved)
                if p.required
            )
            compare = CalibrationQcPair(
                pair_id="compare-plan-b",
                label="Fit under review / Plan B",
                original_path=current_pair.reconstruction_path,
                reconstruction_path=saved_pair.reconstruction_path,
                required=False,
                original_sha256=sha256_file(current_pair.reconstruction_path),
                reconstruction_sha256=sha256_file(saved_pair.reconstruction_path),
            )
            return fallback.study_directory, saved, (compare,)

        self.status.setText("Preparing Plan B comparison…")
        request_inspection(self, ("compare-plan-b", root), prepare)
