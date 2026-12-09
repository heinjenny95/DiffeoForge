"""PySide6 widgets for the first DiffeoForge Desktop vertical slice."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QObject, QRunnable, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from diffeoforge import display_version
from diffeoforge.analysis.landmarks import (
    import_landmark_fcsv_folder,
    import_landmark_txt_folder,
)
from diffeoforge.analysis.mesh_scaling import MeshScalingMode
from diffeoforge.analysis.method_labels import shape_method_description
from diffeoforge.analysis.slicer_json import import_landmark_json_folder
from diffeoforge.config import load_config
from diffeoforge.desktop.activity import ActivityPool
from diffeoforge.desktop.workflow_shell import WorkflowDetails, navigation_icon, product_mark
from diffeoforge.desktop.aspect_svg_widget import AspectRatioSvgWidget
from diffeoforge.desktop.calibration_comparison_widget import (
    CalibrationComparisonCanvas3D,
)
from diffeoforge.desktop.completed_results import (
    CompletedResultRun,
)
from diffeoforge.desktop.feature_scale_dialog import FeatureScaleRulerDialog
from diffeoforge.desktop.gpa_review_dialog import GpaAlignmentReviewDialog
from diffeoforge.desktop.gpa_visualization import (
    GpaAlignmentVisual,
    build_existing_alignment_visual,
    build_gpa_alignment_visual,
)
from diffeoforge.desktop.atlas_review_controls import AtlasStartButtons, AtlasStopFields
from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.desktop.landmark_3d_widget import InteractiveMeshCanvas3D
from diffeoforge.desktop.landmark_editor import LandmarkEditorDialog
from diffeoforge.desktop.live_optimizer_plot import LiveOptimizerPlot, MorphospaceWindows
from diffeoforge.desktop.mesh_preview import (
    DEFAULT_EDGE_BUDGET,
    MeshPreviewError,
    MeshPreviewModel,
    load_mesh_preview,
)
from diffeoforge.desktop.mesh_preview_widget import MeshPreviewCanvas
from diffeoforge.desktop.notifications import notify
from diffeoforge.desktop.parameter_guidance import (
    DEFORMETRICA_PARAMETER_GUIDANCE,
    ParameterGuidance,
)
from diffeoforge.desktop.pilot_subject_picker import PilotSubjectPicker
from diffeoforge.desktop.pilot_specimen_list import PilotSpecimenList
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.desktop.project_review import ProjectReviewResult, review_project
from diffeoforge.desktop.project_setup import (
    DesktopEngine,
    ProjectSetupRequest,
    ProjectSetupResult,
    create_project,
    load_existing_reference_project,
)
from diffeoforge.desktop.qc_recalibration import prepare_qc_recalibration, recalibration_concerns
from diffeoforge.desktop.recent_projects import (
    MODERN_ENGINE,
    RecentProject,
    available_recent_projects,
    recent_project_from_inputs,
    record_recent_project,
)
from diffeoforge.desktop.reference_calibration_dialog import (
    ReferenceCalibrationDialog,
)
from diffeoforge.desktop.reference_execution_controller import (
    ReferenceExecutionController,
    ReferenceExecutionControllerError,
    ReferenceExecutionControllerResult,
)
from diffeoforge.desktop.reference_prelaunch import (
    DesktopReferenceLaunchRequest,
    DesktopReferencePrelaunchError,
    bind_reference_resume_launch_request,
    build_reference_launch_request,
    build_reference_resume_launch_request,
)
from diffeoforge.desktop.reference_preparation_status import (
    DesktopReferencePreparationStatus,
    DesktopReferencePreparationStatusError,
    DesktopReferencePreparationStatusExportError,
    export_reference_preparation_status_report,
    review_reference_preparation_status,
)
from diffeoforge.desktop.reference_preparation_status_verification import (
    DesktopSavedReferencePreparationStatusVerification,
    DesktopSavedReferencePreparationStatusVerificationError,
    DesktopSavedReferencePreparationStatusVerificationExportError,
    export_saved_reference_preparation_status_verification,
    review_saved_reference_preparation_status,
)
from diffeoforge.desktop.reference_readiness import (
    DesktopReferenceReadiness,
    DesktopReferenceReadinessError,
    check_reference_environment,
)
from diffeoforge.desktop.reference_result_review import (
    export_registration_qc_review,
    load_finalized_registration_qc_review,
    load_registration_qc_draft,
    review_desktop_reference_result,
    save_registration_qc_draft,
)
from diffeoforge.desktop.reference_validation_dialog import ReferenceValidationDialog
from diffeoforge.desktop.reference_worker_protocol import DesktopReferenceWorkerEvent
from diffeoforge.desktop.registration_release import (
    inspection_binding,
    load_visual_inspections,
    registration_inspection_plan,
    release_registration_results,
    require_registration_release,
    require_visual_review,
    required_registration_inspections,
)
from diffeoforge.desktop.registration_surface_review import RegistrationSurfaceReview
from diffeoforge.desktop.remote_atlas_controller import (
    DesktopRemoteAtlasController,
    DesktopRemoteAtlasDeletionController,
    DesktopRemoteAtlasDeletionResult,
    DesktopRemoteAtlasError,
    DesktopRemoteAtlasResult,
    create_desktop_remote_atlas_session,
    verify_desktop_remote_atlas_session,
)
from diffeoforge.desktop.result_library import save_library_preference
from diffeoforge.desktop.result_library_dialog import ResultLibraryDialog
from diffeoforge.desktop.result_mesh_loader import ResultMeshLoader
from diffeoforge.desktop.result_review import (
    ModernResultReview,
    ModernResultReviewError,
    review_modern_result,
    verify_result_artifact,
)
from diffeoforge.desktop.resumable_results import (
    AbandonedReferenceRun,
    AbandonedRunDiscovery,
    RecoveredReferenceRun,
    ResumableReferenceRun,
    ResumableRunDiscovery,
    inspect_abandoned_reference_runs,
    inspect_resumable_reference_runs,
    recover_abandoned_reference_run,
)
from diffeoforge.desktop.reviewed_run import (
    DesktopReviewedRemoteRunReadiness,
    DesktopReviewedRunError,
    DesktopReviewedRunReadiness,
    check_reviewed_remote_run_readiness,
    check_reviewed_run_readiness,
)
from diffeoforge.desktop.run_location import (
    RunLookupPurpose,
    describe_run_location,
    explain_missing_run,
)
from diffeoforge.desktop.setup_checkpoint import (
    RestoredSetup,
    load_setup_form,
    restore_setup_checkpoint,
    save_setup_checkpoint,
)
from diffeoforge.desktop.validation_preparation import prepare_validation_from_result
from diffeoforge.desktop.worker_controller import (
    DesktopWorkerController,
    DesktopWorkerControllerError,
    DesktopWorkerControllerResult,
)
from diffeoforge.desktop.worker_protocol import DesktopWorkerEvent
from diffeoforge.desktop.workflow_guidance import alignment_description
from diffeoforge.initialization import SUPPORTED_UNITS, detect_template
from diffeoforge.input_preflight import (
    MeshInputPreflight,
    format_mesh_input_preflight,
    inspect_mesh_input_cohort,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.pca_metadata import (
    PCA_METADATA_HTML,
    PCAMetadataArtifact,
    write_pca_metadata_analysis,
)
from diffeoforge.preprocessing import (
    LandmarkAlignmentPreview,
    preview_landmark_alignment,
)
from diffeoforge.publication_bundle import (
    PUBLICATION_INDEX,
    PublicationBundleArtifact,
    default_publication_bundle_directory,
    write_publication_bundle,
)
from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_TOLERANCE,
    DIFFEOFORGE_TOLERANCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    MORPHOSPACE_STABILITY_UNLIMITED,
    NATIVE_PRESETS,
    OPTIMIZER_CONVERGENCE,
)
from diffeoforge.reference_calibration import (
    PilotSubjectDeclaration,
    ReferenceCalibrationPlan,
    build_reference_calibration_plan,
    read_pilot_subject_declarations,
    reference_calibration_plan_from_provenance,
)
from diffeoforge.reference_calibration_report import (
    CalibrationPlanExport,
    export_reference_calibration_plan,
)
from diffeoforge.reference_calibration_study import (
    calibration_verification_scope,
    create_reference_calibration_study,
    latest_reference_calibration_search_extension_directory,
    load_reference_calibration_study,
)
from diffeoforge.reference_pca import (
    DEFAULT_REFERENCE_PCA_DIRECTORY,
    verify_reference_pca_bundle,
)
from diffeoforge.reference_pca_deformations import (
    DEFAULT_DIRECTORY_NAME as DEFAULT_REFERENCE_PCA_DEFORMATION_DESIGN_DIRECTORY,
)
from diffeoforge.reference_pca_deformations import (
    DEFAULT_RESULT_DIRECTORY as DEFAULT_REFERENCE_PCA_DEFORMATION_RESULT_DIRECTORY,
)
from diffeoforge.reference_pca_deformations import (
    ReferencePCADeformationError,
    create_reference_pca_deformation_design,
    execute_reference_pca_deformation_design,
    verify_reference_pca_deformation_design,
    verify_reference_pca_deformation_result,
)
from diffeoforge.reference_recommendation import (
    ReferenceParameterRecommendation,
    recommend_reference_parameters,
)
from diffeoforge.reference_runtime import launcher_label
from diffeoforge.reference_shape_space_comparison import (
    ALL_METHOD_IDS,
    COMPATIBILITY_METHOD_IDS,
    DEFAULT_COMPARISON_DIRECTORY,
    EXPLORATORY_METHOD_IDS,
    METHOD_LABELS,
    QUICK_METHOD_IDS,
    REPORT_HTML,
    ReferenceShapeSpaceComparison,
    comparison_directory_for_methods,
    verify_reference_shape_space_comparison,
    write_reference_shape_space_comparison,
)
from diffeoforge.reference_shape_space_pdf import (
    ReferenceShapeSpacePdfExport,
    write_reference_shape_space_pdf,
)
from diffeoforge.runs import inspect_resume_source
from diffeoforge.scientific_report import (
    SCIENTIFIC_REPORT_HTML,
    ScientificReportArtifact,
    collect_scientific_atlas_report,
    default_scientific_report_directory,
    write_scientific_atlas_report,
)
from diffeoforge.surface_io import (
    SUPPORTED_SURFACE_EXTENSIONS,
    is_supported_surface_path,
)

_SURFACE_FILE_FILTER = (
    "Supported surface meshes (*.vtk *.ply *.obj *.stl);;"
    "Legacy VTK PolyData (*.vtk);;PLY meshes (*.ply);;"
    "Wavefront OBJ meshes (*.obj);;STL meshes (*.stl)"
)
_DEFAULT_SURFACE_PATTERNS = {f"*{extension}" for extension in SUPPORTED_SURFACE_EXTENSIONS}

_STYLE = """
QMainWindow { background: #f4f7f8; }
QWidget { color: #17252a; font-size: 14px; }
QFrame#rail { background: #123b3a; border: 0; }
QLabel#brandMark { background: #54c6a1; color: #0b302f; border-radius: 18px;
                   font-size: 17px; font-weight: 800; }
QLabel#brand { color: #ffffff; font-size: 20px; font-weight: 700; }
QLabel#railCaption { color: #b9d1cd; font-size: 12px; }
QPushButton#stepActive, QPushButton#stepAvailable, QPushButton#stepFuture {
    background: transparent; border: 1px solid #789b97; border-radius: 6px; min-height: 20px;
    padding: 10px 6px; text-align: left;
}
QPushButton#stepActive { color: #ffffff; font-weight: 700; }
QPushButton#stepActive:disabled { color: #ffffff; }
QPushButton#stepAvailable { color: #c9dedb; font-weight: 500; }
QPushButton#stepAvailable:hover { background: #1b4b49; color: #ffffff; }
QPushButton#stepFuture { color: #789b97; font-weight: 400; }
QPushButton#stepFuture:disabled { color: #789b97; }
QLabel#eyebrow { color: #167c6b; font-size: 12px; font-weight: 700; }
QLabel#title { color: #123b3a; font-size: 30px; font-weight: 750; }
QLabel#subtitle { color: #526b70; font-size: 15px; }
QFrame#boundary { background: #e8f4f0; border: 1px solid #b7dcd2; border-radius: 10px; }
QLabel#boundaryText { color: #245b52; padding: 3px; }
QFrame#card { background: #ffffff; border: 1px solid #dbe4e6; border-radius: 12px; }
QFrame#resultPlotPanel { background: #f7f9f9; border: 1px solid #dbe4e6; border-radius: 8px; }
QFrame#footer { background: #ffffff; border-top: 1px solid #dbe4e6; }
QLabel#sectionTitle { color: #123b3a; font-size: 17px; font-weight: 700; }
QLabel#hint { color: #64777c; font-size: 12px; }
QLabel#conceptDifference {
    background: #eaf7f4; border: 1px solid #9bd5c8; border-radius: 8px;
    color: #123b3a; padding: 12px;
}
QLineEdit, QComboBox { background: #ffffff; border: 1px solid #bdcbce; border-radius: 6px;
                      min-height: 34px; padding: 2px 9px; }
QLineEdit:focus, QComboBox:focus { border: 2px solid #268f7a; }
QComboBox#primaryChoice {
    background: #e5f5ed; border: 2px solid #167c6b; color: #123b3a;
    font-weight: 700;
}
QPushButton {
    background: #eef3f4; border: 1px solid #c8d5d7; color: #24474b;
    border-radius: 6px; min-height: 34px; padding: 2px 13px; font-weight: 600;
}
QPushButton:hover { background: #eaf7f4; border-color: #268f7a; }
QPushButton:disabled { background: #f4f7f8; border-color: #cbd7da; color: #64777c; }
QPushButton#secondary { background: #eef3f4; border: 1px solid #c8d5d7; color: #24474b; }
QPushButton#parameterHelpButton {
    background: #f2f8f6; border: 1px solid #b7dcd2; color: #167c6b; min-height: 24px;
    padding: 2px 7px; text-align: left; font-size: 12px; font-weight: 650;
}
QPushButton#parameterHelpButton:hover { color: #0f5f52; text-decoration: underline; }
QPushButton#infoDisclosureButton {
    background: #f2f8f6; border: 1px solid #b7dcd2; color: #167c6b; min-height: 25px;
    padding: 2px 7px; text-align: left; font-size: 12px; font-weight: 700;
}
QPushButton#infoDisclosureButton:hover { color: #0f5f52; text-decoration: underline; }
QFrame#infoDisclosurePanel {
    background: #f2f8f6; border: 1px solid #cee3dd; border-radius: 7px;
}
QTabWidget#visualizationTabs::pane {
    border: 1px solid #dbe4e6; background: #ffffff;
}
QTabWidget#visualizationTabs QTabBar::tab {
    color: #17252a; background: #eef3f4; border: 1px solid #c8d5d7;
    border-top-left-radius: 5px; border-top-right-radius: 5px;
    padding: 6px 10px; margin-right: 2px;
}
QTabWidget#visualizationTabs QTabBar::tab:selected {
    background: #ffffff; border-bottom: 2px solid #167c6b; font-weight: 600;
}
QTabWidget#visualizationTabs QTabBar::tab:hover { background: #eaf7f4; }
QTabWidget#visualizationTabs QTabBar::tab:disabled {
    color: #64777c; background: #f4f7f8; border-color: #dbe4e6;
}
QLabel#infoDisclosureText { color: #405d61; font-size: 12px; }
QFrame#parameterHelpPanel {
    background: #f2f8f6; border: 1px solid #cee3dd; border-radius: 7px;
}
QTextBrowser#parameterHelpText {
    background: transparent; border: 0; color: #405d61; font-size: 12px;
    padding: 0;
}
QPushButton#primary { background: #167c6b; border: 1px solid #167c6b; color: #ffffff;
                      min-height: 42px; padding: 2px 20px; }
QPushButton#primary:hover { background: #116858; }
QPushButton#primary:disabled { background: #a9bdb9; border-color: #a9bdb9; }
QPushButton#danger { background: #fff0ed; border: 1px solid #d98a7d; color: #8d3025; }
QLabel#status, QPlainTextEdit#status {
    background: #f2f5f6; border-radius: 7px; color: #526b70; padding: 10px;
}
QLabel#statusSuccess, QPlainTextEdit#statusSuccess {
    background: #e5f5ed; border-radius: 7px; color: #176345; padding: 10px;
}
QLabel#statusWarning, QPlainTextEdit#statusWarning {
    background: #fff7df; border-radius: 7px; color: #765500; padding: 10px;
}
QLabel#statusError, QPlainTextEdit#statusError {
    background: #fff0ed; border-radius: 7px; color: #a13a2d; padding: 10px;
}
QLabel#tradeoffLegend {
    background: #eef3f4; border-radius: 7px; color: #526b70; padding: 8px;
    font-size: 12px;
}
QLabel#tradeoffFavorable {
    background: #e5f5ed; border: 1px solid #b7dcca; border-radius: 7px;
    color: #176345; padding: 9px;
}
QLabel#tradeoffCaution {
    background: #fff7df; border: 1px solid #e8cf86; border-radius: 7px;
    color: #765500; padding: 9px;
}
QLabel#tradeoffNeutral {
    background: #eef3f4; border: 1px solid #cbd7da; border-radius: 7px;
    color: #455e65; padding: 9px;
}
QLabel#tradeoffUnfavorable {
    background: #fff0ed; border: 1px solid #e2aaa1; border-radius: 7px;
    color: #91382e; padding: 9px;
}
QPlainTextEdit#status, QPlainTextEdit#statusSuccess,
QPlainTextEdit#statusWarning, QPlainTextEdit#statusError {
    border: 0; font-family: "Segoe UI"; font-size: 13px;
}
QLabel#reviewValue { color: #123b3a; font-weight: 700; }
QLabel#reviewDetail { color: #526b70; font-size: 12px; }
QProgressBar { border: 1px solid #bdcbce; border-radius: 6px; text-align: center;
               background: #eef3f4; min-height: 26px; }
QProgressBar::chunk { background: #54c6a1; border-radius: 5px; }
QPlainTextEdit { background: #f7f9f9; border: 1px solid #dbe4e6; border-radius: 6px;
                 color: #314f53; font-family: Consolas, monospace; font-size: 12px; }
"""

_PRIVATE_STATUS_EXPLANATIONS = {
    "active": "A process holds the lease; this does not yet prove progress.",
    "abandoned": "The valid lease is free; the private state may be abandoned.",
    "unattributed": "The matching directory lacks a trustworthy marker.",
    "invalid_metadata": "The marker or lease does not satisfy the bound contract.",
    "indeterminate": "Permissions or file-system behavior prevent a safe decision.",
    "unsafe_link": "The matching path is a link and was not followed.",
}


class _ReadOnlyStatusText(QPlainTextEdit):
    """Scrollable status report with the QLabel-compatible API used by the window."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setMinimumHeight(52)
        self.setMaximumHeight(110)
        self.setAccessibleName("Status details")
        self.setToolTip(
            "Read-only GPA diagnostics. Scroll to review the complete report; "
            "the text can also be selected and copied."
        )

    def setText(self, text: str) -> None:
        self.setPlainText(text)
        self.verticalScrollBar().setValue(0)

    def text(self) -> str:
        return self.toPlainText()


class _ExpandableParameterHelp(QWidget):
    """Accessible disclosure containing guidance for one parameter."""

    def __init__(
        self,
        parameter_name: str,
        guidance: ParameterGuidance,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.parameter_name = parameter_name
        self._guidance = guidance
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.toggle_button = QPushButton("ⓘ Parameter info")
        self.toggle_button.setObjectName("parameterHelpButton")
        self.toggle_button.setCheckable(True)
        self.toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_button.setAccessibleName(f"Explain {parameter_name}")
        self.toggle_button.setAccessibleDescription(guidance.compact or guidance.summary)
        self.toggle_button.toggled.connect(self._set_expanded)
        layout.addWidget(self.toggle_button)

        self.panel = QFrame()
        self.panel.setObjectName("parameterHelpPanel")
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(10, 7, 10, 7)
        self.text_browser = QTextBrowser()
        self.text_browser.setObjectName("parameterHelpText")
        self.text_browser.setHtml(guidance.to_html())
        self.text_browser.setOpenExternalLinks(False)
        self.text_browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.text_browser.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.text_browser.setMinimumHeight(70)
        self.text_browser.setMaximumHeight(110)
        self.text_browser.setAccessibleName(f"{parameter_name} parameter guidance")
        self.text_browser.setToolTip(
            "Short parameter guidance. Open Detailed reference for the full explanation."
        )
        # Compatibility alias used by existing callers and tests.
        self.text_label = self.text_browser
        reference = QPushButton("Detailed reference")
        reference.clicked.connect(self._show_reference)
        panel_layout.addWidget(reference)
        panel_layout.addWidget(self.text_browser)
        self.panel.hide()
        layout.addWidget(self.panel)

    @Slot(bool)
    def _set_expanded(self, expanded: bool) -> None:
        self.panel.setVisible(expanded)
        self.toggle_button.setText("ⓘ Hide parameter info" if expanded else "ⓘ Parameter info")

    def _show_reference(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self.parameter_name + " · reference")
        dialog.resize(650, 500)
        layout = QVBoxLayout(dialog)
        text = QTextBrowser()
        text.setHtml(self._guidance.full_html())
        layout.addWidget(text)
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()


class _WorkerSignals(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(object)


class _ProjectWorker(QRunnable):
    def __init__(
        self,
        request: ProjectSetupRequest,
        approved_procrustes_preview: LandmarkAlignmentPreview | None = None,
    ) -> None:
        super().__init__()
        self.request = request
        self.approved_procrustes_preview = approved_procrustes_preview
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = create_project(
                self.request,
                approved_procrustes_preview=self.approved_procrustes_preview,
                progress_callback=lambda completed, total, path: self.signals.progress.emit(
                    (completed, total, path.name)
                ),
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(result)


class _QcRecalibrationWorker(QRunnable):
    """Prepare a successor outside the GUI thread without starting an atlas."""

    def __init__(self, review, decisions, inspections, destination, reason):
        super().__init__()
        self.review, self.destination, self.reason = review, destination, reason
        self.decisions, self.inspections = dict(decisions), dict(inspections)
        self.signals = _WorkerSignals()

    @Slot()
    def run(self):
        try:
            path = prepare_qc_recalibration(
                self.review,
                self.decisions,
                self.inspections,
                self.destination,
                reason=self.reason,
                technical_checks_confirmed=True,
                progress_callback=lambda *args: self.signals.progress.emit(args),
            )
            result = load_existing_reference_project(path)
        except (OSError, RuntimeError, KeyError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(result)


class _ReviewWorker(QRunnable):
    def __init__(self, result: ProjectSetupResult, *, atlas_choices: bool = False) -> None:
        super().__init__()
        self.result = result
        self.atlas_choices = atlas_choices
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            review = review_project(self.result.config_path, self.result.engine)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(review)


class _TemplatePreviewWorker(QRunnable):
    """Load one immutable template preview model outside the GUI thread."""

    def __init__(self, template_path: Path) -> None:
        super().__init__()
        self.template_path = template_path
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            model = load_mesh_preview(self.template_path)
        except (MeshPreviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(model)


class _PilotAtlasHandoffWorker(QRunnable):
    def __init__(
        self, config_path: Path, *, early_review: bool = False, initial_fit_review: bool = False,
        direct_start: bool = False, choose_initialization: bool = True,
        stop_mode: str | None = None,
    ) -> None:
        super().__init__()
        self.config_path = config_path
        self.early_review = early_review
        self.initial_fit_review = initial_fit_review
        self.direct_start = direct_start
        self.choose_initialization = choose_initialization
        self.stop_mode = stop_mode
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            from diffeoforge.reference_atlas_handoff import (
                choose_direct_joint_start,
                choose_early_review,
                choose_initial_fit_screen,
                upgrade_saved_pilot_config,
            )
            from diffeoforge.reference_atlas_stop import choose_atlas_stop
            from diffeoforge.reference_calibration_study import calibration_verification_scope

            with calibration_verification_scope():
                path = self.config_path
                if self.choose_initialization:
                    path = upgrade_saved_pilot_config(path)
                    path = choose_direct_joint_start(path, enabled=self.direct_start)
                    if not self.direct_start:
                        path = choose_initial_fit_screen(path, enabled=self.initial_fit_review)
                        path = choose_early_review(path, enabled=self.early_review)
                if self.stop_mode is not None:
                    unlimited = self.stop_mode == MORPHOSPACE_STABILITY_UNLIMITED
                    path = choose_atlas_stop(
                        path, MORPHOSPACE_STABILITY if unlimited else self.stop_mode,
                        unlimited_iterations=unlimited,
                    )
                result = load_existing_reference_project(path)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(result)


class _EarlyAtlasCheckWorker(QRunnable):
    def __init__(self, run: Path) -> None:
        super().__init__()
        self.run_directory = run
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            from diffeoforge.desktop.reference_calibration_dialog import CalibrationQcPair
            from diffeoforge.reference_atlas_handoff import read_early_check
            from diffeoforge.result_report import collect_run_report

            report = collect_run_report(self.run_directory)
            check = read_early_check(self.run_directory, verified_report=report)
            initial = check.get("phase") == "initialization"
            flagged = {row["index"]: row["patches"] for row in check.get("screened", [])}
            subjects = {
                Path(item["staged_path"]).name: item
                for item in report.manifest["inputs"] if item["role"] == "subject"
            }
            pairs = []
            required = set(check["pilot_indices"])
            for item in sorted(check["meshes"], key=lambda row: row["index"] not in required):
                name = check["subject_labels"][item["index"]]
                source = subjects[name]
                after = self.run_directory / "output" / item["after"]["path"]
                markers = []
                if initial:
                    patches = flagged[item["index"]]
                    labels = []
                    for kind, code, description in (
                        ("missing_surface", "M", "missing"),
                        ("extra_surface", "E", "extra"),
                    ):
                        points = [tuple(patch["peak_point"]) for patch in patches
                                  if patch["direction"] == kind]
                        if points:
                            labels.append(f"{code}: {description} surface")
                        markers.extend((f"{code}{i}", point)
                                       for i, point in enumerate(points, 1))
                    label = ", ".join(labels)
                    if item["index"] not in required:
                        label = f"Optional · {label}"
                else:
                    label = "Early atlas / original"
                pairs.append(CalibrationQcPair(
                    name, f"{label} — {name}",
                    self.run_directory / source["staged_path"], after, item["index"] in required,
                    source["geometry"]["sha256"], item["after"]["sha256"], tuple(markers),
                ))
                if not initial:
                    pairs.append(CalibrationQcPair(
                        f"baseline:{name}", f"Preserved pilot / early atlas — {name}",
                        self.run_directory / "output" / item["before"]["path"], after, False,
                        item["before"]["sha256"], item["after"]["sha256"],
                    ))
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit((self.run_directory, tuple(pairs), initial))


class _EarlyAtlasResumeWorker(QRunnable):
    """Keep full-cohort resume verification out of the review callback."""

    def __init__(self, result: ResumableReferenceRun, *, skip_early_review: bool = False) -> None:
        super().__init__()
        self.result = result
        self.skip_early_review = skip_early_review
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.skip_early_review:
                from diffeoforge.reference_atlas_handoff import record_early_review_choice

                record_early_review_choice(self.result.run_directory, enabled=False)
            request = build_reference_resume_launch_request(
                self.result.run_directory,
                request_id=f"reference-resume-{uuid.uuid4().hex}",
                run_id=f"{self.result.run_directory.name[:100]}-resume-{uuid.uuid4().hex[:8]}",
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit((request, self.result))


class _EarlyAtlasDecisionWorker(QRunnable):
    def __init__(self, run: Path, approved: bool, inspected: set[str], notes: str) -> None:
        super().__init__()
        self.run_directory = run
        self.approved = approved
        self.inspected = inspected
        self.notes = notes
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            from diffeoforge.reference_atlas_handoff import record_early_review

            record_early_review(
                self.run_directory, approved=self.approved,
                inspected_subjects=self.inspected, notes=self.notes,
            )
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit((self.run_directory, self.approved))


class _ReferenceCalibrationOpenWorker(QRunnable):
    """Resolve and verify saved pilot evidence before opening it, off the GUI thread."""

    def __init__(
        self, config_path: Path, study_directory: Path, *, existing_only: bool = False
    ) -> None:
        super().__init__()
        self.config_path = config_path
        self.study_directory = study_directory
        self.existing_only = existing_only
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            directory = self.study_directory
            if not directory.exists():
                if self.existing_only:
                    raise ValueError(
                        "The saved pilot is no longer available; no new study was created"
                    )
                create_reference_calibration_study(
                    self.config_path, directory, pilot_max_iterations=150
                )
            from diffeoforge.reference_attachment_comparison import pending
            from diffeoforge.reference_guided_pilot import _pointer, enabled, prepare
            from diffeoforge.reference_sequential_fit import current_sequence_directory

            with calibration_verification_scope():
                directory = latest_reference_calibration_search_extension_directory(directory)
                config = load_config(self.config_path)
                bootstrap = False
                if (not self.existing_only and enabled(config) and pending(config)
                        and not (directory / "fit-search-latest.json").exists()):
                    snapshot = load_reference_calibration_study(directory)
                    bootstrap = not (snapshot.attachment_comparison
                                     or snapshot.selected_candidate_ids)
                if not bootstrap:
                    snapshot = load_reference_calibration_study(
                        current_sequence_directory(directory)
                    )
            if bootstrap:
                # New preparation writes a child and pointer outside the read scope.
                child = prepare(directory)
                _pointer(directory, child.study_directory)
                with calibration_verification_scope():
                    snapshot = load_reference_calibration_study(
                        current_sequence_directory(child.study_directory)
                    )
        except KeyError as error:
            self.signals.failed.emit(f"Saved pilot binding is missing {error}.")
            return
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(snapshot)


class _InputPreflightWorker(QRunnable):
    """Inspect selected meshes and optional landmarks without blocking the GUI."""

    def __init__(
        self,
        mesh_paths: tuple[Path, ...],
        landmark_csv: Path | None,
        template_path: Path,
        procrustes_enabled: bool,
        scale_to_unit_centroid_size: bool,
        scaling_mode: str,
        signature: tuple[object, ...],
        cache_project: Path | None = None,
        force_recheck: bool = False,
    ) -> None:
        super().__init__()
        self.mesh_paths = mesh_paths
        self.landmark_csv = landmark_csv
        self.template_path = template_path
        self.procrustes_enabled = procrustes_enabled
        self.scale_to_unit_centroid_size = scale_to_unit_centroid_size
        self.scaling_mode = scaling_mode
        self.signature = signature
        self.cache_project = cache_project
        self.force_recheck = force_recheck
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            from diffeoforge.mesh_inspection_cache import desktop_locations

            shared, sources = desktop_locations()
            report = inspect_mesh_input_cohort(
                self.mesh_paths,
                template_path=self.template_path,
                landmark_csv=self.landmark_csv,
                procrustes_enabled=self.procrustes_enabled,
                scale_to_unit_centroid_size=self.scale_to_unit_centroid_size,
                scaling_mode=self.scaling_mode,
                cache_project=self.cache_project,
                shared_cache=shared, cache_sources=sources, force_recheck=self.force_recheck,
                inspection_callback=lambda completed, total, path, state:
                self.signals.progress.emit(
                    (completed, total, path.name, state)
                ),
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(report)


class _SetupRestoreWorker(QRunnable):
    """Verify saved checks off the GUI thread; never dispatch a new deep scan."""

    def __init__(self, project, form, paths, landmarks, signature) -> None:
        super().__init__()
        self.project = project
        self.form = form
        self.paths = paths
        self.landmarks = landmarks
        self.signature = signature
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = restore_setup_checkpoint(
                self.project,
                self.form,
                self.paths,
                self.landmarks,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(result)


class _ProcrustesPreviewWorker(QRunnable):
    """Compute one immutable landmark-alignment preview outside the GUI thread."""

    def __init__(
        self,
        *,
        mesh_directory: Path,
        landmarks_file: Path,
        template: Path | None,
        subject_pattern: str,
        scale_to_unit_centroid_size: bool,
        scaling_mode: str,
        target_size: float,
        allow_reflection: bool,
        tolerance: float,
        max_iterations: int,
        source_metadata: tuple[object, ...] | None = None,
        source_scale_metrics: tuple[object, ...] | None = None,
    ) -> None:
        super().__init__()
        self.mesh_directory = mesh_directory
        self.landmarks_file = landmarks_file
        self.template = template
        self.subject_pattern = subject_pattern
        self.scale_to_unit_centroid_size = scale_to_unit_centroid_size
        self.scaling_mode = scaling_mode
        self.target_size = target_size
        self.allow_reflection = allow_reflection
        self.tolerance = tolerance
        self.max_iterations = max_iterations
        self.source_metadata = source_metadata
        self.source_scale_metrics = source_scale_metrics
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            preview = preview_landmark_alignment(
                self.mesh_directory,
                landmarks_file=self.landmarks_file,
                template=self.template,
                subject_pattern=self.subject_pattern,
                scale_to_unit_centroid_size=self.scale_to_unit_centroid_size,
                scaling_mode=self.scaling_mode,
                target_size=self.target_size,
                allow_reflection=self.allow_reflection,
                tolerance=self.tolerance,
                max_iterations=self.max_iterations,
                source_metadata=self.source_metadata,
                source_scale_metrics=self.source_scale_metrics,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(preview)


class _ProcrustesVisualWorker(QRunnable):
    """Build one memory-bounded, hash-bound visual GPA cohort."""

    def __init__(self, preview: LandmarkAlignmentPreview) -> None:
        super().__init__()
        self.preview = preview
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            visual = build_gpa_alignment_visual(self.preview)
        except (MeshPreviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(visual)


class _ExistingAlignmentVisualWorker(QRunnable):
    """Load the selected surfaces in their supplied coordinate frame."""

    def __init__(self, sources: tuple[tuple[Path, int, int], ...]) -> None:
        super().__init__()
        self.sources = sources
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            visual = build_existing_alignment_visual(tuple(path for path, _, _ in self.sources))
        except (MeshPreviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(visual)


class _ReferenceParameterWorker(QRunnable):
    """Analyze one aligned cohort without blocking the Qt event loop."""

    def __init__(
        self,
        *,
        mesh_paths: tuple[Path, ...],
        alignment_basis: str,
        surface_detail_intent: str,
        deformation_scale_intent: str,
        expected_shape_disparity: str,
        transforms: tuple[object, ...] | None,
        alignment_fingerprint: str | None,
    ) -> None:
        super().__init__()
        self.mesh_paths = mesh_paths
        self.alignment_basis = alignment_basis
        self.surface_detail_intent = surface_detail_intent
        self.deformation_scale_intent = deformation_scale_intent
        self.expected_shape_disparity = expected_shape_disparity
        self.transforms = transforms
        self.alignment_fingerprint = alignment_fingerprint
        self.signals = _WorkerSignals()
        self.cancelled = threading.Event()

    def request_cancel(self) -> bool:
        if self.cancelled.is_set():
            return False
        self.cancelled.set()
        return True

    @Slot()
    def run(self) -> None:
        try:
            from PySide6.QtCore import QStandardPaths

            recommendation = recommend_reference_parameters(
                self.mesh_paths,
                alignment_basis=self.alignment_basis,
                surface_detail_intent=self.surface_detail_intent,
                deformation_scale_intent=self.deformation_scale_intent,
                expected_shape_disparity=self.expected_shape_disparity,
                transforms=self.transforms,
                alignment_fingerprint=self.alignment_fingerprint,
                cancel_requested=self.cancelled.is_set,
                cache_directory=Path(QStandardPaths.writableLocation(
                    QStandardPaths.StandardLocation.CacheLocation
                )) / "mesh-measurements",
                progress_callback=lambda done, total, message: self.signals.progress.emit(
                    (done, total, message)
                ),
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(recommendation)


class _ReferenceReadinessWorker(QRunnable):
    """Run exact-config external environment diagnostics outside the GUI thread."""

    def __init__(self, review: ProjectReviewResult) -> None:
        super().__init__()
        self.review = review
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            readiness = check_reference_environment(self.review)
        except (
            DesktopReferenceReadinessError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(readiness)


class _ReferencePreparationStatusWorker(QRunnable):
    """Reconcile one approval-bound preparation outside the GUI thread."""

    def __init__(
        self,
        review: ProjectReviewResult,
        approval_path: Path,
        expected_approval_sha256: str,
    ) -> None:
        super().__init__()
        self.review = review
        self.approval_path = approval_path
        self.expected_approval_sha256 = expected_approval_sha256
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            status = review_reference_preparation_status(
                self.review,
                self.approval_path,
                self.expected_approval_sha256,
            )
        except (
            DesktopReferencePreparationStatusError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(status)


class _SavedReferencePreparationStatusVerificationWorker(QRunnable):
    """Verify one saved preparation status artifact outside the GUI thread."""

    def __init__(self, report_path: Path, expected_report_sha256: str) -> None:
        super().__init__()
        self.report_path = report_path
        self.expected_report_sha256 = expected_report_sha256
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = review_saved_reference_preparation_status(
                self.report_path,
                self.expected_report_sha256,
            )
        except (
            DesktopSavedReferencePreparationStatusVerificationError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(result)


class _ResultReviewWorker(QRunnable):
    """Fully verify one completed atlas/PCA workflow outside the GUI thread."""

    def __init__(self, directory: Path, *, reference: bool = False) -> None:
        super().__init__()
        self.directory = directory
        self.reference = reference
        self.signals = _WorkerSignals()

    @property
    def verification_message(self) -> str:
        scope = (
            "the complete Deformetrica run and its visual review"
            if self.reference
            else "the complete Modern workflow and result bundle"
        )
        return (
            f"Reverifying {scope}… Large runs can take several minutes. "
            "No atlas is being recomputed."
        )

    @Slot()
    def run(self) -> None:
        try:
            review = (
                review_desktop_reference_result(
                    self.directory,
                    progress_callback=lambda completed, total, message: self.signals.progress.emit(
                        (completed, total, message)
                    ),
                )
                if self.reference
                else review_modern_result(self.directory)
            )
        except Exception as error:
            # This is an asynchronous task boundary: an unexpected import error
            # must also release the UI instead of silently abandoning a busy state.
            self.signals.failed.emit(f"{type(error).__name__}: {error}")
            return
        self.signals.succeeded.emit(review)


class _ScientificReportWorker(QRunnable):
    """Create and reverify one report outside the immutable atlas run."""

    def __init__(self, run_directory: Path, destination: Path) -> None:
        super().__init__()
        self.run_directory = run_directory
        self.destination = destination
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            report = collect_scientific_atlas_report(self.run_directory)
            artifact = write_scientific_atlas_report(report, self.destination)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(artifact)


class _PublicationBundleWorker(QRunnable):
    """Package and reverify publication artifacts outside the GUI thread."""

    def __init__(self, run_directory: Path, destination: Path) -> None:
        super().__init__()
        self.run_directory = run_directory
        self.destination = destination
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            artifact = write_publication_bundle(self.run_directory, self.destination)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(artifact)


class _PCAMetadataWorker(QRunnable):
    """Join one CSV to a verified PCA outside the GUI thread."""

    def __init__(
        self,
        pca_bundle: Path,
        metadata_csv: Path,
        destination: Path,
        id_column: str = "subject",
    ) -> None:
        super().__init__()
        self.pca_bundle = pca_bundle
        self.metadata_csv = metadata_csv
        self.destination = destination
        self.id_column = id_column
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            artifact = write_pca_metadata_analysis(
                self.pca_bundle,
                self.metadata_csv,
                self.destination,
                id_column=self.id_column,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(artifact)


class _ReferencePCADeformationWorker(QRunnable):
    """Create, execute, and verify default reference PCA Shooting endpoints."""

    def __init__(
        self, run_directory: Path, project_directory: Path | None = None, *,
        bundle_directory: Path | None = None,
    ) -> None:
        super().__init__()
        self.run_directory = run_directory.expanduser().resolve()
        self.project_directory = project_directory or self.run_directory.parent.parent
        self.bundle_directory = (
            bundle_directory or self.run_directory / DEFAULT_REFERENCE_PCA_DIRECTORY
        )
        self.signals = _WorkerSignals()
        self.cancelled = threading.Event()

    def request_cancel(self) -> None:
        self.cancelled.set()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancelled.is_set():
                raise RuntimeError("Visualization preparation cancelled before native work")
            from diffeoforge.media_runtime import verify_media_runtime

            self.signals.progress.emit("Checking image and video support")
            verify_media_runtime()
            if self.cancelled.is_set():
                raise RuntimeError("Visualization preparation cancelled before native work")
            bundle = verify_reference_pca_bundle(
                self.bundle_directory,
                source_run=self.run_directory,
            )
            components = min(3, bundle.pca.number_of_components)
            if components < 1:
                raise ReferencePCADeformationError(
                    "Reference PCA has no component available for Shooting"
                )
            if bundle.manifest.get("qc_cohort") is not None:
                design = self.bundle_directory.with_name(
                    self.bundle_directory.name + "-deformations"
                )
                result = self.bundle_directory.with_name(
                    self.bundle_directory.name + "-deformations-result"
                )
            else:
                design = (
                    self.run_directory / "analysis"
                    / DEFAULT_REFERENCE_PCA_DEFORMATION_DESIGN_DIRECTORY
                )
                result = self.run_directory / DEFAULT_REFERENCE_PCA_DEFORMATION_RESULT_DIRECTORY
            if design.exists():
                verify_reference_pca_deformation_design(
                    design,
                    source_run=self.run_directory,
                    source_pca_bundle=self.bundle_directory,
                )
            else:
                create_reference_pca_deformation_design(
                    self.run_directory,
                    design,
                    pca_bundle=self.bundle_directory,
                    components=components,
                    standard_deviations=2.0,
                )
            if not result.exists():
                self.signals.progress.emit("Generating native mean and ±2 SD shapes")
                result = execute_reference_pca_deformation_design(design, result)
            verify_reference_pca_deformation_result(
                result,
                source_run=self.run_directory,
                source_pca_bundle=self.bundle_directory,
            )
            from diffeoforge.pca_media import prepare_reference_media

            media = prepare_reference_media(
                self.run_directory, self.project_directory,
                progress=self.signals.progress.emit,
                cancelled=self.cancelled,
                bundle_directory=self.bundle_directory,
                deformation_directory=result,
            )
        except Exception as error:  # Unexpected media/decoder failures must release the UI too.
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(media)


class _ShapeSpaceComparisonDialog(QDialog):
    """Collect one explicit, cost-aware shape-space method selection."""

    def __init__(self, subject_count: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Choose shape-space methods")
        self.setMinimumWidth(720)
        self._subject_count = max(0, int(subject_count))
        self._checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        title = QLabel("Choose only the ordinations you need")
        title.setObjectName("sectionTitle")
        explanation = QLabel(
            "Start with Quick evidence (PCA + PCoA cross-check). More methods cost time "
            "and memory; none reruns the atlas."
        )
        explanation.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(explanation)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Preset"))
        self.preset_combo = QComboBox()
        self.preset_combo.setObjectName("shapeSpacePresetCombo")
        self.preset_combo.addItem("Quick evidence — recommended", QUICK_METHOD_IDS)
        self.preset_combo.addItem("Legacy / publication compatibility", COMPATIBILITY_METHOD_IDS)
        self.preset_combo.addItem("Exploratory nonlinear methods", EXPLORATORY_METHOD_IDS)
        self.preset_combo.addItem("All methods — slow", ALL_METHOD_IDS)
        self.preset_combo.addItem("Custom selection", None)
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)
        preset_row.addWidget(self.preset_combo, 1)
        layout.addLayout(preset_row)

        methods_page = QWidget()
        methods_layout = QVBoxLayout(methods_page)
        methods_layout.setContentsMargins(0, 0, 8, 0)
        for method_id in ALL_METHOD_IDS:
            check = QCheckBox(METHOD_LABELS[method_id])
            if method_id == "roberts_2026_cartesian_momenta_rbf_kpca":
                check.setText("Published Cartesian RBF KernelPCA — Roberts et al. (2026)")
            check.setToolTip(METHOD_LABELS[method_id])
            check.setObjectName(f"shapeSpaceMethod_{method_id}")
            check.toggled.connect(self._selection_changed)
            self._checks[method_id] = check
            methods_layout.addWidget(check)
            help_text = QLabel(shape_method_description(method_id))
            help_text.setObjectName("hint")
            help_text.setWordWrap(True)
            help_text.setContentsMargins(24, 0, 0, 8)
            methods_layout.addWidget(help_text)
        methods_scroll = QScrollArea()
        methods_scroll.setWidgetResizable(True)
        methods_scroll.setFrameShape(QFrame.Shape.NoFrame)
        methods_scroll.setMinimumHeight(280)
        methods_scroll.setMaximumHeight(440)
        methods_scroll.setWidget(methods_page)
        layout.addWidget(methods_scroll, 1)

        self.cost_label = QLabel()
        self.cost_label.setObjectName("statusWarning")
        self.cost_label.setWordWrap(True)
        layout.addWidget(self.cost_label)
        layout.addWidget(
            InfoDisclosure(
                "What the methods mean",
                (

                        'Tangent PCA uses the fitted LDDMM metric. PCoA checks tangent '
                        'distances independently. Cartesian and RBF methods are alternative '
                        'representations; Isomap and diffusion maps are exploratory.'

                ),
                parent=self,
            )
        )

        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondary")
        cancel.clicked.connect(self.reject)
        self.run_button = QPushButton("Run selected methods")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(self.run_button)
        layout.addLayout(actions)
        self._apply_preset(0)

    @property
    def method_ids(self) -> tuple[str, ...]:
        return tuple(
            method_id for method_id in ALL_METHOD_IDS if self._checks[method_id].isChecked()
        )

    @Slot(int)
    def _apply_preset(self, _index: int) -> None:
        selected = self.preset_combo.currentData()
        if selected is None:
            self._update_cost()
            return
        for check in self._checks.values():
            check.blockSignals(True)
        try:
            for method_id, check in self._checks.items():
                check.setChecked(method_id in selected)
        finally:
            for check in self._checks.values():
                check.blockSignals(False)
        self._update_cost()

    @Slot(bool)
    def _selection_changed(self, _checked: bool) -> None:
        selected = self.method_ids
        if self.preset_combo.currentData() != selected:
            custom = self.preset_combo.findText("Custom selection")
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(custom)
            self.preset_combo.blockSignals(False)
        self._update_cost()

    def _update_cost(self) -> None:
        selected = self.method_ids
        pairs = self._subject_count * self._subject_count
        slow = any(method_id in selected for method_id in ("isomap", "diffusion_map"))
        tier = "potentially slow and memory-intensive" if slow or len(selected) >= 7 else "quick"
        self.cost_label.setText(
            f"Cohort estimate: {self._subject_count} specimens, {pairs:,} entries in each "
            f"pairwise matrix, {len(selected)} selected method(s). This selection is {tier}. "
            "Actual time depends on specimen and control-point counts; no atlas computation "
            "is repeated. Completed matching artifacts are verified and reused."
        )
        self.run_button.setEnabled(bool(selected))


@dataclass(frozen=True)
class _ShapeSpaceComparisonResult:
    comparison: ReferenceShapeSpaceComparison
    pdf_export: ReferenceShapeSpacePdfExport


class _ReferenceShapeSpaceComparisonWorker(QRunnable):
    """Create or reverify one selected post-hoc shape-space method comparison."""

    def __init__(
        self,
        run_directory: Path,
        method_ids: tuple[str, ...],
        project_directory: Path,
    ) -> None:
        super().__init__()
        self.run_directory = run_directory.expanduser().resolve()
        self.method_ids = method_ids
        self.project_directory = project_directory.expanduser().resolve()
        self._cancel_requested = threading.Event()
        self.signals = _WorkerSignals()

    def request_cancel(self) -> None:
        self._cancel_requested.set()

    @Slot()
    def run(self) -> None:
        try:
            destination = self.run_directory / comparison_directory_for_methods(self.method_ids)
            artifact = (
                verify_reference_shape_space_comparison(destination)
                if destination.exists()
                else verify_reference_shape_space_comparison(
                    write_reference_shape_space_comparison(
                        self.run_directory,
                        method_ids=self.method_ids,
                        progress_callback=lambda method_id, completed, total: (
                            self.signals.progress.emit(
                                {
                                    "method_id": method_id,
                                    "completed": completed,
                                    "total": total,
                                }
                            )
                        ),
                        should_cancel=self._cancel_requested.is_set,
                    )
                )
            )
            if self._cancel_requested.is_set():
                raise RuntimeError("Shape-space comparison cancelled before PDF export")
            result = _ShapeSpaceComparisonResult(
                comparison=artifact,
                pdf_export=write_reference_shape_space_pdf(
                    artifact,
                    self.project_directory,
                ),
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(result)


class _AbandonedReferenceRecoveryWorker(QRunnable):
    """Finalize one user-confirmed unclean stop outside the GUI thread."""

    def __init__(self, abandoned: AbandonedReferenceRun) -> None:
        super().__init__()
        self.abandoned = abandoned
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            recovered = recover_abandoned_reference_run(
                self.abandoned,
                reason=(
                    "Desktop recovery after an unclean stop; the user explicitly "
                    "confirmed that no Deformetrica process is still writing to the run."
                ),
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(recovered)


class _RunLookupWorker(QRunnable):
    """Verify candidate runs at one selected location outside the GUI thread."""

    def __init__(self, purpose: RunLookupPurpose, directory: Path) -> None:
        super().__init__()
        self.purpose = purpose
        self.directory = directory
        self.signals = _WorkerSignals()

    @property
    def lookup_message(self) -> str:
        return (
            f"Inspecting {self.directory} read-only… Every retained file of a matching "
            "run is hashed, so large runs can take several minutes. Nothing is being "
            "loaded, restarted, or changed yet."
        )

    @Slot()
    def run(self) -> None:
        try:
            discovery = (
                inspect_resumable_reference_runs(self.directory)
                if self.purpose is RunLookupPurpose.RESUME_INTERRUPTED
                else inspect_abandoned_reference_runs(self.directory)
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(discovery)


class _IterationExtensionWorker(QRunnable):
    """Bind an explicit checkpoint continuation without starting the optimizer."""

    def __init__(
        self, source: Path, *, options: dict,
    ) -> None:
        super().__init__()
        self.source = source
        self.options = options
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            suffix = ("morphospace" if "quality_stop" in self.options else
                      "optimizer" if "optimizer_tolerance" in self.options else
                      "target" if "iteration_limit" in self.options else "plus300")
            request, evidence = bind_reference_resume_launch_request(
                self.source,
                request_id=f"reference-extension-{uuid.uuid4().hex}",
                run_id=f"{self.source.name[:95]}-{suffix}-{uuid.uuid4().hex[:8]}",
                **self.options,
            )
            result = ResumableReferenceRun(
                run_directory=evidence.source_run,
                project_name=evidence.manifest["effective_config"]["project"]["name"],
                subject_count=evidence.manifest["input_count"]["subjects"],
                terminal_status=evidence.terminal_status,
                checkpoint_bytes=evidence.checkpoint_bytes,
                source_config_path=request.config_path,
                source_config_sha256=request.expected_config_sha256,
                convergence_origin_iteration=(evidence.atlas_convergence_reference
                                             or evidence.continuation_origin_reference
                                             or {}).get("origin_iteration"),
                optimizer_state=evidence.optimizer_state,
                morphospace_history=evidence.morphospace_history,
            )
            plan = getattr(request, "tolerance_continuation", None)
            maximum = None
            if "quality_stop" not in self.options:
                maximum = (plan.checkpoint_iteration if plan is not None else
                           evidence.manifest["effective_config"]["optimization"]["max_iterations"])
        except (OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit((request, result, maximum))


class _SavedExportWorker(QRunnable):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.signals = _WorkerSignals()

    @Slot()
    def run(self):
        try:
            request = build_reference_resume_launch_request(
                self.source, request_id=f"export-{uuid.uuid4().hex}",
                run_id=f"export-only-{uuid.uuid4().hex[:12]}", final_export_only=True,
            )
            evidence = inspect_resume_source(self.source)
            result = ResumableReferenceRun(
                run_directory=evidence.source_run,
                project_name=evidence.manifest["effective_config"]["project"]["name"],
                subject_count=evidence.manifest["input_count"]["subjects"],
                terminal_status=evidence.terminal_status,
                checkpoint_bytes=evidence.checkpoint_bytes,
                source_config_path=request.config_path,
                source_config_sha256=request.expected_config_sha256,
            )
        except (OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit((request, result))


class _ArtifactWorker(QRunnable):
    """Recheck one reviewed artifact immediately before handing it to the OS."""

    def __init__(self, review: ModernResultReview, key: str) -> None:
        super().__init__()
        self.review = review
        self.key = key
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            path = verify_result_artifact(self.review, self.key)
        except (ModernResultReviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.signals.failed.emit(str(error))
            return
        self.signals.succeeded.emit(path)


class _AtlasWorkerSignals(QObject):
    event = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)
    cancel_failed = Signal(str)


class _AtlasWorker(QRunnable):
    """Run one controller off the GUI thread and bridge validated events to Qt."""

    def __init__(self, controller: DesktopWorkerController) -> None:
        super().__init__()
        self.controller = controller
        self.signals = _AtlasWorkerSignals()
        self._lock = threading.Lock()
        self._cancel_requested = False
        self._finished = False

    def request_cancel(self) -> bool:
        with self._lock:
            if self._finished or self._cancel_requested:
                return False
            self._cancel_requested = True
            idle = self.controller.state == "idle"
        if idle:
            return True
        try:
            self.controller.request_cancel()
        except DesktopWorkerControllerError as error:
            self.signals.cancel_failed.emit(str(error))
        return True

    def _forward_event(self, event: DesktopWorkerEvent) -> None:
        with self._lock:
            cancel_requested = self._cancel_requested
        if cancel_requested:
            self.controller.request_cancel()
        self.signals.event.emit(event)

    @Slot()
    def run(self) -> None:
        try:
            result = self.controller.run(event_callback=self._forward_event)
        except DesktopWorkerControllerError as error:
            message = str(error)
            stderr = getattr(error, "stderr", "").strip()
            if stderr:
                message = f"{message}\n\nWorker stderr:\n{stderr}"
            self.signals.failed.emit(message)
        else:
            self.signals.succeeded.emit(result)
        finally:
            with self._lock:
                self._finished = True


class _RemoteAtlasWorker(QRunnable):
    """Bridge one persistent remote controller into the Qt event loop."""

    def __init__(self, controller: DesktopRemoteAtlasController) -> None:
        super().__init__()
        self.controller = controller
        self.signals = _AtlasWorkerSignals()
        self._lock = threading.Lock()
        self._cancel_requested = False
        self._finished = False

    def request_cancel(self) -> bool:
        with self._lock:
            if self._finished or self._cancel_requested:
                return False
            self._cancel_requested = True
        return self.controller.request_cancel()

    def request_detach(self) -> bool:
        with self._lock:
            if self._finished:
                return False
        return self.controller.request_detach()

    def _forward_event(self, event: dict[str, object]) -> None:
        self.signals.event.emit(event)

    @Slot()
    def run(self) -> None:
        try:
            result = self.controller.run(event_callback=self._forward_event)
        except DesktopRemoteAtlasError as error:
            self.signals.failed.emit(str(error))
        else:
            self.signals.succeeded.emit(result)
        finally:
            with self._lock:
                self._finished = True


class _RemoteAtlasDeletionWorker(QRunnable):
    """Run one explicit terminal server-copy deletion outside the Qt event loop."""

    def __init__(self, controller: DesktopRemoteAtlasDeletionController) -> None:
        super().__init__()
        self.controller = controller
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = self.controller.run()
        except DesktopRemoteAtlasError as error:
            self.signals.failed.emit(str(error))
        else:
            self.signals.succeeded.emit(result)


class _ReferenceAtlasWorker(QRunnable):
    """Bridge the contained Deformetrica controller into the Qt event loop."""

    def __init__(self, controller: ReferenceExecutionController) -> None:
        super().__init__()
        self.controller = controller
        self.signals = _AtlasWorkerSignals()
        self._lock = threading.Lock()
        self._cancel_requested = False
        self._finished = False

    def request_cancel(self) -> bool:
        with self._lock:
            if self._finished or self._cancel_requested:
                return False
            self._cancel_requested = True
            idle = self.controller.state == "idle"
        if idle:
            return True
        try:
            self.controller.request_cancel()
        except ReferenceExecutionControllerError as error:
            self.signals.cancel_failed.emit(str(error))
        return True

    def _forward_event(self, event: DesktopReferenceWorkerEvent) -> None:
        with self._lock:
            cancel_requested = self._cancel_requested
        if cancel_requested:
            self.controller.request_cancel()
        self.signals.event.emit(event)

    @Slot()
    def run(self) -> None:
        try:
            result = self.controller.run(event_callback=self._forward_event)
        except ReferenceExecutionControllerError as error:
            message = str(error)
            stderr = getattr(error, "stderr", "").strip()
            if stderr:
                message = f"{message}\n\nWorker stderr:\n{stderr}"
            self.signals.failed.emit(message)
        else:
            self.signals.succeeded.emit(result)
        finally:
            with self._lock:
                self._finished = True


def _path_row(edit: QLineEdit, button: QPushButton) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.addWidget(edit, 1)
    layout.addWidget(button)
    return row


class _FormControlWheelGuard(QObject):
    """Route wheel input over value controls to their containing page."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.Wheel:
            return super().eventFilter(watched, event)
        if isinstance(watched, QComboBox) and watched.view().isVisible():
            return super().eventFilter(watched, event)

        ancestor = watched.parent()
        while ancestor is not None and not isinstance(ancestor, QScrollArea):
            ancestor = ancestor.parent()
        if not isinstance(ancestor, QScrollArea):
            return super().eventFilter(watched, event)

        pixel_delta = event.pixelDelta().y()
        if pixel_delta:
            distance = pixel_delta
        else:
            angle_delta = event.angleDelta().y()
            distance = round(
                (angle_delta / 120.0) * max(ancestor.verticalScrollBar().singleStep(), 20) * 3
            )
        if distance:
            bar = ancestor.verticalScrollBar()
            bar.setValue(bar.value() - distance)
        event.accept()
        return True


class DiffeoForgeWindow(QMainWindow):
    """Project creation window backed by the Qt-independent setup service."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("diffeoforgeWindow")
        self.setWindowTitle(f"DiffeoForge {display_version()}")
        self.resize(1360, 850)
        self.setMinimumSize(900, 650)
        from diffeoforge.desktop.appearance import AppearanceController

        self.appearance = AppearanceController(self, _STYLE)
        self._thread_pool = ActivityPool(self)
        self._run_lookup_notice: tuple[str, str] | None = None
        self._result_mesh_loader = ResultMeshLoader(self)
        self._result_mesh_loader.loaded.connect(self._atlas_mesh_loaded)
        self._result_mesh_loader.failed.connect(self._atlas_mesh_load_failed)
        self._shape_space_comparison_worker: _ReferenceShapeSpaceComparisonWorker | None = None
        self._shape_space_selected_method_ids: tuple[str, ...] = ()
        self._shape_space_comparison_result: _ShapeSpaceComparisonResult | None = None
        self._close_after_shape_space_comparison = False
        self._worker: (
            _ProjectWorker
            | _ReviewWorker
            | _TemplatePreviewWorker
            | _ProcrustesPreviewWorker
            | _ProcrustesVisualWorker
            | _ExistingAlignmentVisualWorker
            | _SetupRestoreWorker
            | _ReferenceParameterWorker
            | _ReferenceReadinessWorker
            | _ReferenceCalibrationOpenWorker
            | _ReferencePreparationStatusWorker
            | _SavedReferencePreparationStatusVerificationWorker
            | _ResultReviewWorker
            | _ScientificReportWorker
            | _PublicationBundleWorker
            | _PCAMetadataWorker
            | _ReferencePCADeformationWorker
            | _AbandonedReferenceRecoveryWorker
            | _ArtifactWorker
            | _AtlasWorker
            | _RemoteAtlasWorker
            | _RemoteAtlasDeletionWorker
            | _ReferenceAtlasWorker
            | None
        ) = None
        self._result: ProjectSetupResult | None = None
        self._review: ProjectReviewResult | None = None
        self._selected_setup_engine: DesktopEngine | None = None
        self._template_preview: MeshPreviewModel | None = None
        self._input_preflight: MeshInputPreflight | None = None
        self._input_preflight_signature: tuple[object, ...] | None = None
        self._input_preflight_failed_signature: tuple[object, ...] | None = None
        self._input_preflight_worker: _InputPreflightWorker | None = None
        self._restoring_setup = False
        self._setup_checkpoint_save_error: str | None = None
        self._recent_projects: tuple[RecentProject, ...] = ()
        self._shown_input_preflight_fingerprints: set[str] = set()
        self._procrustes_preview: LandmarkAlignmentPreview | None = None
        self._procrustes_visual: GpaAlignmentVisual | None = None
        self._feature_mesh_loader = PreviewMeshLoader(self)
        self._feature_mesh_loader.loaded.connect(self._feature_mesh_ready)
        self._feature_mesh_loader.failed.connect(self._feature_mesh_failed)
        self._procrustes_visual_reviewed_fingerprint: str | None = None
        self._reference_recommendation: ReferenceParameterRecommendation | None = None
        self._reference_recommendation_paths: tuple[Path, ...] | None = None
        self._reference_calibration_plan: ReferenceCalibrationPlan | None = None
        self._reference_pilot_subject_declarations: tuple[PilotSubjectDeclaration, ...] = ()
        self._reference_pilot_declarations_path: Path | None = None
        self._reference_calibration_export: CalibrationPlanExport | None = None
        self._reference_calibration_study_directory: Path | None = None
        self._reference_calibration_dialog: ReferenceCalibrationDialog | None = None
        self._reference_calibrated_config_path: Path | None = None
        self._pilot_status_loader = PreviewMeshLoader(self)
        self._pilot_status_loader.loaded.connect(self._pilot_status_loaded)
        self._pilot_status_loader.failed.connect(self._pilot_status_failed)
        self._pilot_status_key = None
        self._pilot_status_signature = None
        self._pilot_status_watch_paths: tuple[Path, ...] = ()
        self._pilot_status_snapshot = None
        self._pilot_status_error: str | None = None
        self._pilot_status_loading = False
        self._pilot_context_cache = None
        self._pilot_open_context_key = None
        self._pilot_open_review_only = False
        self._pilot_review_source = None
        self._guided_reference_calibration_requested = False
        self._template_preview_worker: _TemplatePreviewWorker | None = None
        self._template_preview_scroll_value: int | None = None
        self._reference_readiness: DesktopReferenceReadiness | None = None
        self._reference_preparation_status: DesktopReferencePreparationStatus | None = None
        self._saved_reference_preparation_status_verification: (
            DesktopSavedReferencePreparationStatusVerification | None
        ) = None
        self._run_readiness: (
            DesktopReviewedRunReadiness | DesktopReviewedRemoteRunReadiness | None
        ) = None
        self._reference_run_request: DesktopReferenceLaunchRequest | None = None
        self._iteration_extension_source: Path | None = None
        self._iteration_extension_after_tolerance = False
        self._checkpoint_continuation = None
        self._run_result: (
            DesktopWorkerControllerResult
            | DesktopRemoteAtlasResult
            | ReferenceExecutionControllerResult
            | None
        ) = None
        self._remote_session_directory: Path | None = None
        self._latest_reference_resource_text = (
            "Live resources: waiting for the first backend-process sample."
        )
        self._result_review: ModernResultReview | None = None
        self._reference_pca_deformation_started_at: float | None = None
        self._reference_pca_deformation_timer = QTimer(self)
        self._reference_pca_deformation_timer.setInterval(1_000)
        self._reference_pca_deformation_timer.timeout.connect(
            self._update_reference_pca_deformation_elapsed
        )
        self._registration_qc_decisions: dict[str, str] = {}
        self._registration_visual_inspections: dict[str, dict[str, str]] = {}
        self._loaded_qc_subject: str | None = None
        self._result_atlas_mesh_total = 0
        self._result_atlas_mesh_filtered = 0
        self._close_after_worker = False
        self._active_step = 0
        self.reference_parameter_help_panels: dict[str, _ExpandableParameterHelp] = {}
        self._reference_parameter_field_pairs: list[tuple[QWidget, QWidget]] = []
        self._build_ui()
        self.statusBar().addWidget(self._thread_pool.indicator, 1)
        self._thread_pool.indicator.bind_loader(self._pilot_status_loader, "Checking saved pilot")
        self._thread_pool.indicator.bind_loader(self._result_mesh_loader, "Loading result meshes")
        self._thread_pool.indicator.bind_loader(
            self._feature_mesh_loader, "Loading feature preview"
        )
        self._form_control_wheel_guard = _FormControlWheelGuard(self)
        from diffeoforge.desktop.combo_wheel import install_combo_wheel_guard

        install_combo_wheel_guard()
        for control_type in (QComboBox, QSpinBox, QDoubleSpinBox):
            for control in self.findChildren(control_type):
                control.installEventFilter(self._form_control_wheel_guard)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_engine_explanation()
        self._restore_recent_project_inputs()
        self._sync_ready_state()

    def _build_ui(self) -> None:
        self._workflow_detail_widgets: dict[int, QWidget] = {}
        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_rail())
        data_form_card, parameter_form_card = self._build_form_cards()
        self.page_stack = QStackedWidget()
        self.page_stack.setObjectName("pageStack")
        self.page_stack.addWidget(self._build_setup_content(data_form_card))
        self.page_stack.addWidget(self._build_parameter_content(parameter_form_card))
        self.page_stack.addWidget(self._build_review_content())
        self.page_stack.addWidget(self._build_run_content())
        results_page = self._build_results_content()
        self.page_stack.addWidget(self._build_quality_review_content())
        self.page_stack.addWidget(results_page)
        from diffeoforge.desktop.visualization_panel import VisualizationPanel

        self.visualization_panel = VisualizationPanel(self)
        self.visualization_panel.retry_requested.connect(self._start_reference_pca_deformations)
        self.visualization_panel.r_export_requested.connect(self._open_r_export)
        self.visualization_panel.cancel_requested.connect(self._cancel_visualization)
        self.visualization_panel.mesh_images_applied.connect(self.method_results_panel.set_mesh_images)
        self.visualization_panel.view_applied.connect(self._visualization_view_applied)
        self.visualization_panel.specimen_comparison_requested.connect(
            self._open_pca_specimen_comparison,
        )
        self.page_stack.addWidget(self.visualization_panel)
        self._pca_auto_attempted = set()
        self._visualization_media_by_run = {}
        root_layout.addWidget(self.page_stack, 1)
        detail = getattr(self.visualization_panel, "workflow_details", None)
        if detail is not None:
            self._workflow_detail_widgets[6] = detail
        self.workflow_details = WorkflowDetails(self, self._workflow_detail_widgets)
        self.page_stack.currentChanged.connect(self.workflow_details.show_step)
        root_layout.addWidget(self.workflow_details)
        self.setCentralWidget(root)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "workflow_details"):
            self.workflow_details.adapt_to_width(event.size().width())


    def _build_rail(self) -> QWidget:
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(222)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(14, 24, 14, 18)
        layout.setSpacing(5)

        brand_row = QHBoxLayout()
        mark = QLabel()
        mark.setPixmap(product_mark())
        mark.setAccessibleName("DiffeoForge logo")
        mark.setObjectName("productMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(36, 36)
        brand = QLabel("DiffeoForge")
        brand.setObjectName("brand")
        brand_row.addWidget(mark)
        brand_row.addSpacing(8)
        brand_row.addWidget(brand)
        brand_row.addStretch()
        layout.addLayout(brand_row)
        layout.addSpacing(25)

        steps = (
            "1  Data & engine",
            "2  Parameter setting",
            "3  Review parameters",
            "4  Compute atlas",
            "5  Visual quality review",
            "6  Results & PCA",
            "7  Visualization",
        )
        self.rail_steps: list[QPushButton] = []
        for index, text in enumerate(steps):
            step_label = text.split("  ", 1)[1]
            button = QPushButton(text.replace("&", "&&"))
            button.setObjectName("stepActive" if index == 0 else "stepFuture")
            button.setIcon(navigation_icon(index))
            button.setProperty("stepLabel", step_label)
            button.setAccessibleName(f"Go to step {index + 1}: {step_label}")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, step=index: self._navigate_to_step(step))
            layout.addWidget(button)
            self.rail_steps.append(button)
        layout.addStretch()
        boundary = QLabel("PRE-ALPHA\nNo scientific validation")
        boundary.setObjectName("railCaption")
        boundary.setWordWrap(True)
        layout.addWidget(boundary)
        appearance_button = QPushButton("Appearance")
        appearance_button.setObjectName("appearanceButton")
        appearance_button.setIcon(navigation_icon(7))
        appearance_button.clicked.connect(self.appearance.show_dialog)
        layout.addWidget(appearance_button)
        return rail

    def _build_setup_content(self, data_form_card: QWidget) -> QWidget:
        scroll = QScrollArea()
        self.setup_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        container = QWidget()
        container.setObjectName("content")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(15)

        title = QLabel("Data & engine")
        title.setObjectName("title")
        layout.addWidget(title)

        resume_row = QWidget()
        resume_layout = QHBoxLayout(resume_row)
        resume_layout.setContentsMargins(0, 0, 0, 0)
        resume_layout.setSpacing(10)
        self.load_last_project_button = QPushButton("Load last paths")
        self.load_last_project_button.setObjectName("actionLink")
        self.load_last_project_button.setToolTip(
            "Fill all input paths from the last available project. "
            "Validation starts only when clicked."
        )
        self.load_last_project_button.clicked.connect(self._load_last_project_inputs)
        self.load_last_project_button.setEnabled(False)
        self.recent_projects_button = QPushButton("Recent projects")
        self.recent_projects_button.setObjectName("actionLink")
        self.recent_projects_button.setToolTip(
            "Fill the fields below with the inputs of a recently opened project. "
            "Nothing is loaded, verified, or changed until you choose explicitly."
        )
        self.recent_projects_button.clicked.connect(self._select_recent_project)
        self.recent_projects_button.hide()
        self.open_completed_run_button = QPushButton("Open results")
        self.open_completed_run_button.setObjectName("actionLink")
        self.open_completed_run_button.setToolTip(
            "Find completed atlases in known projects, or add a project folder to search."
        )
        self.open_completed_run_button.clicked.connect(self._select_completed_run)
        self.resume_interrupted_run_button = QPushButton("Resume interrupted run")
        self.resume_interrupted_run_button.setObjectName("actionLink")
        self.resume_interrupted_run_button.setToolTip(
            'Continue an interrupted run from its verified checkpoint in a new run folder.'
        )
        self.resume_interrupted_run_button.clicked.connect(self._select_interrupted_run)
        self.recover_abandoned_run_button = QPushButton("Recover after crash")
        self.recover_abandoned_run_button.setObjectName("actionLink")
        self.recover_abandoned_run_button.setToolTip(
            'Recover a run after a power loss or hard stop. Its processes must already be stopped.'
        )
        self.recover_abandoned_run_button.clicked.connect(self._select_abandoned_run)
        history_row = QWidget()
        history_layout = QHBoxLayout(history_row)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(10)
        history_layout.addWidget(self.load_last_project_button)
        history_layout.addWidget(self.recent_projects_button)
        history_layout.addStretch()
        layout.addWidget(history_row)
        resume_layout.addWidget(self.open_completed_run_button)
        resume_layout.addWidget(self.resume_interrupted_run_button)
        resume_layout.addWidget(self.recover_abandoned_run_button)
        self.saved_export_button = QPushButton("Recover final export")
        self.saved_export_button.setObjectName("actionLink")
        self.saved_export_button.setToolTip(
            "Export a stopped saved state in a new run, without more optimization."
        )
        self.saved_export_button.clicked.connect(self._select_saved_export)
        resume_layout.addWidget(self.saved_export_button)
        resume_layout.addStretch()
        layout.addWidget(resume_row)
        layout.addWidget(data_form_card)
        layout.addStretch()
        scroll.setWidget(container)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(28, 14, 28, 14)
        footer_layout.setSpacing(18)
        self.data_status_label = QLabel("Enter a mesh folder, project folder, and coordinate unit.")
        self.data_status_label.setObjectName("status")
        self.data_status_label.setWordWrap(True)
        footer_layout.addWidget(self.data_status_label, 1)
        self.continue_parameter_button = QPushButton("Continue to parameter setting")
        self.continue_parameter_button.setObjectName("primary")
        self.continue_parameter_button.clicked.connect(self._continue_to_parameter_setting)
        self.new_project_instead_button = QPushButton("Set up new project instead")
        self.new_project_instead_button.setObjectName("actionLink")
        self.new_project_instead_button.setToolTip(
            "Keep the existing project unchanged and continue with the inputs above. "
            "Choose a different project folder, or explicitly confirm replacement later."
        )
        self.new_project_instead_button.clicked.connect(
            self._continue_new_project_to_parameter_setting
        )
        self.new_project_instead_button.hide()
        footer_layout.addWidget(self.new_project_instead_button)
        footer_layout.addWidget(self.continue_parameter_button)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(scroll, 1)
        content_layout.addWidget(footer)
        return content

    def _build_parameter_content(self, parameter_form_card: QWidget) -> QWidget:
        scroll = QScrollArea()
        self.parameter_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        container = QWidget()
        container.setObjectName("content")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(15)

        title = QLabel("Parameter setting")
        title.setObjectName("title")
        layout.addWidget(title)

        layout.addWidget(parameter_form_card)
        self.active_parameter_project_label = QLabel()
        self.active_parameter_project_label.setWordWrap(True)
        self.active_parameter_project_label.hide()
        layout.addWidget(self.active_parameter_project_label)

        self.result_card = self._build_result_card()
        self.result_card.hide()
        layout.addWidget(self.result_card)
        layout.addWidget(self._build_saved_reference_preparation_status_card())
        layout.addStretch()
        scroll.setWidget(container)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_outer = QVBoxLayout(footer)
        footer_outer.setContentsMargins(28, 14, 28, 14)
        self.review_saved_reference_pilot_button = QPushButton("Open saved pilot")
        self.review_saved_reference_pilot_button.setObjectName("secondary")
        self.review_saved_reference_pilot_button.setToolTip(
            "Open the saved pilot, including completed results and the optional "
            "control-point density comparison. Opening does not apply parameters or run a fit."
        )
        self.review_saved_reference_pilot_button.clicked.connect(
            self._review_saved_reference_pilot
        )
        self.review_saved_reference_pilot_button.hide()
        footer_outer.addWidget(
            self.review_saved_reference_pilot_button, 0, Qt.AlignmentFlag.AlignRight
        )
        footer_layout = QHBoxLayout()
        footer_outer.addLayout(footer_layout)
        footer_layout.setSpacing(12)
        back = QPushButton("Back to data & engine")
        back.setObjectName("secondary")
        back.clicked.connect(self._show_setup_page)
        footer_layout.addWidget(back)
        self.status_label = QLabel("Analyze the aligned meshes before creating the project.")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        footer_layout.addWidget(self.status_label, 1)
        self.skip_reference_pilot_button = QPushButton("Use current parameters & skip pilot")
        self.skip_reference_pilot_button.setObjectName("secondary")
        self.skip_reference_pilot_button.setToolTip(
            "Create the project with the parameter values currently shown, record them "
            "as an explicit manual choice, and continue without pilot calibration."
        )
        self.skip_reference_pilot_button.clicked.connect(
            self._use_current_reference_parameters_without_pilot
        )
        self.skip_reference_pilot_button.hide()
        footer_layout.addWidget(self.skip_reference_pilot_button)
        self.new_parameter_workflow_button = QPushButton(
            "New project or calibration"
        )
        self.new_parameter_workflow_button.setObjectName("secondary")
        self.new_parameter_workflow_button.setToolTip(
            "Leave the loaded project and its pilot evidence unchanged, then return to "
            "the data page to choose a new project destination."
        )
        self.new_parameter_workflow_button.clicked.connect(
            self._begin_new_project_from_current_inputs
        )
        self.new_parameter_workflow_button.hide()
        footer_layout.addWidget(self.new_parameter_workflow_button)
        self.create_button = QPushButton("Validate data & create project")
        self.create_button.setObjectName("primary")
        self.create_button.clicked.connect(self._setup_primary_action)
        footer_layout.addWidget(self.create_button)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        page_layout.addWidget(scroll, 1)
        page_layout.addWidget(footer)
        return page

    def _build_reference_calibration_execution_card(self) -> QWidget:
        calibration = QFrame()
        calibration.setObjectName("card")
        calibration_layout = QVBoxLayout(calibration)
        calibration_layout.setContentsMargins(24, 22, 24, 24)
        calibration_layout.setSpacing(10)
        calibration_title = QLabel("Run and review the automatic pilot calibration")
        calibration_title.setObjectName("sectionTitle")
        self.reference_calibration_execution_status = QLabel(
            "Complete the aligned-mesh analysis and build the calibration plan first."
        )
        self.reference_calibration_execution_status.setObjectName("status")
        self.reference_calibration_execution_status.setWordWrap(True)
        calibration_detail = QLabel(

                'Fit and inspect the pilot reconstructions. Keep an acceptable option at each '
                'stage, then check the combined model. Your approved choice supplies the atlas '
                'settings.'

        )
        calibration_detail.setObjectName("reviewDetail")
        calibration_detail.setWordWrap(True)
        self.open_reference_calibration_button = QPushButton("Prepare pilot calibration")
        self.open_reference_calibration_button.setObjectName("secondary")
        self.open_reference_calibration_button.clicked.connect(
            self._prepare_or_open_reference_calibration
        )
        self.open_reference_calibration_button.setEnabled(False)
        calibration_layout.addWidget(calibration_title)
        calibration_layout.addWidget(self.reference_calibration_execution_status)
        calibration_layout.addWidget(
            InfoDisclosure("What happens during calibration", calibration_detail)
        )
        calibration_layout.addWidget(
            self.open_reference_calibration_button,
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        self.reference_calibration_execution_card = calibration
        self.reference_calibration_execution_card.hide()
        return calibration

    def _build_saved_reference_preparation_status_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 22, 24, 24)
        layout.setSpacing(10)

        title = QLabel("Verify a saved reference status")
        title.setObjectName("sectionTitle")
        self.saved_reference_status_verification_label = QLabel(
            "No saved status report has been verified."
        )
        self.saved_reference_status_verification_label.setObjectName("status")
        self.saved_reference_status_verification_label.setWordWrap(True)

        form = QFormLayout()
        form.setHorizontalSpacing(22)
        form.setVerticalSpacing(10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.saved_reference_status_report_edit = QLineEdit()
        self.saved_reference_status_report_edit.setObjectName("savedReferenceStatusReportEdit")
        self.saved_reference_status_report_edit.setPlaceholderText(
            "Previously exported preparation-status JSON report"
        )
        self.saved_reference_status_report_edit.textChanged.connect(
            self._saved_reference_status_inputs_changed
        )
        choose = QPushButton("Browse")
        choose.setObjectName("secondary")
        choose.clicked.connect(self._choose_saved_reference_status_report)
        form.addRow(
            "Status report",
            _path_row(self.saved_reference_status_report_edit, choose),
        )
        self.saved_reference_status_hash_edit = QLineEdit()
        self.saved_reference_status_hash_edit.setObjectName("savedReferenceStatusHashEdit")
        self.saved_reference_status_hash_edit.setPlaceholderText(
            "Independently recorded SHA-256 of the complete report file"
        )
        self.saved_reference_status_hash_edit.textChanged.connect(
            self._saved_reference_status_inputs_changed
        )
        form.addRow("Report-SHA-256", self.saved_reference_status_hash_edit)

        self.saved_reference_status_verification_detail_label = QLabel(
            'Check the saved report against its recorded hash.'
        )
        self.saved_reference_status_verification_detail_label.setObjectName("reviewDetail")
        self.saved_reference_status_verification_detail_label.setWordWrap(True)
        self.saved_reference_status_verification_detail_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.verify_saved_reference_status_button = QPushButton('Check saved report')
        self.verify_saved_reference_status_button.setObjectName("secondary")
        self.verify_saved_reference_status_button.clicked.connect(
            self._verify_saved_reference_status
        )
        self.saved_reference_status_verification_export_label = QLabel(

                'Export is enabled after verification. The evidence contains private paths and '
                'provenance.'

        )
        self.saved_reference_status_verification_export_label.setObjectName("hint")
        self.saved_reference_status_verification_export_label.setWordWrap(True)
        self.saved_reference_status_verification_export_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.export_saved_reference_status_verification_button = QPushButton(
            'Export check…'
        )
        self.export_saved_reference_status_verification_button.setObjectName("secondary")
        self.export_saved_reference_status_verification_button.clicked.connect(
            self._export_saved_reference_status_verification
        )

        layout.addWidget(title)
        layout.addWidget(self.saved_reference_status_verification_label)
        layout.addLayout(form)
        layout.addWidget(self.saved_reference_status_verification_detail_label)
        layout.addWidget(
            self.verify_saved_reference_status_button,
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        layout.addWidget(self.saved_reference_status_verification_export_label)
        layout.addWidget(
            self.export_saved_reference_status_verification_button,
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        return card

    def _build_review_content(self) -> QWidget:
        scroll = QScrollArea()
        self.review_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(15)

        title = QLabel("Review parameters")
        title.setObjectName("title")
        layout.addWidget(title)

        boundary = QFrame()
        boundary.setObjectName("boundary")
        boundary_layout = QHBoxLayout(boundary)
        boundary_layout.setContentsMargins(13, 9, 13, 9)
        self.review_boundary_label = QLabel()
        self.review_boundary_label.setObjectName("boundaryText")
        self.review_boundary_label.setWordWrap(True)
        boundary_layout.addWidget(self.review_boundary_label)
        summary = QFrame()
        summary.setObjectName("card")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(24, 22, 24, 24)
        summary_title = QLabel("Verified project")
        summary_title.setObjectName("sectionTitle")
        self.review_summary_label = QLabel()
        self.review_summary_label.setObjectName("reviewSummary")
        self.review_summary_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.review_summary_label.setWordWrap(True)
        summary_layout.addWidget(summary_title)
        summary_layout.addWidget(self.review_summary_label)
        review_details = QWidget()
        details_layout = QVBoxLayout(review_details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addWidget(boundary)
        details_layout.addWidget(summary)

        self.pilot_atlas_start_card = QFrame()
        self.pilot_atlas_start_card.setObjectName("card")
        start_layout = QVBoxLayout(self.pilot_atlas_start_card)
        start_layout.setContentsMargins(24, 22, 24, 24)
        start_layout.setSpacing(8)
        start_title = QLabel("Atlas initialization")
        start_title.setObjectName("sectionTitle")
        self.pilot_atlas_start_combo = QComboBox()
        self.pilot_atlas_start_combo.setAccessibleName("Atlas initialization")
        self.pilot_atlas_start_combo.addItem(
            "Start from individual fits", False
        )
        self.pilot_atlas_start_combo.addItem("Direct start", True)
        self.atlas_start_buttons = AtlasStartButtons(self.pilot_atlas_start_combo)
        self.pilot_atlas_start_detail = QLabel()
        self.pilot_atlas_start_detail.setObjectName("reviewDetail")
        self.pilot_atlas_start_detail.setWordWrap(True)
        self.initial_fit_review_check = QCheckBox(
            "Pause before joint fitting if starting fits need review"
        )
        self.initial_fit_review_check.setToolTip(
            "Inspect initialized specimens for missing or extra surface before joint fitting."
        )
        self.early_atlas_review_check = QCheckBox(
            "Pause after 10 joint iterations for an optional anatomical check"
        )
        self.prepare_pilot_holdout_button = QPushButton("Prepare a held-out check")
        self.prepare_pilot_holdout_button.setObjectName("secondary")
        self.prepare_pilot_holdout_button.clicked.connect(self._prepare_pilot_holdout)
        start_layout.addWidget(start_title)
        start_layout.addWidget(self.atlas_start_buttons)
        start_options = QWidget()
        start_options_layout = QVBoxLayout(start_options)
        start_options_layout.setContentsMargins(0, 0, 0, 0)
        for widget in (
            self.pilot_atlas_start_detail,
            self.initial_fit_review_check, self.early_atlas_review_check,
            self.prepare_pilot_holdout_button,
        ):
            start_options_layout.addWidget(widget)
        start_layout.addWidget(InfoDisclosure("Initialization options", start_options))
        self.pilot_atlas_start_card.hide()
        layout.addWidget(self.pilot_atlas_start_card)
        self.pilot_atlas_start_combo.currentIndexChanged.connect(self._pilot_atlas_start_changed)
        self.initial_fit_review_check.toggled.connect(self._pilot_atlas_start_changed)
        self.early_atlas_review_check.toggled.connect(self._pilot_atlas_start_changed)

        self.atlas_stop_card = QFrame()
        self.atlas_stop_card.setObjectName("card")
        stop_layout = QVBoxLayout(self.atlas_stop_card)
        stop_layout.setContentsMargins(24, 22, 24, 24)
        stop_title = QLabel("Atlas stopping rule")
        stop_title.setObjectName("sectionTitle")
        self.atlas_stop_combo = QComboBox()
        self.atlas_stop_combo.setAccessibleName("Atlas stopping rule")
        self.atlas_stop_combo.addItem(
            "Optimizer convergence · 1e-6 (DiffeoForge default)", DIFFEOFORGE_TOLERANCE
        )
        self.atlas_stop_combo.addItem(
            "Optimizer convergence · 1e-4 (Deformetrica 4.3 default)", DEFORMETRICA_TOLERANCE
        )
        self.atlas_stop_combo.addItem(
            "Morphospace stability · with iteration limit", MORPHOSPACE_STABILITY
        )
        self.atlas_stop_combo.addItem(
            "Morphospace stability · no iteration limit",
            MORPHOSPACE_STABILITY_UNLIMITED,
        )
        self.atlas_stop_combo.addItem("Run to iteration limit", ITERATION_TARGET)
        self.atlas_stop_fields = AtlasStopFields(self.atlas_stop_combo)
        self.atlas_stop_detail = QLabel()
        self.atlas_stop_detail.setObjectName("reviewDetail")
        self.atlas_stop_detail.setWordWrap(True)
        stop_layout.addWidget(stop_title)
        stop_layout.addWidget(self.atlas_stop_fields)
        stop_layout.addWidget(InfoDisclosure("Stopping rule details", self.atlas_stop_detail))
        self.atlas_stop_card.hide()
        layout.addWidget(self.atlas_stop_card)
        self.atlas_stop_combo.currentIndexChanged.connect(self._pilot_atlas_start_changed)

        template_preview = QFrame()
        template_preview.setObjectName("card")
        template_preview_layout = QVBoxLayout(template_preview)
        template_preview_layout.setContentsMargins(24, 22, 24, 24)
        template_preview_layout.setSpacing(10)
        template_preview_title = QLabel("Native template preview")
        template_preview_title.setObjectName("sectionTitle")
        self.template_preview_status_label = QLabel(
            "The read-only wireframe preview has not been loaded."
        )
        self.template_preview_status_label.setObjectName("status")
        self.template_preview_status_label.setWordWrap(True)
        self.template_preview_canvas = MeshPreviewCanvas()
        self.template_preview_plane_combo = QComboBox()
        self.template_preview_plane_combo.setObjectName("templatePreviewPlane")
        self.template_preview_plane_combo.addItem("XY · view along Z", "xy")
        self.template_preview_plane_combo.addItem("XZ · view along Y", "xz")
        self.template_preview_plane_combo.addItem("YZ · view along X", "yz")
        self.template_preview_plane_combo.setEnabled(False)
        self.template_preview_plane_combo.currentIndexChanged.connect(
            self._update_template_preview_plane
        )
        self.template_preview_detail_label = QLabel(
            '2D projection. Use the 3D viewer for anatomical inspection.'
        )
        self.template_preview_detail_label.setObjectName("reviewDetail")
        self.template_preview_detail_label.setWordWrap(True)
        self.template_preview_detail_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.refresh_template_preview_button = QPushButton("Load template read-only")
        self.refresh_template_preview_button.setObjectName("secondary")
        self.refresh_template_preview_button.clicked.connect(self._load_template_preview)
        preview_controls = QHBoxLayout()
        preview_controls.addWidget(QLabel("Projection"))
        preview_controls.addWidget(self.template_preview_plane_combo)
        preview_controls.addStretch()
        preview_controls.addWidget(self.refresh_template_preview_button)
        template_preview_layout.addWidget(template_preview_title)
        template_preview_layout.addWidget(self.template_preview_status_label)
        template_preview_layout.addWidget(self.template_preview_canvas)
        template_preview_layout.addLayout(preview_controls)
        template_preview_layout.addWidget(self.template_preview_detail_label)
        self.template_preview_card = template_preview
        self.template_preview_card.hide()
        details_layout.addWidget(self.template_preview_card)

        details_layout.addWidget(self._build_review_card("Effective parameters", "parameterReview"))
        self.workload_card = self._build_review_card("Workload evidence", "workloadReview")
        details_layout.addWidget(self.workload_card)

        reference_readiness = QFrame()
        reference_readiness.setObjectName("card")
        reference_readiness_layout = QVBoxLayout(reference_readiness)
        reference_readiness_layout.setContentsMargins(24, 22, 24, 24)
        reference_readiness_layout.setSpacing(10)
        reference_readiness_title = QLabel("Deformetrica installation & system check")
        reference_readiness_title.setObjectName("sectionTitle")
        self.reference_readiness_status_label = QLabel(
            "The automatic Deformetrica setup check has not started."
        )
        self.reference_readiness_status_label.setObjectName("status")
        self.reference_readiness_status_label.setWordWrap(True)
        self.reference_readiness_detail_label = QLabel(
            'Checks the engine, memory and project destination.'
        )
        self.reference_readiness_detail_label.setObjectName("reviewDetail")
        self.reference_readiness_detail_label.setWordWrap(True)
        self.reference_readiness_detail_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.refresh_reference_readiness_button = QPushButton("Check setup again")
        self.refresh_reference_readiness_button.setObjectName("secondary")
        self.refresh_reference_readiness_button.clicked.connect(self._check_reference_readiness)
        reference_readiness_layout.addWidget(reference_readiness_title)
        reference_readiness_layout.addWidget(self.reference_readiness_status_label)
        reference_readiness_layout.addWidget(self.reference_readiness_detail_label)
        reference_readiness_layout.addWidget(
            self.refresh_reference_readiness_button,
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        self.reference_readiness_card = reference_readiness
        self.reference_readiness_card.hide()
        details_layout.addWidget(self.reference_readiness_card)

        reference_preparation_status = QFrame()
        reference_preparation_status.setObjectName("card")
        reference_preparation_status_layout = QVBoxLayout(reference_preparation_status)
        reference_preparation_status_layout.setContentsMargins(24, 22, 24, 24)
        reference_preparation_status_layout.setSpacing(10)
        reference_preparation_status_title = QLabel("Approval-bound preparation status")
        reference_preparation_status_title.setObjectName("sectionTitle")
        self.reference_preparation_status_label = QLabel(
            "No approval file has been checked read-only."
        )
        self.reference_preparation_status_label.setObjectName("status")
        self.reference_preparation_status_label.setWordWrap(True)
        preparation_form = QFormLayout()
        preparation_form.setHorizontalSpacing(22)
        preparation_form.setVerticalSpacing(10)
        preparation_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.reference_preparation_approval_edit = QLineEdit()
        self.reference_preparation_approval_edit.setObjectName("referencePreparationApprovalEdit")
        self.reference_preparation_approval_edit.setPlaceholderText(
            "Previously verified preparation-only approval file"
        )
        self.reference_preparation_approval_edit.textChanged.connect(
            self._reference_preparation_inputs_changed
        )
        reference_preparation_approval_button = QPushButton("Browse")
        reference_preparation_approval_button.setObjectName("secondary")
        reference_preparation_approval_button.clicked.connect(
            self._choose_reference_preparation_approval
        )
        preparation_form.addRow(
            "Approval file",
            _path_row(
                self.reference_preparation_approval_edit,
                reference_preparation_approval_button,
            ),
        )
        self.reference_preparation_hash_edit = QLineEdit()
        self.reference_preparation_hash_edit.setObjectName("referencePreparationHashEdit")
        self.reference_preparation_hash_edit.setPlaceholderText(
            "Independently recorded SHA-256 of the complete approval file"
        )
        self.reference_preparation_hash_edit.textChanged.connect(
            self._reference_preparation_inputs_changed
        )
        preparation_form.addRow(
            "Approval-SHA-256",
            self.reference_preparation_hash_edit,
        )
        self.reference_preparation_detail_label = QLabel(
            "This view checks only the exact approved destination and explicitly named "
            "private stages. It follows no links and changes nothing."
        )
        self.reference_preparation_detail_label.setObjectName("reviewDetail")
        self.reference_preparation_detail_label.setWordWrap(True)
        self.reference_preparation_detail_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.refresh_reference_preparation_status_button = QPushButton(
            "Check preparation status read-only"
        )
        self.refresh_reference_preparation_status_button.setObjectName("secondary")
        self.refresh_reference_preparation_status_button.clicked.connect(
            self._check_reference_preparation_status
        )
        self.reference_preparation_export_label = QLabel(
            "Export is available only after a successful check. The complete report contains "
            "absolute paths and file names and must be treated as private provenance."
        )
        self.reference_preparation_export_label.setObjectName("hint")
        self.reference_preparation_export_label.setWordWrap(True)
        self.reference_preparation_export_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.export_reference_preparation_status_button = QPushButton(
            "Export verified status as a new JSON file"
        )
        self.export_reference_preparation_status_button.setObjectName("secondary")
        self.export_reference_preparation_status_button.clicked.connect(
            self._export_reference_preparation_status
        )
        reference_preparation_status_layout.addWidget(reference_preparation_status_title)
        reference_preparation_status_layout.addWidget(self.reference_preparation_status_label)
        reference_preparation_status_layout.addLayout(preparation_form)
        reference_preparation_status_layout.addWidget(self.reference_preparation_detail_label)
        reference_preparation_status_layout.addWidget(
            self.refresh_reference_preparation_status_button,
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        reference_preparation_status_layout.addWidget(self.reference_preparation_export_label)
        reference_preparation_status_layout.addWidget(
            self.export_reference_preparation_status_button,
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        self.reference_preparation_status_card = reference_preparation_status
        self.reference_preparation_status_card.hide()
        details_layout.addWidget(self.reference_preparation_status_card)

        warnings = QFrame()
        warnings.setObjectName("card")
        warnings_layout = QVBoxLayout(warnings)
        warnings_layout.setContentsMargins(24, 22, 24, 24)
        warnings_title = QLabel("Review notices")
        warnings_title.setObjectName("sectionTitle")
        self.review_warnings_label = QLabel()
        self.review_warnings_label.setObjectName("reviewWarnings")
        self.review_warnings_label.setWordWrap(True)
        self.review_warnings_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        warnings_layout.addWidget(warnings_title)
        warnings_layout.addWidget(self.review_warnings_label)
        self.review_details_disclosure = InfoDisclosure(
            "Effective model parameters", review_details
        )
        details_layout.addWidget(warnings)
        layout.addWidget(self.review_details_disclosure)
        self.review_blockers_label = QLabel()
        self.review_blockers_label.setWordWrap(True)
        self.review_blockers_label.setObjectName("statusError")
        self.review_blockers_label.hide()
        layout.addWidget(self.review_blockers_label)
        layout.addStretch()
        scroll.setWidget(container)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(28, 14, 28, 14)
        footer_layout.setSpacing(12)
        back = QPushButton("Back to parameter setting")
        back.setObjectName("secondary")
        back.clicked.connect(lambda: self._navigate_to_step(1))
        footer_layout.addWidget(back)
        self.open_review_report_button = QPushButton("Open review report")
        self.open_review_report_button.setObjectName("secondary")
        self.open_review_report_button.clicked.connect(self._open_review_report)
        footer_layout.addWidget(self.open_review_report_button)
        footer_layout.addStretch()
        self.show_run_button = QPushButton("Atlas execution continues in Step 4")
        self.show_run_button.setObjectName("primary")
        self.show_run_button.clicked.connect(self._show_run_page)
        self.show_run_button.setEnabled(False)
        footer_layout.addWidget(self.show_run_button)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        page_layout.addWidget(scroll, 1)
        page_layout.addWidget(footer)
        return page

    def _build_run_content(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(15)

        self.run_title_label = QLabel("Compute atlas")
        self.run_title_label.setObjectName("title")
        self.run_mode_label = QLabel()
        self.run_mode_label.setObjectName("sectionTitle")
        self.run_subtitle_label = QLabel(
            "Run the exact reviewed configuration in a separate process and observe real "
            "workflow events."
        )
        self.run_subtitle_label.setObjectName("subtitle")
        self.run_subtitle_label.setWordWrap(True)
        run_heading = QHBoxLayout()
        run_heading.addWidget(self.run_title_label)
        self.run_activity_indicator = QLabel("Running")
        self.run_activity_indicator.setObjectName("runActivity")
        self.run_activity_indicator.hide()
        run_heading.addWidget(self.run_activity_indicator)
        run_heading.addStretch()
        layout.addLayout(run_heading)

        boundary = QFrame()
        boundary.setObjectName("boundary")
        boundary_layout = QHBoxLayout(boundary)
        boundary_layout.setContentsMargins(13, 9, 13, 9)
        self.run_boundary_label = QLabel(
            "Experimental Modern route. Runtime, peak RAM, and percentage progress are "
            "not estimated. Cancellation acts only at designated safe points and runs are "
            "not currently resumable."
        )
        self.run_boundary_label.setObjectName("boundaryText")
        self.run_boundary_label.setWordWrap(True)
        boundary_layout.addWidget(self.run_boundary_label)

        self.execution_location_card = QFrame()
        self.execution_location_card.setObjectName("card")
        execution_location_layout = QVBoxLayout(self.execution_location_card)
        execution_location_layout.setContentsMargins(24, 22, 24, 24)
        execution_location_layout.setSpacing(10)
        execution_location_title = QLabel("Execution location")
        execution_location_title.setObjectName("sectionTitle")
        self.execution_location_combo = QComboBox()
        self.execution_location_combo.addItem("This computer", "local")
        self.execution_location_combo.addItem("Private DiffeoForge server", "remote")
        self.execution_location_combo.currentIndexChanged.connect(self._execution_location_changed)
        execution_location_layout.addWidget(execution_location_title)
        execution_location_layout.addWidget(self.execution_location_combo)

        self.remote_execution_controls = QWidget()
        remote_form = QFormLayout(self.remote_execution_controls)
        remote_form.setContentsMargins(0, 6, 0, 0)
        remote_form.setSpacing(9)
        self.remote_server_edit = QLineEdit()
        self.remote_server_edit.setPlaceholderText("https://atlas.example.edu:8787")
        self.remote_server_edit.textChanged.connect(self._sync_ready_state)
        remote_form.addRow("Server URL", self.remote_server_edit)
        self.remote_token_edit = QLineEdit()
        self.remote_token_edit.setPlaceholderText("Private bearer-token file")
        self.remote_token_edit.textChanged.connect(self._sync_ready_state)
        remote_token_button = QPushButton("Browse")
        remote_token_button.setObjectName("secondary")
        remote_token_button.clicked.connect(self._choose_remote_token)
        remote_form.addRow("Token file", _path_row(self.remote_token_edit, remote_token_button))
        self.remote_ca_edit = QLineEdit()
        self.remote_ca_edit.setPlaceholderText("Optional private CA PEM file")
        self.remote_ca_edit.textChanged.connect(self._sync_ready_state)
        remote_ca_button = QPushButton("Browse")
        remote_ca_button.setObjectName("secondary")
        remote_ca_button.clicked.connect(self._choose_remote_ca)
        remote_form.addRow("TLS CA file", _path_row(self.remote_ca_edit, remote_ca_button))
        self.remote_session_edit = QLineEdit()
        self.remote_session_edit.setPlaceholderText(
            "Optional existing DiffeoForge remote-session folder"
        )
        self.remote_session_edit.textChanged.connect(self._sync_ready_state)
        remote_session_button = QPushButton("Browse")
        remote_session_button.setObjectName("secondary")
        remote_session_button.clicked.connect(self._choose_remote_session)
        remote_form.addRow(
            "Reconnect session",
            _path_row(self.remote_session_edit, remote_session_button),
        )
        self.remote_upload_authorization = QCheckBox(
            "I authorize uploading the packaged raw meshes and specimen filenames "
            "to this exact private server."
        )
        self.remote_upload_authorization.toggled.connect(self._sync_ready_state)
        remote_form.addRow("", self.remote_upload_authorization)
        self.remote_execution_hint = QLabel(
            "The token is read from the selected file and is never copied into the project "
            "or remote-session folder. Closing this app does not implicitly cancel a server job."
        )
        self.remote_execution_hint.setObjectName("reviewDetail")
        self.remote_execution_hint.setWordWrap(True)
        remote_form.addRow("", self.remote_execution_hint)
        execution_location_layout.addWidget(self.remote_execution_controls)
        self.remote_execution_controls.hide()
        layout.addWidget(self.execution_location_card)

        self.run_technical_toggle = QPushButton("+ Technical details")
        self.run_technical_toggle.setObjectName("secondary")
        self.run_technical_toggle.setCheckable(True)
        self.run_technical_toggle.setAccessibleDescription(
            "Show configuration hashes, destination binding, and runtime installation details."
        )
        self.run_technical_toggle.toggled.connect(self._set_run_technical_details_expanded)
        self.run_technical_details = QWidget()
        run_technical_layout = QVBoxLayout(self.run_technical_details)
        run_technical_layout.setContentsMargins(0, 0, 0, 0)
        run_technical_layout.setSpacing(12)
        run_technical_layout.addWidget(self.run_mode_label)
        run_technical_layout.addWidget(self.run_subtitle_label)
        run_technical_layout.addWidget(boundary)

        summary = QFrame()
        summary.setObjectName("card")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(24, 22, 24, 24)
        summary_title = QLabel("Bound execution")
        summary_title.setObjectName("sectionTitle")
        self.run_summary_label = QLabel()
        self.run_summary_label.setWordWrap(True)
        self.run_summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        summary_layout.addWidget(summary_title)
        summary_layout.addWidget(self.run_summary_label)
        run_technical_layout.addWidget(summary)

        readiness = QFrame()
        readiness.setObjectName("card")
        readiness_layout = QVBoxLayout(readiness)
        readiness_layout.setContentsMargins(24, 22, 24, 24)
        readiness_layout.setSpacing(10)
        readiness_title = QLabel("Storage and recovery")
        readiness_title.setObjectName("sectionTitle")
        self.run_readiness_status_label = QLabel("Destination status has not been checked.")
        self.run_readiness_status_label.setObjectName("status")
        self.run_readiness_status_label.setWordWrap(True)
        self.run_readiness_detail_label = QLabel(
            "This check is read-only and deletes, renames, publishes, and starts nothing."
        )
        self.run_readiness_detail_label.setObjectName("reviewDetail")
        self.run_readiness_detail_label.setWordWrap(True)
        self.run_readiness_detail_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.refresh_run_readiness_button = QPushButton("Check destination status again")
        self.refresh_run_readiness_button.setObjectName("secondary")
        self.refresh_run_readiness_button.clicked.connect(self._refresh_run_readiness)
        readiness_layout.addWidget(readiness_title)
        readiness_layout.addWidget(self.run_readiness_status_label)
        readiness_layout.addWidget(self.run_readiness_detail_label)
        readiness_layout.addWidget(self.refresh_run_readiness_button, 0, Qt.AlignmentFlag.AlignLeft)
        run_technical_layout.addWidget(readiness)
        self.run_technical_details.hide()

        progress = QFrame()
        progress.setObjectName("card")
        progress_layout = QVBoxLayout(progress)
        progress_layout.setContentsMargins(24, 22, 24, 24)
        progress_layout.setSpacing(10)
        progress_title = QLabel("Run progress")
        progress_title.setObjectName("sectionTitle")
        self.run_state_label = QLabel("Ready; no worker has started.")
        self.run_state_label.setObjectName("status")
        self.run_state_label.setWordWrap(True)
        self.run_stage_label = QLabel("Atlas ready to start")
        self.run_stage_label.setObjectName("reviewValue")
        self.run_stage_label.setWordWrap(True)
        self.run_progress_bar = QProgressBar()
        self.run_progress_bar.setRange(0, 7)
        self.run_progress_bar.setValue(0)
        self.run_progress_bar.setFormat("Completed stages: %v of %m")
        self.run_optimizer_label = QLabel("No optimization decision yet.")
        self.run_optimizer_label.setObjectName("reviewDetail")
        self.run_optimizer_label.setWordWrap(True)
        self.run_event_log = QPlainTextEdit()
        self.run_event_log.setObjectName("workerEventLog")
        self.run_event_log.setReadOnly(True)
        self.run_event_log.setMaximumBlockCount(500)
        self.run_event_log.setMaximumHeight(220)
        progress_layout.addWidget(progress_title)
        progress_layout.addWidget(self.run_progress_bar)
        self.run_live_optimizer_plot = LiveOptimizerPlot(run_metrics=True)
        self.run_live_optimizer_plot.hide()
        progress_layout.addWidget(self.run_live_optimizer_plot)
        self.run_stop_rule_label = QLabel()
        self.run_stop_rule_label.setTextFormat(Qt.TextFormat.PlainText)
        self.run_stop_rule_label.setWordWrap(True)
        self.run_stop_rule_label.hide()
        progress_layout.addWidget(self.run_stop_rule_label)
        self.run_stability_windows = MorphospaceWindows()
        progress_layout.addWidget(self.run_stability_windows)
        progress_layout.addWidget(self.run_optimizer_label)
        progress_layout.addWidget(InfoDisclosure("Event log", self.run_event_log))
        layout.addWidget(progress)
        layout.addWidget(self.run_technical_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.run_technical_details)

        self.run_result_card = QFrame()
        self.run_result_card.setObjectName("card")
        result_layout = QVBoxLayout(self.run_result_card)
        result_layout.setContentsMargins(24, 22, 24, 24)
        result_title = QLabel("Verified result")
        result_title.setObjectName("sectionTitle")
        self.run_result_label = QLabel()
        self.run_result_label.setWordWrap(True)
        self.run_result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.open_run_result_button = QPushButton("Open result folder")
        self.open_run_result_button.setObjectName("secondary")
        self.open_run_result_button.clicked.connect(self._open_run_result)
        self.delete_remote_server_copy_button = QPushButton("Delete server copy")
        self.delete_remote_server_copy_button.setObjectName("danger")
        self.delete_remote_server_copy_button.clicked.connect(self._delete_remote_server_copy)
        self.delete_remote_server_copy_button.hide()
        result_button_row = QHBoxLayout()
        result_button_row.addWidget(self.open_run_result_button)
        self.run_more_iterations_button = QPushButton("Continue +300 iterations")
        self.run_more_iterations_button.clicked.connect(self._prepare_iteration_extension)
        self.run_more_iterations_button.hide()
        result_button_row.addWidget(self.run_more_iterations_button)
        self.review_early_atlas_button = QPushButton("Review early atlas check")
        self.review_early_atlas_button.setObjectName("primary")
        self.review_early_atlas_button.clicked.connect(self._open_early_atlas_check)
        self.review_early_atlas_button.hide()
        result_button_row.addWidget(self.review_early_atlas_button)
        result_button_row.addWidget(self.delete_remote_server_copy_button)
        result_button_row.addStretch()
        result_layout.addWidget(result_title)
        result_layout.addWidget(self.run_result_label)
        result_layout.addLayout(result_button_row)
        self.run_checkpoint_button = self._build_checkpoint_button()
        result_layout.addWidget(self.run_checkpoint_button)
        self.run_result_card.hide()
        layout.addWidget(self.run_result_card)
        layout.addStretch()
        scroll.setWidget(container)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(28, 14, 28, 14)
        footer_layout.setSpacing(12)
        self.run_back_button = QPushButton("Back to parameter review")
        self.run_back_button.setObjectName("secondary")
        self.run_back_button.clicked.connect(self._show_review_page)
        self.cancel_atlas_button = QPushButton("Cancel safely")
        self.cancel_atlas_button.setObjectName("danger")
        self.cancel_atlas_button.clicked.connect(self._cancel_atlas)
        self.cancel_atlas_button.setEnabled(False)
        self.start_atlas_button = QPushButton("Start reviewed Modern atlas")
        self.start_atlas_button.setObjectName("primary")
        self.start_atlas_button.clicked.connect(self._run_primary_action)
        self.start_atlas_button.setEnabled(False)
        footer_layout.addWidget(self.run_back_button)
        footer_layout.addStretch()
        footer_layout.addWidget(self.cancel_atlas_button)
        footer_layout.addWidget(self.start_atlas_button)

        current_activity = QFrame()
        current_activity.setObjectName("footer")
        activity_layout = QVBoxLayout(current_activity)
        activity_layout.setContentsMargins(28, 8, 28, 0)
        activity_layout.setSpacing(3)
        activity_layout.addWidget(self.run_stage_label)
        activity_layout.addWidget(self.run_state_label)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        page_layout.addWidget(scroll, 1)
        page_layout.addWidget(current_activity)
        page_layout.addWidget(footer)
        return page

    def _build_results_content(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(52, 40, 52, 24)
        layout.setSpacing(15)

        self.results_page_title = QLabel("Results & PCA")
        self.results_page_title.setObjectName("title")
        layout.addWidget(self.results_page_title)

        boundary = QFrame()
        boundary.setObjectName("boundary")
        boundary_layout = QHBoxLayout(boundary)
        boundary_layout.setContentsMargins(13, 9, 13, 9)
        self.result_boundary_label = QLabel("Technical verification is not scientific validation.")
        self.result_boundary_label.setObjectName("boundaryText")
        self.result_boundary_label.setWordWrap(True)
        self.result_boundary_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        boundary_layout.addWidget(self.result_boundary_label)
        layout.addWidget(boundary)
        self.result_qc_warning_label = QLabel()
        self.result_qc_warning_label.setObjectName("statusWarning")
        self.result_qc_warning_label.setWordWrap(True)
        self.result_qc_warning_label.hide()
        layout.addWidget(self.result_qc_warning_label)
        from diffeoforge.desktop.results_explorer import ResultsExplorer

        self.results_explorer = ResultsExplorer()
        self.results_explorer.inspect_requested.connect(self._open_pca_specimen_comparison)
        self.pca_workflow_details = self.results_explorer.details
        self._workflow_detail_widgets[5] = self.pca_workflow_details
        layout.addWidget(self.results_explorer, 1)

        summary = QFrame()
        summary.setObjectName("card")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(24, 22, 24, 24)
        summary_title = QLabel('Result details')
        summary_title.setObjectName("sectionTitle")
        self.result_summary_label = QLabel()
        self.result_summary_label.setWordWrap(True)
        self.result_summary_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        summary_layout.addWidget(summary_title)
        self.result_completion_label = QLabel("Awaiting a verified result snapshot.")
        self.result_completion_label.setObjectName("status")
        self.result_completion_label.setWordWrap(True)
        summary_layout.addWidget(self.result_completion_label)
        summary_layout.addWidget(InfoDisclosure("Provenance", self.result_summary_label))
        layout.addWidget(summary)

        atlas_viewer = QFrame()
        atlas_viewer.setObjectName("card")
        atlas_viewer_layout = QVBoxLayout(atlas_viewer)
        atlas_viewer_layout.setContentsMargins(24, 22, 24, 24)
        atlas_viewer_layout.setSpacing(12)
        atlas_mesh_group_controls = QHBoxLayout()
        atlas_mesh_group_controls.setSpacing(10)
        atlas_mesh_group_controls.addWidget(QLabel("Content"))
        self.result_atlas_mesh_group_combo = QComboBox()
        self.result_atlas_mesh_group_combo.setObjectName("resultAtlasMeshGroupCombo")
        self.result_atlas_mesh_group_combo.addItem(
            "Template & PCA end forms",
            "summary",
        )
        self.result_atlas_mesh_group_combo.addItem(
            "All specimen meshes",
            "specimens",
        )
        self.result_atlas_mesh_group_combo.currentIndexChanged.connect(
            self._populate_selected_atlas_mesh_group
        )
        atlas_mesh_group_controls.addWidget(self.result_atlas_mesh_group_combo, 1)
        atlas_mesh_controls = QHBoxLayout()
        atlas_mesh_controls.setSpacing(10)
        atlas_mesh_controls.addWidget(QLabel("Surface"))
        self.result_atlas_mesh_combo = QComboBox()
        self.result_atlas_mesh_combo.setObjectName("resultAtlasMeshCombo")
        self.result_atlas_mesh_combo.currentIndexChanged.connect(self._load_selected_atlas_mesh)
        atlas_mesh_controls.addWidget(self.result_atlas_mesh_combo, 1)
        self.result_atlas_mesh_counter_label = QLabel("0 meshes")
        self.result_atlas_mesh_counter_label.setObjectName("hint")
        atlas_mesh_controls.addWidget(self.result_atlas_mesh_counter_label)
        self.result_next_specimen_button = QPushButton("Show next specimen →")
        self.result_next_specimen_button.setObjectName("secondary")
        self.result_next_specimen_button.setToolTip(
            "Show the next mesh in the displayed list without recording a QC decision. "
            "Choose All specimen meshes and clear the search to inspect the full cohort."
        )
        self.result_next_specimen_button.clicked.connect(self._show_next_registration_specimen)
        self.result_next_specimen_button.hide()
        atlas_mesh_search_controls = QHBoxLayout()
        atlas_mesh_search_controls.setSpacing(10)
        self.result_atlas_mesh_search_label = QLabel("Find specimen")
        self.result_atlas_mesh_search_edit = QLineEdit()
        self.result_atlas_mesh_search_edit.setObjectName("resultAtlasMeshSearchEdit")
        self.result_atlas_mesh_search_edit.setPlaceholderText(
            "Type part of a specimen name or number"
        )
        self.result_atlas_mesh_search_edit.textChanged.connect(
            self._populate_selected_atlas_mesh_group
        )
        atlas_mesh_search_controls.addWidget(self.result_atlas_mesh_search_label)
        atlas_mesh_search_controls.addWidget(self.result_atlas_mesh_search_edit, 1)
        self.result_atlas_mesh_search_label.hide()
        self.result_atlas_mesh_search_edit.hide()
        atlas_view_controls = QHBoxLayout()
        atlas_view_controls.setSpacing(10)
        atlas_view_controls.addWidget(QLabel("View"))
        self.result_atlas_view_combo = QComboBox()
        self.result_atlas_view_combo.setObjectName("resultAtlasViewCombo")
        for label, value in (
            ("Three-quarter", "three-quarter"),
            ("Front", "front"),
            ("Back", "back"),
            ("Left", "left"),
            ("Right", "right"),
            ("Top", "top"),
            ("Bottom", "bottom"),
        ):
            self.result_atlas_view_combo.addItem(label, value)
        self.result_atlas_view_combo.currentIndexChanged.connect(self._set_atlas_view_preset)
        atlas_view_controls.addWidget(self.result_atlas_view_combo)
        reset_atlas_view_button = QPushButton("Reset view")
        reset_atlas_view_button.setObjectName("secondary")
        reset_atlas_view_button.clicked.connect(self._reset_atlas_view)
        atlas_view_controls.addWidget(reset_atlas_view_button)
        self.result_retention_button = QPushButton("Trace approved anatomy")
        self.result_retention_button.setObjectName("secondary")
        self.result_retention_button.clicked.connect(self._open_atlas_retention)
        self.result_retention_button.hide()
        atlas_view_controls.addWidget(self.result_retention_button)
        atlas_view_controls.addStretch()
        self.result_atlas_status_label = QLabel("Awaiting a verified atlas or reconstruction.")
        self.result_atlas_status_label.setObjectName("status")
        self.result_atlas_status_label.setWordWrap(True)
        overlay_controls = QHBoxLayout()
        self.result_show_original_check = QCheckBox("Original (orange)")
        self.result_show_original_check.setChecked(True)
        self.result_show_reconstruction_check = QCheckBox("Reconstruction (blue)")
        self.result_show_reconstruction_check.setChecked(True)
        self.result_show_original_check.toggled.connect(self._set_registration_qc_original_visible)
        self.result_show_reconstruction_check.toggled.connect(
            self._set_registration_qc_reconstruction_visible
        )
        overlay_controls.addWidget(self.result_show_original_check)
        overlay_controls.addWidget(self.result_show_reconstruction_check)
        overlay_controls.addStretch()
        self.result_show_original_check.hide()
        self.result_show_reconstruction_check.hide()
        decision_controls = QHBoxLayout()
        decision_controls.addWidget(QLabel("Decision"))
        self.result_qc_pass_button = QPushButton("Plausible")
        self.result_qc_uncertain_button = QPushButton("Uncertain")
        self.result_qc_fail_button = QPushButton("Implausible")
        for button, decision in (
            (self.result_qc_pass_button, "pass"),
            (self.result_qc_uncertain_button, "uncertain"),
            (self.result_qc_fail_button, "fail"),
        ):
            button.setObjectName("secondary")
            button.clicked.connect(
                lambda _checked=False, value=decision: self._record_registration_qc_decision(value)
            )
            button.hide()
            decision_controls.addWidget(button)
        self.result_qc_export_button = QPushButton("Export QC status")
        self.result_qc_export_button.setObjectName("secondary")
        self.result_qc_export_button.clicked.connect(self._export_registration_qc_status)
        self.result_qc_export_button.hide()
        self.result_qc_recalibrate_button = QPushButton("Recalibrate QC concerns")
        self.result_qc_recalibrate_button.setObjectName("secondary")
        self.result_qc_recalibrate_button.setToolTip(
            "Prepare a separate pilot with all Uncertain/Implausible cases and controls. "
            "The current atlas and PCA remain unchanged."
        )
        self.result_qc_recalibrate_button.clicked.connect(self._prepare_qc_recalibration)
        self.result_qc_recalibrate_button.hide()
        self.result_qc_finalize_button = QPushButton("Finish review && view results")
        self.result_qc_finalize_button.setObjectName("primary")
        self.result_qc_finalize_button.clicked.connect(self._finalize_registration_qc_review)
        self.result_qc_finalize_button.hide()
        decision_controls.addStretch()
        self.result_qc_inspected_check = QCheckBox(
            "I visually inspected both meshes for this specimen"
        )
        self.result_qc_inspected_check.setObjectName("registrationVisualInspectionCheck")
        self.result_qc_inspected_check.toggled.connect(self._sync_visual_decision_controls)
        self.result_qc_decision_hint = QLabel()
        self.result_qc_decision_hint.setWordWrap(True)
        self.result_qc_decision_hint.setObjectName("status")
        # Keep render-ready feedback from resizing the canvas and invalidating its frame.
        self.result_qc_decision_hint.setFixedHeight(
            3 * self.result_qc_decision_hint.fontMetrics().lineSpacing()
        )
        self.result_qc_summary_label = QLabel("QC review has not started.")
        self.result_qc_summary_label.setObjectName("status")
        self.result_qc_summary_label.setWordWrap(True)
        self.result_qc_summary_label.hide()
        self.result_qc_last_action_label = QLabel(
            "No registration-QC decision has been saved in this session."
        )
        self.result_qc_last_action_label.setObjectName("status")
        self.result_qc_last_action_label.setWordWrap(True)
        self.result_qc_last_action_label.hide()
        self.result_atlas_canvas = InteractiveMeshCanvas3D()
        self.result_atlas_canvas.setObjectName("resultAtlasViewer3D")
        self.result_atlas_canvas.setAccessibleName(
            "Interactive verified atlas and registration quality-control viewer"
        )
        self.result_atlas_canvas.set_picking_enabled(False)
        self.result_atlas_canvas.setMinimumHeight(440)
        self.result_atlas_canvas.hide()
        self.result_registration_qc_canvas = CalibrationComparisonCanvas3D()
        self.result_registration_qc_canvas.fullResolutionReadyChanged.connect(
            self._sync_visual_decision_controls
        )
        self.result_registration_qc_canvas.setObjectName("resultRegistrationQcViewer3D")
        self.result_registration_qc_canvas.setAccessibleName(
            "Original and reconstruction overlay ranked by registration residual"
        )
        self.result_registration_qc_canvas.setMinimumHeight(440)
        self.result_registration_qc_canvas.hide()
        self.result_registration_surface_review = RegistrationSurfaceReview(
            self.result_registration_qc_canvas,
            lambda: (self._result_review, self._loaded_qc_subject),
        )
        self.qc_workflow_details = QWidget()
        self._workflow_detail_widgets[4] = self.qc_workflow_details
        qc_details = QVBoxLayout(self.qc_workflow_details)
        qc_details.setContentsMargins(0, 0, 0, 0)
        qc_details.addLayout(atlas_mesh_group_controls)
        qc_details.addLayout(atlas_mesh_search_controls)
        qc_details.addWidget(self.result_qc_summary_label)
        qc_details.addWidget(self.result_qc_export_button)
        qc_details.addWidget(self.result_qc_recalibrate_button)
        atlas_mesh_controls.addWidget(self.result_next_specimen_button)
        atlas_viewer_layout.addLayout(atlas_mesh_controls)
        for combo in (self.result_atlas_mesh_group_combo, self.result_atlas_mesh_combo):
            combo.setMinimumContentsLength(10)
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
        atlas_viewer_layout.addWidget(self.result_atlas_canvas, 1)
        atlas_viewer_layout.addWidget(self.result_registration_qc_canvas, 1)
        atlas_viewer_layout.addLayout(overlay_controls)
        atlas_viewer_layout.addLayout(atlas_view_controls)
        atlas_viewer_layout.addWidget(self.result_registration_surface_review)
        atlas_viewer_layout.addWidget(self.result_atlas_status_label)
        atlas_viewer_layout.addWidget(self.result_qc_decision_hint)
        atlas_viewer_layout.addWidget(self.result_qc_inspected_check)
        atlas_viewer_layout.addLayout(decision_controls)
        atlas_viewer_layout.addWidget(self.result_qc_last_action_label)
        self._registration_viewer_card = atlas_viewer
        open_mesh_review = QPushButton("Open 3D atlas / visual quality review (Step 5)")
        open_mesh_review.setObjectName("secondary")
        open_mesh_review.clicked.connect(lambda: self._navigate_to_step(4))
        layout.addWidget(open_mesh_review)

        overview_card, self.result_overview_layout = self._build_result_items_card(
            "Atlas and dataset", "resultOverview"
        )
        optimization_card, self.result_optimization_layout = self._build_result_items_card(
            "Optimization", "resultOptimization"
        )
        pca_card, self.result_pca_layout = self._build_result_items_card("PCA", "resultPca")
        self.result_pca_title = pca_card.layout().itemAt(0).widget()
        quality_card, self.result_quality_layout = self._build_result_items_card(
            "Verification and quality evidence", "resultQuality"
        )
        layout.addWidget(overview_card)
        layout.addWidget(optimization_card)

        convergence_plot_card = QFrame()
        convergence_plot_card.setObjectName("card")
        convergence_plot_layout = QVBoxLayout(convergence_plot_card)
        convergence_plot_layout.setContentsMargins(24, 22, 24, 24)
        convergence_plot_layout.setSpacing(14)
        convergence_plot_title = QLabel("Optimizer convergence")
        convergence_plot_title.setObjectName("sectionTitle")
        self.result_optimizer_convergence_hint = QLabel(
            "The upper panel shows committed objective components; the lower panel shows "
            "block-gradient norms against the configured tolerance. A completed curve is "
            "not automatically a converged curve."
        )
        self.result_optimizer_convergence_hint.setObjectName("hint")
        self.result_optimizer_convergence_hint.setWordWrap(True)
        (
            convergence_panel,
            self.result_optimizer_convergence_plot,
            self.result_optimizer_convergence_plot_status,
        ) = self._build_result_plot_panel(
            "Objective and block gradients",
            "resultOptimizerConvergencePlot",
            "Awaiting a verified optimizer-convergence plot.",
        )
        convergence_plot_layout.addWidget(convergence_plot_title)
        convergence_plot_layout.addWidget(self.result_optimizer_convergence_hint)
        convergence_plot_layout.addWidget(convergence_panel)
        self.result_more_iterations_button = QPushButton("Continue +300 iterations")
        self.result_more_iterations_button.clicked.connect(self._prepare_iteration_extension)
        self.result_more_iterations_button.hide()
        convergence_plot_layout.addWidget(self.result_more_iterations_button)
        self.result_checkpoint_button = self._build_checkpoint_button()
        convergence_plot_layout.addWidget(self.result_checkpoint_button)
        layout.addWidget(convergence_plot_card)
        layout.addWidget(pca_card)

        pca_plots = QFrame()
        pca_plots.setObjectName("card")
        pca_plots_layout = QVBoxLayout(pca_plots)
        pca_plots_layout.setContentsMargins(24, 22, 24, 24)
        pca_plots_layout.setSpacing(14)
        self.result_pca_plots_title = QLabel("Shape-space plots")
        self.result_pca_plots_title.setObjectName("sectionTitle")
        pca_plots_hint = QLabel(
            "All views are loaded directly from independently verified, script-free SVG "
            "artifacts. Hover over a score point to see its specimen name and PC values. "
            "Axis labels report explained variance; PCA signs remain conventional."
        )
        pca_plots_hint.setObjectName("hint")
        pca_plots_hint.setWordWrap(True)
        (
            scree_panel,
            self.result_pca_scree_plot,
            self.result_pca_scree_plot_status,
        ) = self._build_result_plot_panel(
            "Explained variance", "resultPcaScreePlot", "Awaiting a verified scree plot."
        )
        (
            pc1_pc2_panel,
            self.result_pc1_pc2_plot,
            self.result_pc1_pc2_plot_status,
        ) = self._build_result_plot_panel(
            "PC1 vs PC2", "resultPc1Pc2Plot", "Awaiting a verified PCA plot."
        )
        (
            pc2_pc3_panel,
            self.result_pc2_pc3_plot,
            self.result_pc2_pc3_plot_status,
        ) = self._build_result_plot_panel(
            "PC2 vs PC3", "resultPc2Pc3Plot", "Awaiting a verified PCA plot."
        )
        self.result_pca_scree_title = scree_panel.layout().itemAt(0).widget()
        self.result_pc1_pc2_title = pc1_pc2_panel.layout().itemAt(0).widget()
        self.result_pc2_pc3_title = pc2_pc3_panel.layout().itemAt(0).widget()
        self.result_pca_method_disclosure = InfoDisclosure(
            "Which shape-space method is this?",
            (
                "The exact verified method will be shown after a result is loaded. An "
                "LDDMM deformation kernel used as a tangent-space metric is not the same "
                "thing as nonlinear generic RBF KernelPCA."
            ),
            parent=pca_plots,
        )
        pca_plots_layout.addWidget(self.result_pca_plots_title)
        pca_plots_layout.addWidget(pca_plots_hint)
        pca_plots_layout.addWidget(self.result_pca_method_disclosure)
        self.result_pca_short_help = QLabel()
        self.result_pca_short_help.setWordWrap(True)
        pca_plots_layout.addWidget(self.result_pca_short_help)
        self.export_r_results_button = QPushButton("Export data for R / geomorph")
        self.export_r_results_button.setObjectName("secondary")
        self.export_r_results_button.clicked.connect(self._open_r_export)
        pca_plots_layout.addWidget(self.export_r_results_button, 0, Qt.AlignmentFlag.AlignLeft)
        pca_plots_layout.addWidget(scree_panel)
        pca_plots_layout.addWidget(pc1_pc2_panel)
        pca_plots_layout.addWidget(pc2_pc3_panel)
        layout.addWidget(pca_plots)

        self.shape_space_comparison_card = QFrame()
        self.shape_space_comparison_card.setObjectName("card")
        shape_space_layout = QVBoxLayout(self.shape_space_comparison_card)
        shape_space_layout.setContentsMargins(24, 22, 24, 24)
        shape_space_layout.setSpacing(10)
        shape_space_title = QLabel("Shape-space method comparison")
        shape_space_title.setObjectName("sectionTitle")
        shape_space_summary = QLabel(
            "Compare PCA with alternative shape-space views using the completed atlas. "
            "Choose methods below; no atlas rerun."
        )
        shape_space_summary.setWordWrap(True)
        self.shape_space_comparison_status_label = QLabel(
            "Load a completed Deformetrica result to compare shape-space methods."
        )
        self.shape_space_comparison_status_label.setObjectName("status")
        self.shape_space_comparison_status_label.setWordWrap(True)
        self.create_shape_space_comparison_button = QPushButton("Compare shape-space methods")
        self.create_shape_space_comparison_button.setObjectName("primary")
        self.create_shape_space_comparison_button.clicked.connect(
            self._start_shape_space_comparison
        )
        self.create_shape_space_comparison_button.setEnabled(False)
        self.cancel_shape_space_comparison_button = QPushButton("Cancel comparison")
        self.cancel_shape_space_comparison_button.setObjectName("secondary")
        self.cancel_shape_space_comparison_button.clicked.connect(
            self._cancel_shape_space_comparison
        )
        self.cancel_shape_space_comparison_button.hide()
        self.open_shape_space_pdf_button = QPushButton("Open PDF report")
        self.open_shape_space_pdf_button.setObjectName("secondary")
        self.open_shape_space_pdf_button.clicked.connect(self._open_shape_space_pdf_report)
        self.open_shape_space_pdf_button.hide()
        self.open_shape_space_html_button = QPushButton("Open HTML evidence")
        self.open_shape_space_html_button.setObjectName("secondary")
        self.open_shape_space_html_button.clicked.connect(self._open_shape_space_html_report)
        self.open_shape_space_html_button.hide()
        self.shape_space_comparison_progress = QProgressBar()
        self.shape_space_comparison_progress.setObjectName("shapeSpaceComparisonProgress")
        self.shape_space_comparison_progress.setRange(0, 1)
        self.shape_space_comparison_progress.setValue(0)
        self.shape_space_comparison_progress.setFormat("No comparison running")
        shape_space_layout.addWidget(shape_space_title)
        shape_space_layout.addWidget(shape_space_summary)
        shape_space_layout.addWidget(
            InfoDisclosure(
                "How DiffeoForge uses this evidence",
                (

                        'Tangent-metric PCA describes the fitted deformation model. PCoA is an '
                        'independent distance check. RBF, Isomap and diffusion maps are '
                        'exploratory and use different variance definitions.'

                ),
                parent=self.shape_space_comparison_card,
            )
        )
        shape_space_layout.addWidget(self.shape_space_comparison_status_label)
        self.shape_space_comparison_details = QLabel()
        self.shape_space_comparison_details.setWordWrap(True)
        self.shape_space_comparison_disclosure = InfoDisclosure(
            "Numerical method-check details", self.shape_space_comparison_details
        )
        self.shape_space_comparison_disclosure.hide()
        shape_space_layout.addWidget(self.shape_space_comparison_disclosure)
        shape_space_layout.addWidget(self.shape_space_comparison_progress)
        shape_space_actions = QHBoxLayout()
        shape_space_actions.addWidget(self.create_shape_space_comparison_button)
        shape_space_actions.addWidget(self.cancel_shape_space_comparison_button)
        shape_space_actions.addWidget(self.open_shape_space_pdf_button)
        shape_space_actions.addWidget(self.open_shape_space_html_button)
        shape_space_actions.addStretch()
        shape_space_layout.addLayout(shape_space_actions)
        from diffeoforge.desktop.method_results import MethodResultsPanel

        self.method_results_panel = MethodResultsPanel(self.shape_space_comparison_card)
        shape_space_layout.addWidget(self.method_results_panel)
        self.shape_space_comparison_card.hide()
        layout.addWidget(self.shape_space_comparison_card)
        layout.addWidget(quality_card)

        self.reference_pca_deformation_card = QFrame()
        self.reference_pca_deformation_card.setObjectName("card")
        reference_pca_deformation_layout = QVBoxLayout(self.reference_pca_deformation_card)
        reference_pca_deformation_layout.setContentsMargins(24, 22, 24, 24)
        reference_pca_deformation_layout.setSpacing(10)
        reference_pca_deformation_title = QLabel("Shape changes along PC axes")
        reference_pca_deformation_title.setObjectName("sectionTitle")
        reference_pca_deformation_summary = QLabel(
            "View the mean and −2 / +2 SD shapes for PC1–PC3."
        )
        reference_pca_deformation_summary.setWordWrap(True)
        self.reference_pca_deformation_status_label = QLabel(
            "Load a completed Deformetrica result to inspect availability."
        )
        self.reference_pca_deformation_status_label.setObjectName("status")
        self.reference_pca_deformation_status_label.setWordWrap(True)
        self.generate_reference_pca_deformations_button = QPushButton(
            "Show shape changes along PC axes"
        )
        self.generate_reference_pca_deformations_button.setObjectName("primary")
        self.generate_reference_pca_deformations_button.clicked.connect(
            self._start_reference_pca_deformations
        )
        self.generate_reference_pca_deformations_button.setEnabled(False)
        reference_pca_deformation_layout.addWidget(reference_pca_deformation_title)
        reference_pca_deformation_layout.addWidget(reference_pca_deformation_summary)
        reference_pca_deformation_layout.addWidget(
            InfoDisclosure(
                "What this does and does not mean",
                (
                    "This runs one separate Deformetrica compute Shooting operation. It "
                    "does not refit or modify the atlas. PCA signs are conventional and "
                    "the endpoint meshes are visual aids, not observed specimens, "
                    "confidence intervals, group effects, or biological validation."
                ),
                parent=self.reference_pca_deformation_card,
            )
        )
        reference_pca_deformation_layout.addWidget(self.reference_pca_deformation_status_label)
        reference_pca_deformation_layout.addWidget(self.generate_reference_pca_deformations_button)
        self.reference_pca_sd_previews = QWidget()
        self.reference_pca_sd_previews.setLayout(QVBoxLayout())
        reference_pca_deformation_layout.addWidget(self.reference_pca_sd_previews)
        self.reference_pca_deformation_card.hide()
        layout.insertWidget(layout.indexOf(pca_plots) + 1, self.reference_pca_deformation_card)

        validation_lab = QFrame()
        validation_lab.setObjectName("card")
        validation_layout = QVBoxLayout(validation_lab)
        validation_layout.setContentsMargins(24, 22, 24, 24)
        validation_layout.setSpacing(10)
        validation_title = QLabel("DiffeoForge Validation Lab")
        validation_title.setObjectName("sectionTitle")
        validation_summary = QLabel(
            "Optional robustness check of nearby kernel/control-point settings. "
            "Noise stays fixed. This does not replace visual QC or identify universally "
            "correct parameters."
        )
        validation_summary.setWordWrap(True)
        self.open_validation_lab_button = QPushButton("Open Validation Lab")
        self.open_validation_lab_button.setObjectName("primary")
        self.open_validation_lab_button.clicked.connect(self._open_validation_lab)
        self.open_validation_lab_button.setEnabled(False)
        validation_layout.addWidget(validation_title)
        validation_layout.addWidget(validation_summary)
        validation_layout.addWidget(
            InfoDisclosure(
                "What additional evidence it creates",
                (

                        'Compare nearby settings across training resamples and an untouched '
                        'holdout. Biological validation remains separate.'

                ),
                parent=validation_lab,
            )
        )
        validation_layout.addWidget(self.open_validation_lab_button)
        self.mesh_resolution_study_button = QPushButton("Scientific mesh-resolution study")
        self.mesh_resolution_study_button.clicked.connect(self._open_mesh_resolution_study)
        validation_layout.addWidget(self.mesh_resolution_study_button)
        layout.addWidget(validation_lab)

        scientific_report = QFrame()
        scientific_report.setObjectName("card")
        scientific_report_layout = QVBoxLayout(scientific_report)
        scientific_report_layout.setContentsMargins(24, 22, 24, 24)
        scientific_report_layout.setSpacing(10)
        scientific_report_title = QLabel("Scientific atlas report")
        scientific_report_title.setObjectName("sectionTitle")
        scientific_report_summary = QLabel(
            "Export QC decisions, methods, tables and figures. Missing evidence stays explicit."
        )
        scientific_report_summary.setWordWrap(True)
        self.scientific_report_status_label = QLabel(
            "Load a verified atlas result before creating the report."
        )
        self.scientific_report_status_label.setObjectName("status")
        self.scientific_report_status_label.setWordWrap(True)
        self.create_scientific_report_button = QPushButton("Create scientific report")
        self.create_scientific_report_button.setObjectName("primary")
        self.create_scientific_report_button.clicked.connect(self._create_scientific_report)
        self.create_scientific_report_button.setEnabled(False)
        scientific_report_layout.addWidget(scientific_report_title)
        scientific_report_layout.addWidget(scientific_report_summary)
        scientific_report_layout.addWidget(
            InfoDisclosure(
                "How claims are bounded",
                (
                    "The report labels each claim as supported, partial, not assessed, or "
                    "not supported. Residual extremes are visual-inspection priorities, "
                    "never automatic biological outliers. GPA landmarks remain "
                    "pre-alignment data and are not presented as atlas-validation evidence."
                ),
                parent=scientific_report,
            )
        )
        scientific_report_layout.addWidget(self.scientific_report_status_label)
        scientific_report_layout.addWidget(self.create_scientific_report_button)
        layout.addWidget(scientific_report)

        publication_card = QFrame()
        publication_card.setObjectName("card")
        publication_layout = QVBoxLayout(publication_card)
        publication_layout.setContentsMargins(24, 22, 24, 24)
        publication_layout.setSpacing(10)
        publication_title = QLabel("Presentation and publication export")
        publication_title.setObjectName("sectionTitle")
        publication_summary = QLabel(
            "Create one immutable folder with the scientific report, verified SVG "
            "figures, open tables, the estimated template, and available PCA endpoint "
            "meshes. The source atlas and PCA are not rerun or modified."
        )
        publication_summary.setWordWrap(True)
        self.publication_status_label = QLabel(
            "Load a verified atlas result before creating a publication bundle."
        )
        self.publication_status_label.setObjectName("status")
        self.publication_status_label.setWordWrap(True)
        self.create_publication_bundle_button = QPushButton("Create publication bundle")
        self.create_publication_bundle_button.setObjectName("primary")
        self.create_publication_bundle_button.clicked.connect(self._create_publication_bundle)
        self.create_publication_bundle_button.setEnabled(False)
        publication_layout.addWidget(publication_title)
        publication_layout.addWidget(publication_summary)
        publication_layout.addWidget(
            InfoDisclosure(
                "Exact export boundary",
                (

                        'Figures use SVG. Review names and metadata before sharing; no '
                        'credentials or checkpoints are included.'

                ),
                parent=publication_card,
            )
        )
        publication_layout.addWidget(self.publication_status_label)
        publication_layout.addWidget(self.create_publication_bundle_button)
        layout.addWidget(publication_card)

        metadata_card = QFrame()
        metadata_card.setObjectName("card")
        metadata_layout = QVBoxLayout(metadata_card)
        metadata_layout.setContentsMargins(24, 22, 24, 24)
        metadata_layout.setSpacing(10)
        metadata_title = QLabel("Subject metadata after PCA")
        metadata_title.setObjectName("sectionTitle")
        metadata_summary = QLabel(
            "Load a CSV with taxonomy, sex, body size, locality, or other subject "
            "variables. DiffeoForge matches exact specimen IDs, colors verified PCA "
            "scores, and exports descriptive group and continuous-variable tables."
        )
        metadata_summary.setWordWrap(True)
        self.pca_metadata_status_label = QLabel(
            "Load a verified PCA result before selecting metadata."
        )
        self.pca_metadata_status_label.setObjectName("status")
        self.pca_metadata_status_label.setWordWrap(True)
        self.create_pca_metadata_button = QPushButton("Load metadata CSV")
        self.create_pca_metadata_button.setObjectName("primary")
        self.create_pca_metadata_button.clicked.connect(self._create_pca_metadata)
        self.create_pca_metadata_button.setEnabled(False)
        self.compare_atlas_groups_button = QPushButton("Compare group effects across atlases")
        self.compare_atlas_groups_button.setObjectName("secondary")
        self.compare_atlas_groups_button.clicked.connect(self._compare_atlas_groups)
        self.compare_atlas_groups_button.setEnabled(False)
        metadata_layout.addWidget(metadata_title)
        metadata_layout.addWidget(metadata_summary)
        metadata_layout.addWidget(
            InfoDisclosure(
                "No supervised shape fitting",
                (
                    "Metadata are joined only after the atlas PCA is fixed. Colors, "
                    "correlations, group summaries, and score-radius flags are "
                    "descriptive; they do not create clusters, change shape axes, "
                    "validate registration, or exclude specimens."
                ),
                parent=metadata_card,
            )
        )
        metadata_layout.addWidget(self.pca_metadata_status_label)
        metadata_layout.addWidget(self.create_pca_metadata_button)
        metadata_layout.addWidget(self.compare_atlas_groups_button)
        layout.addWidget(metadata_card)

        artifacts = QFrame()
        artifacts.setObjectName("card")
        artifacts_layout = QVBoxLayout(artifacts)
        artifacts_layout.setContentsMargins(24, 22, 24, 24)
        artifacts_title = QLabel("Verified open artifacts")
        artifacts_title.setObjectName("sectionTitle")
        artifacts_hint = QLabel(
            "Atlas and reconstruction VTK files are rendered in the Step 5 internal viewer. "
            "Tables, JSON, text, and static SVG files are handed to the locally associated "
            "application only after another size and SHA-256 check."
        )
        artifacts_hint.setObjectName("hint")
        artifacts_hint.setWordWrap(True)
        self.result_artifacts_widget = QWidget()
        self.result_artifacts_widget.setObjectName("resultArtifacts")
        self.result_artifacts_layout = QVBoxLayout(self.result_artifacts_widget)
        self.result_artifacts_layout.setContentsMargins(0, 4, 0, 0)
        self.result_artifacts_layout.setSpacing(10)
        self.result_artifact_buttons: list[QPushButton] = []
        artifacts_layout.addWidget(artifacts_title)
        artifacts_layout.addWidget(artifacts_hint)
        artifacts_layout.addWidget(self.result_artifacts_widget)
        details_layout = self.pca_workflow_details.layout()
        details_layout.addWidget(self.export_r_results_button)
        details_layout.addWidget(open_mesh_review)
        details_layout.addStretch()
        for heading, cards in (
            ("Atlas and PCA details", (summary, boundary, overview_card, optimization_card,
                                       convergence_plot_card, pca_card, quality_card)),
            ("Saved plots and shape-space analyses", (pca_plots, self.shape_space_comparison_card,
                                                      self.reference_pca_deformation_card)),
            ("Reports and exports", (metadata_card, scientific_report, publication_card,
                                     validation_lab, artifacts)),
        ):
            content = QWidget()
            content_layout = QVBoxLayout(content)
            for card in cards:
                content_layout.addWidget(card)
            layout.addWidget(InfoDisclosure(heading, content))
        layout.addStretch()
        scroll.setWidget(container)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(28, 14, 28, 14)
        footer_layout.setSpacing(12)
        self.result_back_button = QPushButton("Back to atlas run")
        self.result_back_button.setObjectName("secondary")
        self.result_back_button.clicked.connect(self._show_run_page_from_results)
        self.result_status_label = QLabel("No result snapshot has been loaded.")
        self.result_status_label.setObjectName("status")
        self.result_status_label.setWordWrap(True)
        footer_layout.addWidget(self.result_back_button)
        footer_layout.addWidget(self.result_status_label, 1)
        visualization_button = QPushButton("Visualization")
        visualization_button.setObjectName("primary")
        visualization_button.clicked.connect(lambda: self._navigate_to_step(6))
        footer_layout.addWidget(visualization_button)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        page_layout.addWidget(scroll, 1)
        page_layout.addWidget(footer)
        return page

    def _build_quality_review_content(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(52, 32, 52, 24)
        title = QLabel("Visual quality review")
        title.setObjectName("title")
        boundary = QLabel(
            'For Deformetrica, Implausible excludes a specimen from PCA. '
            'Uncertain keeps it in the PCA with a warning.'
        )
        boundary.setObjectName("boundaryText")
        boundary.setWordWrap(True)
        self.registration_release_status_label = QLabel("Awaiting a completed atlas.")
        self.registration_release_status_label.setObjectName("statusWarning")
        self.registration_release_status_label.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(self.registration_release_status_label)
        qc_details = self.qc_workflow_details.layout()
        qc_details.addWidget(boundary)
        qc_details.addWidget(
            InfoDisclosure(
                "QC scope and limitations",
                (

                        'Review flagged cases at Original detail. Reduced views can hide local '
                        'errors. Unflagged cases may still fit poorly; spot checks are useful. '
                        'Unresolved cases keep results exploratory.'

                ),
            )
        )
        qc_details.addStretch()
        layout.addWidget(self._registration_viewer_card, 1)
        scroll.setWidget(content)
        footer = QFrame()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        self.registration_review_back_button = QPushButton("Back to atlas run")
        self.registration_review_back_button.setObjectName("secondary")
        self.registration_review_back_button.clicked.connect(lambda: self._navigate_to_step(3))
        footer_layout.addWidget(self.registration_review_back_button)
        self.qc_more_iterations_button = QPushButton("Continue +300 iterations")
        self.qc_more_iterations_button.clicked.connect(self._prepare_iteration_extension)
        self.qc_more_iterations_button.hide()
        footer_layout.addWidget(self.qc_more_iterations_button)
        footer_layout.addStretch()
        footer_layout.addWidget(self.result_qc_finalize_button)
        self.registration_results_button = QPushButton("Open Results && PCA")
        self.registration_results_button.setObjectName("primary")
        self.registration_results_button.setEnabled(False)
        self.registration_results_button.clicked.connect(lambda: self._navigate_to_step(5))
        footer_layout.addWidget(self.registration_results_button)
        page = QWidget()
        page.setObjectName("registrationQualityReviewPage")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.addWidget(scroll, 1)
        self.qc_checkpoint_button = self._build_checkpoint_button()
        page_layout.addWidget(self.qc_checkpoint_button)
        page_layout.addWidget(footer)
        return page

    @staticmethod
    def _build_result_items_card(title: str, object_name: str) -> tuple[QWidget, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 22, 24, 24)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        rows = QWidget()
        rows.setObjectName(object_name)
        rows_layout = QVBoxLayout(rows)
        rows_layout.setContentsMargins(0, 4, 0, 0)
        rows_layout.setSpacing(13)
        layout.addWidget(heading)
        layout.addWidget(rows)
        return card, rows_layout

    @staticmethod
    def _build_result_plot_panel(
        title: str,
        object_name: str,
        pending_text: str,
    ) -> tuple[QWidget, AspectRatioSvgWidget, QLabel]:
        panel = QFrame()
        panel.setObjectName("resultPlotPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)
        heading = QLabel(title)
        heading.setObjectName("reviewValue")
        status = QLabel(pending_text)
        status.setObjectName("status")
        status.setWordWrap(True)
        plot = AspectRatioSvgWidget()
        plot.setObjectName(object_name)
        plot.setMinimumHeight(440)
        plot.setMaximumHeight(900)
        plot.setMaximumWidth(1320)
        plot.hide()
        layout.addWidget(heading)
        layout.addWidget(status)
        layout.addWidget(plot, 0, Qt.AlignmentFlag.AlignHCenter)
        return panel, plot, status

    def _build_review_card(self, title: str, object_name: str) -> QWidget:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 22, 24, 24)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        rows = QWidget()
        rows.setObjectName(object_name)
        rows_layout = QVBoxLayout(rows)
        rows_layout.setContentsMargins(0, 4, 0, 0)
        rows_layout.setSpacing(13)
        layout.addWidget(rows)
        if object_name == "parameterReview":
            self.parameter_review_layout = rows_layout
        else:
            self.workload_review_layout = rows_layout
        return card

    def _build_form_cards(self) -> tuple[QWidget, QWidget]:
        data_card = QFrame()
        data_card.setObjectName("card")
        data_card_layout = QVBoxLayout(data_card)
        data_card_layout.setContentsMargins(24, 22, 24, 24)
        data_card_layout.setSpacing(15)
        parameter_card = QFrame()
        parameter_card.setObjectName("card")
        parameter_card_layout = QVBoxLayout(parameter_card)
        parameter_card_layout.setContentsMargins(24, 22, 24, 24)
        parameter_card_layout.setSpacing(15)
        data_form = QFormLayout()
        parameter_form = QFormLayout()
        for form in (data_form, parameter_form):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            form.setHorizontalSpacing(22)
            form.setVerticalSpacing(12)

        self.engine_combo = QComboBox()
        self.engine_combo.setObjectName("engineCombo")
        self.engine_combo.addItem("DiffeoForge Modern (experimental)", DesktopEngine.MODERN_CPU)
        self.engine_combo.addItem(
            "Deformetrica 4.3 (recommended backend)",
            DesktopEngine.DEFORMETRICA_REFERENCE,
        )
        # This is a fresh-form default, not a migration of existing configurations.
        self.engine_combo.setCurrentIndex(
            self.engine_combo.findData(DesktopEngine.DEFORMETRICA_REFERENCE)
        )
        self.engine_combo.currentIndexChanged.connect(self._update_engine_explanation)
        engine_box = QWidget()
        engine_layout = QVBoxLayout(engine_box)
        engine_layout.setContentsMargins(0, 0, 0, 0)
        engine_layout.setSpacing(4)
        engine_layout.addWidget(self.engine_combo)
        self.engine_hint = QLabel()
        self.engine_hint.setObjectName("hint")
        self.engine_hint.setWordWrap(True)
        self.engine_hint.hide()
        data_form.addRow("Engine", engine_box)

        self.pairwise_combo = QComboBox()
        self.pairwise_combo.setObjectName("pairwiseEvaluationCombo")
        self.pairwise_combo.addItem(
            "Dense — small pilot / correctness baseline",
            "dense",
        )
        self.pairwise_combo.addItem(
            "Blockwise 256 × 256 — high-face-count experiment",
            "blockwise_256",
        )
        self.pairwise_combo.currentIndexChanged.connect(self._update_pairwise_explanation)
        pairwise_box = QWidget()
        self.pairwise_box = pairwise_box
        pairwise_layout = QVBoxLayout(pairwise_box)
        pairwise_layout.setContentsMargins(0, 0, 0, 0)
        pairwise_layout.setSpacing(4)
        pairwise_layout.addWidget(self.pairwise_combo)
        self.pairwise_hint = QLabel()
        self.pairwise_hint.setObjectName("hint")
        self.pairwise_hint.setWordWrap(True)
        pairwise_layout.addWidget(self.pairwise_hint)
        parameter_form.addRow("Pairwise evaluation", pairwise_box)

        self.optimization_effort_combo = QComboBox()
        self.optimization_effort_combo.setObjectName("optimizationEffortCombo")
        self.optimization_effort_combo.addItem(
            "Technical pilot — 3 cycles",
            3,
        )
        self.optimization_effort_combo.addItem(
            "Convergence attempt — up to 50 cycles",
            50,
        )
        self.optimization_effort_combo.currentIndexChanged.connect(
            self._update_optimization_explanation
        )
        optimization_effort_box = QWidget()
        self.optimization_effort_box = optimization_effort_box
        optimization_effort_layout = QVBoxLayout(optimization_effort_box)
        optimization_effort_layout.setContentsMargins(0, 0, 0, 0)
        optimization_effort_layout.setSpacing(4)
        optimization_effort_layout.addWidget(self.optimization_effort_combo)
        self.optimization_effort_hint = QLabel()
        self.optimization_effort_hint.setObjectName("hint")
        self.optimization_effort_hint.setWordWrap(True)
        optimization_effort_layout.addWidget(self.optimization_effort_hint)
        parameter_form.addRow("Optimization effort", optimization_effort_box)

        self.modern_device_combo = QComboBox()
        self.modern_device_combo.setObjectName("modernDeviceCombo")
        self.modern_device_combo.addItem("CPU / float64 — built into this app", "cpu")
        self.modern_device_combo.addItem(
            "NVIDIA CUDA / float64 — verified external runtime",
            "cuda",
        )
        self.modern_device_combo.currentIndexChanged.connect(
            self._update_modern_execution_explanation
        )
        modern_device_box = QWidget()
        self.modern_device_box = modern_device_box
        modern_device_layout = QVBoxLayout(modern_device_box)
        modern_device_layout.setContentsMargins(0, 0, 0, 0)
        modern_device_layout.setSpacing(4)
        modern_device_layout.addWidget(self.modern_device_combo)
        self.modern_device_hint = QLabel()
        self.modern_device_hint.setObjectName("hint")
        self.modern_device_hint.setWordWrap(True)
        modern_device_layout.addWidget(self.modern_device_hint)
        parameter_form.addRow("Modern execution device", modern_device_box)

        self.modern_template_gradient_combo = QComboBox()
        self.modern_template_gradient_combo.setObjectName("modernTemplateGradientCombo")
        self.modern_template_gradient_combo.addItem(
            "Euclidean — established Modern baseline",
            "euclidean",
        )
        self.modern_template_gradient_combo.addItem(
            "Sobolev — smooth template updates (opt-in)",
            "sobolev",
        )
        self.modern_template_gradient_combo.currentIndexChanged.connect(
            self._update_modern_execution_explanation
        )
        self.modern_sobolev_ratio_spin = QDoubleSpinBox()
        self.modern_sobolev_ratio_spin.setObjectName("modernSobolevRatioSpin")
        self.modern_sobolev_ratio_spin.setDecimals(6)
        self.modern_sobolev_ratio_spin.setRange(0.000001, 1000000.0)
        self.modern_sobolev_ratio_spin.setValue(1.0)
        self.modern_sobolev_ratio_spin.setToolTip(
            "Sobolev smoothing width = deformation-kernel width × this ratio."
        )
        modern_gradient_box = QWidget()
        self.modern_gradient_box = modern_gradient_box
        modern_gradient_layout = QVBoxLayout(modern_gradient_box)
        modern_gradient_layout.setContentsMargins(0, 0, 0, 0)
        modern_gradient_layout.setSpacing(4)
        modern_gradient_layout.addWidget(self.modern_template_gradient_combo)
        modern_gradient_layout.addWidget(self.modern_sobolev_ratio_spin)
        self.modern_gradient_hint = QLabel()
        self.modern_gradient_hint.setObjectName("hint")
        self.modern_gradient_hint.setWordWrap(True)
        modern_gradient_layout.addWidget(self.modern_gradient_hint)
        parameter_form.addRow("Template update gradient", modern_gradient_box)

        self.reference_parameter_box = QFrame()
        self.reference_parameter_box.setObjectName("parameterEditor")
        reference_parameter_layout = QVBoxLayout(self.reference_parameter_box)
        reference_parameter_layout.setContentsMargins(0, 0, 0, 0)
        reference_parameter_layout.setSpacing(8)
        self.reference_parameter_profile_combo = QComboBox()
        self.reference_parameter_profile_combo.setObjectName("referenceParameterProfileCombo")
        self.reference_parameter_profile_combo.addItem("Analyze aligned meshes first", "pending")
        self.reference_parameter_profile_combo.addItem(
            "Guided pilot calibration (recommended)", "data_assisted"
        )
        self.reference_parameter_profile_combo.addItem(
            "Advanced manual parameters (skip pilot calibration)", "advanced"
        )
        self.reference_parameter_profile_combo.currentIndexChanged.connect(
            self._update_reference_parameter_profile
        )
        self.reference_parameter_section_label = QLabel(
            "Final parameter values — complete the pilot calibration first"
        )
        self.reference_parameter_section_label.setObjectName("sectionTitle")
        self.reference_parameter_section_label.setWordWrap(True)
        reference_parameter_layout.addWidget(self.reference_parameter_section_label)
        reference_parameter_layout.addWidget(self.reference_parameter_profile_combo)
        reference_parameter_layout.addWidget(
            self._parameter_help(
                "recommendation_mode",
                "Deformetrica parameter mode",
            )
        )

        self.reference_parameter_form = QFormLayout()
        self.reference_parameter_form.setHorizontalSpacing(18)
        self.reference_parameter_form.setVerticalSpacing(7)
        self.reference_attachment_ratio_spin = self._length_spin_box(
            "Absolute attachment-kernel width in the current mesh coordinate system."
        )
        self.reference_deformation_ratio_spin = self._length_spin_box(
            "Absolute deformation-kernel width in the current mesh coordinate system."
        )
        self.reference_control_spacing_ratio_spin = self._length_spin_box(
            "Absolute initial control-point spacing in the current mesh coordinate system."
        )
        self.reference_noise_ratio_spin = self._length_spin_box(
            "Absolute noise standard deviation in the current mesh coordinate system."
        )
        self.reference_max_iterations_spin = QSpinBox()
        self.reference_max_iterations_spin.setRange(1, 100000)
        self.reference_max_iterations_spin.setSingleStep(10)
        self.reference_step_size_spin = QDoubleSpinBox()
        self.reference_step_size_spin.setDecimals(8)
        self.reference_step_size_spin.setRange(0.00000001, 1000000.0)
        self.reference_step_size_spin.setSingleStep(0.001)
        self.reference_tolerance_spin = QDoubleSpinBox()
        self.reference_tolerance_spin.setDecimals(10)
        self.reference_tolerance_spin.setRange(0.0000000001, 1.0)
        self.reference_tolerance_spin.setSingleStep(0.0001)
        for label, widget, key in (
            (
                "Attachment kernel width (surface-matching detail)",
                self.reference_attachment_ratio_spin,
                "attachment_ratio",
            ),
            (
                "Deformation kernel width (deformation smoothness)",
                self.reference_deformation_ratio_spin,
                "deformation_ratio",
            ),
            (
                "Initial control-point spacing",
                self.reference_control_spacing_ratio_spin,
                "control_spacing_ratio",
            ),
            ("Noise standard deviation", self.reference_noise_ratio_spin, "noise_ratio"),
            (
                "Maximum iterations",
                self.reference_max_iterations_spin,
                "maximum_iterations",
            ),
            (
                "Initial step size",
                self.reference_step_size_spin,
                "initial_step_size",
            ),
            (
                "Convergence tolerance",
                self.reference_tolerance_spin,
                "convergence_tolerance",
            ),
        ):
            self.reference_parameter_form.addRow(
                label,
                self._parameter_field_with_help(
                    widget,
                    key=key,
                    parameter_name=label,
                ),
            )
        reference_parameter_layout.addLayout(self.reference_parameter_form)
        self.reference_iteration_budget_hint = QLabel(
            "Iteration budget: the pilot can recommend more headroom. "
            "Reaching this cap is not convergence."
        )
        self.reference_iteration_budget_hint.setWordWrap(True)
        self.reference_iteration_budget_hint.setObjectName("hint")
        reference_parameter_layout.addWidget(self.reference_iteration_budget_hint)
        self.reference_effective_widths_label = QLabel()
        self.reference_effective_widths_label.setObjectName("status")
        self.reference_effective_widths_label.setWordWrap(True)
        self.reference_effective_widths_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        reference_parameter_layout.addWidget(self.reference_effective_widths_label)
        for spin in (
            self.reference_attachment_ratio_spin,
            self.reference_deformation_ratio_spin,
            self.reference_control_spacing_ratio_spin,
            self.reference_noise_ratio_spin,
        ):
            spin.valueChanged.connect(self._update_reference_effective_widths)
        self.reference_expert_toggle = QCheckBox("Show expert settings")
        self.reference_expert_toggle.setObjectName("referenceExpertToggle")
        self.reference_expert_toggle.toggled.connect(self._update_reference_expert_visibility)
        reference_parameter_layout.addWidget(self.reference_expert_toggle)
        self.reference_expert_box = QWidget()
        self.reference_expert_box.setObjectName("referenceExpertBox")
        expert_form = QFormLayout(self.reference_expert_box)
        expert_form.setContentsMargins(0, 4, 0, 0)
        expert_form.setHorizontalSpacing(18)
        expert_form.setVerticalSpacing(7)
        self.reference_attachment_type_combo = QComboBox()
        self.reference_attachment_type_combo.addItem(
            "Automatic — compare both methods (recommended)", "auto"
        )
        self.reference_attachment_type_combo.addItem("Current (orientation-sensitive)", "current")
        self.reference_attachment_type_combo.addItem(
            "Varifold (orientation-insensitive)", "varifold"
        )
        self.reference_attachment_type_combo.currentIndexChanged.connect(self._sync_ready_state)
        self.reference_timepoints_spin = QSpinBox()
        self.reference_timepoints_spin.setRange(2, 1000)
        self.reference_timepoints_spin.setValue(10)
        self.reference_rk2_check = QCheckBox("Use RK2")
        self.reference_line_search_spin = QSpinBox()
        self.reference_line_search_spin.setRange(1, 10000)
        self.reference_line_search_spin.setValue(10)
        self.reference_save_every_spin = QSpinBox()
        self.reference_save_every_spin.setRange(1, 100000)
        self.reference_save_every_spin.setValue(5)
        self.reference_print_every_spin = QSpinBox()
        self.reference_print_every_spin.setRange(1, 100000)
        self.reference_print_every_spin.setValue(1)
        self.reference_scale_step_check = QCheckBox("Scale initial step size")
        self.reference_scale_step_check.setChecked(True)
        self.reference_sobolev_check = QCheckBox("Use Sobolev gradient")
        self.reference_sobolev_check.setChecked(True)
        self.reference_sobolev_check.toggled.connect(self._update_reference_expert_dependencies)
        self.reference_sobolev_ratio_spin = QDoubleSpinBox()
        self.reference_sobolev_ratio_spin.setDecimals(6)
        self.reference_sobolev_ratio_spin.setRange(0.000001, 1000000.0)
        self.reference_sobolev_ratio_spin.setValue(1.0)
        self.reference_freeze_template_check = QCheckBox("Freeze template")
        self.reference_freeze_control_points_check = QCheckBox("Freeze control points")
        self.reference_acceleration_combo = QComboBox()
        self.reference_acceleration_combo.setObjectName("referenceAccelerationCombo")
        self.reference_acceleration_combo.addItem(
            "Automatic — use GPU kernels when available (recommended)",
            "auto",
        )
        self.reference_acceleration_combo.addItem(
            "Require NVIDIA GPU kernels",
            "gpu",
        )
        self.reference_acceleration_combo.addItem("CPU only", "cpu")
        self.reference_threads_spin = QSpinBox()
        self.reference_threads_spin.setRange(1, 256)
        self.reference_threads_spin.setValue(4)
        self.reference_random_seed_spin = QSpinBox()
        self.reference_random_seed_spin.setRange(0, 2147483647)
        self.reference_random_seed_spin.setValue(20260715)
        for label, widget, key in (
            (
                "Attachment type",
                self.reference_attachment_type_combo,
                "attachment_type",
            ),
            ("Time points", self.reference_timepoints_spin, "time_points"),
            ("Integration", self.reference_rk2_check, "integration"),
            (
                "Line-search limit",
                self.reference_line_search_spin,
                "line_search_limit",
            ),
            ("Save interval", self.reference_save_every_spin, "save_interval"),
            ("Log interval", self.reference_print_every_spin, "log_interval"),
            (
                "Step-size scaling",
                self.reference_scale_step_check,
                "step_size_scaling",
            ),
            ("Sobolev gradient", self.reference_sobolev_check, "sobolev_gradient"),
            (
                "Sobolev width ratio",
                self.reference_sobolev_ratio_spin,
                "sobolev_width_ratio",
            ),
            (
                "Template update",
                self.reference_freeze_template_check,
                "template_update",
            ),
            (
                "Control-point update",
                self.reference_freeze_control_points_check,
                "control_point_update",
            ),
            (
                "Compute acceleration",
                self.reference_acceleration_combo,
                "compute_acceleration",
            ),
            ("CPU threads", self.reference_threads_spin, "cpu_threads"),
            ("Random seed", self.reference_random_seed_spin, "random_seed"),
        ):
            expert_form.addRow(
                label,
                self._parameter_field_with_help(
                    widget,
                    key=key,
                    parameter_name=label,
                ),
            )
        reference_parameter_layout.addWidget(self.reference_expert_box)
        self._reference_expert_widgets = (
            self.reference_attachment_type_combo,
            self.reference_timepoints_spin,
            self.reference_rk2_check,
            self.reference_line_search_spin,
            self.reference_save_every_spin,
            self.reference_print_every_spin,
            self.reference_scale_step_check,
            self.reference_sobolev_check,
            self.reference_sobolev_ratio_spin,
            self.reference_freeze_template_check,
            self.reference_freeze_control_points_check,
            self.reference_acceleration_combo,
            self.reference_threads_spin,
            self.reference_random_seed_spin,
        )
        self.reference_expert_box.hide()
        self.reference_parameter_hint = QLabel(
            "No values are active until aligned meshes are analyzed or Advanced manual "
            "control is selected. Every effective value will be shown again in Step 3."
        )
        self.reference_parameter_hint.setObjectName("hint")
        self.reference_parameter_hint.setWordWrap(True)
        reference_parameter_layout.addWidget(self.reference_parameter_hint)
        self.parameter_input_form = parameter_form
        self.data_input_form = data_form

        self.required_fields_legend = QLabel("* Required")
        self.required_fields_legend.setObjectName("requiredFieldsLegend")
        self.required_fields_legend.setProperty("required", True)
        data_form.addRow(self.required_fields_legend)

        self.mesh_edit = QLineEdit()
        self.mesh_edit.setObjectName("meshDirectoryEdit")
        self.mesh_edit.setPlaceholderText(r"e.g. C:\Data\Beetles\meshes")
        self.mesh_edit.textChanged.connect(self._clear_run_lookup_notice)
        self.mesh_edit.textChanged.connect(self._sync_ready_state)
        self.mesh_edit.textChanged.connect(self._invalidate_input_preflight)
        self.mesh_edit.textChanged.connect(self._invalidate_procrustes_preview)
        self.mesh_edit.editingFinished.connect(self._detect_template_from_text)
        mesh_button = QPushButton("Browse")
        mesh_button.setObjectName("secondary")
        mesh_button.clicked.connect(self._choose_mesh_directory)
        self.mesh_field_label = QLabel("Mesh folder *")
        self.mesh_field_label.setObjectName("meshDirectoryLabel")
        data_form.addRow(self.mesh_field_label, _path_row(self.mesh_edit, mesh_button))

        self.template_edit = QLineEdit()
        self.template_edit.setObjectName("templateEdit")
        self.template_edit.setPlaceholderText("automatic: template.vtk/.ply/.obj/.stl")
        self.template_edit.textChanged.connect(self._invalidate_input_preflight)
        self.template_edit.textChanged.connect(self._invalidate_procrustes_preview)
        template_button = QPushButton("Browse")
        template_button.setObjectName("secondary")
        template_button.clicked.connect(self._choose_template)
        template_row = _path_row(self.template_edit, template_button)
        data_form.addRow("Template", template_row)

        self.pattern_edit = QLineEdit("*.vtk")
        self.pattern_edit.setObjectName("subjectPatternEdit")
        self.pattern_edit.setToolTip(
            "The template is automatically removed from the subject list. PLY, OBJ, "
            "and STL inputs require reviewed landmark Procrustes preprocessing and are "
            "then converted to canonical VTK copies."
        )
        self.pattern_edit.textChanged.connect(self._invalidate_input_preflight)
        self.pattern_edit.textChanged.connect(self._invalidate_procrustes_preview)
        data_form.addRow("File pattern", self.pattern_edit)

        from diffeoforge.desktop.template_suggestion import TemplateSuggestionPanel

        self.template_suggestion_panel = TemplateSuggestionPanel(self)
        template_row.layout().addWidget(self.template_suggestion_panel.suggest)
        self.template_suggestion_panel.hide()
        self.template_suggestion_panel.suggest.clicked.connect(self.template_suggestion_panel.show)
        self.pattern_edit.textChanged.connect(self.template_suggestion_panel.invalidate)
        data_form.addRow(self.template_suggestion_panel)

        self.validate_meshes_button = QPushButton("Run deep mesh validation")
        self.validate_meshes_button.setObjectName("secondary")
        self.validate_meshes_button.setToolTip(
            "Fill the input paths first, then check this selection. No automatic repeat."
        )
        self.validate_meshes_button.clicked.connect(self._start_input_preflight)
        self.revalidate_meshes_button = QPushButton("Revalidate meshes")
        self.revalidate_meshes_button.setObjectName("secondary")
        self.revalidate_meshes_button.setToolTip(
            "Ignore saved mesh checks and inspect this selection again.")
        self.revalidate_meshes_button.clicked.connect(
            lambda: self._start_input_preflight(force_recheck=True))
        self.input_preflight_status_label = _ReadOnlyStatusText(
            "Fill the paths, then click Run deep mesh validation."
        )
        self.input_preflight_status_label.setObjectName("status")

        self.project_edit = QLineEdit()
        self.project_edit.textChanged.connect(self.template_suggestion_panel.invalidate)
        self.project_edit.setObjectName("projectDirectoryEdit")
        self.project_edit.setPlaceholderText("Folder for configuration and later results")
        self.project_edit.textChanged.connect(self._clear_run_lookup_notice)
        self.project_edit.textChanged.connect(self._sync_ready_state)
        project_button = QPushButton("Browse")
        project_button.setObjectName("secondary")
        project_button.clicked.connect(self._choose_project_directory)
        self.project_field_label = QLabel("Project folder *")
        self.project_field_label.setObjectName("projectDirectoryLabel")
        data_form.addRow(
            self.project_field_label,
            _path_row(self.project_edit, project_button),
        )

        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("projectNameEdit")
        self.name_edit.setPlaceholderText("optional; otherwise derived from the folder name")
        data_form.addRow("Project name", self.name_edit)

        self.units_combo = QComboBox()
        self.units_combo.setObjectName("unitsCombo")
        self.units_combo.addItem("Select a unit", None)
        labels = {
            "unitless": "Unitless",
            "micrometer": "Micrometer (µm)",
            "millimeter": "Millimeter (mm)",
            "centimeter": "Centimeter (cm)",
            "meter": "Meter (m)",
        }
        for unit in SUPPORTED_UNITS:
            self.units_combo.addItem(labels[unit], unit)
        self.units_combo.currentIndexChanged.connect(self._sync_ready_state)
        self.units_combo.currentIndexChanged.connect(self._reference_recommendation_inputs_changed)
        self.units_field_label = QLabel("Coordinate unit *")
        self.units_field_label.setObjectName("coordinateUnitLabel")
        data_form.addRow(self.units_field_label, self.units_combo)

        self.landmarks_edit = QLineEdit()
        self.landmarks_edit.setObjectName("landmarksEdit")
        self.landmarks_edit.setPlaceholderText(
            "optional: landmark CSV, or import a per-mesh TXT/FCSV/JSON folder"
        )
        self.landmarks_edit.textChanged.connect(self._invalidate_input_preflight)
        self.landmarks_edit.textChanged.connect(self._update_procrustes_visibility)
        landmarks_button = QPushButton("Select file")
        landmarks_button.setAccessibleName("Select landmark CSV, TXT, FCSV or JSON file")
        landmarks_button.setObjectName("secondary")
        landmarks_button.setToolTip(
            "Select a canonical cohort CSV or any one tagged per-mesh TXT or Slicer "
            "FCSV/Markups JSON file. Selecting TXT/FCSV/JSON imports matching files "
            "automatically."
        )
        landmarks_button.clicked.connect(self._choose_landmarks)
        self.landmarks_button = landmarks_button
        self.import_landmark_txt_button = QPushButton("Import folder")
        self.import_landmark_txt_button.setAccessibleName(
            "Import landmark TXT, FCSV or JSON folder"
        )
        self.import_landmark_txt_button.setObjectName("importLandmarkTxtButton")
        self.import_landmark_txt_button.setToolTip(
            "Match one tagged TXT or Slicer FCSV/Markups JSON file per mesh by exact "
            "filename stem and create a canonical CSV without changing source files."
        )
        self.import_landmark_txt_button.clicked.connect(self._import_landmark_txt_folder)
        self.place_landmarks_button = QPushButton("Place landmarks")
        self.place_landmarks_button.setObjectName("secondary")
        self.place_landmarks_button.clicked.connect(self._place_landmarks)
        landmarks_row = QHBoxLayout()
        landmarks_row.setContentsMargins(0, 0, 0, 0)
        landmarks_row.setSpacing(8)
        landmarks_row.addWidget(self.landmarks_edit, 1)
        landmarks_row.addWidget(landmarks_button)
        landmarks_row.addWidget(self.import_landmark_txt_button)
        landmarks_row.addWidget(self.place_landmarks_button)
        data_form.addRow("Landmarks", landmarks_row)
        self.correct_landmarks_button = QPushButton("Edit landmarks")
        self.correct_landmarks_button.setObjectName("secondary")
        self.correct_landmarks_button.setAccessibleName("Correct/change existing landmarks")
        self.correct_landmarks_button.setToolTip(
            "Load the selected landmark CSV and choose one or more specimens to correct. "
            "Other specimens retain their points; saving creates a separate corrected CSV.")
        self.correct_landmarks_button.clicked.connect(self._correct_existing_landmarks)
        correction_row = QHBoxLayout()
        correction_row.addWidget(self.correct_landmarks_button)
        self.export_r_landmarks_button = QPushButton("Export for R / geomorph")
        self.export_r_landmarks_button.setObjectName("secondary")
        self.export_r_landmarks_button.clicked.connect(self._open_r_export)
        correction_row.addWidget(self.export_r_landmarks_button)
        correction_row.addStretch()
        data_form.addRow("", correction_row)

        self.landmark_count_spin = QSpinBox()
        self.landmark_count_spin.setObjectName("landmarkCountSpin")
        self.landmark_count_spin.setRange(3, 2_147_483_647)
        self.landmark_count_spin.setValue(3)
        self.landmark_count_spin.setToolTip(
            "At least three non-collinear landmarks are required for generalized "
            "Procrustes. DiffeoForge imposes no study-specific ten-landmark cap."
        )
        self.landmark_auto_advance_check = QCheckBox("Load next mesh automatically")
        self.landmark_auto_advance_check.setToolTip(
            "Load the next mesh after all planned landmarks on the current mesh are placed."
        )
        self.landmark_auto_advance_check.setObjectName("autoAdvanceLandmarkMeshCheck")
        self.landmark_auto_advance_check.setChecked(True)
        landmark_plan = QHBoxLayout()
        landmark_plan.setContentsMargins(0, 0, 0, 0)
        landmark_plan.setSpacing(12)
        landmark_plan.addWidget(self.landmark_count_spin)
        landmark_plan.addWidget(self.landmark_auto_advance_check, 1)
        data_form.addRow("Planned landmarks", landmark_plan)
        validation_actions = QHBoxLayout()
        validation_actions.addWidget(self.validate_meshes_button)
        validation_actions.addWidget(self.revalidate_meshes_button)
        data_form.addRow("Data validation", validation_actions)
        data_form.addRow("Data preflight", self.input_preflight_status_label)

        self.procrustes_box = QWidget()
        procrustes_layout = QVBoxLayout(self.procrustes_box)
        procrustes_layout.setContentsMargins(0, 0, 0, 0)
        procrustes_layout.setSpacing(6)
        self.procrustes_apply_check = QCheckBox(
            "Apply generalized Procrustes before atlas computation"
        )
        self.procrustes_apply_check.setChecked(True)
        self.procrustes_apply_check.toggled.connect(self._alignment_policy_changed)
        self.procrustes_scaling_combo = QComboBox()
        self.procrustes_scaling_combo.setObjectName("procrustesScalingModeCombo")
        self.procrustes_scaling_combo.addItem(
            "Shape only — surface scale, resolution-independent (recommended)",
            MeshScalingMode.PAMS_AREA_WEIGHTED.value,
        )
        self.procrustes_scaling_combo.addItem(
            "Shape only — published PAMS (vertex CS; working size 1000 preset)",
            MeshScalingMode.PAMS_VERTEX_CENTROID.value,
        )
        self.procrustes_scaling_combo.addItem(
            "Size + shape — preserve specimen size",
            MeshScalingMode.PRESERVE_SIZE.value,
        )
        self.procrustes_scaling_combo.addItem(
            "Legacy — scale from landmark centroid size",
            MeshScalingMode.LANDMARK_CENTROID_LEGACY.value,
        )
        self.procrustes_scaling_combo.setToolTip(
            "Landmarks determine homologous orientation. Shape-only modes remove size "
            "from the complete surface separately; the legacy mode derives mesh scale "
            "from the landmark configuration."
        )
        self.procrustes_scaling_combo.currentIndexChanged.connect(
            self._procrustes_scaling_mode_changed
        )
        self.procrustes_target_size_spin = QDoubleSpinBox()
        self.procrustes_target_size_spin.setObjectName("procrustesTargetSizeSpin")
        self.procrustes_target_size_spin.setDecimals(6)
        self.procrustes_target_size_spin.setRange(0.000001, 1_000_000_000.0)
        self.procrustes_target_size_spin.setValue(1.0)
        self.procrustes_target_size_spin.setToolTip(
            "Arbitrary common working size after size removal. Changing it requires "
            "pilot recalibration because absolute kernel widths and noise also change."
        )
        self.procrustes_target_size_spin.valueChanged.connect(self._procrustes_inputs_changed)
        self.procrustes_reflection_check = QCheckBox("Allow reflections")
        self.procrustes_reflection_check.toggled.connect(self._procrustes_inputs_changed)
        procrustes_settings = QFormLayout()
        procrustes_settings.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        procrustes_settings.addRow("Size treatment", self.procrustes_scaling_combo)
        working_size = QHBoxLayout()
        working_size.addWidget(self.procrustes_target_size_spin)
        working_size.addWidget(self.procrustes_reflection_check)
        working_size.addStretch()
        procrustes_settings.addRow("Working size", working_size)
        procrustes_advanced = QHBoxLayout()
        self.procrustes_tolerance_spin = QDoubleSpinBox()
        self.procrustes_tolerance_spin.setDecimals(12)
        self.procrustes_tolerance_spin.setRange(0.000000000001, 1.0)
        self.procrustes_tolerance_spin.setValue(0.0000000001)
        self.procrustes_tolerance_spin.valueChanged.connect(self._procrustes_inputs_changed)
        self.procrustes_iterations_spin = QSpinBox()
        self.procrustes_iterations_spin.setRange(1, 100000)
        self.procrustes_iterations_spin.setValue(100)
        self.procrustes_iterations_spin.valueChanged.connect(self._procrustes_inputs_changed)
        procrustes_advanced.addWidget(QLabel("Tolerance"))
        procrustes_advanced.addWidget(self.procrustes_tolerance_spin)
        procrustes_advanced.addWidget(QLabel("Maximum iterations"))
        procrustes_advanced.addWidget(self.procrustes_iterations_spin)
        procrustes_advanced.addStretch()
        procrustes_hint = QLabel(

                'GPA aligns homologous landmarks using the chosen size treatment. Inspect the '
                'transformed cohort before approving it.'

        )
        procrustes_hint.setObjectName("hint")
        procrustes_hint.setWordWrap(True)
        procrustes_layout.addWidget(self.procrustes_apply_check)
        procrustes_layout.addLayout(procrustes_settings)
        self.alignment_choice_hint = QLabel()
        self.alignment_choice_hint.setObjectName("alignmentChoiceHint")
        self.alignment_choice_hint.setWordWrap(True)
        procrustes_layout.addWidget(self.alignment_choice_hint)
        procrustes_layout.addWidget(
            InfoDisclosure(
                "Compare the four alignment and size choices",
                (
                    "Shape only — surface scale, resolution-independent (recommended): "
                    "landmarks remove translation and rotation, while an area-weighted "
                    "whole-surface measure removes specimen size. This is robust to triangle "
                    "subdivision and is the default for shape-only studies.\n\n"
                    "Shape only — published PAMS: landmarks remove translation and rotation, "
                    "and complete-surface vertex centroid size removes specimen size at the "
                    "published working-size preset. It is useful for reproducing that workflow, "
                    "but its scale can depend on vertex sampling density.\n\n"
                    "Size + shape — preserve specimen size: landmarks remove translation and "
                    "rotation but the surfaces retain size differences. Choose this only when "
                    "size is part of the intended signal; large between-group size differences "
                    "can otherwise dominate the morphospace.\n\n"
                    "Legacy — landmark centroid size: the same landmarks determine translation, "
                    "rotation, and scale. This supports older workflows, but the chosen landmark "
                    "configuration can make whole-surface scaling sensitive.\n\n"
                    "In every option, landmarks guide alignment only. They are never used as an "
                    "atlas attachment term, and opening this explanation never changes the "
                    "selected option."
                ),
                parent=self.procrustes_box,
            )
        )
        procrustes_layout.addLayout(procrustes_advanced)
        procrustes_layout.addWidget(InfoDisclosure("Alignment method", procrustes_hint))
        self.preview_procrustes_button = QPushButton("Preview alignment")
        self.preview_procrustes_button.setObjectName("secondary")
        self.preview_procrustes_button.clicked.connect(self._preview_procrustes)
        self.procrustes_preview_status_label = _ReadOnlyStatusText(
            "No alignment preview has been reviewed."
        )
        self.procrustes_preview_status_label.setMinimumHeight(54)
        self.procrustes_preview_status_label.setMaximumHeight(76)
        self.procrustes_preview_status_label.setObjectName("status")
        self.review_procrustes_visual_button = QPushButton("Open visual GPA review")
        self.review_procrustes_visual_button.setObjectName("secondary")
        self.review_procrustes_visual_button.setEnabled(False)
        self.review_procrustes_visual_button.clicked.connect(self._open_procrustes_visual_review)
        self.approve_procrustes_check = QCheckBox("I approve the visually reviewed alignment")
        self.approve_procrustes_check.setEnabled(False)
        self.approve_procrustes_check.toggled.connect(self._reference_recommendation_inputs_changed)
        self.approve_procrustes_check.toggled.connect(self._save_setup_checkpoint)
        procrustes_layout.addWidget(self.preview_procrustes_button)
        procrustes_layout.addWidget(self.procrustes_preview_status_label)
        self.procrustes_preview_details = QLabel()
        self.procrustes_preview_details.setWordWrap(True)
        procrustes_layout.addWidget(
            InfoDisclosure("Alignment details", self.procrustes_preview_details)
        )
        procrustes_layout.addWidget(self.review_procrustes_visual_button)
        procrustes_layout.addWidget(self.approve_procrustes_check)
        self._procrustes_setting_widgets = (
            self.procrustes_scaling_combo,
            self.procrustes_target_size_spin,
            self.procrustes_reflection_check,
            self.procrustes_tolerance_spin,
            self.procrustes_iterations_spin,
        )
        self.procrustes_box.hide()
        self.alignment_field_label = QLabel("Alignment")
        self.alignment_field_label.setToolTip(
            "Check surface orientation, overlap and scale. For GPA, place corresponding "
            "landmarks and verify the alignment preview."
        )
        self.alignment_field_label.setObjectName("alignmentLabel")
        data_form.addRow(self.alignment_field_label, self.procrustes_box)

        self.already_gpa_check = QCheckBox(
            "I confirm that these meshes are already aligned"
        )
        self.already_gpa_check.setObjectName("alreadyGpaAlignedCheck")
        self.already_gpa_check.setToolTip(
            "Use this only when translation, rotation, and the intended size treatment "
            "have already been completed outside DiffeoForge. PLY, OBJ, and STL "
            "surfaces are converted to VTK when the project is created, using the "
            "supplied coordinates."
        )
        self.already_gpa_check.toggled.connect(self._reference_recommendation_inputs_changed)
        self.existing_alignment_box = QWidget()
        existing_alignment_layout = QVBoxLayout(self.existing_alignment_box)
        existing_alignment_layout.setContentsMargins(0, 0, 0, 0)
        self.review_existing_alignment_button = QPushButton("Open alignment viewer")
        self.review_existing_alignment_button.setObjectName("secondary")
        self.review_existing_alignment_button.setToolTip(
            "Inspect the template and subjects together in their supplied coordinates."
        )
        self.review_existing_alignment_button.clicked.connect(self._open_existing_alignment_review)
        self.existing_alignment_notice = QLabel()
        self.existing_alignment_notice.setWordWrap(True)
        self.existing_alignment_notice.setObjectName("statusWarning")
        self.existing_alignment_notice.hide()
        existing_alignment_layout.addWidget(self.review_existing_alignment_button)
        existing_alignment_layout.addWidget(self.already_gpa_check)
        existing_alignment_layout.addWidget(self.existing_alignment_notice)
        data_form.addRow("Existing alignment", self.existing_alignment_box)

        self.reference_guidance_box = QWidget()
        guidance_layout = QVBoxLayout(self.reference_guidance_box)
        guidance_layout.setContentsMargins(0, 0, 0, 0)
        guidance_layout.setSpacing(7)
        guidance_title = QLabel("Calibration settings")
        guidance_title.setObjectName("sectionTitle")
        guidance_layout.addWidget(guidance_title)
        guidance_intro = QLabel(

                'Declare relevant biological scales, then analyze aligned meshes to propose '
                'pilot settings.'

        )
        guidance_intro.setObjectName("hint")
        guidance_intro.setWordWrap(True)
        guidance_background = QWidget()
        guidance_background_layout = QVBoxLayout(guidance_background)
        guidance_background_layout.setContentsMargins(0, 0, 0, 0)
        guidance_background_layout.setSpacing(8)
        guidance_background_layout.addWidget(guidance_intro)
        self.reference_scale_difference_label = QLabel(

                '<b>Matching resolution:</b> which surface details matter.<br><b>Shape '
                'disparity:</b> how large real differences may be.<br><b>Deformation reach:</b>'
                ' how far a local change spreads. These settings are independent.'

        )
        self.reference_scale_difference_label.setObjectName("conceptDifference")
        self.reference_scale_difference_label.setAccessibleName(
            "Difference between matching resolution and deformation reach"
        )
        self.reference_scale_difference_label.setWordWrap(True)
        guidance_background_layout.addWidget(self.reference_scale_difference_label)
        self.reference_surface_detail_combo = QComboBox()
        self.reference_surface_detail_combo.setObjectName("referenceSurfaceDetailCombo")
        self.reference_surface_detail_combo.addItem(
            "Notice small ridges, pits, and edges (fine)", "fine"
        )
        self.reference_surface_detail_combo.addItem(
            "Balance small features and overall form", "balanced"
        )
        self.reference_surface_detail_combo.addItem(
            "Judge mainly broad overall form (coarse)", "coarse"
        )
        self.reference_surface_detail_combo.setCurrentIndex(
            self.reference_surface_detail_combo.findData("balanced")
        )
        self.reference_surface_detail_combo.currentIndexChanged.connect(
            self._reference_recommendation_inputs_changed
        )
        self.reference_deformation_scale_combo = QComboBox()
        self.reference_deformation_scale_combo.setObjectName("referenceDeformationScaleCombo")
        self.reference_deformation_scale_combo.addItem(
            "Keep changes confined to small regions (local)", "local"
        )
        self.reference_deformation_scale_combo.addItem(
            "Mix local changes and broad coordinated movement", "balanced"
        )
        self.reference_deformation_scale_combo.addItem(
            "Make wider regions move together (broad)", "global"
        )
        self.reference_deformation_scale_combo.setCurrentIndex(
            self.reference_deformation_scale_combo.findData("balanced")
        )
        self.reference_deformation_scale_combo.currentIndexChanged.connect(
            self._reference_recommendation_inputs_changed
        )
        self.reference_shape_disparity_combo = QComboBox()
        self.reference_shape_disparity_combo.setObjectName("referenceShapeDisparityCombo")
        self.reference_shape_disparity_combo.addItem("Specimens differ only modestly", "low")
        self.reference_shape_disparity_combo.addItem(
            "Moderate differences are expected", "moderate"
        )
        self.reference_shape_disparity_combo.addItem(
            "Large biological differences are expected", "high"
        )
        self.reference_shape_disparity_combo.addItem(
            "Extreme biological differences are expected", "extreme"
        )
        self.reference_shape_disparity_combo.setCurrentIndex(
            self.reference_shape_disparity_combo.findData("moderate")
        )
        self.reference_shape_disparity_combo.currentIndexChanged.connect(
            self._reference_recommendation_inputs_changed
        )
        guidance_form = QFormLayout()
        guidance_form.setContentsMargins(0, 0, 0, 0)
        guidance_form.setHorizontalSpacing(18)
        guidance_form.setVerticalSpacing(7)
        guidance_form.addRow(
            "Matching resolution",
            self._parameter_field_with_help(
                self.reference_surface_detail_combo,
                key="surface_detail",
                parameter_name="Matching resolution",
            ),
        )
        guidance_form.addRow(
            "Expected shape disparity",
            self._parameter_field_with_help(
                self.reference_shape_disparity_combo,
                key="shape_disparity",
                parameter_name="Expected difference amplitude",
            ),
        )
        guidance_form.addRow(
            "Deformation reach",
            self._parameter_field_with_help(
                self.reference_deformation_scale_combo,
                key="deformation_scale",
                parameter_name="Deformation reach",
            ),
        )
        guidance_layout.addLayout(guidance_form)
        guidance_hint = QLabel(
            "DiffeoForge measures mesh sampling and turns these three "
            "independent choices into pilot candidates. High or extreme expected "
            "disparity tests control capacity early and widens movement-scale contrasts. "
            "It does not prescribe local or broad movement; compare the resulting fits."
        )
        guidance_hint.setObjectName("hint")
        guidance_hint.setWordWrap(True)
        guidance_background_layout.addWidget(guidance_hint)
        guidance_layout.addWidget(
            InfoDisclosure(
                "How these three choices work",
                guidance_background,
                accessible_name=("Information about matching resolution and deformation reach"),
            )
        )
        self.analyze_reference_parameters_button = QPushButton("Analyze aligned meshes")
        self.analyze_reference_parameters_button.setObjectName("secondary")
        self.analyze_reference_parameters_button.clicked.connect(self._analyze_reference_parameters)
        guidance_layout.addWidget(self.analyze_reference_parameters_button)
        self.cancel_parameter_analysis_button = QPushButton("Cancel analysis")
        self.cancel_parameter_analysis_button.clicked.connect(self._cancel_parameter_analysis)
        self.cancel_parameter_analysis_button.hide()
        guidance_layout.addWidget(self.cancel_parameter_analysis_button)
        self.reference_guidance_summary_label = QLabel(
            "No aligned-mesh analysis has been completed."
        )
        self.reference_guidance_summary_label.setObjectName("status")
        self.reference_guidance_summary_label.setWordWrap(True)
        guidance_layout.addWidget(self.reference_guidance_summary_label)
        self.reference_guidance_status_label = QLabel(
            "No aligned-mesh analysis has been completed."
        )
        self.reference_guidance_status_label.setObjectName("status")
        self.reference_guidance_status_label.setWordWrap(True)
        self.reference_guidance_status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        guidance_layout.addWidget(
            InfoDisclosure(
                "Analysis details",
                self.reference_guidance_status_label,
                accessible_name="Detailed aligned-mesh analysis",
            )
        )

        calibration_box = QFrame()
        calibration_box.setObjectName("parameterEditor")
        calibration_layout = QVBoxLayout(calibration_box)
        calibration_layout.setContentsMargins(0, 10, 0, 0)
        calibration_layout.setSpacing(8)
        calibration_title = QLabel("Pilot specimens")
        calibration_title.setObjectName("sectionTitle")
        calibration_layout.addWidget(calibration_title)
        self.pilot_specimen_list = PilotSpecimenList()
        calibration_layout.addWidget(self.pilot_specimen_list)
        selection_tools = QWidget()
        selection_layout = QVBoxLayout(selection_tools)
        selection_layout.setContentsMargins(0, 0, 0, 0)
        calibration_form = QFormLayout()
        calibration_form.setContentsMargins(0, 0, 0, 0)
        calibration_form.setHorizontalSpacing(18)
        calibration_form.setVerticalSpacing(7)
        self.reference_feature_scale_spin = QDoubleSpinBox()
        self.reference_feature_scale_spin.setObjectName("referenceFeatureScaleSpin")
        self.reference_feature_scale_spin.setDecimals(8)
        self.reference_feature_scale_spin.setRange(0.0, 1_000_000_000.0)
        self.reference_feature_scale_spin.setSpecialValueText("Not measured")
        self.reference_feature_scale_spin.setToolTip(
            "Optional researcher-measured smallest anatomical feature to preserve. "
            "This is recorded as a scientific decision and constrained by the measured "
            "mesh-sampling floor."
        )
        self.reference_feature_scale_spin.valueChanged.connect(
            self._reference_calibration_inputs_changed
        )
        self.measure_reference_feature_button = QPushButton("Measure on template")
        self.measure_reference_feature_button.setObjectName("secondary")
        self.measure_reference_feature_button.clicked.connect(self._measure_reference_feature)
        feature_row = QWidget()
        feature_row_layout = QHBoxLayout(feature_row)
        feature_row_layout.setContentsMargins(0, 0, 0, 0)
        feature_row_layout.setSpacing(8)
        feature_row_layout.addWidget(self.reference_feature_scale_spin, 1)
        feature_row_layout.addWidget(self.measure_reference_feature_button)
        guidance_form.addRow("Smallest relevant feature", feature_row)

        self.reference_pilot_subject_count_spin = QSpinBox()
        self.reference_pilot_subject_count_spin.setObjectName("referencePilotSubjectCountSpin")
        self.reference_pilot_subject_count_spin.setRange(2, 20)
        self.reference_pilot_subject_count_spin.setValue(3)
        self.reference_pilot_subject_count_spin.setToolTip(
            "Total pilot subjects, including manual choices. Remaining slots use "
            "automatic shape coverage. Capped at the available subject count; "
            "the template is included separately."
        )
        self.reference_pilot_subject_count_spin.valueChanged.connect(
            self._reference_calibration_inputs_changed
        )
        calibration_form.addRow(
            "Representative pilot subjects",
            self.reference_pilot_subject_count_spin,
        )
        self.reference_pilot_auto_count = QCheckBox("Recommend size from form diversity")
        self.reference_pilot_auto_count.setToolTip(
            "Suggest a pilot from measured form diversity within an automatic budget. "
            "Turn off the recommendation to set the number of pilot subjects yourself."
        )
        self.reference_pilot_auto_count.setChecked(True)
        self.reference_pilot_auto_count.toggled.connect(self._reference_calibration_inputs_changed)
        self.reference_pilot_auto_count.toggled.connect(
            lambda checked: self.reference_pilot_subject_count_spin.setEnabled(not checked)
        )
        calibration_form.addRow(self.reference_pilot_auto_count)

        self.reference_pilot_subject_picker = PilotSubjectPicker(maximum=20)
        self.reference_pilot_subject_picker.selectionChanged.connect(
            self._reference_manual_pilot_subjects_changed
        )
        calibration_form.addRow("Always include these meshes", self.reference_pilot_subject_picker)

        self.reference_pilot_declarations_edit = QLineEdit()
        self.reference_pilot_declarations_edit.setObjectName("referencePilotDeclarationsEdit")
        self.reference_pilot_declarations_edit.setReadOnly(True)
        self.reference_pilot_declarations_edit.setPlaceholderText(
            "optional CSV: filename, stratum, is_extreme"
        )
        self.reference_pilot_declarations_edit.setToolTip(
            "Optional researcher declarations. DiffeoForge guarantees inclusion of "
            "every declared extreme and coverage of every declared stratum, or refuses "
            "to build an undersized pilot."
        )
        self.load_reference_pilot_declarations_button = QPushButton("Load CSV")
        self.load_reference_pilot_declarations_button.setObjectName("secondary")
        self.load_reference_pilot_declarations_button.clicked.connect(
            self._load_reference_pilot_declarations
        )
        self.clear_reference_pilot_declarations_button = QPushButton("Clear")
        self.clear_reference_pilot_declarations_button.setObjectName("secondary")
        self.clear_reference_pilot_declarations_button.clicked.connect(
            self._clear_reference_pilot_declarations
        )
        declaration_row = QWidget()
        declaration_layout = QHBoxLayout(declaration_row)
        declaration_layout.setContentsMargins(0, 0, 0, 0)
        declaration_layout.setSpacing(8)
        declaration_layout.addWidget(self.reference_pilot_declarations_edit, 1)
        declaration_layout.addWidget(self.load_reference_pilot_declarations_button)
        declaration_layout.addWidget(self.clear_reference_pilot_declarations_button)
        calibration_form.addRow("Biological strata / extremes", declaration_row)
        selection_layout.addLayout(calibration_form)

        calibration_actions = QHBoxLayout()
        self.build_reference_calibration_button = QPushButton("Build pilot plan")
        self.build_reference_calibration_button.setObjectName("secondary")
        self.build_reference_calibration_button.clicked.connect(
            self._build_reference_calibration_plan
        )
        self.export_reference_calibration_button = QPushButton("Export plan and methods report")
        self.export_reference_calibration_button.setObjectName("secondary")
        self.export_reference_calibration_button.clicked.connect(
            self._export_reference_calibration_plan
        )
        calibration_actions.addWidget(self.build_reference_calibration_button)
        calibration_actions.addWidget(self.export_reference_calibration_button)
        calibration_actions.addStretch()
        selection_layout.addLayout(calibration_actions)
        self.pilot_selection_details = InfoDisclosure("Pilot selection", selection_tools)
        calibration_layout.addWidget(self.pilot_selection_details)
        self.reference_calibration_summary_label = QLabel("No pilot plan has been built.")
        self.reference_calibration_summary_label.setObjectName("status")
        self.reference_calibration_summary_label.setWordWrap(True)
        calibration_layout.addWidget(self.reference_calibration_summary_label)
        self.reference_calibration_status = _ReadOnlyStatusText(
            "Analyze the aligned meshes before building a calibration plan."
        )
        self.reference_calibration_status.setAccessibleName("Parameter calibration plan summary")
        calibration_layout.addWidget(
            InfoDisclosure(
                "Pilot plan details",
                self.reference_calibration_status,
                accessible_name="Detailed pilot calibration plan",
            )
        )
        calibration_layout.addWidget(self._build_reference_calibration_execution_card())
        guidance_layout.addWidget(calibration_box)
        parameter_form.addRow(self.reference_guidance_box)
        self.model_parameters_disclosure = InfoDisclosure(
            "Model parameters", self.reference_parameter_box
        )
        parameter_form.addRow(self.model_parameters_disclosure)

        data_card_layout.addLayout(data_form)
        parameter_card_layout.addLayout(parameter_form)
        return data_card, parameter_card

    def _build_result_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 22, 24, 24)
        heading = QLabel("Project created successfully")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        self.result_label = QLabel()
        self.result_label.setObjectName("resultSummary")
        self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        self.result_details_label = QLabel()
        self.result_details_label.setWordWrap(True)
        self.result_details_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.result_details = InfoDisclosure(
            "Project files and preparation details",
            self.result_details_label,
            accessible_name="Project paths, provenance and preparation notices",
        )
        layout.addWidget(self.result_details)
        button_row = QHBoxLayout()
        open_config = QPushButton("Open configuration")
        open_config.setObjectName("secondary")
        open_config.clicked.connect(self._open_config)
        open_folder = QPushButton("Open project folder")
        open_folder.setObjectName("secondary")
        open_folder.clicked.connect(self._open_project_directory)
        button_row.addWidget(open_config)
        button_row.addWidget(open_folder)
        button_row.addStretch()
        layout.addLayout(button_row)
        return card

    @Slot()
    def _choose_mesh_directory(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select mesh folder")
        if not selected:
            return
        self.mesh_edit.setText(selected)
        if not self.project_edit.text().strip():
            mesh_directory = Path(selected)
            self.project_edit.setText(str(mesh_directory.parent / "diffeoforge-project"))
        self._detect_template_from_text()

    def _input_preflight_request(
        self,
    ) -> tuple[tuple[Path, ...], Path | None, tuple[object, ...]]:
        mesh_text = self.mesh_edit.text().strip()
        if not mesh_text:
            raise ValueError("Select a mesh folder first.")
        directory = Path(mesh_text).expanduser().resolve()
        if not directory.is_dir():
            raise ValueError(f"Mesh folder does not exist: {directory}")
        mesh_paths = self._current_surface_cohort()
        if len(mesh_paths) < 2:
            raise ValueError("Select a folder containing at least two supported meshes.")
        landmark_text = self.landmarks_edit.text().strip()
        landmark_csv: Path | None = None
        if landmark_text:
            candidate = Path(landmark_text).expanduser().resolve()
            if candidate.suffix.casefold() != ".csv":
                raise ValueError("Select a landmark CSV, or use Import folder first.")
            if not candidate.is_file():
                raise ValueError(f"Landmark CSV does not exist: {candidate}")
            landmark_csv = candidate
        mesh_state = tuple(
            (str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in mesh_paths
        )
        landmark_state: tuple[object, ...] | None = None
        if landmark_csv is not None:
            landmark_stat = landmark_csv.stat()
            landmark_state = (
                str(landmark_csv),
                landmark_stat.st_size,
                landmark_stat.st_mtime_ns,
            )
        signature: tuple[object, ...] = (
            mesh_state,
            landmark_state,
            self.procrustes_apply_check.isChecked(),
            self._current_procrustes_scaling_mode(),
            self.procrustes_target_size_spin.value(),
        )
        return mesh_paths, landmark_csv, signature

    @Slot()
    def _invalidate_input_preflight(self) -> None:
        self._input_preflight = None
        self._input_preflight_signature = None
        self._input_preflight_failed_signature = None
        if hasattr(self, "input_preflight_status_label"):
            self.input_preflight_status_label.setObjectName("status")
            self.input_preflight_status_label.setStyleSheet("")
            self.input_preflight_status_label.setText(
                "Inputs changed. Click Run deep mesh validation when ready."
            )
        if hasattr(self, "continue_parameter_button"):
            self._sync_ready_state()

    def _current_input_preflight_signature(self) -> tuple[object, ...] | None:
        try:
            _paths, _landmarks, signature = self._input_preflight_request()
        except (OSError, TypeError, ValueError):
            return None
        return signature

    @Slot()
    def _start_input_preflight(self, *, force_recheck: bool = False) -> None:
        """Dispatch only from the explicit validation button; never queue a retry."""
        if self._input_preflight_worker is not None or self._worker is not None:
            return
        try:
            mesh_paths, landmark_csv, signature = self._input_preflight_request()
        except (OSError, TypeError, ValueError) as error:
            self._input_preflight = None
            self._input_preflight_signature = None
            self._input_preflight_failed_signature = None
            self.input_preflight_status_label.setObjectName("status")
            self.input_preflight_status_label.setStyleSheet("")
            self.input_preflight_status_label.setText(str(error))
            self._sync_ready_state()
            return
        if (not force_recheck and self._input_preflight is not None
                and self._input_preflight_signature == signature):
            return
        worker = _InputPreflightWorker(
            mesh_paths,
            landmark_csv,
            mesh_paths[0],
            landmark_csv is not None and self.procrustes_apply_check.isChecked(),
            self._current_procrustes_removes_size(),
            self._current_procrustes_scaling_mode(),
            signature,
            Path(self.project_edit.text().strip()).expanduser().resolve()
            if self.project_edit.text().strip()
            else None,
            force_recheck=force_recheck,
        )
        worker.signals.succeeded.connect(self._input_preflight_succeeded)
        worker.signals.failed.connect(self._input_preflight_failed)
        worker.signals.progress.connect(self._input_preflight_progress)
        self._input_preflight = None
        self._input_preflight_signature = None
        self._input_preflight_failed_signature = None
        self._input_preflight_worker = worker
        self.input_preflight_status_label.setObjectName("status")
        self.input_preflight_status_label.setStyleSheet("")
        self.input_preflight_status_label.setText(
            f"Checking {len(mesh_paths)} files. Reusing saved mesh validation where compatible; "
            "only new or changed meshes need deep inspection."
        )
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _input_preflight_progress(self, progress: tuple[int, int, str]) -> None:
        if self._input_preflight_worker is None:
            return
        completed, total, filename = progress[:3]
        action = progress[3] if len(progress) > 3 else "Mesh checked"
        self.input_preflight_status_label.setText(
            f"{completed} of {total} · {action}: {filename}"
        )

    @Slot(object)
    def _input_preflight_succeeded(self, report: MeshInputPreflight) -> None:
        worker = self._input_preflight_worker
        if worker is None:
            return
        completed_signature = worker.signature
        self._input_preflight_worker = None
        current_signature = self._current_input_preflight_signature()
        if completed_signature != current_signature:
            self._invalidate_input_preflight()
            return
        self._input_preflight = report
        self._input_preflight_signature = completed_signature
        self._input_preflight_failed_signature = None
        rendered = format_mesh_input_preflight(report)
        if report.blockers:
            self.input_preflight_status_label.setObjectName("statusError")
        elif report.warnings:
            self.input_preflight_status_label.setObjectName("statusWarning")
        else:
            self.input_preflight_status_label.setObjectName("statusSuccess")
        self.input_preflight_status_label.setStyleSheet("")
        self.input_preflight_status_label.setText(rendered)
        if report.issues and report.fingerprint not in self._shown_input_preflight_fingerprints:
            self._shown_input_preflight_fingerprints.add(report.fingerprint)
            QMessageBox.warning(self, "Mesh data preflight", rendered)
        self._sync_ready_state()
        self._save_setup_checkpoint()

    @Slot(str)
    def _input_preflight_failed(self, message: str) -> None:
        worker = self._input_preflight_worker
        if worker is None:
            return
        completed_signature = worker.signature
        self._input_preflight_worker = None
        current_signature = self._current_input_preflight_signature()
        if completed_signature != current_signature:
            self._invalidate_input_preflight()
            return
        self._input_preflight = None
        self._input_preflight_signature = None
        self._input_preflight_failed_signature = completed_signature
        self.input_preflight_status_label.setObjectName("statusError")
        self.input_preflight_status_label.setStyleSheet("")
        self.input_preflight_status_label.setText(
            f"Mesh data preflight failed: {message}\n"
            "DiffeoForge will not continue from an unreadable or unmatched cohort."
        )
        QMessageBox.warning(
            self,
            "Mesh data preflight unavailable",
            f"The selected cohort could not be inspected safely:\n\n{message}",
        )
        self._sync_ready_state()

    @Slot()
    def _choose_project_directory(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select project folder")
        if selected:
            self.project_edit.setText(selected)

    @Slot()
    def _choose_template(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select template",
            self.mesh_edit.text().strip(),
            _SURFACE_FILE_FILTER,
        )
        if selected:
            self.template_edit.setText(selected)
            self._adopt_template_format_pattern(Path(selected))

    @Slot()
    def _choose_landmarks(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select landmark CSV or one per-mesh TXT/FCSV/JSON file",
            self.mesh_edit.text().strip(),
            "Landmark files (*.csv *.txt *.fcsv *.json);;Canonical CSV (*.csv);;"
            "Tagged TXT (*.txt);;3D Slicer FCSV (*.fcsv);;"
            "3D Slicer Markups JSON (*.mrk.json *.json)",
        )
        if not selected:
            return
        selected_path = Path(selected).expanduser()
        if selected_path.suffix.casefold() == ".csv":
            self.landmarks_edit.setText(selected)
            return
        if selected_path.suffix.casefold() == ".txt":
            self._complete_landmark_txt_import(selected_path.parent)
            return
        if selected_path.suffix.casefold() == ".fcsv":
            self._complete_landmark_fcsv_import(selected_path.parent)
            return
        if selected_path.suffix.casefold() == ".json":
            self._complete_landmark_json_import(selected_path.parent)
            return
        QMessageBox.warning(
            self,
            "Unsupported landmark file",
            "Select a canonical .csv file or a per-mesh .txt/.fcsv/.mrk.json file.",
        )

    @Slot()
    def _import_landmark_txt_folder(self) -> None:
        selected_directory = QFileDialog.getExistingDirectory(
            self,
            "Select folder with one landmark TXT, FCSV, or Slicer JSON per mesh",
            self.mesh_edit.text().strip(),
        )
        if not selected_directory:
            return
        selected_path = Path(selected_directory)
        try:
            formats = {
                path.suffix.casefold()
                for path in selected_path.iterdir()
                if path.is_file() and path.suffix.casefold() in {".txt", ".fcsv", ".json"}
            }
        except OSError as error:
            QMessageBox.warning(self, "Landmark folder unavailable", str(error))
            return
        if len(formats) > 1:
            QMessageBox.warning(
                self,
                "Choose one landmark format",
                "This folder contains multiple landmark file formats. Use "
                "'Select CSV/TXT/FCSV/JSON…' and choose one representative file so "
                "DiffeoForge knows which complete cohort to import.",
            )
            return
        if ".json" in formats:
            self._complete_landmark_json_import(selected_path)
            return
        if ".fcsv" in formats:
            self._complete_landmark_fcsv_import(selected_path)
            return
        self._complete_landmark_txt_import(selected_path)

    def _complete_landmark_txt_import(self, selected_directory: Path) -> None:
        try:
            cohort = self._current_surface_cohort()
            project_text = self.project_edit.text().strip()
            output_parent = (
                Path(project_text).expanduser()
                if project_text
                else Path(self.mesh_edit.text().strip()).expanduser().parent
            )
            output = output_parent / "landmarks.csv"
            overwrite = False
            if output.exists():
                answer = QMessageBox.question(
                    self,
                    "Replace existing landmark CSV?",
                    f"A landmark working CSV already exists at:\n{output.resolve()}\n\n"
                    "Replace it with a fresh import from the currently selected TXT "
                    "folder? The replacement is written atomically; the original TXT "
                    "files are not changed.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                overwrite = True
            result = import_landmark_txt_folder(
                selected_directory,
                cohort,
                output,
                overwrite=overwrite,
            )
            self.landmark_count_spin.setValue(len(result.landmark_labels))
            self.landmarks_edit.setText(str(result.csv_path))
            self._invalidate_input_preflight()
            ignored = (
                f"\n\nUnmatched TXT files ignored: {len(result.ignored_txt_files)}."
                if result.ignored_txt_files
                else ""
            )
            QMessageBox.information(
                self,
                "Landmark TXT import complete",
                f"Imported {len(result.txt_files)} TXT files with "
                f"{len(result.landmark_labels)} ordered 3D landmarks each.\n\n"
                f"DiffeoForge created the working CSV automatically at:\n"
                f"{result.csv_path}\n\n"
                "You do not need to select a CSV separately. The original TXT files "
                "and coordinate values were not changed. No unit conversion or "
                "semilandmark sliding was applied."
                f"{ignored}",
            )
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Landmark TXT import unavailable", str(error))

    def _complete_landmark_fcsv_import(self, selected_directory: Path) -> None:
        try:
            cohort = self._current_surface_cohort()
            project_text = self.project_edit.text().strip()
            output_parent = (
                Path(project_text).expanduser()
                if project_text
                else Path(self.mesh_edit.text().strip()).expanduser().parent
            )
            output = output_parent / "landmarks.csv"
            overwrite = False
            if output.exists():
                answer = QMessageBox.question(
                    self,
                    "Replace existing landmark CSV?",
                    f"A landmark working CSV already exists at:\n{output.resolve()}\n\n"
                    "Replace it with a fresh import from the currently selected FCSV "
                    "folder? The replacement is written atomically; the original FCSV "
                    "files are not changed.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                overwrite = True
            result = import_landmark_fcsv_folder(
                selected_directory,
                cohort,
                output,
                overwrite=overwrite,
            )
            self.landmark_count_spin.setValue(len(result.landmark_labels))
            self.landmarks_edit.setText(str(result.csv_path))
            self._invalidate_input_preflight()
            ignored = (
                f"\n\nUnmatched FCSV files ignored: {len(result.ignored_fcsv_files)}."
                if result.ignored_fcsv_files
                else ""
            )
            QMessageBox.information(
                self,
                "Landmark FCSV import complete",
                f"Imported {len(result.fcsv_files)} FCSV files with "
                f"{len(result.landmark_labels)} ordered defined 3D points each.\n\n"
                f"Declared coordinate system: {result.coordinate_system}.\n\n"
                f"DiffeoForge created the working CSV automatically at:\n"
                f"{result.csv_path}\n\n"
                "Coordinates and source files were not changed. DiffeoForge did not "
                "convert RAS/LPS, infer units, or interpret curve/sliding metadata. "
                "Point order is used as the homology contract and the normal GPA "
                "preview remains required."
                f"{ignored}",
            )
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Landmark FCSV import unavailable", str(error))

    def _complete_landmark_json_import(self, selected_directory: Path) -> None:
        try:
            cohort = self._current_surface_cohort()
            project_text = self.project_edit.text().strip()
            output_parent = (
                Path(project_text).expanduser()
                if project_text
                else Path(self.mesh_edit.text().strip()).expanduser().parent
            )
            output = output_parent / "landmarks.csv"
            overwrite = False
            if output.exists():
                answer = QMessageBox.question(
                    self,
                    "Replace existing landmark CSV?",
                    f"A landmark working CSV already exists at:\n{output.resolve()}\n\n"
                    "Replace it with a fresh import from the selected Slicer JSON folder? "
                    "The replacement is written atomically; original JSON files are not changed.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                overwrite = True
            result = import_landmark_json_folder(
                selected_directory,
                cohort,
                output,
                overwrite=overwrite,
            )
            self.landmark_count_spin.setValue(len(result.landmark_labels))
            self.landmarks_edit.setText(str(result.csv_path))
            self._invalidate_input_preflight()
            ignored = (
                f"\n\nUnmatched JSON files ignored: {len(result.ignored_json_files)}."
                if result.ignored_json_files
                else ""
            )
            QMessageBox.information(
                self,
                "Slicer JSON import complete",
                f"Imported {len(result.json_files)} JSON files with "
                f"{len(result.landmark_labels)} ordered defined 3D points each.\n\n"
                f"Declared coordinate system: {result.coordinate_system}.\n"
                f"Coordinate units: {result.units_label}.\n\n"
                f"DiffeoForge created the working CSV automatically at:\n{result.csv_path}\n\n"
                "Check that mesh and landmark frames and units match, then review GPA. "
                "Point order defines homology; no RAS/LPS or unit conversion was applied."
                f"{ignored}",
            )
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Slicer JSON import unavailable", str(error))

    @Slot()
    def _choose_remote_token(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select DiffeoForge server token file",
            filter="Token files (*.token *.txt);;All files (*)",
        )
        if selected:
            self.remote_token_edit.setText(selected)

    @Slot()
    def _choose_remote_ca(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select private TLS CA file",
            filter="PEM certificates (*.pem *.crt);;All files (*)",
        )
        if selected:
            self.remote_ca_edit.setText(selected)

    @Slot()
    def _choose_remote_session(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            "Select existing DiffeoForge remote session",
        )
        if selected:
            self.remote_session_edit.setText(selected)

    def _remote_execution_selected(self) -> bool:
        return self.execution_location_combo.currentData() == "remote"

    def _remote_controls_ready(self) -> bool:
        if not self._remote_execution_selected():
            return True
        return bool(
            self.remote_token_edit.text().strip()
            and self.remote_upload_authorization.isChecked()
            and (self.remote_session_edit.text().strip() or self.remote_server_edit.text().strip())
        )

    @Slot()
    def _execution_location_changed(self) -> None:
        remote = self._remote_execution_selected()
        self.remote_execution_controls.setVisible(remote)
        self.run_technical_toggle.setAccessibleDescription(
            "Show configuration hashes, destination binding, and remote session details."
            if remote
            else "Show configuration hashes, destination binding, and runtime details."
        )
        if (
            self._review is not None
            and self._review.engine is DesktopEngine.MODERN_CPU
            and self._worker is None
        ):
            self._refresh_run_readiness()
        self._sync_ready_state()

    @Slot()
    def _correct_existing_landmarks(self) -> None:
        if self._worker is not None or getattr(self, "_landmark_correction_open", False):
            return
        from diffeoforge.desktop.landmark_correction import LandmarkCorrectionPicker

        self._landmark_correction_open = True
        try:
            if not self.landmarks_edit.text().strip() or not self.project_edit.text().strip():
                raise ValueError("Select the existing landmark CSV and project folder first.")
            source = Path(self.landmarks_edit.text().strip()).expanduser().resolve()
            mesh_directory = Path(self.mesh_edit.text().strip()).expanduser().resolve()
            template = (Path(self.template_edit.text().strip()).expanduser().resolve()
                        if self.template_edit.text().strip() else detect_template(mesh_directory))
            if template is None or not source.is_file():
                raise ValueError("Select the existing landmark CSV and template mesh first.")
            paths = (template, *tuple(p.resolve() for p in sorted(
                mesh_directory.glob(self.pattern_edit.text().strip()))
                if p.is_file() and p.resolve() != template and is_supported_surface_path(p)))
            picker = LandmarkCorrectionPicker(
                source, paths, Path(self.project_edit.text().strip()), self)
            if picker.exec() != QDialog.DialogCode.Accepted:
                return
            session = picker.session
            selected = tuple(p for p in paths if p.name in session.selected)
            dialog = LandmarkEditorDialog(selected, session.output, self,
                initial_landmark_count=len(session.labels), auto_advance_mesh=False,
                correction=session)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.landmarks_edit.setText(str(dialog.output_path))
                self._invalidate_input_preflight()
                self._invalidate_procrustes_preview()
                self.status_label.setText(
                    "Corrected landmarks saved. Recheck GPA/alignment before preparing "
                    "the pilot. Previous landmark files and saved fits remain preserved.")
        except (OSError, TypeError, ValueError, MeshPreviewError) as error:
            QMessageBox.warning(self, "Landmark correction unavailable", str(error))
        finally:
            self._landmark_correction_open = False

    @Slot()
    def _place_landmarks(self) -> None:
        try:
            mesh_directory = Path(self.mesh_edit.text().strip()).expanduser().resolve()
            project_directory = Path(self.project_edit.text().strip()).expanduser().resolve()
            if not mesh_directory.is_dir() or not self.project_edit.text().strip():
                raise ValueError("Select the mesh folder and project folder first.")
            template_text = self.template_edit.text().strip()
            template = (
                Path(template_text).expanduser().resolve()
                if template_text
                else detect_template(mesh_directory)
            )
            if template is None:
                raise ValueError("Select an explicit template mesh first.")
            subjects = tuple(
                path.resolve()
                for path in sorted(mesh_directory.glob(self.pattern_edit.text().strip()))
                if (
                    path.is_file()
                    and path.resolve() != template
                    and is_supported_surface_path(path)
                )
            )
            if not subjects:
                raise ValueError("No subject meshes match the current file pattern.")
            dialog = LandmarkEditorDialog(
                (template, *subjects),
                project_directory / "landmarks.csv",
                self,
                initial_landmark_count=self.landmark_count_spin.value(),
                auto_advance_mesh=self.landmark_auto_advance_check.isChecked(),
            )
            result = dialog.exec()
            self.landmark_count_spin.setValue(len(dialog.labels))
            self.landmark_auto_advance_check.setChecked(dialog.auto_advance_mesh_check.isChecked())
            if result == QDialog.DialogCode.Accepted:
                self.landmarks_edit.setText(str(dialog.output_path))
                self._invalidate_input_preflight()
        except (OSError, TypeError, ValueError, MeshPreviewError) as error:
            QMessageBox.warning(self, "Landmark placement unavailable", str(error))

    @Slot()
    def _update_procrustes_visibility(self) -> None:
        has_landmarks = bool(self.landmarks_edit.text().strip())
        self.procrustes_box.setVisible(has_landmarks)
        self.alignment_field_label.setText(
            "Alignment *"
            if has_landmarks and self.procrustes_apply_check.isChecked()
            else "Alignment"
        )
        self._invalidate_procrustes_preview()

    @Slot()
    def _procrustes_inputs_changed(self) -> None:
        self._invalidate_procrustes_preview()

    def _current_procrustes_scaling_mode(self) -> str:
        value = self.procrustes_scaling_combo.currentData()
        if value is None:
            return MeshScalingMode.PAMS_AREA_WEIGHTED.value
        return str(value)

    def _current_procrustes_removes_size(self) -> bool:
        return self._current_procrustes_scaling_mode() not in {
            MeshScalingMode.PRESERVE_SIZE.value,
            MeshScalingMode.LANDMARK_RIGID_LEGACY.value,
        }

    @Slot(int)
    def _procrustes_scaling_mode_changed(self, _index: int) -> None:
        preset_target = (
            1000.0
            if self._current_procrustes_scaling_mode() == MeshScalingMode.PAMS_VERTEX_CENTROID.value
            else 1.0
        )
        self.procrustes_target_size_spin.blockSignals(True)
        self.procrustes_target_size_spin.setValue(preset_target)
        self.procrustes_target_size_spin.blockSignals(False)
        self._alignment_policy_changed()

    @Slot()
    def _alignment_policy_changed(self) -> None:
        self.alignment_field_label.setText(
            "Alignment *"
            if self.landmarks_edit.text().strip() and self.procrustes_apply_check.isChecked()
            else "Alignment"
        )
        self.procrustes_target_size_spin.setEnabled(
            self.procrustes_apply_check.isChecked() and self._current_procrustes_removes_size()
        )
        self._procrustes_inputs_changed()
        self._invalidate_input_preflight()

    @Slot()
    def _invalidate_procrustes_preview(self) -> None:
        had_preview = self._procrustes_preview is not None
        preview_running = isinstance(
            self._worker,
            (_ProcrustesPreviewWorker, _ProcrustesVisualWorker),
        )
        self._procrustes_preview = None
        self._procrustes_visual = None
        self._procrustes_visual_reviewed_fingerprint = None
        self.approve_procrustes_check.setChecked(False)
        self.approve_procrustes_check.setEnabled(False)
        self.review_procrustes_visual_button.setText("Open visual GPA review")
        self.review_procrustes_visual_button.setEnabled(False)
        self.procrustes_preview_details.clear()
        self.procrustes_preview_status_label.setObjectName("status")
        self.procrustes_preview_status_label.setStyleSheet("")
        if preview_running:
            self.procrustes_preview_status_label.setText(
                "Inputs changed while the read-only preview was running. Its result will "
                "be discarded."
            )
        elif had_preview:
            self.procrustes_preview_status_label.setText(
                "The approved preview was invalidated because an input or alignment "
                "setting changed. Run the preview again."
            )
        else:
            self.procrustes_preview_status_label.setText("No alignment preview has been reviewed.")
        self._invalidate_reference_recommendation(
            "Alignment inputs changed; analyze the aligned meshes again.",
            sync=False,
        )
        self._update_procrustes_controls()
        self._sync_ready_state()

    @Slot()
    def _update_procrustes_controls(self) -> None:
        enabled = self.procrustes_apply_check.isChecked()
        self.alignment_choice_hint.setText(alignment_description(
            self._current_procrustes_scaling_mode(), enabled=enabled,
            reflections=self.procrustes_reflection_check.isChecked(),
        ))
        for widget in self._procrustes_setting_widgets:
            widget.setEnabled(enabled)
        self.procrustes_target_size_spin.setEnabled(
            enabled and self._current_procrustes_removes_size()
        )
        self.preview_procrustes_button.setEnabled(
            enabled and bool(self.landmarks_edit.text().strip()) and self._worker is None
        )
        visual_ready = bool(
            enabled
            and self._procrustes_preview is not None
            and self._procrustes_preview.alignment.converged
            and self._preview_matches_current_procrustes_inputs()
        )
        self.review_procrustes_visual_button.setEnabled(visual_ready and self._worker is None)
        self.approve_procrustes_check.setEnabled(
            visual_ready
            and self._procrustes_preview is not None
            and self._procrustes_visual_reviewed_fingerprint == self._procrustes_preview.fingerprint
            and self._worker is None
        )
        self._set_action_emphasis(
            self.preview_procrustes_button,
            bool(self.preview_procrustes_button.isEnabled() and self._procrustes_preview is None),
        )
        self._set_action_emphasis(
            self.review_procrustes_visual_button,
            bool(
                self.review_procrustes_visual_button.isEnabled()
                and self._procrustes_visual_reviewed_fingerprint
                != (
                    self._procrustes_preview.fingerprint
                    if self._procrustes_preview is not None
                    else None
                )
            ),
        )

    def _open_r_export(self) -> None:
        from diffeoforge.desktop.r_export_dialog import RExportDialog

        meshes, landmarks = (), None
        if self.landmarks_edit.text().strip():
            try:
                meshes = self._current_surface_cohort()
                landmarks = Path(self.landmarks_edit.text().strip()).expanduser().resolve()
            except (OSError, ValueError):
                pass  # The dialog explains that the input cohort is not yet selected.
        dialog = RExportDialog(
            self, review=self._result_review, landmarks=landmarks, meshes=meshes,
            unit=self.units_combo.currentData(),
        )
        dialog.exec()

    def _current_surface_cohort(self) -> tuple[Path, ...]:
        directory = Path(self.mesh_edit.text().strip()).expanduser().resolve()
        if not directory.is_dir():
            raise ValueError("Select an existing mesh folder first.")
        template_text = self.template_edit.text().strip()
        template = (
            Path(template_text).expanduser().resolve()
            if template_text
            else detect_template(directory)
        )
        if template is None or not template.is_file():
            raise ValueError("Select an explicit template mesh first.")
        if not is_supported_surface_path(template):
            raise ValueError("The selected template is not a supported surface mesh.")
        pattern = self.pattern_edit.text().strip()
        if not pattern:
            raise ValueError("Enter a subject file pattern.")
        try:
            subjects = tuple(
                path.resolve()
                for path in sorted(directory.glob(pattern))
                if (
                    path.is_file()
                    and path.resolve() != template
                    and is_supported_surface_path(path)
                )
            )
        except (OSError, ValueError) as error:
            raise ValueError(f"Invalid subject file pattern: {error}") from error
        if len(subjects) < 2:
            raise ValueError(
                "Parameter guidance requires at least two subject meshes in addition "
                "to the template."
            )
        return (template, *subjects)

    def _reference_alignment_context(
        self,
    ) -> tuple[str, tuple[object, ...] | None, str | None]:
        uses_diffeoforge_gpa = bool(
            self.landmarks_edit.text().strip() and self.procrustes_apply_check.isChecked()
        )
        if uses_diffeoforge_gpa:
            fingerprint = self._approved_procrustes_fingerprint()
            preview = self._procrustes_preview
            if fingerprint is None or preview is None:
                raise ValueError(
                    "Complete and approve the read-only DiffeoForge GPA preview first."
                )
            return (
                "diffeoforge_gpa",
                tuple(preview.alignment.transforms),
                fingerprint,
            )
        if not self.already_gpa_check.isChecked():
            raise ValueError(
                "Confirm the existing mesh alignment, or place landmarks "
                "and complete the DiffeoForge GPA preview first."
            )
        return "declared_gpa", None, None

    def _existing_alignment_sources(self) -> tuple[tuple[Path, int, int], ...]:
        if not self.mesh_edit.text().strip():
            raise ValueError("Select a mesh folder first.")
        sources = []
        for path in self._current_surface_cohort():
            stat = path.stat()
            sources.append((path, stat.st_size, stat.st_mtime_ns))
        return tuple(sources)

    @Slot()
    def _open_existing_alignment_review(self) -> None:
        if not self.review_existing_alignment_button.isEnabled():
            return
        try:
            sources = self._existing_alignment_sources()
        except (OSError, ValueError) as error:
            self._existing_alignment_visual_failed(str(error))
            return
        worker = _ExistingAlignmentVisualWorker(sources)
        worker.signals.succeeded.connect(self._existing_alignment_visual_succeeded)
        worker.signals.failed.connect(self._existing_alignment_visual_failed)
        self.existing_alignment_notice.hide()
        self._worker = worker
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _existing_alignment_visual_succeeded(self, visual: GpaAlignmentVisual) -> None:
        worker = self._worker
        if not isinstance(worker, _ExistingAlignmentVisualWorker):
            return
        try:
            if worker.sources != self._existing_alignment_sources() or (
                self.landmarks_edit.text().strip() and self.procrustes_apply_check.isChecked()
            ):
                raise ValueError("Mesh inputs changed while loading. Open the viewer again.")
            dialog = GpaAlignmentReviewDialog(None, visual, self)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self._existing_alignment_visual_failed(str(error))
            return
        self._worker = None
        self._sync_ready_state()
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    @Slot(str)
    def _existing_alignment_visual_failed(self, message: str) -> None:
        if isinstance(self._worker, _ExistingAlignmentVisualWorker):
            self._worker = None
        self.existing_alignment_notice.setText(message)
        self.existing_alignment_notice.show()
        self._sync_ready_state()

    def _reference_recommendation_matches_current_inputs(self) -> bool:
        recommendation = self._reference_recommendation
        if recommendation is None or self._reference_recommendation_paths is None:
            return False
        try:
            paths = self._current_surface_cohort()
            alignment_basis, _transforms, alignment_fingerprint = (
                self._reference_alignment_context()
            )
        except (OSError, TypeError, ValueError):
            return False
        return bool(
            paths == self._reference_recommendation_paths
            and recommendation.alignment_basis == alignment_basis
            and recommendation.alignment_fingerprint == alignment_fingerprint
            and recommendation.surface_detail_intent
            == self.reference_surface_detail_combo.currentData()
            and recommendation.deformation_scale_intent
            == self.reference_deformation_scale_combo.currentData()
            and recommendation.expected_shape_disparity
            == self.reference_shape_disparity_combo.currentData()
        )

    def _invalidate_reference_recommendation(
        self,
        message: str = "Inputs changed; analyze the aligned meshes again.",
        *,
        sync: bool = True,
    ) -> None:
        self._reference_calibrated_config_path = None
        self.reference_parameter_profile_combo.setEnabled(True)
        self.reference_expert_toggle.setEnabled(True)
        for expert_widget in self._reference_expert_widgets:
            expert_widget.setEnabled(True)
        self._update_reference_expert_dependencies()
        calibrated_index = self.reference_parameter_profile_combo.findData("data_assisted")
        if calibrated_index >= 0:
            self.reference_parameter_profile_combo.setItemText(
                calibrated_index,
                "Guided pilot calibration (recommended)",
            )
        self._invalidate_reference_calibration_plan(
            "Aligned-mesh inputs changed; rebuild the calibration plan after analysis.",
            sync=False,
        )
        had_recommendation = self._reference_recommendation is not None
        self._reference_recommendation = None
        self._reference_recommendation_paths = None
        if self.reference_parameter_profile_combo.currentData() in {
            "data_assisted",
            "advanced",
        }:
            self.reference_parameter_profile_combo.blockSignals(True)
            self.reference_parameter_profile_combo.setCurrentIndex(
                self.reference_parameter_profile_combo.findData("pending")
            )
            self.reference_parameter_profile_combo.blockSignals(False)
            self._set_reference_parameter_fields_visible(False)
            self.reference_parameter_hint.setText(
                "No parameter values are active. Analyze the aligned meshes again before "
                "reviewing or editing absolute kernel widths."
            )
        if had_recommendation:
            self.reference_guidance_summary_label.setObjectName("statusWarning")
            self.reference_guidance_summary_label.setStyleSheet("")
            self.reference_guidance_summary_label.setText(
                "Inputs changed. Analyze the aligned meshes again."
            )
            self.reference_guidance_status_label.setObjectName("statusWarning")
            self.reference_guidance_status_label.setStyleSheet("")
            self.reference_guidance_status_label.setText(message)
        elif not isinstance(self._worker, _ReferenceParameterWorker):
            self.reference_guidance_summary_label.setObjectName("status")
            self.reference_guidance_summary_label.setStyleSheet("")
            self.reference_guidance_summary_label.setText(
                "No aligned-mesh analysis has been completed."
            )
            self.reference_guidance_status_label.setObjectName("status")
            self.reference_guidance_status_label.setStyleSheet("")
            self.reference_guidance_status_label.setText(
                "No aligned-mesh analysis has been completed."
            )
        self._update_reference_effective_widths()
        if sync:
            self._update_reference_guidance_controls()
            self._sync_ready_state()

    @Slot()
    def _reference_recommendation_inputs_changed(self) -> None:
        self._invalidate_reference_recommendation()

    def _current_reference_feature_scale(self) -> float | None:
        value = self.reference_feature_scale_spin.value()
        return None if value <= 0 else float(value)

    def _reference_calibration_plan_matches_current_inputs(self) -> bool:
        plan = self._reference_calibration_plan
        recommendation = self._reference_recommendation
        if plan is None or recommendation is None:
            # A QC successor is restored from its verified stored plan, not a
            # fresh setup recommendation. Reopening it must not demand another
            # geometry analysis (which would discard its required stress cases).
            context = self._reference_calibration_context()
            if context is not None and context[0].qc_recalibration_source and self._review:
                try:
                    config = load_config(self._review.config_path)
                    inputs = config["input"]
                    return bool(
                        sha256_file(self._review.config_path) == self._review.config_sha256
                        and Path(self.mesh_edit.text()).resolve()
                        == Path(inputs["directory"]).resolve()
                        and Path(self.template_edit.text()).resolve()
                        == Path(inputs["template"]).resolve()
                        and Path(self.project_edit.text()).resolve()
                        == self._review.config_path.parent.resolve()
                        and self.pattern_edit.text() == inputs["subject_pattern"]
                        and self.units_combo.currentData() == inputs["units"]
                        and not self.landmarks_edit.text().strip()
                    )
                except (OSError, RuntimeError, TypeError, ValueError):
                    return False
            return False
        return bool(
            plan.recommendation_fingerprint == recommendation.fingerprint
            and plan.coordinate_unit == str(self.units_combo.currentData() or "unitless")
            and plan.requested_pilot_subject_count
            == self.reference_pilot_subject_count_spin.value()
            and plan.smallest_relevant_feature == self._current_reference_feature_scale()
            and plan.pilot_subject_declarations == self._reference_pilot_subject_declarations
            and plan.required_subject_filenames
            == self.reference_pilot_subject_picker.selected_filenames
        )

    def _invalidate_reference_calibration_plan(
        self,
        message: str = "Calibration inputs changed; rebuild the staged pilot plan.",
        *,
        sync: bool = True,
    ) -> None:
        had_plan = self._reference_calibration_plan is not None
        self._reference_calibration_plan = None
        self._reference_calibration_export = None
        if had_plan:
            self.reference_calibration_summary_label.setObjectName("statusWarning")
            self.reference_calibration_summary_label.setStyleSheet("")
            self.reference_calibration_summary_label.setText(
                "Pilot inputs changed. Rebuild the plan."
            )
            self.reference_calibration_status.setObjectName("statusWarning")
            self.reference_calibration_status.setStyleSheet("")
            self.reference_calibration_status.setText(message)
        elif self._reference_recommendation is None:
            self.reference_calibration_summary_label.setObjectName("status")
            self.reference_calibration_summary_label.setStyleSheet("")
            self.reference_calibration_summary_label.setText("No pilot plan has been built.")
            self.reference_calibration_status.setObjectName("status")
            self.reference_calibration_status.setStyleSheet("")
            self.reference_calibration_status.setText(
                "Analyze the aligned meshes before building a calibration plan."
            )
        self._update_reference_guidance_controls()
        if sync:
            self._sync_ready_state()

    @Slot()
    def _reference_calibration_inputs_changed(self) -> None:
        self._invalidate_reference_calibration_plan()

    @Slot()
    def _reference_manual_pilot_subjects_changed(self) -> None:
        # Manual subjects occupy slots; increase the visible total only if
        # needed. They are never silently dropped to fit a smaller pilot.
        self.reference_pilot_subject_count_spin.setMinimum(
            max(2, len(self.reference_pilot_subject_picker.selected_filenames))
        )
        self._invalidate_reference_calibration_plan()

    @Slot()
    def _load_reference_pilot_declarations(self) -> None:
        initial = self.mesh_edit.text().strip() or str(Path.cwd())
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "Select biological pilot declarations",
            initial,
            "CSV files (*.csv);;All files (*)",
        )
        if not selected:
            return
        path = Path(selected).expanduser().resolve()
        try:
            declarations = read_pilot_subject_declarations(path)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.reference_calibration_summary_label.setObjectName("statusError")
            self.reference_calibration_summary_label.setStyleSheet("")
            self.reference_calibration_summary_label.setText(
                "Biological pilot declarations could not be loaded."
            )
            self.reference_calibration_status.setObjectName("statusError")
            self.reference_calibration_status.setStyleSheet("")
            self.reference_calibration_status.setText(str(error))
            return
        self._reference_pilot_subject_declarations = declarations
        self._reference_pilot_declarations_path = path
        self.reference_pilot_declarations_edit.setText(str(path))
        self._invalidate_reference_calibration_plan(
            f"Loaded {len(declarations)} researcher declarations. Rebuild the pilot "
            "plan to bind their strata/extreme coverage."
        )

    @Slot()
    def _clear_reference_pilot_declarations(self) -> None:
        if not self._reference_pilot_subject_declarations:
            return
        self._reference_pilot_subject_declarations = ()
        self._reference_pilot_declarations_path = None
        self.reference_pilot_declarations_edit.clear()
        self._invalidate_reference_calibration_plan(
            "Biological pilot declarations were cleared. Rebuild the pilot plan."
        )

    @staticmethod
    def _set_action_emphasis(button: QPushButton, emphasized: bool) -> None:
        """Make only the contextually recommended action visually primary."""

        desired = "primary" if emphasized else "secondary"
        if button.objectName() == desired:
            return
        button.setObjectName(desired)
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _reference_calibration_completed(self) -> bool:
        path = self._reference_calibrated_config_path
        return bool(
            path is not None and path.is_file() and self._bound_project_matches_form()
        )

    def _update_reference_guidance_controls(self) -> None:
        reference = self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
        uses_diffeoforge_gpa = bool(
            self.landmarks_edit.text().strip() and self.procrustes_apply_check.isChecked()
        )
        self.already_gpa_check.setEnabled(
            reference and not uses_diffeoforge_gpa and self._worker is None
        )
        self.review_existing_alignment_button.setVisible(reference and not uses_diffeoforge_gpa)
        self.review_existing_alignment_button.setEnabled(
            reference and not uses_diffeoforge_gpa
            and bool(self.mesh_edit.text().strip()) and bool(self.pattern_edit.text().strip())
            and self._worker is None and self._input_preflight_worker is None
        )
        self.review_existing_alignment_button.setText(
            "Loading alignment viewer…"
            if isinstance(self._worker, _ExistingAlignmentVisualWorker)
            else "Open alignment viewer"
        )
        alignment_ready = bool(
            self._approved_procrustes_fingerprint() is not None
            if uses_diffeoforge_gpa
            else self.already_gpa_check.isChecked()
        )
        self.analyze_reference_parameters_button.setEnabled(
            reference and alignment_ready and self._worker is None
        )
        if isinstance(self._worker, _ReferenceParameterWorker):
            self.analyze_reference_parameters_button.setText("Analyzing aligned meshes…")
        else:
            self.analyze_reference_parameters_button.setText(
                "Analyze aligned meshes"
            )
        measuring = isinstance(self._worker, _ReferenceParameterWorker)
        self.cancel_parameter_analysis_button.setVisible(measuring)
        self.cancel_parameter_analysis_button.setEnabled(
            measuring and not self._worker.cancelled.is_set()
        )
        recommendation_ready = bool(
            reference
            and self._reference_recommendation is not None
            and self._reference_recommendation_matches_current_inputs()
            and self._worker is None
        )
        guided_mode = self.reference_parameter_profile_combo.currentData() == "data_assisted"
        pilot_design_ready = bool(recommendation_ready and guided_mode)
        self.measure_reference_feature_button.setEnabled(pilot_design_ready)
        self.reference_feature_scale_spin.setEnabled(pilot_design_ready)
        self.reference_pilot_subject_count_spin.setEnabled(
            pilot_design_ready and not self.reference_pilot_auto_count.isChecked())
        self.reference_pilot_subject_picker.setEnabled(pilot_design_ready)
        self.reference_pilot_declarations_edit.setEnabled(pilot_design_ready)
        self.load_reference_pilot_declarations_button.setEnabled(pilot_design_ready)
        self.clear_reference_pilot_declarations_button.setEnabled(
            pilot_design_ready and bool(self._reference_pilot_subject_declarations)
        )
        self.build_reference_calibration_button.setEnabled(pilot_design_ready)
        self.export_reference_calibration_button.setEnabled(
            pilot_design_ready and self._reference_calibration_plan_matches_current_inputs()
        )
        plan_ready = bool(
            recommendation_ready and self._reference_calibration_plan_matches_current_inputs()
        )
        calibration_complete = self._reference_calibration_completed()
        self._set_action_emphasis(
            self.analyze_reference_parameters_button,
            bool(reference and alignment_ready and not recommendation_ready),
        )
        self._set_action_emphasis(
            self.build_reference_calibration_button,
            bool(guided_mode and recommendation_ready and not plan_ready),
        )
        self._set_action_emphasis(
            self.open_reference_calibration_button,
            bool(plan_ready and guided_mode and not calibration_complete),
        )
        self._refresh_reference_calibration_execution_card()

    @Slot()
    def _measure_reference_feature(self) -> None:
        if (
            self._reference_recommendation is None
            or self._reference_recommendation_paths is None
            or not self._reference_recommendation_matches_current_inputs()
        ):
            self._invalidate_reference_calibration_plan(
                "Analyze the current aligned meshes before measuring a feature."
            )
            return
        self.measure_reference_feature_button.setEnabled(False)
        self._feature_mesh_loader.request_paths(
            id(self._reference_recommendation),
            (self._reference_recommendation_paths[0],),
        )

    @Slot(object, str)
    def _feature_mesh_failed(self, _key: object, message: str) -> None:
        self._update_reference_guidance_controls()
        self.reference_calibration_status.setText(f"Feature ruler preview unavailable: {message}")

    @Slot(object, object)
    def _feature_mesh_ready(self, key: object, models: object) -> None:
        self._update_reference_guidance_controls()
        if (
            key != id(self._reference_recommendation)
            or self._reference_recommendation is None
            or not self._reference_recommendation_matches_current_inputs()
        ):
            return
        try:
            model = models[0]
            distance_scale = 1.0
            coordinate_unit = str(self.units_combo.currentData() or "unitless")
            if self._reference_recommendation.alignment_basis == "diffeoforge_gpa":
                preview = self._procrustes_preview
                if preview is None or not preview.alignment.transforms:
                    raise ValueError(
                        "The approved GPA transform is unavailable for feature measurement."
                    )
                distance_scale = preview.alignment.transforms[0].scale
                if preview.scale_to_unit_centroid_size:
                    coordinate_unit = "unitless"
        except (MeshPreviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.reference_calibration_status.setObjectName("statusError")
            self.reference_calibration_status.setStyleSheet("")
            self.reference_calibration_status.setText(
                f"The 3D feature ruler could not load the template: {error}"
            )
            return
        dialog = FeatureScaleRulerDialog(
            model,
            coordinate_unit=coordinate_unit,
            distance_scale=distance_scale,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        distance = dialog.measured_distance
        if distance is not None:
            self.reference_feature_scale_spin.setValue(distance)

    @Slot()
    def _build_reference_calibration_plan(self) -> None:
        recommendation = self._reference_recommendation
        if recommendation is None or not self._reference_recommendation_matches_current_inputs():
            self._invalidate_reference_calibration_plan(
                "Analyze the current aligned meshes before building a calibration plan."
            )
            return
        try:
            from diffeoforge.pilot_design import coverage_suggestion

            suggestion = coverage_suggestion(
                recommendation,
                required=self.reference_pilot_subject_picker.selected_filenames,
                declarations=self._reference_pilot_subject_declarations,
            )
            automatic_count = self.reference_pilot_auto_count.isChecked()
            count_spin = self.reference_pilot_subject_count_spin
            signals_were_blocked = count_spin.blockSignals(True)
            count_spin.setMaximum(recommendation.subject_count)
            if automatic_count:
                count_spin.setValue(suggestion["recommended_count"])
            count_spin.blockSignals(signals_were_blocked)
            plan = build_reference_calibration_plan(
                recommendation,
                coordinate_unit=str(self.units_combo.currentData() or "unitless"),
                requested_pilot_subject_count=count_spin.value(),
                smallest_relevant_feature=self._current_reference_feature_scale(),
                pilot_subject_declarations=self._reference_pilot_subject_declarations,
                required_subject_filenames=self.reference_pilot_subject_picker.selected_filenames,
            )
            from dataclasses import replace

            from diffeoforge.reference_sequential_fit import _fingerprint

            suggestion["accepted_count"] = plan.pilot_subject_count
            suggestion["automatic_count_accepted"] = automatic_count
            accepted_template = getattr(self, "_template_suggestion_accepted", None)
            if accepted_template and accepted_template["sha256"] == recommendation.template_sha256:
                suggestion["template_recommendation"] = accepted_template
            plan = _fingerprint(replace(plan, design_suggestion=suggestion))
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self._reference_calibration_plan = None
            self._reference_calibration_export = None
            self.reference_calibration_summary_label.setObjectName("statusError")
            self.reference_calibration_summary_label.setStyleSheet("")
            self.reference_calibration_summary_label.setText(
                "Pilot plan could not be built. Open the info below for details."
            )
            self.reference_calibration_status.setObjectName("statusError")
            self.reference_calibration_status.setStyleSheet("")
            self.reference_calibration_status.setText(
                f"Calibration plan could not be built: {error}"
            )
            self._update_reference_guidance_controls()
            return
        self._reference_calibration_plan = plan
        self._reference_calibration_export = None
        self.reference_calibration_summary_label.setObjectName("statusSuccess")
        self.reference_calibration_summary_label.setStyleSheet("")
        self.reference_calibration_summary_label.setText(
            f"Pilot: {plan.pilot_subject_count} of {plan.subject_count} targets. "
            "Start with two method trials on one specimen; review before more work."
            + (
                " Size based on measured form coverage."
                if automatic_count else
                f" Suggested count: {suggestion['recommended_count']}; manual count retained."
            )
            + (
                " Some forms are outside the automatic coverage radius. "
                "Increase the pilot size manually to cover more."
                if automatic_count and suggestion["budget_limited"] else ""
            )
            + (
                " Some forms remain outside the suggested coverage at this manual size."
                if plan.pilot_subject_count < suggestion["recommended_count"] else ""
            )
        )
        self.reference_calibration_status.setObjectName("statusSuccess")
        self.reference_calibration_status.setStyleSheet("")
        coverage_text = "\n".join(
            f"{r['filename']}: {r['reason']} ({r['represented_by']})"
            for r in suggestion["omitted"]
        )
        self.reference_calibration_status.setText(
            plan.summary_text() + "\n\nAutomatic coverage suggestion (heuristic):\n"
            f"Suggested {suggestion['recommended_count']} subjects "
            f"with a budget of {suggestion['budget']}. "
            f"Maximum remaining descriptor distance {suggestion['maximum_uncovered_distance']:.3g} "
            f"at a coverage radius of {suggestion['redundancy_threshold']:.3g}.\n"
            + coverage_text
            + "\n" + suggestion["limitation"]
        )
        self._update_reference_guidance_controls()
        self._sync_ready_state()

    @Slot()
    def _export_reference_calibration_plan(self) -> None:
        plan = self._reference_calibration_plan
        if plan is None or not self._reference_calibration_plan_matches_current_inputs():
            self._invalidate_reference_calibration_plan()
            return
        project_text = self.project_edit.text().strip()
        initial_directory = Path(project_text).expanduser() if project_text else Path.cwd()
        selected = QFileDialog.getExistingDirectory(
            self,
            "Select calibration-report folder",
            str(initial_directory),
        )
        if not selected:
            return
        destination = Path(selected).expanduser().resolve()
        targets = (
            destination / "parameter-calibration-plan.json",
            destination / "parameter-calibration-plan.html",
            destination / "parameter-calibration-plan.sha256",
            destination / "aligned-mesh-recommendation.json",
        )
        overwrite = False
        if any(path.exists() for path in targets):
            answer = QMessageBox.question(
                self,
                "Replace calibration-plan export?",
                "One or more calibration-plan files already exist in this folder. "
                "Replace the complete JSON, HTML, and SHA-256 bundle?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.reference_calibration_status.setObjectName("statusWarning")
                self.reference_calibration_status.setStyleSheet("")
                self.reference_calibration_status.setText(
                    "Calibration-plan export cancelled; existing files are unchanged."
                )
                return
            overwrite = True
        try:
            result = export_reference_calibration_plan(
                plan,
                destination,
                recommendation=self._reference_recommendation,
                overwrite=overwrite,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.reference_calibration_status.setObjectName("statusError")
            self.reference_calibration_status.setStyleSheet("")
            self.reference_calibration_status.setText(f"Calibration-plan export failed: {error}")
            return
        self._reference_calibration_export = result
        self.reference_calibration_status.setObjectName("statusSuccess")
        self.reference_calibration_status.setStyleSheet("")
        self.reference_calibration_status.setText(
            f"{plan.summary_text()}\n"
            "Exported JSON, HTML, SHA-256 sidecar, and full aligned-mesh "
            f"evidence to: {result.directory}\n"
            f"JSON SHA-256: {result.json_sha256}"
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.html_path)))

    @Slot()
    def _cancel_parameter_analysis(self) -> None:
        worker = self._worker
        if isinstance(worker, _ReferenceParameterWorker) and worker.request_cancel():
            self.cancel_parameter_analysis_button.setEnabled(False)
            self.reference_guidance_status_label.setText(
                "Cancellation requested. Finishing the current mesh check…"
            )

    @Slot()
    def _analyze_reference_parameters(self) -> None:
        if self._worker is not None:
            return
        try:
            paths = self._current_surface_cohort()
            alignment_basis, transforms, alignment_fingerprint = self._reference_alignment_context()
        except (OSError, TypeError, ValueError) as error:
            self._reference_parameter_analysis_failed(str(error))
            return
        worker = _ReferenceParameterWorker(
            mesh_paths=paths,
            alignment_basis=alignment_basis,
            surface_detail_intent=str(self.reference_surface_detail_combo.currentData()),
            deformation_scale_intent=str(self.reference_deformation_scale_combo.currentData()),
            expected_shape_disparity=str(self.reference_shape_disparity_combo.currentData()),
            transforms=transforms,
            alignment_fingerprint=alignment_fingerprint,
        )
        worker.signals.succeeded.connect(self._reference_parameter_analysis_succeeded)
        worker.signals.failed.connect(self._reference_parameter_analysis_failed)
        self._worker = worker
        self._reference_recommendation = None
        self._reference_recommendation_paths = None
        self._reference_calibration_plan = None
        self._reference_calibration_export = None
        self.reference_guidance_status_label.setObjectName("status")
        self.reference_guidance_status_label.setStyleSheet("")
        self.reference_guidance_status_label.setText(
            "Reading the aligned coordinates and measuring cohort scale, centroid "
            "dispersion, and mesh sampling. No mesh is being changed."
        )
        self.reference_guidance_summary_label.setObjectName("status")
        self.reference_guidance_summary_label.setStyleSheet("")
        self.reference_guidance_summary_label.setText("Analyzing aligned meshes…")
        self._update_reference_guidance_controls()
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _reference_parameter_analysis_succeeded(
        self,
        recommendation: ReferenceParameterRecommendation,
    ) -> None:
        worker = self._worker
        self._worker = None
        if not isinstance(worker, _ReferenceParameterWorker):
            self._reference_parameter_analysis_failed(
                "The completed analysis is no longer bound to the active request."
            )
            return
        if worker.cancelled.is_set():
            self._reference_parameter_analysis_failed("Parameter analysis cancelled")
            return
        try:
            current_paths = self._current_surface_cohort()
            alignment_basis, _transforms, alignment_fingerprint = (
                self._reference_alignment_context()
            )
        except (OSError, TypeError, ValueError) as error:
            self._reference_parameter_analysis_failed(str(error))
            return
        inputs_match = bool(
            current_paths == worker.mesh_paths
            and alignment_basis == worker.alignment_basis
            and alignment_fingerprint == worker.alignment_fingerprint
            and self.reference_surface_detail_combo.currentData() == worker.surface_detail_intent
            and self.reference_deformation_scale_combo.currentData()
            == worker.deformation_scale_intent
            and self.reference_shape_disparity_combo.currentData()
            == worker.expected_shape_disparity
        )
        if not inputs_match:
            self._reference_parameter_analysis_failed(
                "Analysis discarded because alignment, mesh selection, or scientific "
                "scale choices changed while it was running."
            )
            return

        self._reference_calibrated_config_path = None
        self._reference_recommendation = recommendation
        self._reference_recommendation_paths = current_paths
        self.reference_pilot_subject_picker.set_subjects(
            [item.filename for item in recommendation.observations[1:]],
            cohort_key=tuple(str(path) for path in current_paths),
        )
        self.reference_pilot_subject_count_spin.setMaximum(recommendation.subject_count)
        self.reference_parameter_profile_combo.blockSignals(True)
        self.reference_parameter_profile_combo.setCurrentIndex(
            self.reference_parameter_profile_combo.findData("data_assisted")
        )
        self.reference_parameter_profile_combo.blockSignals(False)
        self._update_reference_parameter_profile()
        effective = recommendation.effective_values
        coordinate_label = (
            f"normalized coordinates ({self._procrustes_preview.scaling_label})"
            if (
                recommendation.alignment_basis == "diffeoforge_gpa"
                and self._procrustes_preview is not None
                and self._procrustes_preview.scale_to_unit_centroid_size
            )
            else self.units_combo.currentText()
        )
        warning_lines = "\n".join(f"• {warning}" for warning in recommendation.warnings)
        _coordinate_description, feature_suffix = self._reference_coordinate_labels()
        self.reference_feature_scale_spin.setSuffix(feature_suffix)
        self.reference_feature_scale_spin.setSingleStep(
            max(recommendation.template_diagonal / 1000.0, 0.00000001)
        )
        self.reference_calibration_status.setObjectName("status")
        self.reference_calibration_status.setStyleSheet("")
        self.reference_calibration_status.setText(
            "Aligned-mesh evidence is ready. The values shown below are provisional "
            "centers, not final atlas parameters. Optionally measure the smallest "
            "relevant feature, choose a pilot size, and build the staged comparison plan. "
            "No Deformetrica process starts at this step."
        )
        self.reference_calibration_summary_label.setObjectName("status")
        self.reference_calibration_summary_label.setStyleSheet("")
        self.reference_calibration_summary_label.setText(
            "Analysis ready. Choose the pilot size and build the comparison plan."
        )
        self.reference_guidance_summary_label.setObjectName("statusSuccess")
        self.reference_guidance_summary_label.setStyleSheet("")
        self.reference_guidance_summary_label.setText(
            f"Analysis ready: {recommendation.subject_count} subjects plus template. "
            "Suggested starting values are shown below."
        )
        self.reference_guidance_status_label.setObjectName("statusSuccess")
        self.reference_guidance_status_label.setStyleSheet("")
        self.reference_guidance_status_label.setText(
            f"Analyzed {recommendation.mesh_count} aligned meshes "
            f"({recommendation.subject_count} subjects + template).\n"
            f"Cohort median diagonal: {recommendation.cohort_median_diagonal:.6g}; "
            f"median sampled edge / diagonal: "
            f"{recommendation.median_edge_to_diagonal_ratio:.4g}; "
            f"centroid dispersion / diagonal: "
            f"{recommendation.normalized_centroid_dispersion:.4g}.\n"
            f"Suggested absolute attachment KW: "
            f"{effective['attachment_kernel_width']:.6g}; deformation KW: "
            f"{effective['deformation_kernel_width']:.6g}; control spacing: "
            f"{effective['initial_control_point_spacing']:.6g} "
            f"({coordinate_label}). The corresponding proportions of the template "
            f"diagonal are {recommendation.attachment_kernel_width_ratio:.3%}, "
            f"{recommendation.deformation_kernel_width_ratio:.3%}, and "
            f"{recommendation.control_point_spacing_ratio:.3%}.\n"
            f"Provisional absolute noise SD: {effective['noise_std']:.6g} "
            f"({recommendation.provisional_noise_std_ratio:.3%} of the diagonal); "
            "this is not inferable from "
            "geometry and must be calibrated in pilot registrations.\n"
            f"Recommendation fingerprint: {recommendation.fingerprint}\n"
            f"{warning_lines}"
        )
        self._update_reference_guidance_controls()
        self._sync_ready_state()

    @Slot(str)
    def _reference_parameter_analysis_failed(self, message: str) -> None:
        self._worker = None
        self._reference_recommendation = None
        self._reference_recommendation_paths = None
        self._reference_calibration_plan = None
        self._reference_calibration_export = None
        self.reference_guidance_summary_label.setObjectName("statusError")
        self.reference_guidance_summary_label.setStyleSheet("")
        self.reference_guidance_summary_label.setText(
            "Aligned-mesh analysis failed. Open the info below for details."
        )
        self.reference_guidance_status_label.setObjectName("statusError")
        self.reference_guidance_status_label.setStyleSheet("")
        self.reference_guidance_status_label.setText(
            f"Aligned-mesh parameter analysis failed: {message}"
        )
        if message.startswith("Parameter analysis cancelled"):
            self.reference_guidance_summary_label.setText("Analysis cancelled.")
            self.reference_guidance_summary_label.setObjectName("status")
            self.reference_guidance_status_label.setText("Existing inputs were preserved.")
            self.reference_guidance_status_label.setObjectName("status")
        self._update_reference_effective_widths()
        self._update_reference_guidance_controls()
        self._sync_ready_state()

    def _current_procrustes_paths(
        self,
    ) -> tuple[Path, Path, Path | None, str]:
        mesh_text = self.mesh_edit.text().strip()
        landmark_text = self.landmarks_edit.text().strip()
        pattern = self.pattern_edit.text().strip()
        if not mesh_text:
            raise ValueError("Select a mesh folder first.")
        if not landmark_text:
            raise ValueError("Select or create a landmark CSV first.")
        if not pattern:
            raise ValueError("Enter a subject file pattern first.")
        mesh_directory = Path(mesh_text).expanduser().resolve()
        if not mesh_directory.is_dir():
            raise ValueError(f"Mesh folder does not exist: {mesh_directory}")
        landmarks_file = Path(landmark_text).expanduser().resolve()
        if not landmarks_file.is_file():
            raise ValueError(f"Landmark CSV does not exist: {landmarks_file}")
        template_text = self.template_edit.text().strip()
        template = Path(template_text).expanduser().resolve() if template_text else None
        if template is not None and not template.is_file():
            raise ValueError(f"Template mesh does not exist: {template}")
        return mesh_directory, landmarks_file, template, pattern

    def _preview_matches_current_procrustes_inputs(self) -> bool:
        preview = self._procrustes_preview
        if preview is None:
            return False
        try:
            mesh_directory, landmarks_file, template, pattern = self._current_procrustes_paths()
            resolved_template = template or detect_template(mesh_directory)
        except (OSError, TypeError, ValueError):
            return False
        return bool(
            resolved_template is not None
            and preview.mesh_directory == mesh_directory
            and preview.landmarks == landmarks_file
            and preview.template == resolved_template.resolve()
            and preview.subject_pattern == pattern
            and preview.scaling_mode.value == self._current_procrustes_scaling_mode()
            and preview.target_size == self.procrustes_target_size_spin.value()
            and preview.allow_reflection == self.procrustes_reflection_check.isChecked()
            and preview.tolerance == self.procrustes_tolerance_spin.value()
            and preview.max_iterations == self.procrustes_iterations_spin.value()
        )

    def _approved_procrustes_fingerprint(self) -> str | None:
        if (
            self.procrustes_apply_check.isChecked()
            and self.approve_procrustes_check.isChecked()
            and self._preview_matches_current_procrustes_inputs()
            and self._procrustes_preview is not None
            and self._procrustes_preview.alignment.converged
            and self._procrustes_visual_reviewed_fingerprint == self._procrustes_preview.fingerprint
        ):
            return self._procrustes_preview.fingerprint
        return None

    @Slot()
    def _preview_procrustes(self) -> None:
        if self._worker is not None or not self.procrustes_apply_check.isChecked():
            return
        try:
            mesh_directory, landmarks_file, template, pattern = self._current_procrustes_paths()
        except (OSError, TypeError, ValueError) as error:
            self._procrustes_preview_failed(str(error))
            return
        worker = _ProcrustesPreviewWorker(
            mesh_directory=mesh_directory,
            landmarks_file=landmarks_file,
            template=template,
            subject_pattern=pattern,
            scale_to_unit_centroid_size=self._current_procrustes_removes_size(),
            scaling_mode=self._current_procrustes_scaling_mode(),
            target_size=self.procrustes_target_size_spin.value(),
            allow_reflection=self.procrustes_reflection_check.isChecked(),
            tolerance=self.procrustes_tolerance_spin.value(),
            max_iterations=self.procrustes_iterations_spin.value(),
            source_metadata=(
                self._input_preflight.metadata
                if self._input_preflight is not None
                and self._input_preflight_signature == self._current_input_preflight_signature()
                else None
            ),
            source_scale_metrics=(
                self._input_preflight.mesh_scale_metrics
                if self._input_preflight is not None
                and self._input_preflight_signature == self._current_input_preflight_signature()
                else None
            ),
        )
        worker.signals.succeeded.connect(self._procrustes_preview_succeeded)
        worker.signals.failed.connect(self._procrustes_preview_failed)
        self._worker = worker
        self._procrustes_preview = None
        self._procrustes_visual = None
        self._procrustes_visual_reviewed_fingerprint = None
        self.approve_procrustes_check.setChecked(False)
        self.approve_procrustes_check.setEnabled(False)
        self.procrustes_preview_status_label.setObjectName("status")
        self.procrustes_preview_status_label.setStyleSheet("")
        self.procrustes_preview_status_label.setText(
            "Landmarks are being aligned and complete source hashes are being verified "
            "outside the event loop. Existing mesh-preflight metadata is reused when "
            "available. The preview is saved in the project; input files stay unchanged."
        )
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _procrustes_preview_succeeded(
        self,
        preview: LandmarkAlignmentPreview,
    ) -> None:
        self._worker = None
        self._procrustes_preview = preview
        self._procrustes_visual = None
        self._procrustes_visual_reviewed_fingerprint = None
        if not self._preview_matches_current_procrustes_inputs():
            self._procrustes_preview = None
            self.approve_procrustes_check.setChecked(False)
            self.approve_procrustes_check.setEnabled(False)
            self.procrustes_preview_status_label.setObjectName("statusWarning")
            self.procrustes_preview_status_label.setStyleSheet("")
            self.procrustes_preview_status_label.setText(
                "Preview discarded because its path, file pattern, or settings no longer "
                "match the form. No file was changed; run the preview again."
            )
            self._update_procrustes_controls()
            self._sync_ready_state()
            return

        alignment = preview.alignment
        residuals = sorted(alignment.residuals)
        midpoint = len(residuals) // 2
        median_residual = (
            residuals[midpoint]
            if len(residuals) % 2
            else (residuals[midpoint - 1] + residuals[midpoint]) / 2.0
        )
        scales = tuple(transform.scale for transform in alignment.transforms)
        post_vertex_sizes = preview.post_vertex_centroid_sizes
        post_surface_sizes = preview.post_area_weighted_rms_radii
        sensitivity = preview.scaling_sensitivity
        sensitivity_warnings = "".join(f"\n• {warning}" for warning in sensitivity["warnings"])
        final_iteration = alignment.history[-1]
        specimen_count = len(preview.source_paths)
        format_counts: dict[str, int] = {}
        for metadata in preview.source_metadata:
            format_counts[metadata.source_format] = format_counts.get(metadata.source_format, 0) + 1
        format_summary = ", ".join(
            f"{name.upper()}: {count}" for name, count in sorted(format_counts.items())
        )
        status = "converged" if alignment.converged else "did not converge"
        self.procrustes_preview_status_label.setObjectName(
            "statusSuccess" if alignment.converged else "statusError"
        )
        self.procrustes_preview_status_label.setStyleSheet("")
        diagnostics = (
            ("State", f"{status} · {alignment.termination_reason}"),
            ("Meshes / landmarks / iterations",
             f"{specimen_count} / {len(preview.landmark_labels)} / {len(alignment.history)}"),
            ("Source formats", format_summary),
            ("Final mean change", f"{final_iteration.mean_change:.6g}"),
            ("Total squared residual", f"{final_iteration.total_squared_residual:.6g}"),
            ("Residual min / median / max",
             f"{residuals[0]:.6g} / {median_residual:.6g} / {residuals[-1]:.6g}"),
            ("Size treatment / working size",
             f"{preview.scaling_label} / {preview.target_size:.6g}"),
            ("Applied scale min / max", f"{min(scales):.6g} / {max(scales):.6g}"),
            ("Surface RMS radius min / max",
             f"{min(post_surface_sizes):.6g} / {max(post_surface_sizes):.6g}"),
            ("Vertex centroid size min / max",
             f"{min(post_vertex_sizes):.6g} / {max(post_vertex_sizes):.6g}"),
            ("Size policies compared", str(len(sensitivity["modes"]))),
            ("Preview fingerprint", preview.fingerprint),
        )
        self.procrustes_preview_details.setText(
            "<table>" + "".join(
                f"<tr><td>{escape(label)}</td><td>{escape(value)}</td></tr>"
                for label, value in diagnostics
            ) + "</table><p>This numerical preview does not establish "
            "biological landmark quality.</p>"
            + ("<p>" + escape(sensitivity_warnings).replace("\n", "<br>") + "</p>"
               if sensitivity_warnings else "")
        )
        self.procrustes_preview_status_label.setText(
            f"Alignment preview ready: {specimen_count} meshes. Open visual GPA review."
            if alignment.converged
            else "Alignment did not converge. Check the alignment details."
        )
        self.approve_procrustes_check.setChecked(False)
        self.approve_procrustes_check.setEnabled(False)
        self._update_procrustes_controls()
        self._sync_ready_state()

        self._save_setup_checkpoint()

    @Slot()
    def _open_procrustes_visual_review(self) -> None:
        preview = self._procrustes_preview
        if (
            self._worker is not None
            or preview is None
            or not preview.alignment.converged
            or not self._preview_matches_current_procrustes_inputs()
        ):
            return
        if (
            self._procrustes_visual is not None
            and self._procrustes_visual.fingerprint == preview.fingerprint
        ):
            self._show_loaded_procrustes_visual_review()
            return
        worker = _ProcrustesVisualWorker(preview)
        worker.signals.succeeded.connect(self._procrustes_visual_succeeded)
        worker.signals.failed.connect(self._procrustes_visual_failed)
        self._worker = worker
        self.review_procrustes_visual_button.setText("Loading visual GPA review...")
        self._update_procrustes_controls()
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _procrustes_visual_succeeded(self, visual: GpaAlignmentVisual) -> None:
        self._worker = None
        preview = self._procrustes_preview
        self.review_procrustes_visual_button.setText("Open visual GPA review")
        if (
            preview is None
            or visual.fingerprint != preview.fingerprint
            or not self._preview_matches_current_procrustes_inputs()
        ):
            self._procrustes_visual = None
            self._procrustes_visual_reviewed_fingerprint = None
            self.approve_procrustes_check.setChecked(False)
            self.procrustes_preview_status_label.setObjectName("statusWarning")
            self.procrustes_preview_status_label.setStyleSheet("")
            self.procrustes_preview_status_label.setText(
                "Visual GPA preview discarded because the numerical preview or its "
                "inputs changed while meshes were loading. Run the alignment preview "
                "again; no file was created or changed."
            )
            self._update_procrustes_controls()
            self._sync_ready_state()
            return
        self._procrustes_visual = visual
        self._update_procrustes_controls()
        self._sync_ready_state()
        self._show_loaded_procrustes_visual_review()

    def _show_loaded_procrustes_visual_review(self) -> None:
        preview = self._procrustes_preview
        visual = self._procrustes_visual
        if preview is None or visual is None or preview.fingerprint != visual.fingerprint:
            return
        try:
            dialog = GpaAlignmentReviewDialog(preview, visual, self)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self._procrustes_visual_failed(str(error))
            return
        dialog.previewInvalidated.connect(self._procrustes_visual_invalidated)
        result = dialog.exec()
        if (
            result == QDialog.DialogCode.Accepted
            and dialog.reviewed_fingerprint == preview.fingerprint
            and self._preview_matches_current_procrustes_inputs()
        ):
            self._procrustes_visual_reviewed_fingerprint = preview.fingerprint
            self.procrustes_preview_details.setText(
                self.procrustes_preview_details.text()
                + "\nVisual review completed; "
                + f"{dialog.viewed_mesh_count} individual meshes opened, all meshes in overlay."
            )
            self.procrustes_preview_status_label.setText(
                "Visual review complete. Confirm the alignment below."
            )
            self.approve_procrustes_check.setChecked(False)
        self._save_setup_checkpoint()
        self._update_procrustes_controls()
        self._sync_ready_state()

    @Slot(str)
    def _procrustes_visual_failed(self, message: str) -> None:
        if isinstance(self._worker, _ProcrustesVisualWorker):
            self._worker = None
        self._procrustes_visual = None
        self._procrustes_visual_reviewed_fingerprint = None
        self.review_procrustes_visual_button.setText("Open visual GPA review")
        self.approve_procrustes_check.setChecked(False)
        report = self.procrustes_preview_status_label.text()
        self.procrustes_preview_status_label.setObjectName("statusError")
        self.procrustes_preview_status_label.setStyleSheet("")
        self.procrustes_preview_status_label.setText(
            f"{report}\nVisual GPA review could not be built: {message}\n"
            "Approval remains locked. No source or aligned file was created or changed."
        )
        self._update_procrustes_controls()
        self._sync_ready_state()

    @Slot(str)
    def _procrustes_visual_invalidated(self, message: str) -> None:
        self._procrustes_preview = None
        self._procrustes_visual = None
        self._procrustes_visual_reviewed_fingerprint = None
        self.approve_procrustes_check.setChecked(False)
        self.approve_procrustes_check.setEnabled(False)
        self.procrustes_preview_status_label.setObjectName("statusError")
        self.procrustes_preview_status_label.setStyleSheet("")
        self.procrustes_preview_status_label.setText(
            f"{message}\nRun the numerical GPA preview again. No file was changed."
        )
        self._invalidate_reference_recommendation(
            "The visual GPA review detected changed inputs; analyze again.",
            sync=False,
        )
        self._update_procrustes_controls()
        self._sync_ready_state()

    @Slot(str)
    def _procrustes_preview_failed(self, message: str) -> None:
        if isinstance(self._worker, _ProcrustesPreviewWorker):
            self._worker = None
        self._procrustes_preview = None
        self._procrustes_visual = None
        self._procrustes_visual_reviewed_fingerprint = None
        self.approve_procrustes_check.setChecked(False)
        self.approve_procrustes_check.setEnabled(False)
        self.procrustes_preview_status_label.setObjectName("statusError")
        self.procrustes_preview_status_label.setStyleSheet("")
        self.procrustes_preview_status_label.setText(
            f"Alignment preview failed: {message}\n"
            "No aligned meshes or project files were created or changed."
        )
        self._update_procrustes_controls()
        self._sync_ready_state()

    @Slot()
    def _choose_reference_preparation_approval(self) -> None:
        start = (
            str(self._review.config_path.parent)
            if self._review is not None
            else self.project_edit.text().strip()
        )
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select preparation-only approval",
            start,
            "JSON files (*.json)",
        )
        if selected:
            self.reference_preparation_approval_edit.setText(selected)

    @Slot()
    def _choose_saved_reference_status_report(self) -> None:
        current = self.saved_reference_status_report_edit.text().strip()
        start = str(Path(current).expanduser().parent) if current else ""
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select saved preparation-status report",
            start,
            "JSON files (*.json)",
        )
        if selected:
            self.saved_reference_status_report_edit.setText(selected)

    @Slot()
    def _saved_reference_status_inputs_changed(self) -> None:
        self._saved_reference_preparation_status_verification = None
        self.saved_reference_status_verification_label.setObjectName("status")
        self.saved_reference_status_verification_label.setStyleSheet("")
        if isinstance(
            self._worker,
            _SavedReferencePreparationStatusVerificationWorker,
        ):
            message = (
                "Inputs changed during verification; the in-progress result will be discarded."
            )
        else:
            message = "No saved status report has been verified."
        self.saved_reference_status_verification_label.setText(message)
        self.saved_reference_status_verification_detail_label.setText(
            'Check the saved report against its recorded hash.'
        )
        self.saved_reference_status_verification_export_label.setObjectName("hint")
        self.saved_reference_status_verification_export_label.setStyleSheet("")
        self.saved_reference_status_verification_export_label.setText(

                'Export is enabled after verification. The evidence contains private paths and '
                'provenance.'

        )
        self._sync_saved_reference_status_verification_controls()

    def _saved_reference_status_inputs_valid(self) -> bool:
        digest = self.saved_reference_status_hash_edit.text().strip().lower()
        return bool(
            self.saved_reference_status_report_edit.text().strip()
            and len(digest) == 64
            and all(character in "0123456789abcdef" for character in digest)
        )

    def _saved_reference_status_worker_matches_inputs(
        self,
        worker: _SavedReferencePreparationStatusVerificationWorker,
    ) -> bool:
        report_text = self.saved_reference_status_report_edit.text().strip()
        digest = self.saved_reference_status_hash_edit.text().strip().lower()
        return bool(
            report_text
            and Path(report_text).expanduser().resolve()
            == worker.report_path.expanduser().resolve()
            and digest == worker.expected_report_sha256.strip().lower()
        )

    def _sync_saved_reference_status_verification_controls(self) -> None:
        self.verify_saved_reference_status_button.setEnabled(
            self._saved_reference_status_inputs_valid() and self._worker is None
        )
        self.export_saved_reference_status_verification_button.setEnabled(
            self._saved_reference_status_result_matches_inputs() and self._worker is None
        )

    def _saved_reference_status_result_matches_inputs(self) -> bool:
        result = self._saved_reference_preparation_status_verification
        report_text = self.saved_reference_status_report_edit.text().strip()
        return bool(
            result is not None
            and report_text
            and result.report_path == Path(report_text).expanduser().resolve()
            and result.expected_report_sha256
            == self.saved_reference_status_hash_edit.text().strip().lower()
        )

    @Slot()
    def _reference_preparation_inputs_changed(self) -> None:
        self._reference_preparation_status = None
        self.reference_preparation_status_label.setObjectName("status")
        self.reference_preparation_status_label.setStyleSheet("")
        if isinstance(self._worker, _ReferencePreparationStatusWorker):
            message = (
                "Inputs changed during verification; the in-progress result will be discarded."
            )
        else:
            message = "No approval file has been checked read-only."
        self.reference_preparation_status_label.setText(message)
        self.reference_preparation_detail_label.setText(
            "This view checks only the exact approved destination and explicitly named "
            "private stages. It follows no links and changes nothing."
        )
        self.reference_preparation_export_label.setObjectName("hint")
        self.reference_preparation_export_label.setStyleSheet("")
        self.reference_preparation_export_label.setText(
            "Export is available only after a successful check. The complete report contains "
            "absolute paths and file names and must be treated as private provenance."
        )
        self._sync_reference_preparation_status_controls()

    def _reference_preparation_inputs_valid(self) -> bool:
        digest = self.reference_preparation_hash_edit.text().strip().lower()
        return bool(
            self.reference_preparation_approval_edit.text().strip()
            and len(digest) == 64
            and all(character in "0123456789abcdef" for character in digest)
        )

    def _sync_reference_preparation_status_controls(self) -> None:
        ready = bool(
            self._review is not None
            and self._review.engine is DesktopEngine.DEFORMETRICA_REFERENCE
            and self._reference_preparation_inputs_valid()
            and self._worker is None
        )
        self.refresh_reference_preparation_status_button.setEnabled(ready)
        self.export_reference_preparation_status_button.setEnabled(
            self._reference_preparation_status_matches_inputs() and self._worker is None
        )

    def _reference_preparation_status_matches_inputs(self) -> bool:
        status = self._reference_preparation_status
        review = self._review
        approval_text = self.reference_preparation_approval_edit.text().strip()
        return bool(
            status is not None
            and review is not None
            and review.engine is DesktopEngine.DEFORMETRICA_REFERENCE
            and status.config_path == review.config_path.resolve()
            and status.config_sha256 == review.config_sha256
            and approval_text
            and status.approval_path == Path(approval_text).expanduser().resolve()
            and status.approval_sha256
            == self.reference_preparation_hash_edit.text().strip().lower()
        )

    @Slot()
    def _verify_saved_reference_status(self) -> None:
        if not self._saved_reference_status_inputs_valid() or self._worker is not None:
            return
        worker = _SavedReferencePreparationStatusVerificationWorker(
            Path(self.saved_reference_status_report_edit.text().strip()),
            self.saved_reference_status_hash_edit.text().strip(),
        )
        worker.signals.succeeded.connect(self._saved_reference_status_verification_succeeded)
        worker.signals.failed.connect(self._saved_reference_status_verification_failed)
        self._worker = worker
        self._saved_reference_preparation_status_verification = None
        self.saved_reference_status_verification_label.setObjectName("status")
        self.saved_reference_status_verification_label.setStyleSheet("")
        self.saved_reference_status_verification_label.setText(
            "File hash, strict JSON, schema, and deterministic bytes are being checked read-only…"
        )
        self.saved_reference_status_verification_detail_label.setText(
            "Current project, approval, run, container, and engine state is not read."
        )
        self.saved_reference_status_verification_export_label.setObjectName("hint")
        self.saved_reference_status_verification_export_label.setStyleSheet("")
        self.saved_reference_status_verification_export_label.setText(
            "Evidence export is locked until verification succeeds and remains bound to "
            "the exact same inputs."
        )
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _saved_reference_status_verification_succeeded(
        self,
        result: DesktopSavedReferencePreparationStatusVerification,
    ) -> None:
        worker = self._worker
        self._worker = None
        if (
            not isinstance(
                worker,
                _SavedReferencePreparationStatusVerificationWorker,
            )
            or not self._saved_reference_status_worker_matches_inputs(worker)
            or not isinstance(
                result,
                DesktopSavedReferencePreparationStatusVerification,
            )
            or result.report_path != worker.report_path.expanduser().resolve()
            or result.expected_report_sha256 != worker.expected_report_sha256.strip().lower()
        ):
            self._saved_reference_preparation_status_verification = None
            self.saved_reference_status_verification_label.setObjectName("statusError")
            self.saved_reference_status_verification_label.setStyleSheet("")
            self.saved_reference_status_verification_label.setText(
                "Verification result discarded because the report path or hash input no "
                "longer matches exactly."
            )
            self.saved_reference_status_verification_detail_label.setText(
                "Nothing was changed. Verify again with the current inputs."
            )
            self.saved_reference_status_verification_export_label.setObjectName("statusError")
            self.saved_reference_status_verification_export_label.setStyleSheet("")
            self.saved_reference_status_verification_export_label.setText(
                "No evidence export: the discarded result is no longer bound to the current inputs."
            )
            self._sync_ready_state()
            return

        self._saved_reference_preparation_status_verification = result
        engine_started = (
            "no" if result.engine_execution_started is False else "not observed in the saved status"
        )
        details = [
            f"Report: {self._wrappable_path(result.report_path)}",
            f"Bytes: {result.report_byte_count}",
            f"Report-SHA-256: {result.report_sha256}",
            f"Report-Schema: {result.report_schema_version}",
            f"Recorded status: {result.report_status}",
            f"Recorded action required: {'yes' if result.action_required else 'no'}",
            "Deterministic DiffeoForge serialization: yes",
            f"Run-ID: {result.run_id}",
            f"Approval-SHA-256: {result.approval_sha256}",
            f"Plan-Fingerprint: {result.plan_fingerprint}",
            f"Recorded destination status: {result.destination_status}",
            f"Recorded engine execution: {engine_started}",
            f"Recorded private stages: {result.private_stage_count}",
            f"Verification-Schema: {result.verification_schema_version}",
            f"DiffeoForge-Verifier: {result.verifier_version}",
            f"Evidence-Bytes: {result.evidence_byte_count}",
            f"Evidence-SHA-256: {result.evidence_sha256}",
            f"Complete checks: {len(result.checks)}",
            "Report unchanged during verification: yes",
            "Mutation by this verification: no",
            f"Boundary: {result.scientific_boundary}",
        ]
        if result.manifest_sha256 is not None:
            details.insert(12, f"Manifest-SHA-256: {result.manifest_sha256}")
        self.saved_reference_status_verification_detail_label.setText("\n".join(details))
        self.saved_reference_status_verification_label.setObjectName("statusSuccess")
        self.saved_reference_status_verification_label.setStyleSheet("")
        self.saved_reference_status_verification_label.setText(
            "Saved status report exactly matches the external SHA-256, schema, and "
            "deterministic serialization."
        )
        self.saved_reference_status_verification_export_label.setObjectName("hint")
        self.saved_reference_status_verification_export_label.setStyleSheet("")
        self.saved_reference_status_verification_export_label.setText(
            "Evidence export ready: exactly the ASCII JSON bytes hashed above will be "
            "written to a new file. Review private provenance before sharing."
        )
        self._sync_ready_state()

    @Slot(str)
    def _saved_reference_status_verification_failed(self, message: str) -> None:
        worker = self._worker
        self._worker = None
        inputs_match = isinstance(
            worker,
            _SavedReferencePreparationStatusVerificationWorker,
        ) and self._saved_reference_status_worker_matches_inputs(worker)
        self._saved_reference_preparation_status_verification = None
        self.saved_reference_status_verification_label.setObjectName("statusError")
        self.saved_reference_status_verification_label.setStyleSheet("")
        if inputs_match:
            self.saved_reference_status_verification_label.setText(
                f"Saved status report cannot be verified safely: {message}"
            )
        else:
            self.saved_reference_status_verification_label.setText(
                "Failure result discarded because the report path or hash input changed."
            )
        self.saved_reference_status_verification_detail_label.setText(
            "No artifact release. No file was repaired or modified, and no project, run, "
            "container, or engine state was read."
        )
        self.saved_reference_status_verification_export_label.setObjectName("statusError")
        self.saved_reference_status_verification_export_label.setStyleSheet("")
        self.saved_reference_status_verification_export_label.setText(
            "No evidence export without a currently bound, fully validated verification."
        )
        self._sync_ready_state()

    @Slot()
    def _export_saved_reference_status_verification(self) -> None:
        result = self._saved_reference_preparation_status_verification
        if (
            result is None
            or not self._saved_reference_status_result_matches_inputs()
            or self._worker is not None
        ):
            self._sync_saved_reference_status_verification_controls()
            return
        default = result.report_path.parent / (
            f"reference-preparation-status-verification-{result.run_id}.json"
        )
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Select a new verification-evidence file (no overwrite)",
            str(default),
            "JSON files (*.json)",
        )
        if not selected:
            return
        if not self._saved_reference_status_result_matches_inputs():
            self.saved_reference_status_verification_export_label.setObjectName("statusError")
            self.saved_reference_status_verification_export_label.setStyleSheet("")
            self.saved_reference_status_verification_export_label.setText(
                "Evidence export discarded because the report path or hash input no longer "
                "matches the verified evidence exactly."
            )
            self._sync_saved_reference_status_verification_controls()
            return
        try:
            exported = export_saved_reference_preparation_status_verification(
                result,
                selected,
            )
        except (
            DesktopSavedReferencePreparationStatusVerificationExportError,
            OSError,
            TypeError,
            ValueError,
        ) as error:
            self.saved_reference_status_verification_export_label.setObjectName("statusError")
            self.saved_reference_status_verification_export_label.setStyleSheet("")
            self.saved_reference_status_verification_export_label.setText(
                f"Verification evidence was not exported: {error}"
            )
            self._sync_saved_reference_status_verification_controls()
            return
        self.saved_reference_status_verification_export_label.setObjectName("statusSuccess")
        self.saved_reference_status_verification_export_label.setStyleSheet("")
        self.saved_reference_status_verification_export_label.setText(
            f"New verification evidence written: "
            f"{self._wrappable_path(exported.path)}\n"
            f"Schema: {exported.schema_version} · Bytes: {exported.byte_count} · "
            f"SHA-256: {exported.sha256}\n"
            "Private provenance; no project, run, or engine file was modified."
        )
        self._sync_saved_reference_status_verification_controls()

    @Slot()
    def _detect_template_from_text(self) -> None:
        mesh_text = self.mesh_edit.text().strip()
        if not mesh_text or self.template_edit.text().strip():
            return
        try:
            template = detect_template(mesh_text)
        except ValueError:
            return
        if template is not None:
            self.template_edit.setText(str(template))
            self._adopt_template_format_pattern(template)

    def _adopt_template_format_pattern(self, template: Path) -> None:
        """Follow a newly selected format while preserving an explicit custom glob."""

        current = self.pattern_edit.text().strip().casefold()
        if current in _DEFAULT_SURFACE_PATTERNS:
            self.pattern_edit.setText(f"*{template.suffix.casefold()}")

    @staticmethod
    def _length_spin_box(tooltip: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setDecimals(8)
        spin.setRange(0.00000001, 1_000_000_000.0)
        spin.setSingleStep(0.01)
        spin.setSuffix(" coordinate units")
        spin.setToolTip(tooltip)
        return spin

    def _parameter_help(
        self,
        key: str,
        parameter_name: str,
    ) -> _ExpandableParameterHelp:
        help_panel = _ExpandableParameterHelp(
            parameter_name,
            DEFORMETRICA_PARAMETER_GUIDANCE[key],
        )
        help_panel.setObjectName(f"parameterHelp_{key}")
        self.reference_parameter_help_panels[key] = help_panel
        return help_panel

    def _parameter_field_with_help(
        self,
        widget: QWidget,
        *,
        key: str,
        parameter_name: str,
    ) -> QWidget:
        field = QWidget()
        field.setObjectName(f"parameterField_{key}")
        layout = QVBoxLayout(field)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(widget)
        layout.addWidget(self._parameter_help(key, parameter_name))
        self._reference_parameter_field_pairs.append((widget, field))
        return field

    def _reference_parameter_field(self, widget: QWidget) -> QWidget:
        for candidate, field in self._reference_parameter_field_pairs:
            if candidate is widget:
                return field
        raise LookupError("No parameter field is registered for the requested widget")

    def _reference_parameter_widgets(self) -> tuple[QWidget, ...]:
        return (
            self.reference_attachment_ratio_spin,
            self.reference_deformation_ratio_spin,
            self.reference_control_spacing_ratio_spin,
            self.reference_noise_ratio_spin,
            self.reference_max_iterations_spin,
            self.reference_step_size_spin,
            self.reference_tolerance_spin,
        )

    def _set_reference_parameter_fields_visible(self, visible: bool) -> None:
        for widget in self._reference_parameter_widgets():
            widget.setVisible(visible)
            field = self._reference_parameter_field(widget)
            field.setVisible(visible)
            label = self.reference_parameter_form.labelForField(field)
            if label is not None:
                label.setVisible(visible)
        self.reference_effective_widths_label.setVisible(visible)

    def _reference_coordinate_labels(self) -> tuple[str, str]:
        recommendation = self._reference_recommendation
        if (
            recommendation is not None
            and recommendation.alignment_basis == "diffeoforge_gpa"
            and self._procrustes_preview is not None
            and self._procrustes_preview.scale_to_unit_centroid_size
        ):
            return (
                f"normalized coordinates ({self._procrustes_preview.scaling_label})",
                " normalized units",
            )
        unit = str(self.units_combo.currentData() or "unitless")
        labels = {
            "unitless": ("mesh coordinate units", " coordinate units"),
            "micrometer": ("micrometers", " micrometers"),
            "millimeter": ("millimeters", " mm"),
            "centimeter": ("centimeters", " cm"),
            "meter": ("meters", " m"),
        }
        return labels.get(unit, ("mesh coordinate units", " coordinate units"))

    @Slot()
    def _update_reference_effective_widths(self) -> None:
        recommendation = self._reference_recommendation
        if recommendation is None:
            self.reference_effective_widths_label.setText(
                "There is no single KW: attachment KW controls matching detail; "
                "deformation KW controls deformation smoothness. Analyze the aligned "
                "meshes before choosing absolute values."
            )
            return
        diagonal = recommendation.template_diagonal
        coordinate_label, suffix = self._reference_coordinate_labels()
        length_spins = (
            self.reference_attachment_ratio_spin,
            self.reference_deformation_ratio_spin,
            self.reference_control_spacing_ratio_spin,
            self.reference_noise_ratio_spin,
        )
        for spin in length_spins:
            spin.setSuffix(suffix)
            spin.setSingleStep(max(diagonal / 1000.0, 0.00000001))
        attachment = self.reference_attachment_ratio_spin.value()
        deformation = self.reference_deformation_ratio_spin.value()
        control_spacing = self.reference_control_spacing_ratio_spin.value()
        noise = self.reference_noise_ratio_spin.value()
        self.reference_effective_widths_label.setText(
            f"Absolute values in {coordinate_label}; template diagonal {diagonal:.6g}. "
            f"Attachment KW {attachment:.6g} "
            f"({100.0 * attachment / diagonal:.3g}% of diagonal) | "
            f"deformation KW {deformation:.6g} "
            f"({100.0 * deformation / diagonal:.3g}%) | "
            f"control-point spacing {control_spacing:.6g} "
            f"({100.0 * control_spacing / diagonal:.3g}%) | "
            f"noise SD {noise:.6g} ({100.0 * noise / diagonal:.3g}%)"
        )

    @Slot()
    def _update_reference_parameter_profile(self) -> None:
        key = str(self.reference_parameter_profile_combo.currentData())
        calibrated = self._reference_calibration_completed()
        self.reference_parameter_profile_combo.setEnabled(not calibrated)
        self.reference_expert_toggle.setEnabled(not calibrated)
        for expert_widget in self._reference_expert_widgets:
            expert_widget.setEnabled(not calibrated)
        if not calibrated:
            self._update_reference_expert_dependencies()
        if key == "pending":
            self._set_reference_parameter_fields_visible(False)
            self.reference_parameter_section_label.setText(
                "Final parameter values — complete the pilot calibration first"
            )
            self.reference_parameter_hint.setText(
                "No parameter values are active. Confirm existing alignment or complete "
                "the DiffeoForge landmark-GPA preview, then analyze the aligned meshes."
            )
            self._update_reference_effective_widths()
            self._sync_ready_state()
            return

        recommendation = self._reference_recommendation
        if key == "data_assisted":
            if calibrated and recommendation is None:
                self._set_reference_parameter_fields_visible(True)
                for widget in self._reference_parameter_widgets():
                    widget.setEnabled(False)
                self.reference_parameter_section_label.setText(
                    "Final pilot-calibrated parameter values"
                )
                self.reference_parameter_hint.setText(
                    "These read-only values were restored from the completed pilot's "
                    "verified configuration. No aligned-mesh analysis, GPA, or pilot "
                    "candidate was rerun."
                )
                self.reference_effective_widths_label.setText(
                    "Absolute values restored from the completed pilot configuration; "
                    "the verified configuration and Step 3 review retain their full "
                    "scale provenance."
                )
                self._sync_ready_state()
                return
            if recommendation is None:
                self._set_reference_parameter_fields_visible(False)
                self.reference_parameter_section_label.setText(
                    "Final parameter values — aligned-mesh analysis required"
                )
                self.reference_parameter_hint.setText(
                    "No current aligned-mesh recommendation is available. Run the geometry "
                    "analysis again or choose Advanced manual control."
                )
                self._update_reference_effective_widths()
                self._sync_ready_state()
                return
            effective = recommendation.effective_values
            values = (
                (
                    self.reference_attachment_ratio_spin,
                    effective["attachment_kernel_width"],
                ),
                (
                    self.reference_deformation_ratio_spin,
                    effective["deformation_kernel_width"],
                ),
                (
                    self.reference_control_spacing_ratio_spin,
                    effective["initial_control_point_spacing"],
                ),
                (
                    self.reference_noise_ratio_spin,
                    effective["noise_std"],
                ),
                (self.reference_max_iterations_spin, recommendation.max_iterations),
                (self.reference_step_size_spin, recommendation.initial_step_size),
                (
                    self.reference_tolerance_spin,
                    recommendation.convergence_tolerance,
                ),
            )
            self._set_reference_parameter_fields_visible(True)
            if not calibrated:
                for widget, value in values:
                    widget.setValue(value)
            for widget, _value in values:
                widget.setEnabled(False)
            if calibrated:
                for expert_widget in self._reference_expert_widgets:
                    expert_widget.setEnabled(False)
            if calibrated:
                self.reference_parameter_section_label.setText(
                    "Final pilot-calibrated parameter values"
                )
                self.reference_parameter_hint.setText(
                    "These read-only values are the candidate selections you approved "
                    "during the staged pilot calibration. They are the values sent to "
                    "Step 3 for final full-cohort review."
                )
            else:
                self.reference_parameter_section_label.setText(
                    "Provisional starting values — pilot calibration still required"
                )
                self.reference_parameter_hint.setText(
                    "These geometry-derived values only center the pilot comparisons. "
                    "They are deliberately locked and are not yet the final atlas "
                    "parameters. Complete Steps 2 and 3 above."
                )
            self._update_reference_effective_widths()
            self._sync_ready_state()
            return

        if recommendation is None:
            self._set_reference_parameter_fields_visible(False)
            self.reference_parameter_section_label.setText(
                "Advanced manual parameters — aligned-mesh analysis required"
            )
            self.reference_parameter_hint.setText(
                "Analyze the aligned meshes first. DiffeoForge needs their measured "
                "coordinate scale before manual kernel widths can be entered in intuitive "
                "absolute units."
            )
            self._update_reference_effective_widths()
            self._sync_ready_state()
            return
        self._set_reference_parameter_fields_visible(True)
        for widget in self._reference_parameter_widgets():
            widget.setEnabled(True)
        if key == "advanced":
            self.reference_parameter_section_label.setText(
                "Advanced manual parameters — pilot calibration will be skipped"
            )
            self.reference_parameter_hint.setText(

                    'Advanced values use mesh units. Ratios to the median mesh size are '
                    'recorded for reproducibility.'

            )
        self._update_reference_effective_widths()
        self._sync_ready_state()

    @Slot()
    def _update_reference_expert_visibility(self) -> None:
        self.reference_expert_box.setVisible(self.reference_expert_toggle.isChecked())

    @Slot()
    def _update_reference_expert_dependencies(self) -> None:
        self.reference_sobolev_ratio_spin.setEnabled(self.reference_sobolev_check.isChecked())

    @Slot()
    def _update_engine_explanation(self) -> None:
        selected = self.engine_combo.currentData()
        previous = self._selected_setup_engine
        if previous is not None and selected != previous:
            if self._worker is not None:
                # Keep an in-flight project's callbacks bound to its original engine.
                blocked = self.engine_combo.blockSignals(True)
                self.engine_combo.setCurrentIndex(self.engine_combo.findData(previous))
                self.engine_combo.blockSignals(blocked)
                return
            self._clear_engine_project_state()
            self.status_label.setObjectName("status")
            self.status_label.setStyleSheet("")
            self.status_label.setText(
                "Engine changed. Prepare a configuration for the selected engine; "
                "existing files, landmarks and GPA alignment remain unchanged."
            )
        self._selected_setup_engine = selected
        modern = selected == DesktopEngine.MODERN_CPU
        self.landmarks_edit.setEnabled(True)
        self.landmarks_button.setEnabled(True)
        self.parameter_input_form.setRowVisible(self.pairwise_box, modern)
        self.parameter_input_form.setRowVisible(self.optimization_effort_box, modern)
        self.parameter_input_form.setRowVisible(self.modern_device_box, modern)
        self.parameter_input_form.setRowVisible(self.modern_gradient_box, modern)
        self.data_input_form.setRowVisible(self.existing_alignment_box, not modern)
        self.parameter_input_form.setRowVisible(self.reference_guidance_box, not modern)
        self.parameter_input_form.setRowVisible(self.model_parameters_disclosure, not modern)
        if modern:
            self.engine_hint.setText(
                "Experimental, opt-in engine. Its technical pilot is not the guided "
                "Deformetrica parameter calibration. CPU/float64 is included; CUDA "
                "requires a separately verified runtime."
            )
        else:
            self.engine_hint.setText(
                "Deformetrica 4.3 is the recommended numerical backend. Optional landmark "
                "Procrustes is performed by DiffeoForge first; its verified execution "
                "environment is "
                "managed automatically."
            )
        self._update_pairwise_explanation()
        self._update_optimization_explanation()
        self._update_modern_execution_explanation()
        self.engine_combo.setToolTip(self.engine_hint.text())
        self._update_reference_parameter_profile()
        self._update_reference_guidance_controls()

    def _clear_engine_project_state(self) -> None:
        """Forget engine-bound UI evidence, never input data or approved alignment."""

        self._guided_reference_calibration_requested = False
        self._reference_calibrated_config_path = None
        self._reference_calibration_study_directory = None
        self._result = None
        self._review = None
        self._template_preview = None
        self._reference_readiness = None
        self._reference_preparation_status = None
        self._run_readiness = None
        self._reference_run_request = None
        self._run_result = None
        self._result_review = None
        self._parameter_project_form_binding = None
        self.active_parameter_project_label.hide()
        self.method_results_panel.clear()
        self.result_card.hide()
        self._refresh_convergence_advice(None)
        self.run_live_optimizer_plot.clear()
        self.run_live_optimizer_plot.hide()
        self.run_stop_rule_label.hide()
        self.run_stability_windows.hide()
        self.template_preview_card.hide()
        self.reference_readiness_card.hide()
        self.reference_preparation_status_card.hide()
        self.reference_preparation_approval_edit.clear()
        self.reference_preparation_hash_edit.clear()
        self.template_preview_canvas.set_model(None)
        self.show_run_button.setEnabled(False)
        self.start_atlas_button.setEnabled(False)
        self.run_result_card.hide()

    def _open_mesh_resolution_study(self) -> None:
        from diffeoforge.desktop.mesh_resolution_dialog import MeshResolutionDialog

        dialog = MeshResolutionDialog(self)
        dialog.exec()

    @Slot()
    def _update_modern_execution_explanation(self) -> None:
        modern = self.engine_combo.currentData() == DesktopEngine.MODERN_CPU
        sobolev = self.modern_template_gradient_combo.currentData() == "sobolev"
        self.modern_sobolev_ratio_spin.setVisible(modern and sobolev)
        if not modern:
            return
        if self.modern_device_combo.currentData() == "cuda":
            self.modern_device_hint.setText(
                "Requires a read-only verified CUDA-capable DiffeoForge runtime. "
                "Project review blocks execution if CUDA, the device, or Engine 1.8 "
                "cannot be verified; the CPU installer never pretends to provide CUDA."
            )
        else:
            self.modern_device_hint.setText(
                "Uses the contained CPU/float64 worker shipped with DiffeoForge."
            )
        if sobolev:
            self.modern_gradient_hint.setText(
                "Smooths each template update with the deformation-kernel Gaussian. "
                "Ratio 1.0 passed a prospective 236-subject engineering gate, but that "
                "single-cohort result is not a universal preset."
            )
        else:
            self.modern_gradient_hint.setText(
                "Uses the raw template gradient and preserves the established Modern "
                "baseline. The 236-subject Euclidean arm also passed its frozen gate."
            )

    @Slot()
    def _update_pairwise_explanation(self) -> None:
        if self.engine_combo.currentData() != DesktopEngine.MODERN_CPU:
            self.pairwise_hint.setText(
                "Pairwise execution is configured inside the external Deformetrica route."
            )
            return
        if self.pairwise_combo.currentData() == "blockwise_256":
            self.pairwise_hint.setText(
                "Exact same all-pairs mathematics in explicit tiles. This bounds one "
                "pairwise allocation, not total RAM or computation time; benchmark "
                "representative meshes before production."
            )
            return
        self.pairwise_hint.setText(
            "Full pair matrices provide the correctness baseline and are intended for "
            "small pilot meshes."
        )

    @Slot()
    def _update_optimization_explanation(self) -> None:
        if self.engine_combo.currentData() != DesktopEngine.MODERN_CPU:
            self.optimization_effort_hint.setText(
                "Optimization settings are defined by the external Deformetrica configuration."
            )
            return
        if self.optimization_effort_combo.currentData() == 50:
            self.optimization_effort_hint.setText(
                "Runs up to 50 complete block cycles but stops earlier at the gradient "
                "tolerance. This may take much longer and still does not guarantee convergence."
            )
            return
        self.optimization_effort_hint.setText(
            "Fast end-to-end software check. Reaching the three-cycle cap is expected and "
            "must not be interpreted as optimizer convergence."
        )

    def _step_is_unlocked(self, step: int) -> bool:
        if step in (5, 6) and isinstance(self._worker, _ReferencePCADeformationWorker):
            return self._registration_results_released()
        if self._worker is not None:
            return False
        if step == 0:
            return True
        if step == 1:
            return bool(
                self._data_inputs_ready()
                or self._result is not None
                or self._review is not None
                or self._run_result is not None
                or self._result_review is not None
            )
        if step == 2:
            return self._review is not None
        if step == 3:
            if self._run_result is not None or self._result_review is not None:
                return True
            if self._review is None:
                return False
            if self._review.engine is DesktopEngine.MODERN_CPU:
                return True
            if (
                self._reference_run_request is not None
                and self._reference_run_request.resume_source is not None
            ):
                return True
            if self._pilot_atlas_start_pending():
                return False
            return bool(self._reference_readiness is not None and self._reference_readiness.ready)
        if step == 4:
            return self._result_review is not None
        if step in (5, 6):
            return self._registration_results_released()
        return False

    def _sync_navigation_state(self) -> None:
        locked_reasons = (
            "Select the required data and coordinate unit in Step 1 first.",
            "Create and verify the parameterized project in Step 2 first.",
            "Complete parameter review in Step 3 before atlas computation.",
            "Complete and verify an atlas run before visual quality review.",
            "Approve the visual quality review in Step 5 before opening Results & PCA.",
            "Approve the visual quality review in Step 5 before opening Visualization.",
        )
        for index, button in enumerate(self.rail_steps):
            unlocked = self._step_is_unlocked(index)
            button.setEnabled(unlocked)
            button.setCursor(
                Qt.CursorShape.PointingHandCursor if unlocked else Qt.CursorShape.ArrowCursor
            )
            if index == self._active_step:
                button.setObjectName("stepActive")
            elif unlocked:
                button.setObjectName("stepAvailable")
            else:
                button.setObjectName("stepFuture")
            if self._worker is not None:
                button.setToolTip(
                    "Navigation is locked while DiffeoForge completes the current operation."
                )
            elif unlocked:
                button.setToolTip(f"Open {button.property('stepLabel')}.")
            elif index > 0:
                button.setToolTip(locked_reasons[index - 1])
            else:
                button.setToolTip("")
            button.setStyleSheet("")

    def _missing_required_data_fields(self) -> tuple[str, ...]:
        missing: list[str] = []
        if not self.mesh_edit.text().strip():
            missing.append("Mesh folder")
        if not self.project_edit.text().strip():
            missing.append("Project folder")
        if self.units_combo.currentData() is None:
            missing.append("Coordinate unit")
        return tuple(missing)

    def _data_inputs_ready(self) -> bool:
        basic_ready = not self._missing_required_data_fields()
        if not basic_ready:
            return False
        current_signature = self._current_input_preflight_signature()
        if current_signature is None:
            return False
        return bool(
            self._input_preflight_worker is None
            and self._input_preflight_failed_signature != current_signature
            and self._input_preflight is not None
            and self._input_preflight_signature == current_signature
            and not self._input_preflight.blockers
        )

    def _restore_recent_project_inputs(self) -> None:
        """Offer history without populating any startup fields or launching work."""

        try:
            entries = available_recent_projects()
        except Exception:  # noqa: BLE001 - convenience state must never block startup
            entries = ()
        self._recent_projects = entries
        self.recent_projects_button.setVisible(bool(entries))
        self.load_last_project_button.setEnabled(bool(entries) and self._worker is None)

    @Slot()
    def _load_last_project_inputs(self) -> None:
        """Restore all recorded paths only after an explicit user click."""
        if self._worker is not None or self._input_preflight_worker is not None:
            return
        self._restore_recent_project_inputs()
        entries = self._recent_projects
        if not entries:
            return
        self._apply_recent_project(entries[0], announce=True)
        self._sync_ready_state()

    def _apply_recent_project(self, entry: RecentProject, *, announce: bool) -> None:
        """Copy one remembered entry into the first-screen fields."""

        self._restoring_setup = True
        try:
            self._clear_engine_project_state()
            engine = (
                DesktopEngine.MODERN_CPU
                if entry.engine == MODERN_ENGINE
                else DesktopEngine.DEFORMETRICA_REFERENCE
            )
            engine_index = self.engine_combo.findData(engine)
            if engine_index >= 0:
                self.engine_combo.setCurrentIndex(engine_index)
            self.mesh_edit.setText(str(entry.mesh_directory))
            self.project_edit.setText(str(entry.project_directory))
            self.pattern_edit.setText(entry.subject_pattern)
            unit_index = self.units_combo.findData(entry.coordinate_unit)
            if unit_index >= 0:
                self.units_combo.setCurrentIndex(unit_index)
            self.name_edit.setText(entry.project_name or "")
            self.template_edit.setText(str(entry.template) if entry.template else "")
            self.landmarks_edit.setText(str(entry.landmarks) if entry.landmarks else "")
            saved_form = load_setup_form(entry.project_directory)
            if saved_form is not None and all(
                saved_form.get(key) == self._setup_checkpoint_form().get(key)
                for key in ("meshes", "template", "landmarks", "pattern", "project", "engine")
            ):
                try:
                    scaling_index = self.procrustes_scaling_combo.findData(
                        saved_form["scaling_mode"]
                    )
                    if scaling_index >= 0:
                        self.procrustes_scaling_combo.setCurrentIndex(scaling_index)
                    self.procrustes_target_size_spin.setValue(saved_form["target_size"])
                    self.procrustes_reflection_check.setChecked(saved_form["allow_reflection"])
                    self.procrustes_tolerance_spin.setValue(saved_form["tolerance"])
                    self.procrustes_iterations_spin.setValue(saved_form["max_iterations"])
                    self.procrustes_apply_check.setChecked(saved_form["apply_alignment"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
            if announce:
                self.data_status_label.setObjectName("status")
                self.data_status_label.setStyleSheet("")
                self.data_status_label.setText("Project paths loaded. Verifying saved checks…")
        finally:
            self._restoring_setup = False
        self._restore_setup_checkpoint()

    def _setup_checkpoint_form(self) -> dict[str, object]:
        def path_text(field) -> str:
            value = field.text().strip()
            return str(Path(value).expanduser().resolve()) if value else ""

        return {
            "meshes": path_text(self.mesh_edit),
            "project": path_text(self.project_edit),
            "template": path_text(self.template_edit),
            "landmarks": path_text(self.landmarks_edit),
            "pattern": self.pattern_edit.text().strip(),
            "engine": str(self.engine_combo.currentData()),
            "unit": self.units_combo.currentData(),
            "apply_alignment": self.procrustes_apply_check.isChecked(),
            "remove_size": self._current_procrustes_removes_size(),
            "scaling_mode": self._current_procrustes_scaling_mode(),
            "target_size": self.procrustes_target_size_spin.value(),
            "allow_reflection": self.procrustes_reflection_check.isChecked(),
            "tolerance": self.procrustes_tolerance_spin.value(),
            "max_iterations": self.procrustes_iterations_spin.value(),
        }

    @Slot()
    def _save_setup_checkpoint(self) -> None:
        if self._restoring_setup or not self.project_edit.text().strip():
            return
        report = (
            self._input_preflight
            if (self._input_preflight_signature == self._current_input_preflight_signature())
            else None
        )
        preview = (
            self._procrustes_preview if self._preview_matches_current_procrustes_inputs() else None
        )
        if report is None and preview is None:
            return
        try:
            save_setup_checkpoint(
                self.project_edit.text().strip(),
                self._setup_checkpoint_form(),
                report,
                preview,
                self._procrustes_visual_reviewed_fingerprint,
                self._approved_procrustes_fingerprint() is not None,
            )
            self._setup_checkpoint_save_error = None
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self._setup_checkpoint_save_error = f"Checks could not be saved: {error}"
        self._sync_ready_state()

    def _restore_setup_checkpoint(self) -> None:
        if self._worker is not None or self._input_preflight_worker is not None:
            return
        self._restoring_setup = True
        try:
            self._input_preflight = None
            self._input_preflight_signature = None
            self._setup_checkpoint_save_error = None
            self._invalidate_procrustes_preview()
        finally:
            self._restoring_setup = False
        try:
            paths, landmarks, signature = self._input_preflight_request()
        except (OSError, TypeError, ValueError):
            return
        worker = _SetupRestoreWorker(
            Path(self.project_edit.text().strip()).expanduser().resolve(),
            self._setup_checkpoint_form(),
            paths,
            landmarks,
            signature,
        )
        worker.signals.succeeded.connect(self._setup_checkpoint_restored)
        worker.signals.failed.connect(self._setup_checkpoint_failed)
        self._worker = worker
        self.input_preflight_status_label.setText("Verifying saved checks; no deep scan…")
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _setup_checkpoint_restored(self, restored: RestoredSetup) -> None:
        worker = self._worker
        if not isinstance(worker, _SetupRestoreWorker):
            return
        self._worker = None
        if (
            worker.form != self._setup_checkpoint_form()
            or worker.signature != self._current_input_preflight_signature()
        ):
            self._sync_ready_state()
            return
        self._restoring_setup = True
        try:
            self._input_preflight = restored.preflight
            self._input_preflight_signature = worker.signature if restored.preflight else None
            self._input_preflight_failed_signature = None
            self.input_preflight_status_label.setText(
                format_mesh_input_preflight(restored.preflight)
                if restored.preflight
                else restored.message
            )
            if restored.preview is not None:
                self._procrustes_preview_succeeded(restored.preview)
                self._procrustes_visual_reviewed_fingerprint = restored.reviewed_fingerprint
                self.approve_procrustes_check.setChecked(restored.approved)
                self.procrustes_preview_status_label.setText(
                    "Saved GPA and its recorded review restored."
                    if restored.approved
                    else "Saved GPA preview restored; review is still required."
                )
        finally:
            self._restoring_setup = False
        self._update_procrustes_controls()
        self._sync_ready_state()
        if restored.preflight is None or not restored.preflight.issues:
            self.data_status_label.setText(restored.message)

    @Slot(str)
    def _setup_checkpoint_failed(self, message: str) -> None:
        if not isinstance(self._worker, _SetupRestoreWorker):
            return
        self._worker = None
        self._sync_ready_state()
        self.data_status_label.setText(f"Saved checks are unavailable: {message}")

    @Slot()
    def _select_recent_project(self) -> None:
        """Let the researcher pick one remembered project without loading it."""

        if self._worker is not None:
            return
        try:
            entries = available_recent_projects()
        except Exception:  # noqa: BLE001 - convenience state must never block the screen
            entries = ()
        self._recent_projects = entries
        self.recent_projects_button.setVisible(bool(entries))
        self.load_last_project_button.setEnabled(bool(entries) and self._worker is None)
        if not entries:
            self.data_status_label.setObjectName("status")
            self.data_status_label.setStyleSheet("")
            self.data_status_label.setText(
                "No remembered project folder still contains a generated configuration."
            )
            return
        labels = [entry.label for entry in entries]
        chosen, accepted = QInputDialog.getItem(
            self,
            "Recent projects",
            "Fill the fields with the inputs of:",
            labels,
            0,
            False,
        )
        if not accepted:
            return
        self._apply_recent_project(entries[labels.index(chosen)], announce=True)
        self._sync_ready_state()

    def _remember_current_project(self, result: ProjectSetupResult) -> None:
        """Record the inputs of a project that was just created or reopened.

        Recording is best-effort convenience state. A failure here must never
        affect the project, so every error is swallowed deliberately.
        """

        project_text = self.project_edit.text().strip()
        mesh_text = self.mesh_edit.text().strip()
        unit = self.units_combo.currentData()
        if not project_text or not mesh_text or unit is None:
            return
        try:
            entry = recent_project_from_inputs(
                engine=str(result.engine),
                project_directory=project_text,
                mesh_directory=mesh_text,
                subject_pattern=self.pattern_edit.text().strip() or "*.vtk",
                coordinate_unit=str(unit),
                project_name=self.name_edit.text().strip() or None,
                template=self.template_edit.text().strip() or None,
                landmarks=self.landmarks_edit.text().strip() or None,
            )
            self._recent_projects = record_recent_project(entry)
        except Exception:  # noqa: BLE001 - never let convenience state break a project
            return
        self.recent_projects_button.setVisible(bool(self._recent_projects))
        self.load_last_project_button.setEnabled(bool(self._recent_projects))

    def _existing_configuration_path_from_form(self) -> Path | None:
        project_text = self.project_edit.text().strip()
        if not project_text:
            return None
        filename = (
            "modern-atlas.yaml"
            if self.engine_combo.currentData() == DesktopEngine.MODERN_CPU
            else "atlas.yaml"
        )
        return (Path(project_text).expanduser() / filename).resolve()

    def _sync_setup_primary_action(self, *, form_ready: bool) -> None:
        current_reference_values_can_skip_pilot = bool(
            self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
            and self.reference_parameter_profile_combo.currentData() == "data_assisted"
            and self._reference_recommendation_matches_current_inputs()
            and not self._reference_calibration_completed()
        )
        self.skip_reference_pilot_button.setVisible(current_reference_values_can_skip_pilot)
        self.skip_reference_pilot_button.setEnabled(
            current_reference_values_can_skip_pilot and self._worker is None
        )
        if isinstance(self._worker, _ProjectWorker):
            self.create_button.setText("Validating data…")
            self.create_button.setEnabled(False)
        elif isinstance(self._worker, _ReviewWorker):
            self.create_button.setText("Reviewing parameters…")
            self.create_button.setEnabled(False)
        elif self._review is not None:
            if self._reference_calibration_pending():
                self.create_button.setText(self._reference_calibration_action_text())
                self.create_button.setEnabled(
                    self._worker is None
                    and not self._pilot_status_loading
                    and self._reference_readiness is not None
                    and self._reference_readiness.ready
                )
            else:
                self.create_button.setText("Continue to review parameters")
                self.create_button.setEnabled(self._worker is None)
        elif self._result is not None:
            self.create_button.setText("Generate parameter review")
            self.create_button.setEnabled(self._worker is None)
        else:
            approval_required = bool(
                self.landmarks_edit.text().strip()
                and self.procrustes_apply_check.isChecked()
                and self._approved_procrustes_fingerprint() is None
            )
            parameter_guidance_required = bool(
                self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
                and (
                    self.reference_parameter_profile_combo.currentData() == "pending"
                    or (
                        self.reference_parameter_profile_combo.currentData()
                        in {"data_assisted", "advanced"}
                        and not self._reference_recommendation_matches_current_inputs()
                    )
                )
            )
            guided_reference = bool(
                self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
                and self.reference_parameter_profile_combo.currentData() == "data_assisted"
                and self._reference_recommendation_matches_current_inputs()
                and not self._reference_calibration_completed()
            )
            if self._procrustes_preview is None:
                alignment_action = "Preview & approve alignment first"
            elif (
                self._procrustes_visual_reviewed_fingerprint != self._procrustes_preview.fingerprint
            ):
                alignment_action = "Complete visual GPA review first"
            else:
                alignment_action = "Approve reviewed alignment first"
            if approval_required:
                self.create_button.setText(alignment_action)
                self.create_button.setEnabled(False)
            elif parameter_guidance_required:
                self.create_button.setText("Analyze aligned meshes")
                self.create_button.setEnabled(self.analyze_reference_parameters_button.isEnabled())
            elif guided_reference:
                plan_ready = self._reference_calibration_plan_matches_current_inputs()
                self.create_button.setText(
                    "Prepare pilot calibration (recommended)"
                    if plan_ready
                    else "Build pilot calibration plan"
                )
                self.create_button.setEnabled(
                    bool(
                        self._worker is None
                        and (plan_ready or self._reference_recommendation_matches_current_inputs())
                    )
                )
            else:
                self.create_button.setText("Validate data & create project")
                self.create_button.setEnabled(form_ready and self._worker is None)

    def _sync_run_primary_action(self) -> None:
        atlas_running = isinstance(
            self._worker, (_AtlasWorker, _RemoteAtlasWorker, _ReferenceAtlasWorker)
        )
        self.run_activity_indicator.setVisible(atlas_running)
        if atlas_running:
            self.start_atlas_button.setText("Atlas computation running…")
            self.start_atlas_button.setEnabled(False)
        elif isinstance(self._worker, _ResultReviewWorker):
            self.start_atlas_button.setText("Preparing visual quality review…")
            self.start_atlas_button.setEnabled(False)
        elif self._result_review is not None:
            self.start_atlas_button.setText(
                "Open Results & PCA"
                if self._registration_results_released()
                else "Review registrations before results"
            )
            self.start_atlas_button.setEnabled(self._worker is None)
        elif self._run_result is not None:
            if self._run_result.completed:
                self.start_atlas_button.setText("Continue to visual quality review")
                self.start_atlas_button.setEnabled(self._worker is None)
        else:
            reference = bool(
                self._review is not None
                and self._review.engine is DesktopEngine.DEFORMETRICA_REFERENCE
            )
            resume = bool(
                reference
                and self._reference_run_request is not None
                and self._reference_run_request.resume_source is not None
            )
            self.start_atlas_button.setText(
                (
                    "Start saved-state export"
                    if self._reference_run_request.final_export_only
                    else "Start atlas continuation"
                    if self._reference_run_request.quality_continuation is not None
                    or getattr(
                        self._reference_run_request.tolerance_continuation, "source_reason", None
                    )
                    else "Start +300 iterations"
                    if self._reference_run_request.additional_iterations
                    else "Resume interrupted Deformetrica run"
                )
                if resume
                else (
                    "Start reviewed Deformetrica atlas"
                    if reference
                    else (
                        "Submit or reconnect remote Modern atlas"
                        if self._remote_execution_selected()
                        else "Start reviewed Modern atlas"
                    )
                )
            )
            self.start_atlas_button.setEnabled(
                bool(
                    self._worker is None
                    and (
                        self._reference_run_request is not None
                        if reference
                        else self._run_readiness is not None
                        and self._run_readiness.ready_for_worker
                        and self._remote_controls_ready()
                    )
                )
            )

    @Slot()
    def _sync_ready_state(self) -> None:
        if hasattr(self, "workflow_details"):
            self.workflow_details.refresh()
        self.review_early_atlas_button.setEnabled(self._worker is None)
        self._sync_pilot_atlas_start_controls()
        for button in (
            self.run_more_iterations_button, self.result_more_iterations_button,
            self.qc_more_iterations_button, self.run_checkpoint_button,
            self.result_checkpoint_button, self.qc_checkpoint_button,
        ):
            button.setEnabled(self._worker is None)
        self.engine_combo.setEnabled(self._worker is None)
        approved_alignment = self._approved_procrustes_fingerprint()
        alignment_ready = bool(
            not self.landmarks_edit.text().strip()
            or not self.procrustes_apply_check.isChecked()
            or approved_alignment is not None
        )
        reference_profile = self.reference_parameter_profile_combo.currentData()
        reference_parameters_ready = bool(
            self.engine_combo.currentData() != DesktopEngine.DEFORMETRICA_REFERENCE
            or (
                reference_profile in {"data_assisted", "advanced"}
                and self._reference_recommendation_matches_current_inputs()
            )
        )
        ready = bool(self._data_inputs_ready() and alignment_ready and reference_parameters_ready)
        data_ready = self._data_inputs_ready()
        missing_required_fields = self._missing_required_data_fields()
        raw_data_ready = not missing_required_fields
        current_preflight_signature = self._current_input_preflight_signature()
        validation_running = self._input_preflight_worker is not None
        validation_current = bool(
            current_preflight_signature is not None
            and self._input_preflight is not None
            and self._input_preflight_signature == current_preflight_signature
        )
        self.validate_meshes_button.setEnabled(
            bool(self.mesh_edit.text().strip())
            and not validation_running
            and not validation_current
            and self._worker is None
        )
        self.validate_meshes_button.setText(
            "Validating meshes…"
            if validation_running
            else ("Meshes checked" if validation_current else "Run deep mesh validation")
        )
        self.revalidate_meshes_button.setEnabled(
            bool(self.mesh_edit.text().strip()) and not validation_running and self._worker is None)
        self.load_last_project_button.setEnabled(
            bool(self._recent_projects) and self._worker is None and not validation_running
        )
        self.recent_projects_button.setEnabled(self._worker is None and not validation_running)
        existing_config = self._existing_configuration_path_from_form()
        resumable_reference_project = bool(
            self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
            and existing_config is not None
            and existing_config.is_file()
        )
        self.continue_parameter_button.setText(
            "Resume existing project"
            if resumable_reference_project
            else "Continue to parameter setting"
        )
        self.continue_parameter_button.setEnabled(
            (data_ready or resumable_reference_project)
            and self._worker is None
            and not validation_running
        )
        self.new_project_instead_button.setVisible(resumable_reference_project)
        self.new_project_instead_button.setEnabled(
            resumable_reference_project and data_ready and self._worker is None
        )
        loaded_project = bool(self._result is not None or self._review is not None)
        self.new_parameter_workflow_button.setVisible(loaded_project)
        self.new_parameter_workflow_button.setEnabled(loaded_project and self._worker is None)
        context = self._reference_calibration_context()
        saved_pilot = bool(context is not None and (context[1] / "study.json").is_file())
        self.review_saved_reference_pilot_button.setVisible(saved_pilot)
        self.review_saved_reference_pilot_button.setEnabled(saved_pilot and self._worker is None)
        if isinstance(self._worker, _ResultReviewWorker):
            self.data_status_label.setObjectName("status")
            self.data_status_label.setText(self._worker.verification_message)
        elif isinstance(self._worker, _RunLookupWorker):
            self.data_status_label.setObjectName("status")
            self.data_status_label.setText(self._worker.lookup_message)
        elif self._run_lookup_notice is not None:
            self.data_status_label.setObjectName(self._run_lookup_notice[0])
            self.data_status_label.setText(self._run_lookup_notice[1])
        elif (
            raw_data_ready
            and self._input_preflight_worker is not None
            and self._input_preflight_worker.signature == current_preflight_signature
        ):
            self.data_status_label.setObjectName("status")
            self.data_status_label.setText(
                "Inspecting mesh topology, workload, and coordinate-scale consistency read-only."
            )
        elif (
            raw_data_ready
            and current_preflight_signature is not None
            and self._input_preflight_failed_signature == current_preflight_signature
        ):
            self.data_status_label.setObjectName("statusError")
            self.data_status_label.setText(
                "Data preflight failed. Resolve the reported input problem before continuing."
            )
        elif (
            raw_data_ready
            and self._input_preflight is not None
            and self._input_preflight_signature == current_preflight_signature
            and self._input_preflight.blockers
        ):
            self.data_status_label.setObjectName("statusError")
            self.data_status_label.setText(
                "Data preflight found blocking mesh-quality or coordinate-frame problems. "
                "Review the named meshes and use corrected working copies before continuing."
            )
        elif (
            raw_data_ready
            and self._input_preflight is not None
            and self._input_preflight_signature == current_preflight_signature
            and self._input_preflight.warnings
        ):
            self.data_status_label.setObjectName("statusWarning")
            self.data_status_label.setText(
                "Data preflight has advisory workload or size-policy findings. Review them; "
                "continuing is allowed."
            )
        elif data_ready:
            self.data_status_label.setObjectName("statusSuccess")
            self.data_status_label.setText(
                "Required data locations and coordinate unit are present. "
                "Continue to parameter setting."
            )
        elif raw_data_ready:
            self.data_status_label.setObjectName("status")
            self.data_status_label.setText(
                "Review the input paths, then click Run deep mesh validation."
            )
        else:
            self.data_status_label.setObjectName("status")
            label = "field" if len(missing_required_fields) == 1 else "fields"
            self.data_status_label.setText(
                f"Missing required {label}: {', '.join(missing_required_fields)}."
            )
        if self._setup_checkpoint_save_error is not None:
            self.data_status_label.setText(
                self.data_status_label.text() + "\n" + self._setup_checkpoint_save_error
            )
        self.data_status_label.setStyleSheet("")
        self._update_procrustes_controls()
        self._update_reference_guidance_controls()
        self._sync_setup_primary_action(form_ready=ready)
        self._sync_run_primary_action()
        self._sync_navigation_state()
        self._sync_reference_preparation_status_controls()
        self._sync_saved_reference_status_verification_controls()
        self.open_completed_run_button.setEnabled(self._worker is None)
        self.open_completed_run_button.setText(
            "Verifying completed run…"
            if isinstance(self._worker, _ResultReviewWorker)
            else "Open results"
        )
        looking_up = self._worker.purpose if isinstance(self._worker, _RunLookupWorker) else None
        self.resume_interrupted_run_button.setEnabled(self._worker is None)
        self.resume_interrupted_run_button.setText(
            "Inspecting selected folder…"
            if looking_up is RunLookupPurpose.RESUME_INTERRUPTED
            else "Resume interrupted run"
        )
        self.recover_abandoned_run_button.setEnabled(self._worker is None)
        self.recover_abandoned_run_button.setText(
            "Inspecting selected folder…"
            if looking_up is RunLookupPurpose.RECOVER_CRASHED
            else "Recover after crash"
        )

    @Slot()
    def _clear_run_lookup_notice(self) -> None:
        self._run_lookup_notice = None

    def _report_run_lookup_problem(
        self,
        title: str,
        message: str,
        *,
        level: str = "statusError",
    ) -> None:
        """Make the outcome of a run lookup impossible to miss on any page."""

        notice = " ".join(part.strip() for part in message.splitlines() if part.strip())
        self._run_lookup_notice = (level, notice)
        self.status_label.setObjectName(level)
        self.status_label.setStyleSheet("")
        self.status_label.setText(notice)
        self._sync_ready_state()
        QMessageBox.warning(self, title, message)

    def _report_missing_run(
        self,
        purpose: RunLookupPurpose,
        selected: Path,
        rejected: tuple = (),
    ) -> None:
        message = explain_missing_run(
            purpose,
            describe_run_location(selected),
            tuple((candidate.run_directory, candidate.reason) for candidate in rejected),
        )
        self._report_run_lookup_problem("No matching run was found", message)

    def _start_run_lookup(self, purpose: RunLookupPurpose, selected: Path) -> None:
        worker = _RunLookupWorker(purpose, selected)
        if purpose is RunLookupPurpose.RESUME_INTERRUPTED:
            worker.signals.succeeded.connect(self._interrupted_run_lookup_succeeded)
        else:
            worker.signals.succeeded.connect(self._abandoned_run_lookup_succeeded)
        worker.signals.failed.connect(self._run_lookup_failed)
        self._clear_run_lookup_notice()
        self._worker = worker
        self.status_label.setObjectName("status")
        self.status_label.setStyleSheet("")
        self.status_label.setText(worker.lookup_message)
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(str)
    def _run_lookup_failed(self, message: str) -> None:
        self._worker = None
        self._report_run_lookup_problem(
            "The selected folder could not be inspected",
            f"The selected folder could not be inspected: {message}\n\n"
            "Nothing was loaded and nothing was changed.",
        )

    @Slot()
    def _select_completed_run(self) -> None:
        if self._worker is not None:
            return
        initial = self.project_edit.text().strip() or self.mesh_edit.text().strip()
        dialog = ResultLibraryDialog(Path(initial) if initial else None, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_result is not None:
            self._clear_run_lookup_notice()
            self._open_completed_result(dialog.selected_result)

    @Slot()
    def _select_interrupted_run(self) -> None:
        if self._worker is not None:
            return
        initial = self.project_edit.text().strip() or self.mesh_edit.text().strip()
        selected = QFileDialog.getExistingDirectory(
            self,
            "Select an interrupted run folder, or the folder that contains its runs folder",
            initial,
        )
        if not selected:
            return
        self._start_run_lookup(RunLookupPurpose.RESUME_INTERRUPTED, Path(selected))

    @Slot(object)
    def _interrupted_run_lookup_succeeded(self, discovery: ResumableRunDiscovery) -> None:
        worker = self._worker
        self._worker = None
        self._sync_ready_state()
        results = discovery.runs
        if not results:
            self._report_missing_run(
                RunLookupPurpose.RESUME_INTERRUPTED,
                worker.directory if isinstance(worker, _RunLookupWorker) else Path(),
                discovery.rejected,
            )
            return
        result = results[0]
        if len(results) > 1:
            labels = [
                (
                    f"{candidate.run_directory.name} — {candidate.terminal_status} — "
                    f"{candidate.checkpoint_bytes:,} checkpoint bytes"
                )
                for candidate in results
            ]
            chosen, accepted = QInputDialog.getItem(
                self,
                "Choose interrupted run",
                "More than one resumable run was found:",
                labels,
                0,
                False,
            )
            if not accepted:
                return
            result = results[labels.index(chosen)]
        self._prepare_reference_resume(result)

    @Slot()
    def _select_abandoned_run(self) -> None:
        if self._worker is not None:
            return
        initial = self.project_edit.text().strip() or self.mesh_edit.text().strip()
        selected = QFileDialog.getExistingDirectory(
            self,
            "Select a crashed run folder, or the folder that contains its runs folder",
            initial,
        )
        if not selected:
            return
        self._start_run_lookup(RunLookupPurpose.RECOVER_CRASHED, Path(selected))

    @Slot(object)
    def _abandoned_run_lookup_succeeded(self, discovery: AbandonedRunDiscovery) -> None:
        worker = self._worker
        self._worker = None
        self._sync_ready_state()
        results = discovery.runs
        if not results:
            self._report_missing_run(
                RunLookupPurpose.RECOVER_CRASHED,
                worker.directory if isinstance(worker, _RunLookupWorker) else Path(),
                discovery.rejected,
            )
            return
        result = results[0]
        if len(results) > 1:
            labels = [
                (
                    f"{candidate.run_directory.name} — started {candidate.started_at} — "
                    + (
                        f"retained {candidate.retained_terminal_status} result"
                        if candidate.retained_terminal_status is not None
                        else (
                            f"{candidate.checkpoint_bytes:,} checkpoint bytes"
                            if candidate.checkpoint_bytes is not None
                            else "no checkpoint"
                        )
                    )
                )
                for candidate in results
            ]
            chosen, accepted = QInputDialog.getItem(
                self,
                "Choose crashed run",
                "More than one nonterminal run was found:",
                labels,
                0,
                False,
            )
            if not accepted:
                return
            result = results[labels.index(chosen)]

        if result.retained_terminal_status is not None:
            checkpoint_detail = (
                f"A complete {result.retained_terminal_status} result is already present; "
                "recovery will verify it and reconcile only its missing lifecycle event."
            )
        elif result.checkpoint_bytes is not None:
            checkpoint_detail = f"A {result.checkpoint_bytes:,}-byte checkpoint was verified."
        else:
            checkpoint_detail = (
                "No checkpoint was found, so this run cannot be continued afterward."
            )
        choice = QMessageBox.warning(
            self,
            "Confirm Deformetrica is stopped",
            "Use crash recovery only after a power loss or hard process stop. Confirm "
            "that no DiffeoForge, Deformetrica, WSL, or container process is still "
            f"writing to this run:\n\n{result.run_directory}\n\n{checkpoint_detail}\n\n"
            "Recovery does not restart or overwrite output. It hashes the retained "
            "artifacts, reconciles any complete terminal result already present, or "
            "otherwise appends an interrupted terminal record.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return

        worker = _AbandonedReferenceRecoveryWorker(result)
        worker.signals.succeeded.connect(self._abandoned_recovery_succeeded)
        worker.signals.failed.connect(self._abandoned_recovery_failed)
        self._worker = worker
        self.status_label.setObjectName("status")
        self.status_label.setStyleSheet("")
        self.status_label.setText(
            "Finalizing the stopped run and hashing retained output. Nothing is being "
            "restarted or overwritten…"
        )
        self._sync_ready_state()
        self.data_status_label.setObjectName("status")
        self.data_status_label.setStyleSheet("")
        self.data_status_label.setText(self.status_label.text())
        self._thread_pool.start(worker)

    @Slot(object)
    def _abandoned_recovery_succeeded(self, recovered: RecoveredReferenceRun) -> None:
        self._worker = None
        if recovered.terminal_status == "completed":
            self.status_label.setObjectName("statusSuccess")
            self.status_label.setStyleSheet("")
            self.status_label.setText(
                "The complete terminal result was already present and has now been "
                "reconciled with the lifecycle log. Reverification is starting."
            )
            self._open_completed_result(CompletedResultRun(recovered.run_directory, reference=True))
            return
        if recovered.resumable is None:
            self.status_label.setObjectName("statusWarning")
            self.status_label.setStyleSheet("")
            self._report_run_lookup_problem(
                "Run recorded as interrupted",
                "The stopped run is now recorded as interrupted, but no checkpoint was "
                "available. Its retained artifacts remain unchanged and it cannot be "
                f"continued.\n\n{recovered.run_directory}",
                level="statusWarning",
            )
            return
        self._prepare_reference_resume(recovered.resumable)

    @Slot(str)
    def _abandoned_recovery_failed(self, message: str) -> None:
        self._worker = None
        self.status_label.setObjectName("statusError")
        self.status_label.setStyleSheet("")
        self._report_run_lookup_problem(
            "Crash recovery stopped",
            "Crash recovery stopped without declaring the run terminal: " + message,
        )

    def _prepare_reference_resume(
        self, result: ResumableReferenceRun, *, early_review_done: bool = False
    ) -> None:
        from diffeoforge.reference_atlas_handoff import EARLY_CHECK, is_initial_fit_review

        approved = getattr(self, "_approved_early_review_run", None) == result.run_directory
        self._approved_early_review_run = None
        skip_early_review = False
        if (
            not early_review_done and not approved
            and (result.run_directory / "output" / EARLY_CHECK).is_file()
        ):
            if is_initial_fit_review(result.run_directory):
                self._open_early_atlas_check(result.run_directory)
                return
            decision = self._optional_early_atlas_decision()
            if decision == "review":
                self._open_early_atlas_check(result.run_directory)
                return
            if decision != "continue":
                return
            skip_early_review = True
        if approved or early_review_done or skip_early_review:
            worker = _EarlyAtlasResumeWorker(result, skip_early_review=skip_early_review)
            worker.signals.succeeded.connect(self._early_atlas_resume_ready)
            worker.signals.failed.connect(self._preserved_atlas_failed)
            self._worker = worker
            self.run_state_label.setText("Verifying the saved atlas continuation in background…")
            self._sync_ready_state()
            self._thread_pool.start(worker)
            return
        run_id = f"{result.run_directory.name[:100]}-resume-{uuid.uuid4().hex[:8]}"
        try:
            request = build_reference_resume_launch_request(
                result.run_directory,
                request_id=f"reference-resume-{uuid.uuid4().hex}",
                run_id=run_id,
            )
        except (
            DesktopReferencePrelaunchError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            self.status_label.setObjectName("statusError")
            self.status_label.setStyleSheet("")
            self.status_label.setText(f"Interrupted run cannot be resumed safely: {error}")
            return

        self._show_reference_resume(request, result)

    def _optional_early_atlas_decision(self) -> str:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Optional early atlas check")
        dialog.setText(
            "The atlas saved a checkpoint for an optional early check. "
            "You can continue from it without recording a new anatomical approval. "
            "Your existing pilot approvals stay saved; the finished atlas needs its own QC."
        )
        continue_button = dialog.addButton(
            "Continue without early check", QMessageBox.ButtonRole.AcceptRole
        )
        review_button = dialog.addButton("Review first", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(continue_button)
        dialog.exec()
        return "continue" if dialog.clickedButton() == continue_button else (
            "review" if dialog.clickedButton() == review_button else "cancel"
        )

    @Slot(object)
    def _early_atlas_resume_ready(self, prepared: tuple) -> None:
        self._worker = None
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        request, result = prepared
        self._show_reference_resume(request, result)

    def _refresh_convergence_advice(self, source: Path | None) -> None:
        if not hasattr(self, "_convergence_advice"):
            from diffeoforge.desktop.convergence_advice import ConvergenceAdviceController

            self._convergence_advice = ConvergenceAdviceController(self, (
                self.run_more_iterations_button, self.result_more_iterations_button,
                self.qc_more_iterations_button,
            ), (
                self.run_checkpoint_button, self.result_checkpoint_button,
                self.qc_checkpoint_button,
            ))
        self._convergence_advice.load(source)

    @Slot()
    def _select_saved_export(self):
        if self._worker is not None:
            return
        selected = QFileDialog.getExistingDirectory(
            self, "Select the failed run whose final export should be recovered"
        )
        if not selected:
            return
        worker = _SavedExportWorker(Path(selected))
        worker.signals.succeeded.connect(self._saved_export_ready)
        worker.signals.failed.connect(self._iteration_extension_failed)
        self._worker = worker
        self._thread_pool.start(worker)
        self._sync_ready_state()

    @Slot(object)
    def _saved_export_ready(self, prepared):
        self._worker = None
        request, result = prepared
        self._show_reference_resume(request, result)

    def _build_checkpoint_button(self) -> QPushButton:
        button = QPushButton("Continue from this checkpoint…")
        button.clicked.connect(self._choose_checkpoint_continuation)
        button.hide()
        return button

    @Slot()
    def _choose_checkpoint_continuation(self) -> None:
        from diffeoforge.desktop.atlas_continuation_dialog import AtlasContinuationDialog

        if self._worker is not None or self._checkpoint_continuation is None:
            return
        source, preview = self._checkpoint_continuation
        dialog = AtlasContinuationDialog(preview, parent=self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self._queue_atlas_continuation(source, dialog.options())
        finally:
            dialog.deleteLater()

    @Slot()
    def _prepare_iteration_extension(self) -> None:
        if self._iteration_extension_source is not None:
            options = {"additional_iterations": 300}
            if self._iteration_extension_after_tolerance:
                options["after_tolerance"] = True
            self._queue_atlas_continuation(self._iteration_extension_source, options)

    def _queue_atlas_continuation(self, source: Path, options: dict) -> None:
        if self._worker is not None:
            return
        worker = _IterationExtensionWorker(source, options=options)
        worker.signals.succeeded.connect(self._iteration_extension_ready)
        worker.signals.failed.connect(self._iteration_extension_failed)
        self._worker = worker
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _iteration_extension_ready(self, prepared: tuple) -> None:
        self._worker = None
        request, result, maximum = prepared
        self._show_reference_resume(request, result, extension_maximum=maximum)

    @Slot(str)
    def _iteration_extension_failed(self, message: str) -> None:
        self._worker = None
        self._sync_ready_state()
        QMessageBox.warning(self, "Continuation unavailable", message)

    def _show_reference_resume(
        self, request: DesktopReferenceLaunchRequest, result: ResumableReferenceRun,
        *, extension_maximum: int | None = None,
    ) -> None:
        from diffeoforge.desktop.convergence_advice import TERMINAL_REASONS
        from diffeoforge.reference_atlas_stop import ITERATION_TARGET

        self._refresh_convergence_advice(None)
        self.review_early_atlas_button.hide()
        self._result = None
        self._run_readiness = None
        self._run_result = None
        self._result_review = None
        self._reference_readiness = None
        self._reference_run_request = request
        self.run_live_optimizer_plot.clear()
        self.run_live_optimizer_plot.show()
        self.run_stop_rule_label.hide()
        self.run_stability_windows.hide()
        quality = request.quality_continuation
        origin = result.convergence_origin_iteration
        plan = request.tolerance_continuation
        resume_detail = (
            "The optimizer restores the saved gradient and line-search step sizes."
            if result.optimizer_state else
            "This checkpoint requires Deformetrica to recalculate its gradient and "
            "initialize its line-search step sizes."
        )
        if origin is not None:
            resume_detail += f" The convergence test keeps the objective from iteration {origin}."
        elif result.optimizer_state:
            resume_detail += " The convergence test keeps the saved objective reference."
        elif getattr(plan, "source_reason", None):
            resume_detail += (
                f" The reference is the objective at iteration {plan.checkpoint_iteration}."
            )
        if getattr(plan, "stage_mode", None) == ITERATION_TARGET:
            resume_detail += (
                " The joint fit continues to the requested iteration even if an objective "
                "or morphospace threshold is met earlier. Cancellation or a technical stop "
                "can end the run."
            )
        history = result.morphospace_history
        if history is not None:
            resume_detail += (
                f" Verified morphospace measurements from iteration {history.origin_iteration} "
                f"carry forward. Next full comparison at iteration {history.next_full_check}."
            )
        elif quality is not None:
            first = quality.checkpoint_iteration + 200
            resume_detail += f" First full comparison at iteration {first}."
        self._review = ProjectReviewResult(
            engine=DesktopEngine.DEFORMETRICA_REFERENCE,
            project_name=result.project_name,
            config_path=result.source_config_path,
            config_sha256=result.source_config_sha256,
            report_path=result.run_directory / "result-report.html",
            report_label=("Completed Deformetrica atlas" if result.terminal_status == "completed"
                          else "Interrupted Deformetrica run"),
            subject_count=result.subject_count,
            parameters=(),
            workload=(),
            warnings=("Resume restores parameters and iteration. " + resume_detail,),
            scientific_boundary=(
                "Numerical reproducibility depends on the runtime and precision."
            ),
        )
        self.run_mode_label.setText("Resume interrupted Deformetrica atlas")
        self.run_subtitle_label.setText(
            "Create a new immutable successor from the verified checkpoint and continue "
            "the protected Deformetrica calculation."
        )
        self.run_boundary_label.setText(
            "Parameters and iteration are restored. " + resume_detail
        )
        self.run_summary_label.setText(
            f"Project: {result.project_name}\n"
            f"Interrupted source: {self._wrappable_path(result.run_directory)}\n"
            f"Checkpoint: {result.checkpoint_bytes:,} bytes\n"
            f"New immutable destination: {self._wrappable_path(request.destination)}"
        )
        self.run_readiness_status_label.setObjectName("statusSuccess")
        self.run_readiness_status_label.setStyleSheet("")
        self.run_readiness_status_label.setText(
            "Source manifest, protected inputs, terminal evidence, inventory, and "
            "checkpoint all verified."
        )
        self.run_readiness_detail_label.setText(
            f"Deformetrica installation: {launcher_label(request.launcher)}\n"
            "Starting creates a separate run next to the source."
        )
        self.run_progress_bar.setRange(0, 1)
        self.run_progress_bar.setValue(0)
        self.run_progress_bar.setFormat("Recovery not started")
        self.run_optimizer_label.setText(
            "Runtime estimate unavailable for checkpoint recovery. Live timing begins "
            "when Deformetrica reports activity."
        )
        self.run_state_label.setObjectName("status")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText("Ready; no successor or Deformetrica process has started.")
        self.run_result_card.hide()
        self.refresh_run_readiness_button.setEnabled(False)
        if extension_maximum is not None:
            plan = request.tolerance_continuation
            stage_mode = plan.stage_mode if plan is not None else None
            self.run_mode_label.setText(
                {
                    ITERATION_TARGET: "Continue atlas to iteration number",
                    OPTIMIZER_CONVERGENCE: "Continue atlas with optimizer convergence",
                }.get(stage_mode, "Continue Deformetrica atlas · +300 iterations")
            )
            self.run_subtitle_label.setText(
                "Review the continuation settings, then start a new run."
            )
            settings = (
                f"Accepted checkpoint {plan.checkpoint_iteration} · "
                f"new iteration limit {plan.maximum_iterations}\n"
                f"Tolerance {plan.source_tolerance:g} → {plan.tolerance:g}\n"
                f"Up to {plan.additional_iterations} more joint iterations\n"
                if plan is not None else
                f"Iteration limit {extension_maximum} → {extension_maximum + 300}\n"
            )
            if stage_mode == ITERATION_TARGET:
                settings = (
                    f"{TERMINAL_REASONS[plan.source_reason]} at accepted iteration "
                    f"{plan.checkpoint_iteration}\nNew iteration limit {plan.maximum_iterations} "
                    f"({plan.additional_iterations} more joint iterations)\n"
                )
            self.run_boundary_label.setText(
                "Parameters and iteration are restored. " + resume_detail
                + (" The optimizer can reach the chosen tolerance before the new limit."
                   if stage_mode == OPTIMIZER_CONVERGENCE else "")
            )
            self.run_summary_label.setText(
                f"Project: {result.project_name}\n"
                f"Source run: {self._wrappable_path(result.run_directory)}\n"
                f"{settings}"
                f"New run: {self._wrappable_path(request.destination)}"
            )
            self.run_progress_bar.setFormat("Continuation not started")
        if quality is not None:
            start = quality.checkpoint_iteration
            budget = ("No joint iteration limit" if quality.maximum_iterations is None else
                      f"Up to {quality.maximum_iterations - start} more joint iterations "
                      f"(limit {quality.maximum_iterations})")
            reason = TERMINAL_REASONS[quality.source_reason]
            self.run_mode_label.setText("Continue atlas until the morphospace stabilizes")
            self.run_subtitle_label.setText(
                "Start from the completed atlas checkpoint and keep both results for comparison."
            )
            self.run_summary_label.setText(
                f"Source run: {self._wrappable_path(result.run_directory)}\n"
                f"{reason} · accepted iteration {start}\n"
                f"{budget}\nNew run: {self._wrappable_path(request.destination)}"
            )
            self.run_boundary_label.setText(
                resume_detail + " Stop when the change in distances is below 1% for the cohort "
                "and below 2% for every specimen. The 400-iteration window also applies once "
                "available."
            )
            self.run_progress_bar.setFormat("Continuation not started")
        if request.final_export_only:
            self.run_mode_label.setText("Recover the saved state's final export")
            self.run_subtitle_label.setText(
                "Write complete trajectories and reconstructions in a new run."
            )
            self.run_boundary_label.setText(
                "No optimization: saved parameters and iteration must remain unchanged. "
                "Original evidence is retained. Review the recovered reconstructions afterwards."
            )
            self.run_optimizer_label.setText(
                "Saved-state export only; no new optimizer iterations."
            )
            self.run_progress_bar.setFormat("Export recovery not started")
        self._navigate_to_step(3)
        self._sync_ready_state()

    def _shape_space_project_directory(self, run_directory: Path) -> Path:
        resolved_run = run_directory.expanduser().resolve()
        if self._result is not None:
            project = self._result.config_path.parent.expanduser().resolve()
            if project.is_dir():
                try:
                    resolved_run.relative_to(project)
                except ValueError:
                    pass
                else:
                    return project
        for candidate in (resolved_run, *resolved_run.parents):
            if (candidate / "atlas.yaml").is_file():
                return candidate
        raise RuntimeError("Could not locate the DiffeoForge project folder containing atlas.yaml")

    @Slot()
    def _start_shape_space_comparison(self) -> None:
        if not self._ensure_results_released():
            return
        review = self._result_review
        if (
            review is None
            or review.engine_route != "deformetrica_reference"
            or review.pca_excluded_subjects
            or self._shape_space_comparison_worker is not None
        ):
            return
        subject_count = len(review.registration_qc)
        if subject_count < 1:
            subject_count = next(
                (
                    int(item.value.split()[0])
                    for item in review.overview
                    if item.label == "Dataset"
                    and item.value.split()
                    and item.value.split()[0].isdigit()
                ),
                0,
            )
        dialog = _ShapeSpaceComparisonDialog(subject_count, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        method_ids = dialog.method_ids
        try:
            project_directory = self._shape_space_project_directory(review.run_directory)
        except RuntimeError as error:
            self._shape_space_comparison_failed(str(error))
            return
        worker = _ReferenceShapeSpaceComparisonWorker(
            review.run_directory,
            method_ids,
            project_directory,
        )
        worker.signals.succeeded.connect(self._shape_space_comparison_succeeded)
        worker.signals.failed.connect(self._shape_space_comparison_failed)
        worker.signals.progress.connect(self._shape_space_comparison_progressed)
        self._shape_space_comparison_worker = worker
        self._shape_space_selected_method_ids = method_ids
        self._shape_space_comparison_result = None
        self.open_shape_space_pdf_button.hide()
        self.open_shape_space_html_button.hide()
        self.create_shape_space_comparison_button.setEnabled(False)
        self.cancel_shape_space_comparison_button.show()
        self.cancel_shape_space_comparison_button.setEnabled(True)
        self.shape_space_comparison_progress.setRange(0, len(method_ids))
        self.shape_space_comparison_progress.setValue(0)
        self.shape_space_comparison_progress.setFormat(
            f"0 of {len(method_ids)} selected methods completed"
        )
        self.create_shape_space_comparison_button.setText("Comparison running…")
        self.shape_space_comparison_status_label.setObjectName("status")
        self.shape_space_comparison_status_label.setStyleSheet("")
        self.shape_space_comparison_status_label.setText(
            "Computing only the selected ordinations from the completed momenta. The atlas "
            "is not being rerun or modified; registration QC remains available."
        )
        self._thread_pool.start(worker)

    @Slot(object)
    def _shape_space_comparison_progressed(self, progress: object) -> None:
        if not isinstance(progress, dict):
            return
        try:
            method_id = str(progress["method_id"])
            completed = int(progress["completed"])
            total = int(progress["total"])
        except (KeyError, TypeError, ValueError):
            return
        self.shape_space_comparison_progress.setRange(0, total)
        self.shape_space_comparison_progress.setValue(completed)
        self.shape_space_comparison_progress.setFormat(
            f"{completed} of {total}: {METHOD_LABELS.get(method_id, method_id)}"
        )
        lines = ["Per-method status:"]
        for index, selected_id in enumerate(self._shape_space_selected_method_ids):
            marker = "✓ completed" if index < completed else "○ pending"
            lines.append(f"{marker} — {METHOD_LABELS[selected_id]}")
        self.shape_space_comparison_status_label.setObjectName("status")
        self.shape_space_comparison_status_label.setStyleSheet("")
        self.shape_space_comparison_status_label.setText("\n".join(lines))

    @Slot()
    def _cancel_shape_space_comparison(self) -> None:
        worker = self._shape_space_comparison_worker
        if worker is None:
            return
        worker.request_cancel()
        self.cancel_shape_space_comparison_button.setEnabled(False)
        self.shape_space_comparison_status_label.setObjectName("statusWarning")
        self.shape_space_comparison_status_label.setStyleSheet("")
        self.shape_space_comparison_status_label.setText(
            "Cancellation requested. The current numerical operation will finish safely; "
            "DiffeoForge will stop before the next method."
        )

    @Slot(object)
    def _shape_space_comparison_succeeded(self, result: _ShapeSpaceComparisonResult) -> None:
        self._shape_space_comparison_worker = None
        self._shape_space_selected_method_ids = ()
        self._shape_space_comparison_result = result
        self.create_shape_space_comparison_button.setEnabled(self._registration_results_released())
        self.cancel_shape_space_comparison_button.hide()
        self.open_shape_space_pdf_button.show()
        self.open_shape_space_pdf_button.setEnabled(self._registration_results_released())
        self.open_shape_space_html_button.show()
        self.open_shape_space_html_button.setEnabled(self._registration_results_released())
        artifact = result.comparison
        decision = artifact.manifest["default_decision"]
        self.create_shape_space_comparison_button.setText("Configure or open method comparison…")
        method_count = len(artifact.manifest["methods"])
        self.shape_space_comparison_progress.setRange(0, method_count)
        self.shape_space_comparison_progress.setValue(method_count)
        self.shape_space_comparison_progress.setFormat(f"{method_count} selected methods verified")
        self.shape_space_comparison_status_label.setObjectName("statusSuccess")
        self.shape_space_comparison_status_label.setStyleSheet("")
        self.shape_space_comparison_status_label.setText(
            f"{method_count} methods ready. Select a method below."
        )
        self.shape_space_comparison_status_label.setToolTip(
            "PDF and HTML reports are saved beside this atlas. Method agreement does not "
            "validate registration or biological interpretation."
        )
        self.shape_space_comparison_details.setText(
            f"{decision['status']}: {decision['reason']} "
            "Generic RBF variants are exploratory; the Roberts preset is a compatibility view. "
            "HTML, scores and exact agreement statistics remain in the immutable bundle."
        )
        self.shape_space_comparison_disclosure.toggle_button.setChecked(False)
        self.shape_space_comparison_disclosure.show()
        if decision["status"] != "validated_for_default":
            self.shape_space_comparison_status_label.setObjectName("statusWarning")
            self.shape_space_comparison_status_label.setText(
                self.shape_space_comparison_status_label.text()
                + " Default-method check incomplete; open details."
            )
            self.shape_space_comparison_status_label.setStyleSheet("")
        if self._result_review is not None:
            self.method_results_panel.load(artifact, self._result_review)
        if self._close_after_shape_space_comparison:
            self._close_after_shape_space_comparison = False
            self.close()

    @Slot()
    def _open_shape_space_pdf_report(self) -> None:
        if not self._ensure_results_released():
            return
        result = self._shape_space_comparison_result
        if result is None:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.pdf_export.pdf_path)))

    @Slot()
    def _open_shape_space_html_report(self) -> None:
        if not self._ensure_results_released():
            return
        result = self._shape_space_comparison_result
        if result is None:
            return
        report_path = result.comparison.artifact_directory / REPORT_HTML
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(
                str(
                    report_path
                    if report_path.is_file()
                    else result.comparison.artifact_directory / "README.md"
                )
            )
        )

    @Slot(str)
    def _shape_space_comparison_failed(self, message: str) -> None:
        self._shape_space_comparison_worker = None
        self._shape_space_selected_method_ids = ()
        self._shape_space_comparison_result = None
        self.create_shape_space_comparison_button.setEnabled(True)
        self.cancel_shape_space_comparison_button.hide()
        self.open_shape_space_pdf_button.hide()
        self.open_shape_space_html_button.hide()
        self.create_shape_space_comparison_button.setText("Configure shape-space methods…")
        self.shape_space_comparison_progress.setRange(0, 1)
        self.shape_space_comparison_progress.setValue(0)
        self.shape_space_comparison_progress.setFormat(
            "Comparison stopped; completed method caches were preserved"
        )
        self.shape_space_comparison_status_label.setObjectName("statusError")
        self.shape_space_comparison_status_label.setStyleSheet("")
        self.shape_space_comparison_status_label.setText(
            f"Shape-space comparison stopped: {message} The completed atlas was not rerun "
            "or modified; any verified method caches remain available."
        )
        if self._close_after_shape_space_comparison:
            self._close_after_shape_space_comparison = False
            self.close()

    @Slot()
    def _start_reference_pca_deformations(self) -> None:
        if not self._ensure_results_released():
            return
        review = self._result_review
        if (
            review is None
            or review.engine_route != "deformetrica_reference"
            or self._worker is not None
        ):
            return
        identity = review.run_directory, review.bundle_manifest_sha256
        media = self._visualization_media_by_run.get(identity)
        if media is not None:
            self._navigate_to_step(6)
            return
        self._pca_auto_attempted.add(identity)
        worker = _ReferencePCADeformationWorker(
            review.run_directory, bundle_directory=review.bundle_directory,
        )
        self._pca_media_source_identity = identity
        worker.signals.succeeded.connect(self._reference_pca_deformation_succeeded)
        worker.signals.failed.connect(self._reference_pca_deformation_failed)
        worker.signals.progress.connect(self._visualization_progress)
        self._worker = worker
        self._reference_pca_deformation_started_at = time.monotonic()
        self._reference_pca_deformation_timer.start()
        self._set_result_controls_enabled(False)
        self.generate_reference_pca_deformations_button.setText("Generating PC shape meshes…")
        self.reference_pca_deformation_status_label.setObjectName("status")
        self.reference_pca_deformation_status_label.setStyleSheet("")
        self.reference_pca_deformation_status_label.setText(
            "Deformetrica Shooting is running in the background · elapsed 0 s. "
            "No endpoint is exposed before atomic publication and full verification."
        )
        self.result_status_label.setObjectName("status")
        self.result_status_label.setStyleSheet("")
        self.result_status_label.setText(
            "Generating verified Deformetrica PC shape meshes in the background…"
        )
        self._thread_pool.start(worker)
        self._sync_navigation_state()

    @Slot(object)
    def _visualization_progress(self, text) -> None:
        self._pca_media_phase = str(text)
        self.visualization_panel.set_busy(str(text))
        self.reference_pca_deformation_status_label.setText(str(text))

    @Slot()
    def _cancel_visualization(self) -> None:
        if isinstance(self._worker, _ReferencePCADeformationWorker):
            self._worker.request_cancel()
            self.visualization_panel.set_busy(
                "Cancellation requested; waiting for the current native Shooting step to finish."
            )

    @Slot()
    def _update_reference_pca_deformation_elapsed(self) -> None:
        if self._reference_pca_deformation_started_at is None:
            self._reference_pca_deformation_timer.stop()
            return
        elapsed = time.monotonic() - self._reference_pca_deformation_started_at
        self.reference_pca_deformation_status_label.setText(
            f"{getattr(self, '_pca_media_phase', 'Preparing PCA visualization')} · "
            f"{self._format_result_duration(elapsed)} elapsed."
        )

    @Slot(object)
    def _reference_pca_deformation_succeeded(self, _result: Path) -> None:
        review = self._result_review
        self._reference_pca_deformation_timer.stop()
        self._reference_pca_deformation_started_at = None
        if review is None:
            self._reference_pca_deformation_failed(
                "The source result review disappeared before final reverification"
            )
            return
        if (review.run_directory, review.bundle_manifest_sha256) != getattr(
            self, "_pca_media_source_identity", None
        ):
            self._reference_pca_deformation_failed(
                "The active result changed; media were kept with their source and not displayed."
            )
            return
        self._visualization_media_by_run[self._pca_media_source_identity] = _result
        self._pca_media_finalizing = True
        worker = _ResultReviewWorker(review.run_directory, reference=True)
        worker.signals.succeeded.connect(self._result_review_succeeded)
        worker.signals.failed.connect(self._reference_pca_deformation_reload_failed)
        self._worker = worker
        self.reference_pca_deformation_status_label.setObjectName("status")
        self.reference_pca_deformation_status_label.setStyleSheet("")
        self.reference_pca_deformation_status_label.setText(
            "Shooting completed. Rechecking the source run, PCA snapshot, new result "
            "inventory, hashes, topology, and every endpoint before viewer reload…"
        )
        self.result_status_label.setObjectName("status")
        self.result_status_label.setStyleSheet("")
        self.result_status_label.setText(
            "PC shapes were published; the complete result snapshot is being reverified…"
        )
        self._dispatch_result_review(worker, self._reference_pca_deformation_reload_failed)

    @Slot(str)
    def _reference_pca_deformation_reload_failed(self, message: str) -> None:
        notify(self, "Result review needs attention", "Open the results for details.", warning=True)
        self._reference_pca_deformation_failed(
            f"Shooting completed, but the refreshed result did not verify: {message}"
        )

    @Slot(str)
    def _reference_pca_deformation_failed(self, message: str) -> None:
        self._worker = None
        self._pca_media_finalizing = False
        if self._result_review is not None:
            identity = self._result_review.run_directory, self._result_review.bundle_manifest_sha256
            self._visualization_media_by_run.pop(identity, None)
        self._reference_pca_deformation_timer.stop()
        self._reference_pca_deformation_started_at = None
        self._set_result_controls_enabled(True)
        if self._result_review is not None:
            self._sync_reference_pca_deformation_action(self._result_review)
        self.reference_pca_deformation_status_label.setObjectName("statusError")
        self.reference_pca_deformation_status_label.setStyleSheet("")
        self.reference_pca_deformation_status_label.setText(
            f"Visualization preparation failed: {message}"
        )
        self.result_status_label.setObjectName("statusError")
        self.result_status_label.setStyleSheet("")
        self.result_status_label.setText(
            "Visualization preparation failed. Your atlas and PCA remain available."
        )
        self.visualization_panel.status.setText(f"Visualization preparation failed: {message}")
        self.visualization_panel.cancel.hide()
        self.visualization_panel.retry.show()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    def _sync_reference_pca_deformation_action(
        self,
        review: ModernResultReview | None,
    ) -> None:
        reference = (review is not None and review.engine_route == "deformetrica_reference"
                     and not review.pca_pending)
        self.reference_pca_deformation_card.setVisible(reference)
        if not reference or review is None:
            self.generate_reference_pca_deformations_button.setEnabled(False)
            return
        try:
            review.artifact("pca-mean-shape")
        except KeyError:
            generated = False
        else:
            generated = True
        self.generate_reference_pca_deformations_button.setText(
            "Open Visualization"
        )
        self.generate_reference_pca_deformations_button.setEnabled(self._worker is None)
        self.reference_pca_deformation_status_label.setObjectName(
            "statusSuccess" if generated else "status"
        )
        self.reference_pca_deformation_status_label.setStyleSheet("")
        self.reference_pca_deformation_status_label.setText(
            "Verified mean and ±PC endpoint meshes are loaded in the atlas viewer."
            if generated
            else ("Mean and ±2 SD views are prepared automatically after result review.")
        )
        identity = review.run_directory, review.bundle_manifest_sha256
        media = self._visualization_media_by_run.get(identity)
        if media is not None and self._registration_results_released():
            try:
                self.visualization_panel.load(media)
            except Exception as error:  # Corrupt cached UI data must not escape a Qt slot.
                self.visualization_panel.clear()
                self.visualization_panel.status.setText(f"Media could not be displayed: {error}")
                self.visualization_panel.retry.show()
                self._visualization_media_by_run.pop(identity, None)
                return
            media = self.visualization_panel.directory
            previews = self.reference_pca_sd_previews.layout()
            if self.reference_pca_sd_previews.property("media") != str(media):
                while previews.count():
                    previews.takeAt(0).widget().deleteLater()
                for path in sorted((media / "PCA-Gallery/figures").glob("PC*-SD.png")):
                    from diffeoforge.desktop.visualization_panel import ResponsiveMediaImage

                    label = ResponsiveMediaImage(path)
                    previews.addWidget(label)
                self.reference_pca_sd_previews.setProperty("media", str(media))
        elif (self._worker is None and self._registration_results_released()
              and identity not in self._pca_auto_attempted):
            self._pca_auto_attempted.add(identity)

            def start_if_current():
                if not isValid(self):
                    return
                current = self._result_review
                if (current is not None
                    and (current.run_directory, current.bundle_manifest_sha256) == identity
                    and self.isVisible() and not self._close_after_worker
                    and self._reference_calibration_dialog is None and self._worker is None):
                    self._start_reference_pca_deformations()
                else:
                    self._pca_auto_attempted.discard(identity)

            QTimer.singleShot(0, start_if_current)

    def _visualization_view_applied(self, media):
        previews = self.reference_pca_sd_previews.layout()
        while previews.count():
            previews.takeAt(0).widget().deleteLater()
        from diffeoforge.desktop.visualization_panel import ResponsiveMediaImage

        for path in sorted((media / "PCA-Gallery/figures").glob("PC*-SD.png")):
            previews.addWidget(ResponsiveMediaImage(path))
        self.reference_pca_sd_previews.setProperty("media", str(media))

    @Slot(str, object)
    def _open_pca_specimen_comparison(self, subject: str, source_run: Path) -> None:
        review = self._result_review
        if (
            review is None
            or review.run_directory.resolve() != source_run.resolve()
            or not self._registration_results_released()
        ):
            return
        try:
            review.registration_qc_item(subject)
        except KeyError:
            QMessageBox.information(
                self, "Specimen comparison", "This score has no verified comparison pair.",
            )
            return

        from diffeoforge.desktop.specimen_comparison_dialog import SpecimenComparisonDialog

        dialog = SpecimenComparisonDialog(
            review, subject, self, pca_view=self.visualization_panel.pca_view,
        )
        dialog.exec()

    @Slot()
    def _open_validation_lab(self) -> None:
        if not self._ensure_results_released():
            return
        review = self._result_review
        if review is None or review.engine_route != "deformetrica_reference":
            QMessageBox.information(
                self,
                "Validation Lab unavailable",
                "Load a completed Deformetrica result first.",
            )
            return
        # Freeze arguments before dispatch; all report/input hashing and study creation
        # happen after the dialog is visible, not in this GUI event handler.
        run_directory = review.run_directory
        preferred = self._reference_calibrated_config_path
        dialog = ReferenceValidationDialog(
            run_directory,
            self,
            prepare=lambda cancelled, phase: prepare_validation_from_result(
                run_directory,
                preferred,
                cancelled,
                phase,
            ),
        )
        dialog.exec()

    def _open_completed_result(self, result: CompletedResultRun) -> None:
        if self._worker is not None:
            return
        worker = _ResultReviewWorker(
            result.run_directory,
            reference=result.reference,
        )
        worker.signals.succeeded.connect(self._result_review_succeeded)
        worker.signals.failed.connect(self._completed_result_review_failed)
        self._worker = worker
        self.status_label.setObjectName("status")
        self.status_label.setStyleSheet("")
        self.status_label.setText(worker.verification_message)
        self._dispatch_result_review(worker, self._completed_result_review_failed)

    def _dispatch_result_review(self, worker: _ResultReviewWorker, failed) -> None:
        """Connect real progress and make dispatch failures visible on every route."""
        worker.signals.progress.connect(self._result_review_progress)
        self.run_stage_label.setText("Atlas saved · preparing QC and PCA; no atlas rerun")
        self.run_optimizer_label.setText(
            "Atlas execution has finished. Previous backend resource readings are no longer live."
        )
        self.run_progress_bar.setRange(0, 0)
        self.run_progress_bar.setFormat("Preparing results")
        try:
            self._sync_ready_state()
            self._thread_pool.start(worker)
        except Exception as error:
            failed(f"Could not start result verification: {type(error).__name__}: {error}")

    @Slot(object)
    def _result_review_progress(self, value: object) -> None:
        if not isinstance(self._worker, _ResultReviewWorker):
            return
        if not isinstance(value, tuple) or len(value) != 3:
            return
        completed, total, message = value
        if (
            not isinstance(completed, int)
            or not isinstance(total, int)
            or not 0 <= completed <= total
            or not isinstance(message, str)
        ):
            return
        count = f"{completed} of {total} · " if total else ""
        text = f"Preparing results · {count}{message}. No atlas is being recomputed."
        self.run_stage_label.setText(text)
        self.data_status_label.setText(text)
        self.status_label.setText(text)
        self.run_progress_bar.setRange(0, total)
        if total:
            self.run_progress_bar.setValue(completed)
            self.run_progress_bar.setFormat("Result preparation: %v of %m")

    @Slot()
    def _setup_primary_action(self) -> None:
        if self._worker is not None:
            return
        project_is_current = self._bound_project_matches_form()
        if self._review is not None and project_is_current:
            if self._reference_calibration_pending():
                self._open_reference_calibration()
            else:
                self._navigate_to_step(2)
        elif self._result is not None and project_is_current:
            self._review_project()
        else:
            reference = self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
            profile = self.reference_parameter_profile_combo.currentData()
            if reference and profile == "pending":
                self._analyze_reference_parameters()
            elif (
                reference
                and profile == "data_assisted"
                and self._reference_recommendation_matches_current_inputs()
                and not self._reference_calibration_completed()
            ):
                if self._reference_calibration_plan_matches_current_inputs():
                    self._prepare_or_open_reference_calibration()
                else:
                    self._build_reference_calibration_plan()
            else:
                self._create_project()

    @Slot()
    def _use_current_reference_parameters_without_pilot(self) -> None:
        """Turn the values on screen into an explicit manual atlas configuration."""

        if (
            self._worker is not None
            or self.engine_combo.currentData() != DesktopEngine.DEFORMETRICA_REFERENCE
            or self.reference_parameter_profile_combo.currentData() != "data_assisted"
            or not self._reference_recommendation_matches_current_inputs()
            or self._reference_calibration_completed()
        ):
            return
        config_path = self._configuration_path(self._request())
        overwrite_confirmed = False
        if config_path.exists():
            if not self._confirm_configuration_overwrite(config_path):
                self.status_label.setObjectName("status")
                self.status_label.setStyleSheet("")
                self.status_label.setText(
                    "Pilot bypass cancelled; the existing project configuration and "
                    "calibration study remain unchanged."
                )
                return
            overwrite_confirmed = True
        advanced_index = self.reference_parameter_profile_combo.findData("advanced")
        if advanced_index < 0:
            return
        self._guided_reference_calibration_requested = False
        self.reference_parameter_profile_combo.setCurrentIndex(advanced_index)
        self.status_label.setObjectName("statusWarning")
        self.status_label.setStyleSheet("")
        self.status_label.setText(
            "Pilot calibration is being skipped explicitly. The parameter values shown "
            "on this page will be recorded as manual choices and reviewed before the "
            "full-cohort atlas can start."
        )
        self._create_project(overwrite_existing_configuration_confirmed=overwrite_confirmed)

    @Slot()
    def _run_primary_action(self) -> None:
        if self._worker is not None:
            return
        if self._result_review is not None:
            self._navigate_to_step(5 if self._registration_results_released() else 4)
        elif self._run_result is not None:
            if self._run_result.completed:
                self._review_run_result()
        else:
            self._start_atlas()

    def _request(self) -> ProjectSetupRequest:
        template = self.template_edit.text().strip()
        landmarks = self.landmarks_edit.text().strip()
        apply_procrustes = bool(landmarks and self.procrustes_apply_check.isChecked())
        blockwise = bool(
            self.engine_combo.currentData() == DesktopEngine.MODERN_CPU
            and self.pairwise_combo.currentData() == "blockwise_256"
        )
        reference_profile = str(self.reference_parameter_profile_combo.currentData())
        recommendation_inputs_are_current = bool(
            reference_profile in {"data_assisted", "advanced"}
            and self._reference_recommendation is not None
            and self._reference_recommendation_matches_current_inputs()
        )
        data_assisted_recommendation_is_current = bool(
            reference_profile == "data_assisted" and recommendation_inputs_are_current
        )
        if (
            self.engine_combo.currentData() == DesktopEngine.MODERN_CPU
            and reference_profile == "pending"
        ):
            reference_profile = "recommended"
        if recommendation_inputs_are_current and self._reference_recommendation is not None:
            if reference_profile == "data_assisted":
                reference_ratios = self._reference_recommendation.parameter_ratios
            else:
                diagonal = self._reference_recommendation.template_diagonal
                reference_ratios = {
                    "attachment_kernel_width": (
                        self.reference_attachment_ratio_spin.value() / diagonal
                    ),
                    "deformation_kernel_width": (
                        self.reference_deformation_ratio_spin.value() / diagonal
                    ),
                    "initial_control_point_spacing": (
                        self.reference_control_spacing_ratio_spin.value() / diagonal
                    ),
                    "noise_std": self.reference_noise_ratio_spin.value() / diagonal,
                }
        else:
            reference_ratios = {
                "attachment_kernel_width": self.reference_attachment_ratio_spin.value(),
                "deformation_kernel_width": self.reference_deformation_ratio_spin.value(),
                "initial_control_point_spacing": (
                    self.reference_control_spacing_ratio_spin.value()
                ),
                "noise_std": self.reference_noise_ratio_spin.value(),
            }
        recommendation_provenance: dict[str, object] | None = None
        if data_assisted_recommendation_is_current and self._reference_recommendation is not None:
            recommendation_provenance = dict(self._reference_recommendation.provenance)
            if self._reference_calibration_plan_matches_current_inputs():
                assert self._reference_calibration_plan is not None
                recommendation_provenance["calibration_plan"] = (
                    self._reference_calibration_plan.provenance
                )
        use_existing_alignment = bool(
            self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
            and not apply_procrustes
            and self.already_gpa_check.isChecked()
        )
        existing_alignment_sources = (
            tuple((item.filename, item.sha256)
                  for item in self._reference_recommendation.observations)
            if use_existing_alignment and recommendation_inputs_are_current
            and self._reference_recommendation is not None
            else None
        )
        return ProjectSetupRequest(
            mesh_directory=Path(self.mesh_edit.text().strip()),
            project_directory=Path(self.project_edit.text().strip()),
            units=self.units_combo.currentData(),
            engine=self.engine_combo.currentData(),
            template=Path(template) if template else None,
            project_name=self.name_edit.text().strip() or None,
            subject_pattern=self.pattern_edit.text(),
            landmarks_file=(Path(landmarks) if apply_procrustes else None),
            use_existing_alignment=use_existing_alignment,
            existing_alignment_sources=existing_alignment_sources,
            pairwise_mode="blockwise" if blockwise else "dense",
            query_tile_size=256 if blockwise else None,
            source_tile_size=256 if blockwise else None,
            max_cycles=int(self.optimization_effort_combo.currentData()),
            modern_runtime_device=str(self.modern_device_combo.currentData()),
            modern_template_gradient=str(self.modern_template_gradient_combo.currentData()),
            modern_sobolev_kernel_width_ratio=(self.modern_sobolev_ratio_spin.value()),
            reference_parameter_profile=reference_profile,
            reference_parameter_ratios=reference_ratios,
            reference_parameter_recommendation=recommendation_provenance,
            reference_max_iterations=self.reference_max_iterations_spin.value(),
            reference_initial_step_size=self.reference_step_size_spin.value(),
            reference_convergence_tolerance=self.reference_tolerance_spin.value(),
            reference_attachment_type=self.reference_attachment_type_combo.currentData(),
            reference_timepoints=self.reference_timepoints_spin.value(),
            reference_use_rk2=self.reference_rk2_check.isChecked(),
            reference_max_line_search_iterations=self.reference_line_search_spin.value(),
            reference_save_every_n_iterations=self.reference_save_every_spin.value(),
            reference_print_every_n_iterations=self.reference_print_every_spin.value(),
            reference_scale_initial_step_size=self.reference_scale_step_check.isChecked(),
            reference_use_sobolev_gradient=self.reference_sobolev_check.isChecked(),
            reference_sobolev_kernel_width_ratio=self.reference_sobolev_ratio_spin.value(),
            reference_freeze_template=self.reference_freeze_template_check.isChecked(),
            reference_freeze_control_points=(
                self.reference_freeze_control_points_check.isChecked()
            ),
            reference_acceleration=self.reference_acceleration_combo.currentData(),
            reference_threads=self.reference_threads_spin.value(),
            reference_random_seed=self.reference_random_seed_spin.value(),
            procrustes_scale_to_unit_centroid_size=self._current_procrustes_removes_size(),
            procrustes_scaling_mode=self._current_procrustes_scaling_mode(),
            procrustes_target_size=self.procrustes_target_size_spin.value(),
            procrustes_allow_reflection=self.procrustes_reflection_check.isChecked(),
            procrustes_tolerance=self.procrustes_tolerance_spin.value(),
            procrustes_max_iterations=self.procrustes_iterations_spin.value(),
            approved_procrustes_fingerprint=(
                self._approved_procrustes_fingerprint() if apply_procrustes else None
            ),
        )

    @staticmethod
    def _configuration_path(request: ProjectSetupRequest) -> Path:
        filename = (
            "modern-atlas.yaml" if request.engine == DesktopEngine.MODERN_CPU else "atlas.yaml"
        )
        return (request.project_directory / filename).expanduser().resolve()

    def _confirm_configuration_overwrite(self, config_path: Path) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Overwrite existing project configuration?")
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setText(
            "A project configuration already exists at:\n"
            f"{config_path}\n\nAre you sure you want to overwrite it?"
        )
        dialog.setInformativeText(
            "Only a recognized DiffeoForge-generated configuration can be replaced. "
            "Generated workload evidence will be refreshed during Step 3. Source meshes, "
            "landmarks, and completed run directories will not be overwritten or removed."
        )
        cancel_button = dialog.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        overwrite_button = dialog.addButton(
            "Overwrite",
            QMessageBox.ButtonRole.DestructiveRole,
        )
        dialog.setDefaultButton(cancel_button)
        dialog.setEscapeButton(cancel_button)
        dialog.exec()
        return dialog.clickedButton() is overwrite_button

    @Slot()
    def _create_project(
        self,
        *,
        overwrite_existing_configuration_confirmed: bool = False,
    ) -> None:
        if (
            self.landmarks_edit.text().strip()
            and self.procrustes_apply_check.isChecked()
            and self._approved_procrustes_fingerprint() is None
        ):
            self.status_label.setObjectName("statusWarning")
            self.status_label.setStyleSheet("")
            self.status_label.setText(
                "Run the read-only Procrustes preview and approve that exact result "
                "before creating the project."
            )
            self._sync_ready_state()
            return
        request = self._request()
        config_path = self._configuration_path(request)
        if config_path.exists():
            if (
                not overwrite_existing_configuration_confirmed
                and not self._confirm_configuration_overwrite(config_path)
            ):
                self._guided_reference_calibration_requested = False
                self.status_label.setObjectName("status")
                self.status_label.setStyleSheet("")
                self.status_label.setText(
                    "Project creation cancelled; the existing configuration and all data "
                    "remain unchanged."
                )
                return
            request = replace(request, overwrite_existing_configuration=True)
        self.result_card.hide()
        self._result = None
        self._review = None
        self._reference_calibrated_config_path = None
        self._template_preview = None
        self._reference_readiness = None
        self._reference_preparation_status = None
        self._run_readiness = None
        self._reference_run_request = None
        self._run_result = None
        self._result_review = None
        self._reference_calibration_study_directory = None
        self.template_preview_card.hide()
        self.reference_preparation_status_card.hide()
        self.reference_preparation_approval_edit.clear()
        self.reference_preparation_hash_edit.clear()
        self.template_preview_canvas.set_model(None)
        self.show_run_button.setEnabled(False)
        self.start_atlas_button.setEnabled(False)
        self.run_result_card.hide()
        self.status_label.setObjectName("status")
        self.status_label.setStyleSheet("")
        self.status_label.setText("Meshes and configuration are being validated…")
        self._worker = _ProjectWorker(
            request,
            (
                self._procrustes_preview
                if request.approved_procrustes_fingerprint is not None
                and self._procrustes_preview is not None
                and self._procrustes_preview.fingerprint == request.approved_procrustes_fingerprint
                else None
            ),
        )
        self._worker.signals.succeeded.connect(self._project_succeeded)
        self._worker.signals.failed.connect(self._project_failed)
        self._worker.signals.progress.connect(self._project_progress)
        self._sync_ready_state()
        self._thread_pool.start(self._worker)

    @Slot(object)
    def _project_progress(self, progress: tuple[int, int, str]) -> None:
        if not isinstance(self._worker, _ProjectWorker):
            return
        completed, total, filename = progress
        self.status_label.setText(
            f"Preparing inputs · {completed} of {total} · {filename}"
        )

    @Slot(object)
    def _project_succeeded(self, result: ProjectSetupResult) -> None:
        self._worker = None
        self._result = result
        if result.engine is DesktopEngine.DEFORMETRICA_REFERENCE:
            from diffeoforge.reference_attachment_comparison import pending

            saved = load_config(result.config_path)
            mode = "auto" if pending(saved) else saved["model"]["attachment"]["type"]
            index = self.reference_attachment_type_combo.findData(mode)
            self.reference_attachment_type_combo.blockSignals(True)
            self.reference_attachment_type_combo.setCurrentIndex(index)
            self.reference_attachment_type_combo.blockSignals(False)
        self._parameter_project_form_binding = self._parameter_project_form_signature()
        self.active_parameter_project_label.setText(
            f"Parameter project: {result.config_path.parent.name}"
        )
        self.active_parameter_project_label.setToolTip(str(result.config_path))
        self.active_parameter_project_label.show()
        self._remember_current_project(result)
        self.status_label.setObjectName("statusSuccess")
        self.status_label.setStyleSheet("")
        self.status_label.setText(
            f"Validation passed: {result.subject_count} subject meshes were accepted."
        )
        report = f"\nPreflight report: {result.report_path}" if result.report_path else ""
        preprocessing = (
            f"\nInput preparation evidence: {result.preprocessing_report_path}"
            if result.preprocessing_report_path
            else ""
        )
        notices = "\n".join(f"• {notice}" for notice in result.notices)
        next_action = (
            "Next: review the pilot calibration."
            if result.engine is DesktopEngine.DEFORMETRICA_REFERENCE
            and self.reference_parameter_profile_combo.currentData() != "advanced"
            else "Next: review the configuration before starting the atlas."
        )
        self.result_label.setText(
            f"{result.engine_label} · {result.subject_count} subjects. Atlas not started.\n"
            f"{next_action} Parameters remain provisional."
            + ("\n" + "\n".join(result.warnings) if result.warnings else "")
        )
        self.result_details.toggle_button.setChecked(False)
        self.result_details_label.setText(
            f"Engine: {result.engine_label}\n"
            f"Template: {result.template_path}\n"
            f"Configuration: {result.config_path}{report}{preprocessing}\n\n"
            f"Important notices:\n{notices}"
        )
        self.result_card.show()
        self._sync_ready_state()
        if self._guided_reference_calibration_requested:
            QTimer.singleShot(0, self._review_project)

    @Slot(str)
    def _project_failed(self, message: str) -> None:
        self._worker = None
        self._guided_reference_calibration_requested = False
        if self._approved_procrustes_fingerprint() is not None:
            self._invalidate_procrustes_preview()
        self.status_label.setObjectName("statusError")
        self.status_label.setStyleSheet("")
        self.status_label.setText(f"Project could not be created: {message}")
        self._sync_ready_state()

    @Slot()
    def _review_project(self, *, atlas_choices: bool = False) -> None:
        if self._result is None or self._worker is not None:
            return
        self.status_label.setObjectName("status")
        self.status_label.setStyleSheet("")
        self.status_label.setText(
            "Effective parameters and available workload evidence are being collected…"
        )
        self._worker = _ReviewWorker(self._result, atlas_choices=atlas_choices)
        self._worker.signals.succeeded.connect(self._review_worker_succeeded)
        self._worker.signals.failed.connect(self._review_failed)
        self._sync_ready_state()
        self._thread_pool.start(self._worker)

    @Slot(object)
    def _review_worker_succeeded(self, review: ProjectReviewResult) -> None:
        """Publish a review and start the reference safety check automatically."""

        worker = self._worker
        atlas_choices = isinstance(worker, _ReviewWorker) and worker.atlas_choices
        self._review_succeeded(review, atlas_choices=atlas_choices)
        if review.engine is DesktopEngine.DEFORMETRICA_REFERENCE:
            self._check_reference_readiness()

    @Slot(object)
    def _review_succeeded(
        self, review: ProjectReviewResult, *, atlas_choices: bool = False
    ) -> None:
        self._worker = None
        self._review = review
        self.pilot_atlas_start_combo.blockSignals(True)
        self.pilot_atlas_start_combo.setCurrentIndex(int(review.direct_pilot_atlas))
        self.pilot_atlas_start_combo.blockSignals(False)
        self.atlas_stop_combo.blockSignals(True)
        combo = self.atlas_stop_combo
        custom_index = combo.findData(OPTIMIZER_CONVERGENCE)
        if custom_index >= 0:
            combo.removeItem(custom_index)
        initial_choice = DIFFEOFORGE_TOLERANCE
        if review.atlas_project_tolerance not in NATIVE_PRESETS.values():
            combo.insertItem(
                2, f"Optimizer convergence · {review.atlas_project_tolerance:g} (project setting)",
                OPTIMIZER_CONVERGENCE,
            )
            initial_choice = OPTIMIZER_CONVERGENCE
        combo.setCurrentIndex(combo.findData(review.atlas_stop_mode or initial_choice))
        self.atlas_stop_combo.blockSignals(False)
        for control, checked in (
            (self.initial_fit_review_check, review.pilot_initial_fit_review),
            (self.early_atlas_review_check, review.pilot_early_review),
        ):
            control.blockSignals(True)
            control.setChecked(checked)
            control.blockSignals(False)
        self._template_preview = None
        self._reference_readiness = None
        self._reference_preparation_status = None
        self._run_readiness = None
        self._reference_run_request = None
        self.reference_preparation_approval_edit.clear()
        self.reference_preparation_hash_edit.clear()
        self._populate_review_rows(self.parameter_review_layout, review.parameters)
        self._populate_review_rows(self.workload_review_layout, review.workload)
        self.review_boundary_label.setText(review.scientific_boundary)
        engine_label = (
            (
                "DiffeoForge Modern CUDA (experimental)"
                if review.modern_cuda_runtime is not None
                else "DiffeoForge Modern CPU (experimental)"
            )
            if review.engine is DesktopEngine.MODERN_CPU
            else "Deformetrica 4.3 (managed installation)"
        )
        config_display = self._wrappable_path(review.config_path)
        report_display = self._wrappable_path(review.report_path)
        self.review_summary_label.setText(
            f"Project: {review.project_name}\n"
            f"Engine: {engine_label}\n"
            f"Subjects: {review.subject_count}\n"
            f"Configuration: {config_display}\n"
            f"Verified SHA-256: {review.config_sha256}\n"
            f"{review.report_label}: {report_display}"
        )
        self.review_warnings_label.setText("\n".join(f"• {warning}" for warning in review.warnings))
        blockers = review.production_readiness.blockers if review.production_readiness else ()
        self.review_blockers_label.setText("\n".join(blockers))
        self.review_blockers_label.setVisible(bool(blockers))
        self.open_review_report_button.setText(f"Open {review.report_label}")
        if (
            self._result is not None
            and self._result.config_path.resolve() == review.config_path.resolve()
        ):
            self.template_preview_card.show()
            self.template_preview_canvas.set_model(None)
            self.template_preview_plane_combo.setEnabled(False)
            self.refresh_template_preview_button.setEnabled(True)
            self.template_preview_status_label.setObjectName("status")
            self.template_preview_status_label.setStyleSheet("")
            self.template_preview_status_label.setText(
                "The read-only wireframe preview has not been loaded."
            )
            self.template_preview_detail_label.setText(
                f"Template: {self._wrappable_path(self._result.template_path)}\n"
                "This projection does not modify the mesh and does not replace "
                "3D inspection, mesh QC, or landmark picking."
            )
        else:
            self.template_preview_card.hide()
        if review.engine is DesktopEngine.MODERN_CPU:
            self.reference_readiness_card.hide()
            self.reference_preparation_status_card.hide()
            self.show_run_button.setText("Continue to atlas execution")
            self.show_run_button.setEnabled(True)
        else:
            self.reference_readiness_card.show()
            # Advanced approval/status evidence remains implemented for developer and
            # provenance audits, but it is not an end-user prerequisite.
            self.reference_preparation_status_card.hide()
            self.reference_readiness_status_label.setObjectName("status")
            self.reference_readiness_status_label.setStyleSheet("")
            self.reference_readiness_status_label.setText(
                "The automatic Deformetrica setup check is pending."
            )
            self.reference_readiness_detail_label.setText(
                "DiffeoForge will verify the installed engine and current system resources "
                "in the background. This is not an estimate of atlas computation time."
            )
            self.refresh_reference_readiness_button.setEnabled(True)
            self.reference_preparation_status_label.setObjectName("status")
            self.reference_preparation_status_label.setStyleSheet("")
            self.reference_preparation_status_label.setText(
                "No approval file has been checked read-only."
            )
            self.reference_preparation_detail_label.setText(
                "An approval file and independently recorded SHA-256 are required. "
                "The check changes, publishes, deletes, and starts nothing."
            )
            self.show_run_button.setText("Checking Deformetrica setup automatically…")
            self.show_run_button.setEnabled(False)
        self._refresh_reference_calibration_execution_card()
        target_step = 2 if atlas_choices else 1
        self._set_active_step(target_step)
        self.page_stack.setCurrentIndex(target_step)
        self._sync_ready_state()

    @Slot()
    def _load_template_preview(self) -> None:
        if (
            self._result is None
            or self._review is None
            or self._result.config_path.resolve() != self._review.config_path.resolve()
            or self._template_preview_worker is not None
        ):
            return
        worker = _TemplatePreviewWorker(self._result.template_path.resolve())
        worker.signals.succeeded.connect(self._template_preview_succeeded)
        worker.signals.failed.connect(self._template_preview_failed)
        self._template_preview_worker = worker
        self._template_preview_scroll_value = self.review_scroll.verticalScrollBar().value()
        self.refresh_template_preview_button.clearFocus()
        self._template_preview = None
        self.template_preview_canvas.set_model(None)
        self.template_preview_plane_combo.setEnabled(False)
        self.refresh_template_preview_button.setEnabled(False)
        self.template_preview_status_label.setObjectName("status")
        self.template_preview_status_label.setStyleSheet("")
        self.template_preview_status_label.setText(
            "Loading template preview…"
        )
        self.template_preview_detail_label.setText(
            "The source mesh remains unchanged."
        )
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _template_preview_succeeded(self, model: MeshPreviewModel) -> None:
        self._template_preview_worker = None
        if self._result is None or model.path.resolve() != self._result.template_path.resolve():
            self._template_preview_failed(
                "The loaded preview model does not belong to the current template"
            )
            return
        self._template_preview = model
        self.template_preview_plane_combo.setEnabled(True)
        self.refresh_template_preview_button.setEnabled(True)
        self._update_template_preview_plane(self.template_preview_plane_combo.currentIndex())
        self._restore_template_preview_scroll()
        self._sync_ready_state()

    @Slot(int)
    def _update_template_preview_plane(self, _index: int) -> None:
        model = self._template_preview
        if model is None:
            return
        plane = self.template_preview_plane_combo.currentData()
        try:
            self.template_preview_canvas.set_plane(plane)
            self.template_preview_canvas.set_model(model)
            display = self.template_preview_canvas._display_model
            projection = (
                display.project(plane, edge_budget=DEFAULT_EDGE_BUDGET) if display else None
            )
        except (MeshPreviewError, TypeError, ValueError) as error:
            self.template_preview_canvas.set_model(None)
            self.template_preview_status_label.setObjectName("statusError")
            self.template_preview_status_label.setStyleSheet("")
            self.template_preview_status_label.setText(
                f"{str(plane).upper()} projection cannot be displayed: {error}"
            )
            return

        sampling = (
            "bounded display proxy; source geometry unchanged"
            if model.display_proxy is not None and model.display_proxy.reduced
            else "original small mesh"
        )
        bounds = ", ".join(f"{value:.6g}" for value in model.bounds)
        self.template_preview_detail_label.setText(
            f"Template: {self._wrappable_path(model.path)}\n"
            f"SHA-256: {model.sha256}\n"
            f"Geometry: {model.point_count} points · {model.triangle_count} triangles · "
            f"{model.edge_count} unique edges\n"
            f"Bounds (xmin, xmax, ymin, ymax, zmin, zmax): {bounds}\n"
            f"Display: {projection.displayed_edge_count if projection else 0} of "
            f"{projection.total_edge_count if projection else 0} edges · {sampling}.\n"
            "Orthographic inspection preview only; not a 3D, QC, registration, landmark, "
            "or biological assessment."
        )
        self.template_preview_status_label.setObjectName("statusSuccess")
        self.template_preview_status_label.setStyleSheet("")
        self.template_preview_status_label.setText(
            f"{str(plane).upper()} wireframe rendered from the unchanged template."
        )

    @Slot(str)
    def _template_preview_failed(self, message: str) -> None:
        self._template_preview_worker = None
        self._template_preview = None
        self.template_preview_canvas.set_model(None)
        self.template_preview_plane_combo.setEnabled(False)
        self.refresh_template_preview_button.setEnabled(
            self._result is not None and self._review is not None
        )
        self.template_preview_status_label.setObjectName("statusError")
        self.template_preview_status_label.setStyleSheet("")
        self.template_preview_status_label.setText(f"Template preview was not loaded: {message}")
        self.template_preview_detail_label.setText(
            "No preview released; the template file was not modified."
        )
        self._restore_template_preview_scroll()
        self._sync_ready_state()

    def _restore_template_preview_scroll(self) -> None:
        value = self._template_preview_scroll_value
        self._template_preview_scroll_value = None
        if value is None:
            return
        QTimer.singleShot(
            0,
            lambda saved=value: self.review_scroll.verticalScrollBar().setValue(saved),
        )

    def _reference_calibration_context(
        self,
    ) -> tuple[ReferenceCalibrationPlan, Path] | None:
        if not self._bound_project_matches_form():
            return None
        review = self._review
        if review is None or review.engine is not DesktopEngine.DEFORMETRICA_REFERENCE:
            return None
        directory = self._reference_calibration_study_directory
        cache_key = (
            review.config_path, review.config_sha256, directory,
            self._pilot_file_stamp(review.config_path),
        )
        if self._pilot_context_cache is not None and self._pilot_context_cache[0] == cache_key:
            return self._pilot_context_cache[1]
        try:
            config = load_config(review.config_path)
            stored = config["project"]["parameter_provenance"]["recommendation"]["calibration_plan"]
            plan = reference_calibration_plan_from_provenance(stored)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            return None
        if directory is None:
            from diffeoforge.reference_attachment_comparison import pending

            suffix = f"-methods-{review.config_sha256[:12]}" if pending(config) else ""
            directory = (
                review.config_path.parent
                / "calibration"
                / f"reference-pilot-{plan.fingerprint[:12]}{suffix}"
            ).resolve()
        # Resolving a saved sequence can verify all approved individual fits.
        # It belongs in the background status/open operations, never a repaint.
        context = plan, directory
        self._pilot_context_cache = cache_key, context
        return context

    def _parameter_project_form_signature(self):
        return (
            self.engine_combo.currentData(),
            self.mesh_edit.text().strip(), self.template_edit.text().strip(),
            self.project_edit.text().strip(), self.units_combo.currentText(),
            self.pattern_edit.text().strip(), self.landmarks_edit.text().strip(),
            self.procrustes_apply_check.isChecked(), self.already_gpa_check.isChecked(),
            getattr(self._procrustes_preview, "fingerprint", None),
            self.reference_attachment_type_combo.currentData(),
        )

    def _bound_project_matches_form(self):
        bound = getattr(self, "_parameter_project_form_binding", None)
        return bound is None or bound == self._parameter_project_form_signature()

    @staticmethod
    def _pilot_file_stamp(path: Path):
        try:
            stat = path.stat()
            return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
        except OSError:
            return None

    def _pilot_status_context_key(self, context):
        review = self._review
        if context is None or review is None:
            return None
        return (
            review.config_path, review.config_sha256, context[1],
            self._pilot_file_stamp(review.config_path),
        )

    def _pilot_status_record_signature(self, directory: Path, extra=()):
        paths = (
            directory, directory.parent, directory / "study.json",
            directory / "study.sha256", directory / "events.jsonl",
            directory / "fit-search-latest.json", directory / "specimen-sequence.json",
            *extra,
        )
        return tuple((path, self._pilot_file_stamp(path)) for path in paths)

    def _saved_pilot_status(self, context):
        """Cached UI status only; explicit opening and execution still verify evidence."""
        key = self._pilot_status_context_key(context)
        if key is None:
            self._pilot_status_loader.cancel()
            self._pilot_status_loading = False
            return None
        directory = context[1]
        extra = self._pilot_status_watch_paths if key == self._pilot_status_key else ()
        signature = self._pilot_status_record_signature(directory, extra)
        if key == self._pilot_status_key and signature == self._pilot_status_signature:
            return self._pilot_status_snapshot
        self._pilot_status_key = key
        self._pilot_status_signature = signature
        self._pilot_status_watch_paths = extra
        self._pilot_status_snapshot = None
        self._pilot_status_error = None
        self._pilot_status_loading = True

        def inspect():
            from diffeoforge.reference_calibration_study import _search_extension_series
            from diffeoforge.reference_sequential_fit import current_sequence_directory

            with calibration_verification_scope():
                resolved = latest_reference_calibration_search_extension_directory(directory)
                resolved = current_sequence_directory(resolved)
                snapshot = load_reference_calibration_study(resolved)
                series_root, _depth = _search_extension_series(resolved)
            watches = (
                resolved, resolved / "events.jsonl", resolved / "study.json",
                series_root / "visual-reviews.json", series_root / "specimen-sequence.json",
            )
            if snapshot.final_config_path is not None:
                watches += (snapshot.final_config_path,)
            return snapshot, watches

        self._pilot_status_loader.request_operation(key, inspect)
        return None

    @Slot(object, object)
    def _pilot_status_loaded(self, key, value) -> None:
        context = self._reference_calibration_context()
        if key != self._pilot_status_context_key(context):
            return
        snapshot, watches = value
        self._pilot_status_key = key
        self._pilot_status_watch_paths = watches
        self._pilot_status_signature = self._pilot_status_record_signature(context[1], watches)
        self._pilot_status_snapshot = snapshot
        self._pilot_status_error = None
        self._pilot_status_loading = False
        self._sync_ready_state()

    @Slot(object, str)
    def _pilot_status_failed(self, key, error: str) -> None:
        context = self._reference_calibration_context()
        if key != self._pilot_status_context_key(context):
            return
        self._pilot_status_snapshot = None
        self._pilot_status_error = error
        self._pilot_status_loading = False
        self._sync_ready_state()

    def _reference_calibration_pending(self) -> bool:
        if self._reference_calibration_completed():
            return False
        context = self._reference_calibration_context()
        if context is None:
            return False
        _plan, directory = context
        if not directory.exists():
            return True
        snapshot = self._saved_pilot_status(context)
        if snapshot is None:
            return True
        return snapshot.status != "completed" or not self._reference_calibration_completed()

    def _reference_calibration_action_text(self) -> str:
        """Describe whether the next pilot action runs work or reviews finished work."""

        if self._reference_calibration_completed():
            return "Continue to review parameters"
        context = self._reference_calibration_context()
        if context is None:
            return "Prepare pilot calibration (recommended)"
        _plan, directory = context
        if not directory.exists():
            return "Run pilot calibration (recommended)"
        snapshot = self._saved_pilot_status(context)
        if snapshot is None:
            return (
                "Inspect pilot calibration issue" if self._pilot_status_error
                else "Checking saved pilot…"
            )
        if snapshot.status == "completed" and snapshot.final_config_path is not None:
            return "Apply completed pilot calibration"
        return "Open saved pilot"

    def _refresh_reference_calibration_execution_card(self) -> None:
        reference = self.engine_combo.currentData() == DesktopEngine.DEFORMETRICA_REFERENCE
        plan = self._reference_calibration_plan
        if reference and plan is None and self._review is not None:
            saved = self._reference_calibration_context()
            plan = saved[0] if saved else None
        self.pilot_specimen_list.show_plan(
            plan if reference and isinstance(plan, ReferenceCalibrationPlan) else None,
            (
                self.mesh_edit.text().strip(),
                self._result.template_path.parent if isinstance(self._result, ProjectSetupResult)
                else None,
            ),
        )
        if not reference:
            self.reference_calibration_execution_card.hide()
            self.open_reference_calibration_button.setEnabled(False)
            return
        self.reference_calibration_execution_card.show()
        if self._guided_reference_calibration_requested:
            for worker_type, message in (
                (_ProjectWorker, "Creating and validating the provisional pilot configuration…"),
                (_ReviewWorker, "Reviewing the provisional pilot configuration…"),
                (
                    _ReferenceReadinessWorker,
                    "Checking the managed Deformetrica installation before pilot execution…",
                ),
            ):
                if isinstance(self._worker, worker_type):
                    self.reference_calibration_execution_status.setObjectName("status")
                    self.reference_calibration_execution_status.setStyleSheet("")
                    self.reference_calibration_execution_status.setText(message)
                    self.open_reference_calibration_button.setText("Preparing pilot calibration…")
                    self.open_reference_calibration_button.setEnabled(False)
                    return
        if self.reference_parameter_profile_combo.currentData() == "advanced":
            self.reference_calibration_execution_status.setObjectName("statusWarning")
            self.reference_calibration_execution_status.setStyleSheet("")
            self.reference_calibration_execution_status.setText(
                "Advanced manual parameters are selected, so the guided pilot requirement "
                "is being skipped. Switch back to Guided pilot calibration if you want "
                "DiffeoForge to test and apply parameter candidates."
            )
            self.open_reference_calibration_button.setText("Guided pilot calibration skipped")
            self.open_reference_calibration_button.setEnabled(False)
            return
        plan_is_current = self._reference_calibration_plan_matches_current_inputs()
        if not plan_is_current:
            self.reference_calibration_execution_status.setObjectName("status")
            self.reference_calibration_execution_status.setStyleSheet("")
            self.reference_calibration_execution_status.setText("Build a pilot plan to continue.")
            self.open_reference_calibration_button.setText("Prepare pilot calibration")
            self.open_reference_calibration_button.setEnabled(False)
            return
        if self._reference_calibration_completed():
            assert self._reference_calibrated_config_path is not None
            self.reference_calibration_execution_status.setObjectName("statusSuccess")
            self.reference_calibration_execution_status.setStyleSheet("")
            self.reference_calibration_execution_status.setText(
                "Pilot calibration complete. Your explicit candidate selections have "
                "been applied to the final read-only parameters below; optional visual "
                "QC status remains in the calibration provenance.\n"
                f"Selected configuration: {self._reference_calibrated_config_path}"
            )
            self.open_reference_calibration_button.setText("Open saved pilot")
            self.open_reference_calibration_button.setEnabled(self._worker is None)
            return
        context = self._reference_calibration_context()
        if context is None:
            assert self._reference_calibration_plan is not None
            plan = self._reference_calibration_plan
            self.reference_calibration_execution_status.setObjectName("statusSuccess")
            self.reference_calibration_execution_status.setStyleSheet("")
            self.reference_calibration_execution_status.setText(
                f"Plan ready · {plan.pilot_subject_count} pilot subjects · "
                f"{sum(len(stage.candidates) for stage in plan.stages)} candidate "
                "atlases across four sequential stages. Starting here automatically "
                "creates the provisional pilot configuration and runs the Deformetrica "
                "setup check before opening the calibration."
            )
            self.open_reference_calibration_button.setText("Prepare pilot calibration")
            self.open_reference_calibration_button.setEnabled(self._worker is None)
            return
        plan, directory = context
        ready = bool(
            self._reference_readiness is not None
            and self._reference_readiness.ready
            and self._worker is None
        )
        self.open_reference_calibration_button.setEnabled(ready)
        self.open_reference_calibration_button.setText("Run pilot calibration (recommended)…")
        if not directory.exists():
            self.reference_calibration_execution_status.setObjectName("status")
            self.reference_calibration_execution_status.setStyleSheet("")
            self.reference_calibration_execution_status.setText(
                f"Planned, not started · {plan.pilot_subject_count} pilot subjects · "
                f"{sum(len(stage.candidates) for stage in plan.stages)} candidate "
                "atlases across four sequential stages. The Deformetrica setup check "
                "is running or must pass before execution."
            )
            return
        snapshot = self._saved_pilot_status(context)
        if snapshot is None:
            self.reference_calibration_execution_status.setObjectName(
                "statusError" if self._pilot_status_error else "status"
            )
            self.reference_calibration_execution_status.setStyleSheet("")
            self.reference_calibration_execution_status.setText(
                f"Existing calibration study did not verify: {self._pilot_status_error}"
                if self._pilot_status_error else "Checking saved pilot in the background…"
            )
            self.open_reference_calibration_button.setText(
                "Inspect pilot calibration issue" if self._pilot_status_error
                else "Checking saved pilot…"
            )
            self.open_reference_calibration_button.setEnabled(
                bool(self._pilot_status_error) and self._worker is None
                and self._reference_readiness is not None and self._reference_readiness.ready
            )
            return
        apply_ready = snapshot.status == "completed" and snapshot.final_config_path is not None
        self.reference_calibration_execution_status.setObjectName(
            "statusSuccess" if apply_ready else "status")
        self.reference_calibration_execution_status.setStyleSheet("")
        if apply_ready:
            self.open_reference_calibration_button.setText(
                "Apply completed pilot-selected parameters…"
            )
            message = (
                "Calibration complete. Apply the already selected parameters to continue; "
                "no pilot candidate will run again. Selected full-cohort configuration: "
                f"{snapshot.final_config_path}"
            )
        elif snapshot.status == "awaiting_review":
            assert snapshot.current_stage is not None
            self.open_reference_calibration_button.setText("Open saved pilot")
            complete = sum(candidate.status == "completed" for candidate in snapshot.candidates)
            message = (
                f"Stage {snapshot.current_stage.order}/"
                f"{len(snapshot.plan.stages)} · {complete}/"
                f"{len(snapshot.candidates)} candidates complete. Open the saved pilot "
                "to inspect its current result and continue its remaining checks."
            )
        else:
            self.open_reference_calibration_button.setText("Open saved pilot")
            assert snapshot.current_stage is not None
            complete = sum(candidate.status == "completed" for candidate in snapshot.candidates)
            message = (
                f"Stage {snapshot.current_stage.order}/"
                f"{len(snapshot.plan.stages)} · {snapshot.current_stage.title} · "
                f"{complete}/{len(snapshot.candidates)} candidates complete · "
                f"status {snapshot.status.replace('_', ' ')}"
            )
        self.reference_calibration_execution_status.setText(message)

    @Slot()
    def _prepare_or_open_reference_calibration(self) -> None:
        """Advance the complete guided pre-pilot chain from one explicit action."""

        if (
            self._worker is not None
            or self.engine_combo.currentData() != DesktopEngine.DEFORMETRICA_REFERENCE
        ):
            return
        project_is_current = self._bound_project_matches_form()
        # Defend this entry point as well as the combo signal: a stale Modern
        # result must never skip Reference creation and reach a no-op check.
        if any(
            state is not None and state.engine is not DesktopEngine.DEFORMETRICA_REFERENCE
            for state in (self._result, self._review)
        ):
            self._clear_engine_project_state()
        if project_is_current and self._reference_calibration_completed():
            self._review_saved_reference_pilot()
            return
        if not self._reference_calibration_plan_matches_current_inputs():
            self.reference_calibration_execution_status.setObjectName("statusWarning")
            self.reference_calibration_execution_status.setStyleSheet("")
            self.reference_calibration_execution_status.setText(
                "Analyze the aligned meshes and build the current staged comparison "
                "plan before starting pilot calibration."
            )
            self._sync_ready_state()
            return
        if not project_is_current:
            self._guided_reference_calibration_requested = True
            self.reference_calibration_execution_status.setText(
                "Creating and validating the current pilot configuration…"
            )
            self._create_project()
            return
        context = self._reference_calibration_context()
        if context is not None and self._reference_readiness is not None:
            if self._reference_readiness.ready:
                self._guided_reference_calibration_requested = False
                self._open_reference_calibration()
            else:
                self._guided_reference_calibration_requested = True
                self._check_reference_readiness()
            return

        self._guided_reference_calibration_requested = True
        self.reference_calibration_execution_status.setObjectName("status")
        self.reference_calibration_execution_status.setStyleSheet("")
        if self._result is None:
            self.reference_calibration_execution_status.setText(
                "Creating and validating the provisional pilot configuration…"
            )
            self._create_project()
            return
        if self._review is None:
            self.reference_calibration_execution_status.setText(
                "Reviewing the provisional pilot configuration…"
            )
            self._review_project()
            return
        self._check_reference_readiness()

    def _apply_reference_calibrated_configuration(self, config_path: Path) -> None:
        """Reflect one immutable pilot-selected configuration in the Step 2 editor."""

        resolved = config_path.expanduser().resolve()
        config = load_config(resolved)
        model = config["model"]
        deformation = model["deformation"]
        optimization = config["optimization"]
        runtime = config["runtime"]
        calibration = config.get("project", {}).get("parameter_provenance", {}).get(
            "recommendation", {}).get("calibration_result", {})
        budget = calibration.get("iteration_budget_recommendation")
        self.reference_iteration_budget_hint.setText(
            f"Suggested starting budget: {budget['suggested_max_iterations']} iterations. "
            f"{budget['reason']} "
            "Native tolerance can stop earlier; a cap is not convergence."
            if budget else "Iteration cap is a budget, not a convergence target."
        )
        values = (
            (self.reference_attachment_ratio_spin, model["attachment"]["kernel_width"]),
            (self.reference_deformation_ratio_spin, deformation["kernel_width"]),
            (
                self.reference_control_spacing_ratio_spin,
                deformation["initial_control_point_spacing"],
            ),
            (self.reference_noise_ratio_spin, model["noise_std"]),
            (self.reference_max_iterations_spin, optimization["max_iterations"]),
            (self.reference_step_size_spin, optimization["initial_step_size"]),
            (
                self.reference_tolerance_spin,
                optimization["convergence_tolerance"],
            ),
            (self.reference_timepoints_spin, deformation["timepoints"]),
            (
                self.reference_line_search_spin,
                optimization["max_line_search_iterations"],
            ),
            (
                self.reference_save_every_spin,
                optimization["save_every_n_iterations"],
            ),
            (
                self.reference_print_every_spin,
                optimization["print_every_n_iterations"],
            ),
            (
                self.reference_sobolev_ratio_spin,
                optimization["sobolev_kernel_width_ratio"],
            ),
            (self.reference_threads_spin, runtime["threads"]),
            (self.reference_random_seed_spin, runtime["random_seed"]),
        )
        for widget, value in values:
            widget.setValue(value)
        from diffeoforge.reference_attachment_comparison import pending

        attachment_index = self.reference_attachment_type_combo.findData(
            "auto" if pending(config) else model["attachment"]["type"]
        )
        if attachment_index >= 0:
            self.reference_attachment_type_combo.setCurrentIndex(attachment_index)
        self.reference_rk2_check.setChecked(bool(deformation["use_rk2"]))
        self.reference_scale_step_check.setChecked(bool(optimization["scale_initial_step_size"]))
        self.reference_sobolev_check.setChecked(bool(optimization["use_sobolev_gradient"]))
        self.reference_freeze_template_check.setChecked(bool(optimization["freeze_template"]))
        self.reference_freeze_control_points_check.setChecked(
            bool(optimization["freeze_control_points"])
        )
        acceleration = {
            "cuda": "gpu",
            "gpu": "gpu",
            "cpu": "cpu",
        }.get(str(runtime["device"]).lower(), "auto")
        acceleration_index = self.reference_acceleration_combo.findData(acceleration)
        if acceleration_index >= 0:
            self.reference_acceleration_combo.setCurrentIndex(acceleration_index)

        self._reference_calibrated_config_path = resolved
        profile_index = self.reference_parameter_profile_combo.findData("data_assisted")
        self.reference_parameter_profile_combo.blockSignals(True)
        self.reference_parameter_profile_combo.setCurrentIndex(profile_index)
        self.reference_parameter_profile_combo.setItemText(
            profile_index,
            "Pilot-calibrated selection (read-only)",
        )
        self.reference_parameter_profile_combo.blockSignals(False)
        self._parameter_project_form_binding = self._parameter_project_form_signature()
        self._update_reference_parameter_profile()

    @Slot()
    def _review_saved_reference_pilot(self) -> None:
        self._open_reference_calibration(review_only=True)

    def _open_reference_calibration(self, *, review_only: bool = False) -> None:
        if self._worker is not None:
            return
        if self._reference_calibration_dialog is not None:
            # Reuse the live controller. Only this explicit open action restores it;
            # progress/result signals never activate or raise a window.
            self._reference_calibration_dialog.showNormal()
            return
        context = self._reference_calibration_context()
        if context is None or self._review is None:
            return
        _plan, directory = context
        if review_only and not (directory / "study.json").is_file():
            self.status_label.setText("No saved pilot is available to open.")
            return
        if not review_only and (
            self._reference_readiness is None or not self._reference_readiness.ready
        ):
            QMessageBox.warning(
                self,
                "Deformetrica setup not ready",
                "Wait for the automatic Deformetrica installation and system check "
                "to pass before starting pilot calibration.",
            )
            return
        worker = _ReferenceCalibrationOpenWorker(
            self._review.config_path, directory, existing_only=review_only
        )
        worker.signals.succeeded.connect(self._reference_calibration_opened)
        worker.signals.failed.connect(self._reference_calibration_open_failed)
        self._worker = worker
        self._pilot_open_context_key = self._pilot_status_context_key(context)
        self._pilot_open_review_only = review_only
        self.status_label.setText("Verifying saved pilot before opening…")
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _reference_calibration_opened(self, snapshot) -> None:
        self._worker = None
        review_only = self._pilot_open_review_only
        self._pilot_open_review_only = False
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        key = self._pilot_open_context_key
        self._pilot_open_context_key = None
        if key != self._pilot_status_context_key(self._reference_calibration_context()):
            self.status_label.setText("Project changed; the saved pilot was not applied.")
            self._sync_ready_state()
            return
        self._reference_calibration_study_directory = snapshot.study_directory
        self._pilot_status_loader.cancel()
        self._pilot_status_key = None
        self._pilot_status_loading = False
        if review_only or snapshot.status != "completed":
            try:
                dialog = ReferenceCalibrationDialog(
                    snapshot.study_directory, self, verified_snapshot=snapshot
                )
            except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
                self._reference_calibration_open_failed(str(error))
                return
            dialog.setStyleSheet(self.styleSheet())
            self._reference_calibration_dialog = dialog
            self._pilot_review_source = (
                (snapshot.study_directory.resolve(), snapshot.final_config_path)
                if review_only and snapshot.status == "completed" else None
            )
            dialog.finished.connect(self._reference_calibration_closed)
            self.status_label.setText("Pilot open. Review or continue in the pilot window.")
            self.centralWidget().setEnabled(False)
            dialog.show()
            return
        self._finish_reference_calibration(snapshot)

    def _pilot_atlas_start_source(self) -> Path | None:
        if (
            not self._bound_project_matches_form()
            or self._run_result is not None
            or (
                self._reference_run_request is not None
                and self._reference_run_request.resume_source is not None
            )
        ):
            return None
        if self._reference_calibrated_config_path is not None:
            return self._reference_calibrated_config_path
        if isinstance(self._review, ProjectReviewResult) and self._review.preserved_pilot_atlas:
            return self._review.config_path
        return None

    def _pilot_atlas_start_pending(self) -> bool:
        review = self._review
        if not isinstance(review, ProjectReviewResult):
            return False
        if (self._atlas_stop_source() is not None
                and self.atlas_stop_combo.currentData() != review.atlas_stop_mode):
            return True
        if (review.engine is not DesktopEngine.DEFORMETRICA_REFERENCE
                or self._pilot_atlas_start_source() is None):
            return False
        direct = self.pilot_atlas_start_combo.currentData()
        return not review.preserved_pilot_atlas or direct != review.direct_pilot_atlas or (
            not direct and (
                self.initial_fit_review_check.isChecked() != review.pilot_initial_fit_review
                or self.early_atlas_review_check.isChecked() != review.pilot_early_review
            )
        )

    def _atlas_stop_source(self) -> Path | None:
        review = self._review
        if (isinstance(review, ProjectReviewResult) and review.atlas_stop_available
                and self._bound_project_matches_form() and self._run_result is None
                and not (
                    self._reference_run_request and self._reference_run_request.resume_source
                )):
            return review.config_path
        return None

    @Slot()
    def _pilot_atlas_start_changed(self) -> None:
        self._sync_pilot_atlas_start_controls()
        self._sync_navigation_state()

    def _sync_pilot_atlas_start_controls(self) -> None:
        visible = bool(
            isinstance(self._review, ProjectReviewResult)
            and self._review.engine is DesktopEngine.DEFORMETRICA_REFERENCE
            and self._pilot_atlas_start_source() is not None
        )
        self.pilot_atlas_start_card.setVisible(visible)
        stop_visible = self._atlas_stop_source() is not None
        self.atlas_stop_card.setVisible(stop_visible)
        self.atlas_stop_combo.setEnabled(self._worker is None)
        estimate = (
            self._review.runtime_estimate if isinstance(self._review, ProjectReviewResult) else None
        )
        self.atlas_stop_fields.set_limit(estimate.maximum_iterations if estimate else None)
        self.atlas_stop_fields.sync()
        stop_choice = self.atlas_stop_combo.currentData()
        if stop_choice == ITERATION_TARGET:
            stop_detail = (
                "Run to the configured joint iteration limit even if optimizer convergence or "
                "morphospace stability occurs earlier. Cancellation and technical stops apply."
            )
        elif stop_choice in (*NATIVE_PRESETS, OPTIMIZER_CONVERGENCE):
            stop_detail = (
                "Deformetrica compares the latest objective change with the total change since "
                "joint optimization began. DiffeoForge uses 1e-6 to require a 100× smaller "
                "relative step than 1e-4 before stopping. This can take longer. "
                "For morphospace studies we recommend Morphospace stability, which checks "
                "the cohort (<1% change) and every specimen (<2%)."
            )
        else:
            stop_detail = (
                "Recommended for morphospace studies. Check the distances between specimens "
                "every 25 accepted joint iterations. Stop when cohort change is below "
                "1% and every specimen is below 2% over 200 iterations and also over 400 "
                "once that full window is available. Individual fits are excluded. "
            )
            stop_detail += (
                "Joint fitting has no iteration limit. Cancel or a technical stop can end "
                "the run. Optional anatomical review pauses still apply when enabled."
                if stop_choice == MORPHOSPACE_STABILITY_UNLIMITED else
                "The configured iteration budget applies."
            )
        self.atlas_stop_detail.setText(stop_detail)
        direct = self.pilot_atlas_start_combo.currentData()
        self.pilot_atlas_start_combo.setEnabled(self._worker is None)
        self.atlas_start_buttons.sync()
        self.prepare_pilot_holdout_button.setEnabled(visible and self._worker is None)
        for control in (self.initial_fit_review_check, self.early_atlas_review_check):
            control.setVisible(not direct)
            control.setEnabled(self._worker is None and not direct)
        if not visible and not stop_visible:
            return
        self.pilot_atlas_start_detail.setText(
            "Use the saved pilot fits and skip the separate initialization stage. The remaining "
            "specimens start from the undeformed pilot template. This saves initialization time. "
            "The final fits and PCA may differ, and total runtime depends on the joint optimizer."
            if direct else
            "Use the saved pilot fits and fit each remaining specimen against the fixed pilot "
            "template before joint optimization. This adds initialization time and gives each "
            "specimen a fitted starting point."
        )
        if isinstance(self._worker, _PilotAtlasHandoffWorker):
            self.show_run_button.setText("Preparing atlas choices…")
            self.show_run_button.setEnabled(False)
        elif self._worker is None and self._reference_readiness and self._reference_readiness.ready:
            review_label = "Review atlas choices" if stop_visible else "Review selected atlas start"
            self.show_run_button.setText(
                review_label
                if self._pilot_atlas_start_pending()
                else "Continue to supervised Deformetrica execution"
            )
            self.show_run_button.setEnabled(True)

    @Slot()
    def _prepare_pilot_holdout(self) -> None:
        path = self._pilot_atlas_start_source()
        if path is None or self._worker is not None:
            return
        from diffeoforge.desktop.pilot_holdout_check_dialog import PilotHoldoutCheckDialog

        dialog = PilotHoldoutCheckDialog(path, self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    @Slot()
    def _prepare_preserved_atlas(self) -> None:
        initializer = self._pilot_atlas_start_source()
        stop_source = self._atlas_stop_source()
        path = initializer or stop_source
        if self._worker is not None or path is None or self._run_result is not None:
            return
        direct = self.pilot_atlas_start_combo.currentData()
        worker = _PilotAtlasHandoffWorker(
            path,
            early_review=not direct and self.early_atlas_review_check.isChecked(),
            initial_fit_review=not direct and self.initial_fit_review_check.isChecked(),
            direct_start=direct,
            choose_initialization=initializer is not None,
            stop_mode=self.atlas_stop_combo.currentData() if stop_source else None,
        )
        worker.signals.succeeded.connect(self._preserved_atlas_ready)
        worker.signals.failed.connect(self._preserved_atlas_failed)
        self._worker = worker
        self.status_label.setText("Binding the initialization and stopping rule…")
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _preserved_atlas_ready(self, result: ProjectSetupResult) -> None:
        worker = self._worker
        self._worker = None
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        if (
            isinstance(worker, _PilotAtlasHandoffWorker)
            and worker.config_path != (
                self._pilot_atlas_start_source() or self._atlas_stop_source()
            )
        ):
            self.status_label.setText("Project changed; the prepared atlas setup was not applied.")
            self._sync_ready_state()
            return
        if isinstance(worker, _PilotAtlasHandoffWorker) and worker.choose_initialization:
            self._apply_reference_calibrated_configuration(result.config_path)
        self._result = result
        self._remember_current_project(result)
        self._review = None
        self._reference_readiness = None
        self._reference_run_request = None
        self.status_label.setText(
            "Atlas setup saved. Review the selected initialization and stopping rule."
        )
        self._review_project(atlas_choices=True)

    @Slot(str)
    def _preserved_atlas_failed(self, message: str) -> None:
        self._worker = None
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        self._sync_ready_state()
        self.status_label.setText(f"Atlas initialization could not be prepared: {message}")
        QMessageBox.warning(self, "Atlas initialization unavailable", message)

    def _open_early_atlas_check(self, run: Path | bool | None = None) -> None:
        if self._worker is not None:
            return
        if not isinstance(run, Path):
            if not isinstance(self._run_result, ReferenceExecutionControllerResult):
                return
            run = Path(self._run_result.terminal_event.payload["destination"])
        worker = _EarlyAtlasCheckWorker(run)
        worker.signals.succeeded.connect(self._early_atlas_check_ready)
        worker.signals.failed.connect(self._preserved_atlas_failed)
        self._worker = worker
        self.run_state_label.setText("Verifying the checkpoint and review comparisons…")
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _early_atlas_check_ready(self, prepared: tuple) -> None:
        from diffeoforge.desktop.reference_calibration_dialog import (
            CalibrationCandidateViewerDialog,
        )

        self._worker = None
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        run, pairs, initial = prepared
        self.run_stage_label.setText("Awaiting visual review")
        self.run_state_label.setText("Check the specimen fits to decide whether to continue.")
        dialog = CalibrationCandidateViewerDialog(
            run / "analysis/early-review", SimpleNamespace(
                run_directory=run, candidate_id="early-atlas-check"
            ), self, pairs=pairs,
        )
        dialog.setWindowTitle(
            "Review flagged starting fits before the joint atlas" if initial
            else "Early atlas check — preserve the approved pilot anatomy"
        )
        dialog.setStyleSheet(self.styleSheet())
        try:
            dialog.exec()
            if dialog.review_recorded:
                worker = _EarlyAtlasDecisionWorker(
                    run, dialog.review_complete,
                    dialog._reviewed_pair_ids & dialog._required_pair_ids,
                    dialog.anatomical_notes.text().strip(),
                )
                worker.signals.succeeded.connect(self._early_atlas_review_saved)
                worker.signals.failed.connect(self._preserved_atlas_failed)
                self._worker = worker
                self.run_state_label.setText("Verifying and saving your early atlas decision…")
                self._thread_pool.start(worker)
        finally:
            dialog.deleteLater()
        self._sync_ready_state()

    @Slot(object)
    def _early_atlas_review_saved(self, saved: tuple) -> None:
        self._worker = None
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        run, approved = saved
        if approved:
            self._approved_early_review_run = run
            self._start_run_lookup(RunLookupPurpose.RESUME_INTERRUPTED, run)
            return
        from diffeoforge.reference_atlas_handoff import is_initial_fit_review

        if is_initial_fit_review(run):
            self.run_state_label.setText(
                "Starting-fit review saved. Open the saved pilot to compare the affected "
                "forms in a separate pilot test. The joint atlas has not started."
            )
        else:
            self.run_state_label.setText(
                "Early atlas fit rejected. The checkpoint and review are saved; "
                "this joint atlas will not continue without a new approval."
            )
        self._sync_ready_state()

    @Slot(str)
    def _reference_calibration_open_failed(self, error: str) -> None:
        self._worker = None
        self._pilot_open_review_only = False
        self._pilot_open_context_key = None
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        self.status_label.setText(f"Saved pilot could not be opened: {error}")
        self._sync_ready_state()
        QMessageBox.warning(self, "Pilot calibration unavailable", error)

    @Slot(int)
    def _reference_calibration_closed(self, _result: int) -> None:
        dialog = self._reference_calibration_dialog
        if dialog is None:
            return
        directory = dialog.study_directory.expanduser().resolve()
        self._reference_calibration_dialog = None
        review_source = self._pilot_review_source
        self._pilot_review_source = None
        self.centralWidget().setEnabled(True)
        self.status_label.setText("Pilot closed. Open the saved pilot to continue.")
        dialog.deleteLater()
        self._reference_calibration_study_directory = directory
        try:
            snapshot = dialog.snapshot
            if snapshot is None:
                self._pilot_status_key = None
                self._sync_ready_state()
                return
            if snapshot.study_directory.resolve() != directory:
                raise ValueError("Pilot snapshot belongs to a different study")
            self._pilot_status_key = None
            if review_source == (directory, snapshot.final_config_path):
                self._sync_ready_state()
            else:
                self._finish_reference_calibration(snapshot)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Pilot calibration unavailable", str(error))
            self._sync_ready_state()

    def _finish_reference_calibration(self, snapshot) -> None:
        if (
            snapshot.status != "completed"
            or snapshot.final_config_path is None
            or self._result is None
            or self._result.config_path.resolve() == snapshot.final_config_path.resolve()
        ):
            # The open worker disabled the saved-pilot button. An unfinished
            # resumed project can lack a live preflight or in-memory pilot plan.
            self._sync_ready_state()
            return
        self._apply_reference_calibrated_configuration(snapshot.final_config_path)
        self._result = replace(
            self._result,
            config_path=snapshot.final_config_path,
            report_path=None,
        )
        self.status_label.setObjectName("statusSuccess")
        self.status_label.setStyleSheet("")
        self.status_label.setText(
            "Pilot calibration complete. The recorded parameter values were "
            "applied automatically and are being prepared for Step 3 review."
        )
        self._review = None
        self._reference_readiness = None
        self._reference_run_request = None
        self._refresh_reference_calibration_execution_card()
        self._review_project()

    @Slot()
    def _check_reference_readiness(self) -> None:
        if self._worker is not None:
            return
        if self._review is None or self._review.engine is not DesktopEngine.DEFORMETRICA_REFERENCE:
            self._guided_reference_calibration_requested = False
            for label in (self.status_label, self.reference_calibration_execution_status):
                label.setObjectName("statusWarning")
                label.setStyleSheet("")
                label.setText(
                    "Create and review a Deformetrica project before checking its installation."
                )
            return
        worker = _ReferenceReadinessWorker(self._review)
        worker.signals.succeeded.connect(self._reference_readiness_succeeded)
        worker.signals.failed.connect(self._reference_readiness_failed)
        self._worker = worker
        self._reference_readiness = None
        self._refresh_reference_calibration_execution_card()
        self.refresh_reference_readiness_button.setEnabled(False)
        self.reference_readiness_status_label.setObjectName("status")
        self.reference_readiness_status_label.setStyleSheet("")
        self.reference_readiness_status_label.setText(
            "Deformetrica 4.3, the selected CPU/GPU acceleration, available memory, and "
            "the project folder are being checked automatically…"
        )
        self.reference_readiness_detail_label.setText(
            "This safety check does not start an atlas. Estimated computation time is shown "
            "separately in Step 4 after several optimizer iterations have been observed."
        )
        self.show_run_button.setText("Checking Deformetrica setup automatically…")
        self.show_run_button.setEnabled(False)
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _reference_readiness_succeeded(self, readiness: DesktopReferenceReadiness) -> None:
        self._worker = None
        self._reference_readiness = readiness
        details = [
            f"Configuration: {self._wrappable_path(readiness.config_path)}",
            f"Bound SHA-256: {readiness.config_sha256}",
            f"Project folder: {self._wrappable_path(readiness.workspace)}",
            f"Deformetrica installation: {launcher_label(readiness.launcher)}",
            (
                "Acceleration: NVIDIA KeOps GPU kernels"
                if readiness.device == "cuda"
                else "Acceleration: CPU only"
            ),
            "Observed checks:",
        ]
        for check in readiness.report.checks:
            details.append(f"[{check.status.upper()}] {check.label}: {check.summary}")
            if check.guidance:
                details.append(f"  Guidance: {check.guidance}")
        details.append("No atlas process was started; nothing installed or changed by this check.")
        self.reference_readiness_detail_label.setText("\n".join(details))
        if readiness.report.status == "ready":
            self.reference_readiness_status_label.setObjectName("statusSuccess")
            message = (
                "The DiffeoForge Deformetrica installation is ready. "
                "The supervised Deformetrica execution step is now available."
            )
        elif readiness.report.status == "warning":
            self.reference_readiness_status_label.setObjectName("status")
            message = (
                "The Deformetrica setup check has no blocking error but has warnings. "
                "Reference execution remains locked."
            )
            self.show_run_button.setText("Setup check needs attention")
            self.show_run_button.setEnabled(False)
        else:
            self.reference_readiness_status_label.setObjectName("statusError")
            message = (
                "The DiffeoForge Deformetrica installation needs repair. Guidance appears "
                "below; "
                "nothing was changed or started."
            )
            self.show_run_button.setText("Setup check failed – see guidance")
            self.show_run_button.setEnabled(False)
        self.reference_readiness_status_label.setStyleSheet("")
        self.reference_readiness_status_label.setText(message)
        self.refresh_reference_readiness_button.setEnabled(True)
        if readiness.ready:
            self.show_run_button.setText("Continue to supervised Deformetrica execution")
            self.show_run_button.setEnabled(True)
        self._refresh_reference_calibration_execution_card()
        self._sync_ready_state()
        if self._guided_reference_calibration_requested:
            if readiness.ready:
                self._guided_reference_calibration_requested = False
                QTimer.singleShot(0, self._open_reference_calibration)
            else:
                self._guided_reference_calibration_requested = False

    @Slot(str)
    def _reference_readiness_failed(self, message: str) -> None:
        self._worker = None
        self._guided_reference_calibration_requested = False
        self._reference_readiness = None
        self._reference_run_request = None
        self.reference_readiness_status_label.setObjectName("statusError")
        self.reference_readiness_status_label.setStyleSheet("")
        self.reference_readiness_status_label.setText(
            f"Automatic Deformetrica setup check failed: {message}"
        )
        self.reference_readiness_detail_label.setText(
            "Diagnostic discarded. No reference run was prepared or started, and no "
            "environment setting was changed."
        )
        self.refresh_reference_readiness_button.setEnabled(
            self._review is not None and self._review.engine is DesktopEngine.DEFORMETRICA_REFERENCE
        )
        self.show_run_button.setText("Setup check failed – check again")
        self.show_run_button.setEnabled(False)
        self._refresh_reference_calibration_execution_card()
        self._sync_ready_state()

    def _reference_preparation_worker_matches_inputs(
        self,
        worker: _ReferencePreparationStatusWorker,
    ) -> bool:
        approval_text = self.reference_preparation_approval_edit.text().strip()
        digest = self.reference_preparation_hash_edit.text().strip().lower()
        return bool(
            self._review is worker.review
            and approval_text
            and Path(approval_text).expanduser().resolve()
            == worker.approval_path.expanduser().resolve()
            and digest == worker.expected_approval_sha256.strip().lower()
        )

    @Slot()
    def _check_reference_preparation_status(self) -> None:
        if (
            self._review is None
            or self._review.engine is not DesktopEngine.DEFORMETRICA_REFERENCE
            or not self._reference_preparation_inputs_valid()
            or self._worker is not None
        ):
            return
        worker = _ReferencePreparationStatusWorker(
            self._review,
            Path(self.reference_preparation_approval_edit.text().strip()),
            self.reference_preparation_hash_edit.text().strip(),
        )
        worker.signals.succeeded.connect(self._reference_preparation_status_succeeded)
        worker.signals.failed.connect(self._reference_preparation_status_failed)
        self._worker = worker
        self._reference_preparation_status = None
        self.reference_preparation_status_label.setObjectName("status")
        self.reference_preparation_status_label.setStyleSheet("")
        self.reference_preparation_status_label.setText(
            "Approval, current plan, destination, and private stages are being checked "
            "twice read-only…"
        )
        self.reference_preparation_detail_label.setText(
            "No path is deleted, moved, published, repaired, resumed, prepared, or executed."
        )
        self.reference_preparation_export_label.setObjectName("hint")
        self.reference_preparation_export_label.setStyleSheet("")
        self.reference_preparation_export_label.setText(
            "Export is locked until this read-only check succeeds and remains bound to "
            "the exact same inputs."
        )
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _reference_preparation_status_succeeded(
        self,
        status: DesktopReferencePreparationStatus,
    ) -> None:
        worker = self._worker
        self._worker = None
        if (
            not isinstance(worker, _ReferencePreparationStatusWorker)
            or not self._reference_preparation_worker_matches_inputs(worker)
            or self._review is None
            or status.config_path != self._review.config_path.resolve()
            or status.config_sha256 != self._review.config_sha256
            or status.approval_path != worker.approval_path.expanduser().resolve()
            or status.approval_sha256 != worker.expected_approval_sha256.strip().lower()
        ):
            self._reference_preparation_status = None
            self.reference_preparation_status_label.setObjectName("statusError")
            self.reference_preparation_status_label.setStyleSheet("")
            self.reference_preparation_status_label.setText(
                "Verification result discarded because the review or approval inputs no "
                "longer match exactly."
            )
            self.reference_preparation_detail_label.setText(
                "Nothing was changed. Check again with the current inputs."
            )
            self.reference_preparation_export_label.setObjectName("statusError")
            self.reference_preparation_export_label.setStyleSheet("")
            self.reference_preparation_export_label.setText(
                "No export: the discarded result is no longer bound to the current inputs."
            )
            self._sync_ready_state()
            return

        self._reference_preparation_status = status
        engine_started = (
            "yes"
            if status.engine_execution_started is True
            else "no"
            if status.engine_execution_started is False
            else "cannot be classified safely"
        )
        details = [
            f"Approval: {self._wrappable_path(status.approval_path)}",
            f"Approval-SHA-256: {status.approval_sha256}",
            f"Run-ID: {status.run_id}",
            f"Plan-Fingerprint: {status.plan_fingerprint}",
            f"Report-Schema: {status.report_schema_version}",
            f"Report-Bytes: {status.report_byte_count}",
            f"Report-SHA-256: {status.report_sha256}",
            f"Destination [{status.destination_status}]: "
            f"{self._wrappable_path(status.destination_path)}",
            f"Reason: {status.destination_reason}",
            f"Engine execution started: {engine_started}",
            f"Exactly matching private stages: {len(status.private_stages)}",
        ]
        if status.manifest_sha256 is not None:
            details.append(f"Manifest-SHA-256: {status.manifest_sha256}")
        for stage in status.private_stages:
            details.append(f"[{stage.status}] {self._wrappable_path(stage.path)}: {stage.reason}")
        details.extend(
            (
                "Stable double observation: yes",
                "Mutation by this check: no",
                f"Boundary: {status.scientific_boundary}",
            )
        )
        self.reference_preparation_detail_label.setText("\n".join(details))
        if status.status == "clear_to_prepare":
            self.reference_preparation_status_label.setObjectName("statusSuccess")
            message = (
                "The approved destination is free. The read-only check passed; nothing "
                "was prepared or started."
            )
        elif status.status == "published_prepared_not_executed_verified":
            self.reference_preparation_status_label.setObjectName("statusSuccess")
            message = "The prepared reference run is fully verified and was not executed."
        else:
            self.reference_preparation_status_label.setObjectName("statusError")
            message = "The observed state requires an explicit human decision. Nothing was changed."
        self.reference_preparation_status_label.setStyleSheet("")
        self.reference_preparation_status_label.setText(message)
        self.reference_preparation_export_label.setObjectName("hint")
        self.reference_preparation_export_label.setStyleSheet("")
        self.reference_preparation_export_label.setText(
            "Export ready: exactly the report bytes hashed above will be written to a new "
            "JSON file. The report contains absolute paths and file names; review private "
            "provenance before sharing."
        )
        self._sync_ready_state()

    @Slot(str)
    def _reference_preparation_status_failed(self, message: str) -> None:
        worker = self._worker
        self._worker = None
        inputs_match = isinstance(
            worker, _ReferencePreparationStatusWorker
        ) and self._reference_preparation_worker_matches_inputs(worker)
        self._reference_preparation_status = None
        self.reference_preparation_status_label.setObjectName("statusError")
        self.reference_preparation_status_label.setStyleSheet("")
        if inputs_match:
            self.reference_preparation_status_label.setText(
                f"Preparation status cannot be checked safely: {message}"
            )
        else:
            self.reference_preparation_status_label.setText(
                "Failure result discarded because the approval inputs changed."
            )
        self.reference_preparation_detail_label.setText(
            "No status release. Nothing was deleted, moved, published, repaired, resumed, "
            "prepared, or executed."
        )
        self.reference_preparation_export_label.setObjectName("statusError")
        self.reference_preparation_export_label.setStyleSheet("")
        self.reference_preparation_export_label.setText(
            "No export without a currently bound, fully validated status report."
        )
        self._sync_ready_state()

    @Slot()
    def _export_reference_preparation_status(self) -> None:
        status = self._reference_preparation_status
        if (
            status is None
            or not self._reference_preparation_status_matches_inputs()
            or self._worker is not None
        ):
            self._sync_reference_preparation_status_controls()
            return
        default = status.config_path.parent / (f"reference-preparation-status-{status.run_id}.json")
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Select a new status-report file (no overwrite)",
            str(default),
            "JSON files (*.json)",
        )
        if not selected:
            return
        if not self._reference_preparation_status_matches_inputs():
            self.reference_preparation_export_label.setObjectName("statusError")
            self.reference_preparation_export_label.setStyleSheet("")
            self.reference_preparation_export_label.setText(
                "Export discarded because the review or approval inputs no longer match "
                "the verified report exactly."
            )
            self._sync_reference_preparation_status_controls()
            return
        try:
            exported = export_reference_preparation_status_report(status, selected)
        except (
            DesktopReferencePreparationStatusExportError,
            OSError,
            TypeError,
            ValueError,
        ) as error:
            self.reference_preparation_export_label.setObjectName("statusError")
            self.reference_preparation_export_label.setStyleSheet("")
            self.reference_preparation_export_label.setText(
                f"Status report was not exported: {error}"
            )
            self._sync_reference_preparation_status_controls()
            return
        self.reference_preparation_export_label.setObjectName("statusSuccess")
        self.reference_preparation_export_label.setStyleSheet("")
        self.reference_preparation_export_label.setText(
            f"New status report written: {self._wrappable_path(exported.path)}\n"
            f"Schema: {exported.schema_version} · Bytes: {exported.byte_count} · "
            f"SHA-256: {exported.sha256}\n"
            "Private provenance with absolute paths; no run or engine file was modified."
        )
        self._sync_reference_preparation_status_controls()

    @Slot()
    def _show_run_page(self) -> None:
        if self._pilot_atlas_start_pending():
            self._prepare_preserved_atlas()
        else:
            self._navigate_to_step(3)

    @Slot()
    def _refresh_run_readiness(
        self,
    ) -> (
        DesktopReviewedRunReadiness
        | DesktopReviewedRemoteRunReadiness
        | DesktopReferenceLaunchRequest
        | None
    ):
        review = self._review
        if review is None:
            return None
        if review.engine is DesktopEngine.DEFORMETRICA_REFERENCE:
            return self._refresh_reference_run_readiness(review)
        try:
            if self._remote_execution_selected():
                readiness = check_reviewed_remote_run_readiness(
                    review,
                    request_id=f"desktop-remote-{uuid.uuid4().hex}",
                )
            else:
                readiness = check_reviewed_run_readiness(
                    review,
                    request_id=f"desktop-{uuid.uuid4().hex}",
                )
        except (DesktopReviewedRunError, OSError, RuntimeError, TypeError, ValueError) as error:
            self._run_readiness = None
            self.run_summary_label.setText(
                f"Project: {review.project_name}\n"
                f"Configuration: {self._wrappable_path(review.config_path)}\n"
                f"Verified SHA-256: {review.config_sha256}\n"
                "Destination: could not be bound safely from the reviewed configuration"
            )
            self.run_readiness_status_label.setObjectName("statusError")
            self.run_readiness_status_label.setStyleSheet("")
            self.run_readiness_status_label.setText(
                f"Destination status cannot be checked: {error}"
            )
            self.run_readiness_detail_label.setText(
                "No worker was started. No private or published files were modified."
            )
            self.run_state_label.setObjectName("statusError")
            self.run_state_label.setStyleSheet("")
            self.run_state_label.setText(
                "No worker started. Destination and configuration binding could not be "
                "checked safely."
            )
            self.start_atlas_button.setEnabled(False)
            return None
        self._apply_run_readiness(readiness)
        return readiness

    def _refresh_reference_run_readiness(
        self,
        review: ProjectReviewResult,
    ) -> DesktopReferenceLaunchRequest | None:
        readiness = self._reference_readiness
        previous_request = self._reference_run_request
        self._run_readiness = None
        self._reference_run_request = None
        self.execution_location_card.hide()
        self.run_mode_label.setText("Compute Deformetrica atlas")
        self.run_subtitle_label.setText(
            "Run the exact reviewed configuration in a contained child process and observe "
            "Deformetrica iterations, objective values, elapsed time, and a live computation-"
            "time estimate."
        )
        self.run_boundary_label.setText(
            "A broad pre-run planning range is shown before launch and recalibrated from "
            "observed optimizer timing. It is not a convergence guarantee. Cancellation "
            "preserves terminal evidence and a checkpoint when Deformetrica produced one."
        )
        if readiness is None or not readiness.ready:
            self.run_readiness_status_label.setObjectName("statusError")
            self.run_readiness_status_label.setStyleSheet("")
            self.run_readiness_status_label.setText(
                "Deformetrica execution is blocked until the reviewed environment check passes."
            )
            self.start_atlas_button.setEnabled(False)
            return None
        production_readiness = review.production_readiness
        if production_readiness is not None:
            try:
                production_readiness = production_readiness.refresh_disk_space()
            except OSError as error:
                self.run_readiness_status_label.setObjectName("statusError")
                self.run_readiness_status_label.setStyleSheet("")
                self.run_readiness_status_label.setText(
                    "Could not check the destination's free space."
                )
                self.run_readiness_detail_label.setText(str(error))
                self.start_atlas_button.setEnabled(False)
                return None
        if (
            production_readiness is not None
            and not production_readiness.ready
        ):
            self.run_readiness_status_label.setObjectName("statusError")
            self.run_readiness_status_label.setStyleSheet("")
            self.run_readiness_status_label.setText(
                "Atlas execution is blocked until its recovery and storage "
                "requirements pass."
            )
            self.run_readiness_detail_label.setText("\n".join((
                *production_readiness.recovery_blockers, production_readiness.storage_summary,
            )))
            self.start_atlas_button.setEnabled(False)
            return None
        try:
            request = build_reference_launch_request(
                review,
                readiness,
                request_id=(
                    previous_request.request_id
                    if previous_request is not None
                    else f"reference-{uuid.uuid4().hex}"
                ),
                run_id=(
                    previous_request.run_id
                    if previous_request is not None
                    else f"desktop-ref-{uuid.uuid4().hex[:12]}"
                ),
            )
        except (
            DesktopReferencePrelaunchError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            self.run_readiness_status_label.setObjectName("statusError")
            self.run_readiness_status_label.setStyleSheet("")
            self.run_readiness_status_label.setText(
                f"Reference destination cannot be bound safely: {error}"
            )
            self.run_readiness_detail_label.setText(
                "No worker was started and no run directory was created."
            )
            self.start_atlas_button.setEnabled(False)
            return None
        self._reference_run_request = request
        self.run_summary_label.setText(
            f"Project: {review.project_name}\n"
            f"Configuration: {self._wrappable_path(request.config_path)}\n"
            f"Bound SHA-256: {request.expected_config_sha256}\n"
            f"Non-overwritable destination: {self._wrappable_path(request.destination)}"
        )
        self.run_readiness_status_label.setObjectName("statusSuccess")
        self.run_readiness_status_label.setStyleSheet("")
        self.run_readiness_status_label.setText(
            "Reviewed configuration, ready environment, and absent destination are bound."
        )
        self.run_readiness_detail_label.setText(
            (production_readiness.storage_summary + "\n" if production_readiness else "")
            + f"Deformetrica installation: {launcher_label(request.launcher)}\n"
            "This check was read-only. The destination and all reviewed inputs are checked "
            "again inside the worker immediately before preparation."
        )
        if review.direct_pilot_atlas:
            self.run_mode_label.setText("Compute atlas with direct joint start")
            self.run_subtitle_label.setText(
                "Start the joint optimizer with saved pilot fits. The remaining specimens "
                "start from the undeformed pilot template. Review the finished atlas for "
                "anatomical quality."
            )
        elif review.cold_individual_atlas:
            self.run_mode_label.setText("Fit specimens individually, then compute atlas")
            self.run_subtitle_label.setText(
                "Fit every specimen from zero deformation on the fixed starting template and "
                "control points. Use those fits to initialize joint optimization."
            )
        elif review.preserved_pilot_atlas:
            self.run_mode_label.setText("Initialize and compute atlas")
            initial_step = (
                "Check the starting fits and pause for substantial findings. "
                if review.pilot_initial_fit_review else ""
            )
            joint_step = (
                "Pause after 10 joint iterations for the optional anatomical check. "
                if review.pilot_early_review else "Run the joint optimizer to its configured stop. "
            )
            self.run_subtitle_label.setText(
                "Preserve the pilot fields and initialize other specimens on the same fixed basis. "
                + initial_step + joint_step + "Review the finished atlas for anatomical quality."
            )
        self.run_progress_bar.setRange(0, 1)
        self.run_progress_bar.setValue(0)
        self.run_progress_bar.setFormat("Not started")
        self.run_optimizer_label.setText(self._reference_runtime_estimate_text(review))
        self.run_state_label.setObjectName("status")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText("Ready; no Deformetrica process has started.")
        self._sync_ready_state()
        return request

    def _apply_run_readiness(
        self,
        readiness: DesktopReviewedRunReadiness | DesktopReviewedRemoteRunReadiness,
    ) -> None:
        self._reference_run_request = None
        self.execution_location_card.show()
        remote = isinstance(readiness, DesktopReviewedRemoteRunReadiness)
        self.run_mode_label.setText(
            "Compute Modern atlas on a private server" if remote else "Compute Modern atlas"
        )
        self.run_subtitle_label.setText(
            "Package the exact reviewed configuration, submit it explicitly, and reconnect "
            "to verified server events and a request-bound download."
            if remote
            else "Run the exact reviewed configuration in a separate process and observe "
            "real workflow events."
        )
        self.run_boundary_label.setText(
            (
                f"Experimental remote Modern {readiness.request.runtime_device.upper()} route. "
                "The request contains raw meshes and specimen filenames. Closing this app "
                "does not cancel the job; cancellation and terminal-data deletion are explicit."
            )
            if remote
            else (
                f"Experimental Modern {readiness.request.runtime_device.upper()} route. "
                "Runtime, peak RAM, and percentage progress are not estimated. Cancellation "
                "acts only at designated safe points and runs are not currently resumable."
            )
        )
        self._run_readiness = readiness
        request = readiness.request
        discovery = readiness.discovery
        self.run_summary_label.setText(
            f"Project: {self._review.project_name if self._review else 'unknown'}\n"
            f"Configuration: {self._wrappable_path(request.config_path)}\n"
            f"Bound SHA-256: {request.expected_config_sha256}\n"
            f"Non-overwritable destination: {self._wrappable_path(request.destination)}"
        )
        details = [
            f"Exact destination: {self._wrappable_path(discovery.destination)}",
            f"Discovery-Status: {discovery.status}",
            f"Destination exists: {'yes' if discovery.destination_exists else 'no'}",
        ]
        if remote:
            details.extend(
                (
                    "Execution host: exact operator-supplied private server",
                    "Local persistent session: created before upload; bearer token is not stored",
                    "Reconnect behavior: server job continues across client interruption",
                )
            )
        if (
            isinstance(readiness, DesktopReviewedRunReadiness)
            and readiness.worker_command is not None
            and self._review is not None
        ):
            runtime = self._review.modern_cuda_runtime
            assert runtime is not None
            details.extend(
                (
                    f"Verified CUDA runtime: {runtime.summary}",
                    f"Worker Python: {self._wrappable_path(runtime.python_path)}",
                    f"Worker Python SHA-256: {runtime.python_sha256}",
                    f"Worker module: {self._wrappable_path(runtime.worker_path)}",
                    f"Worker module SHA-256: {runtime.worker_sha256}",
                )
            )
        if discovery.candidates:
            details.append("Private unpublished candidates:")
            for candidate in discovery.candidates:
                details.append(
                    f"[{candidate.status}] {self._wrappable_path(candidate.path)}\n"
                    f"  Meaning: {_PRIVATE_STATUS_EXPLANATIONS[candidate.status]}\n"
                    f"  Technical reason: {candidate.reason}"
                )
        else:
            details.append("Private unpublished candidates: none")
        details.append(
            "Action by this check: read only; nothing deleted, renamed, resumed, or published."
        )
        self.run_readiness_detail_label.setText("\n".join(details))
        can_start = readiness.ready_for_worker and self._run_result is None and self._worker is None
        self.start_atlas_button.setEnabled(can_start)
        if readiness.ready_for_worker:
            self.run_readiness_status_label.setObjectName("statusSuccess")
            self.run_readiness_status_label.setStyleSheet("")
            self.run_readiness_status_label.setText(
                "Destination is free: no published result or exact private candidate was found."
            )
            if self._worker is None:
                self.run_state_label.setObjectName("status")
                self.run_state_label.setStyleSheet("")
                self.run_state_label.setText(
                    "Ready; destination status was checked read-only. It will be checked "
                    "again before execution."
                )
        else:
            self.run_readiness_status_label.setObjectName("statusError")
            self.run_readiness_status_label.setStyleSheet("")
            self.run_readiness_status_label.setText(
                "Atlas execution blocked: this exact destination is not free."
            )
            if self._worker is None:
                self.run_state_label.setObjectName("statusError")
                self.run_state_label.setStyleSheet("")
                self.run_state_label.setText(
                    "No worker started. The private or published destination state requires "
                    "explicit review."
                )

    @Slot()
    def _show_review_page(self) -> None:
        self._navigate_to_step(2)

    @Slot(bool)
    def _set_run_technical_details_expanded(self, expanded: bool) -> None:
        self.run_technical_details.setVisible(expanded)
        self.run_technical_toggle.setText(
            "- Hide technical details" if expanded else "+ Technical details"
        )

    def _prepare_remote_session(
        self,
        readiness: DesktopReviewedRemoteRunReadiness,
    ) -> Path:
        existing_text = self.remote_session_edit.text().strip()
        if existing_text:
            session = Path(existing_text).expanduser().resolve()
            state = verify_desktop_remote_atlas_session(session)
            request_state = state["request"]
            if (
                request_state["original_config_sha256"] != readiness.request.expected_config_sha256
                or Path(request_state["original_config_path"]).resolve()
                != readiness.request.config_path.resolve()
                or Path(request_state["result_destination"]).resolve()
                != readiness.request.destination.resolve()
            ):
                raise DesktopRemoteAtlasError(
                    "Selected remote session does not match the reviewed configuration "
                    "and destination"
                )
            supplied_server = self.remote_server_edit.text().strip()
            if supplied_server and supplied_server != state["server_url"]:
                raise DesktopRemoteAtlasError(
                    "Selected remote session is bound to a different server URL"
                )
            stored_ca = state["tls"]["ca_file"]
            supplied_ca = self.remote_ca_edit.text().strip()
            if supplied_ca and (
                stored_ca is None
                or Path(supplied_ca).expanduser().resolve() != Path(stored_ca).resolve()
            ):
                raise DesktopRemoteAtlasError(
                    "Selected remote session is bound to a different TLS CA file"
                )
            self.remote_server_edit.setText(state["server_url"])
            self.remote_ca_edit.setText("" if stored_ca is None else stored_ca)
        else:
            server_url = self.remote_server_edit.text().strip()
            if not server_url:
                raise DesktopRemoteAtlasError("Enter the exact private server URL")
            ca_text = self.remote_ca_edit.text().strip()
            submission_id = uuid.uuid4().hex
            session = readiness.request.config_path.parent / ".diffeoforge-remote" / submission_id
            session = create_desktop_remote_atlas_session(
                readiness.request,
                session,
                server_url=server_url,
                ca_file=Path(ca_text) if ca_text else None,
                submission_id=submission_id,
            )
            self.remote_session_edit.setText(str(session))
        self._remote_session_directory = session
        return session

    @Slot()
    def _start_atlas(self) -> None:
        if self._review is None or self._worker is not None or self._run_result is not None:
            return
        if self._pilot_atlas_start_pending():
            return
        reference = self._review.engine is DesktopEngine.DEFORMETRICA_REFERENCE
        remote = not reference and self._remote_execution_selected()
        resume_request = (
            self._reference_run_request
            if reference
            and self._reference_run_request is not None
            and self._reference_run_request.resume_source is not None
            else None
        )
        readiness = resume_request or self._refresh_run_readiness()
        if reference:
            if not isinstance(readiness, DesktopReferenceLaunchRequest):
                return
            request = readiness
            worker: _AtlasWorker | _RemoteAtlasWorker | _ReferenceAtlasWorker = (
                _ReferenceAtlasWorker(ReferenceExecutionController(request))
            )
        elif remote:
            if (
                not isinstance(readiness, DesktopReviewedRemoteRunReadiness)
                or not readiness.ready_for_worker
                or not self._remote_controls_ready()
            ):
                return
            request = readiness.request
            try:
                session = self._prepare_remote_session(readiness)
                worker = _RemoteAtlasWorker(
                    DesktopRemoteAtlasController(
                        session,
                        token_file=Path(self.remote_token_edit.text().strip()),
                    )
                )
            except (OSError, RuntimeError, TypeError, ValueError) as error:
                self.run_state_label.setObjectName("statusError")
                self.run_state_label.setStyleSheet("")
                self.run_state_label.setText(f"Remote atlas session could not be prepared: {error}")
                self.run_event_log.appendPlainText(
                    f"GUI: remote session preparation failed: {error}"
                )
                self._sync_ready_state()
                return
        else:
            if (
                not isinstance(readiness, DesktopReviewedRunReadiness)
                or not readiness.ready_for_worker
            ):
                return
            request = readiness.request
            worker = _AtlasWorker(
                DesktopWorkerController(
                    request,
                    worker_command=readiness.worker_command,
                )
            )
        worker.signals.event.connect(self._atlas_event)
        worker.signals.succeeded.connect(self._atlas_succeeded)
        worker.signals.failed.connect(self._atlas_failed)
        worker.signals.cancel_failed.connect(self._atlas_cancel_failed)
        self._worker = worker
        self._result_review = None
        self._refresh_convergence_advice(None)
        self.run_live_optimizer_plot.clear()
        self.run_live_optimizer_plot.setVisible(reference)
        self.run_stop_rule_label.hide()
        self.run_stability_windows.hide()
        self.run_result_card.hide()
        self.run_event_log.clear()
        self._reference_cancel_pending = False
        self.run_technical_toggle.setChecked(False)
        if reference:
            self.run_progress_bar.setRange(0, 0)
            self.run_progress_bar.setFormat("Starting Deformetrica")
        else:
            self.run_progress_bar.setRange(0, 7)
            self.run_progress_bar.setValue(0)
            self.run_progress_bar.setFormat("Completed stages: %v of %m")
        self.run_stage_label.setText("Start atlas worker")
        self.run_optimizer_label.setText(
            (
                self._reference_runtime_estimate_text(self._review)
                + "\nLive timing: waiting for Deformetrica activity."
            )
            if reference
            else "No optimization decision yet."
        )
        self.run_state_label.setObjectName("status")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText(
            "Persistent session is starting; request, server identity, token file, and "
            "destination are being checked again."
            if remote
            else "Child process is starting; configuration binding and destination are "
            "being checked again."
        )
        self.run_summary_label.setText(
            f"Project: {self._review.project_name}\n"
            f"Request-ID: {request.request_id}\n"
            f"Configuration: {self._wrappable_path(request.config_path)}\n"
            f"Bound SHA-256: {request.expected_config_sha256}\n"
            + (
                f"Resume source: {self._wrappable_path(request.resume_source)}\n"
                if isinstance(request, DesktopReferenceLaunchRequest)
                and request.resume_source is not None
                else ""
            )
            + f"Non-overwritable destination: {self._wrappable_path(request.destination)}"
            + (
                f"\nRemote session: {self._wrappable_path(self._remote_session_directory)}"
                if remote and self._remote_session_directory is not None
                else ""
            )
        )
        self.start_atlas_button.setEnabled(False)
        self.refresh_run_readiness_button.setEnabled(False)
        self.cancel_atlas_button.setEnabled(True)
        self.run_back_button.setEnabled(False)
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot()
    def _cancel_atlas(self) -> None:
        worker = self._worker
        if (
            not isinstance(worker, (_AtlasWorker, _RemoteAtlasWorker, _ReferenceAtlasWorker))
            or not worker.request_cancel()
        ):
            return
        self.cancel_atlas_button.setEnabled(False)
        self._reference_cancel_pending = isinstance(worker, _ReferenceAtlasWorker)
        self.run_state_label.setObjectName("status")
        self.run_state_label.setStyleSheet("")
        if isinstance(worker, _ReferenceAtlasWorker):
            self.run_state_label.setText(
                "Cancellation requested — waiting for confirmed backend shutdown. "
                "The last saved checkpoint will be retained."
            )
        elif isinstance(worker, _RemoteAtlasWorker):
            self.run_state_label.setText(
                "Remote cancellation requested. The server may finish its current tensor "
                "operation before confirming cancellation; no local fallback will start."
            )
        else:
            self.run_state_label.setText(
                "Cancellation requested. The current tensor operation may finish; "
                "DiffeoForge will stop at the next safe point and will not publish a "
                "partial run."
            )
        self.run_event_log.appendPlainText("GUI: cooperative cancellation requested")

    @Slot(str)
    def _atlas_cancel_failed(self, message: str) -> None:
        self.run_state_label.setObjectName("statusError")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText(
            f"Cancellation command could not be confirmed: {message}. "
            "The parent continues to monitor the child process."
        )
        self.run_event_log.appendPlainText(f"GUI: cancellation transfer failed: {message}")

    @Slot(object)
    def _atlas_event(
        self,
        event: DesktopWorkerEvent | DesktopReferenceWorkerEvent | dict[str, object],
    ) -> None:
        if isinstance(event, dict):
            self._remote_atlas_event(event)
            return
        if isinstance(event, DesktopReferenceWorkerEvent):
            self._reference_atlas_event(event)
            return
        message: str
        if event.kind == "started":
            message = "Worker started; the reviewed configuration is bound."
            self.run_state_label.setText(message)
        elif event.kind == "progress":
            progress = event.payload["modern_progress"]
            message = str(progress["message"])
            completed = int(progress["completed_stages"])
            total = int(progress["total_stages"])
            self.run_progress_bar.setRange(0, total)
            self.run_progress_bar.setValue(completed)
            self.run_stage_label.setText(
                f"Workflow stage: {progress['phase']} · {progress['status']} · {message}"
            )
            optimizer = progress["optimizer"]
            if optimizer is not None:
                block = optimizer["block"] or "initial"
                gradient = optimizer["gradient_norm"]
                gradient_text = "not computed" if gradient is None else f"{gradient:.6g}"
                self.run_optimizer_label.setText(
                    "Optimization: "
                    f"decision {optimizer['completed_decisions']} of "
                    f"{optimizer['maximum_decisions']} · cycle {optimizer['cycle']} of "
                    f"{optimizer['max_cycles']} · block {block} · status "
                    f"{optimizer['status']} · Objective {optimizer['objective']:.6g} · "
                    f"gradient norm {gradient_text}"
                )
        elif event.kind == "completed":
            message = "Worker reports completion; parent verification is running."
            self.run_state_label.setText(message)
        elif event.kind == "cancelled":
            message = str(event.payload["message"])
            self.run_state_label.setText(
                "Worker reports safe cancellation; the parent is checking the outcome."
            )
        else:
            message = str(event.payload["message"])
            self.run_state_label.setText(
                "Worker reports an error; the parent is reconciling process termination."
            )
        self.run_event_log.appendPlainText(f"#{event.sequence} {event.kind}: {message}")
    def _remote_atlas_event(self, event: dict[str, object]) -> None:
        index = int(event["index"])
        kind = str(event["kind"])
        status = str(event["status"])
        message = str(event["message"])
        progress = event["progress"]
        if kind == "modern_progress" and isinstance(progress, dict):
            completed = int(progress["completed_stages"])
            total = int(progress["total_stages"])
            self.run_progress_bar.setRange(0, total)
            self.run_progress_bar.setValue(completed)
            self.run_stage_label.setText(
                f"Remote workflow: {progress['phase']} · {progress['status']} · {message}"
            )
            optimizer = progress["optimizer"]
            if isinstance(optimizer, dict):
                block = optimizer["block"] or "initial"
                gradient = optimizer["gradient_norm"]
                gradient_text = "not computed" if gradient is None else f"{gradient:.6g}"
                self.run_optimizer_label.setText(
                    "Remote optimization: "
                    f"decision {optimizer['completed_decisions']} of "
                    f"{optimizer['maximum_decisions']} · cycle {optimizer['cycle']} of "
                    f"{optimizer['max_cycles']} · block {block} · "
                    f"Objective {optimizer['objective']:.6g} · gradient norm {gradient_text}"
                )
        else:
            self.run_stage_label.setText(f"Remote job: {status} · {message}")
        self.run_state_label.setText(f"Remote server: {message}")
        self.run_event_log.appendPlainText(f"remote #{index} {kind}/{status}: {message}")

    @staticmethod
    def _format_resource_bytes(value: object) -> str:
        amount = max(0.0, float(value))
        for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
            if amount < 1024.0 or unit == "TiB":
                return f"{amount:.3g} {unit}"
            amount /= 1024.0
        raise AssertionError("unreachable resource unit")

    @classmethod
    def _reference_resource_text(cls, value: object) -> str:
        if not isinstance(value, Mapping):
            return "Live resources: telemetry is not available yet."
        process = value.get("process_tree")
        gpu = value.get("gpu")
        parts: list[str] = []
        if isinstance(process, Mapping) and process.get("status") == "observed":
            cpu = process.get("cpu_percent")
            rss = process.get("rss_bytes")
            system = process.get("system_memory_percent")
            process_count = process.get("process_count")
            parts.append(
                "backend tree "
                f"{float(cpu):.1f}% CPU, {cls._format_resource_bytes(rss)} RSS, "
                f"{int(process_count)} visible processes"
            )
            if system is not None:
                parts.append(f"system RAM {float(system):.1f}% used")
        elif isinstance(process, Mapping):
            parts.append(f"CPU/RAM unavailable ({process.get('reason')})")
        if isinstance(gpu, Mapping) and gpu.get("status") == "observed":
            parts.append(
                f"GPU device {float(gpu['utilization_percent']):.1f}% busy, "
                f"{cls._format_resource_bytes(gpu['memory_used_bytes'])} / "
                f"{cls._format_resource_bytes(gpu['memory_total_bytes'])} used"
            )
            parts.append("GPU values are device-wide, not attributed solely to this run")
        elif isinstance(gpu, Mapping) and gpu.get("status") == "unavailable":
            parts.append(f"GPU telemetry unavailable ({gpu.get('reason')})")
        return "Live resources: " + (" · ".join(parts) if parts else "not observed")

    def _reference_atlas_event(self, event: DesktopReferenceWorkerEvent) -> None:
        message: str
        if event.kind == "accepted":
            message = "Reference worker accepted the exact reviewed configuration."
            self.run_state_label.setText(message)
        elif event.kind == "phase":
            phase = str(event.payload["phase"])
            message = str(event.payload["message"])
            export_only = getattr(self._reference_run_request, "final_export_only", False)
            self.run_stage_label.setText({
                "verify_request": "Check launch", "preflight": "Check inputs",
                "prepare": "Prepare run",
                "execute": "Export saved atlas" if export_only else "Start atlas computation",
                "finalize": "Save output inventory", "verify_result": "Check completed result",
            }[phase])
            if phase != "execute":
                self.run_progress_bar.setRange(0, 0)
                self.run_progress_bar.setFormat(f"Stage: {phase.replace('_', ' ')}")
            else:
                self.run_progress_bar.setRange(0, 0)
                self.run_progress_bar.setFormat(
                    "Writing saved meshes" if export_only else "Waiting for optimizer output"
                )
                self._latest_reference_resource_text = (
                    "Live resources: waiting for the first backend-process sample."
                )
            self.run_state_label.setText(message)
        elif event.kind == "inspection":
            completed = int(event.payload["completed"])
            total = int(event.payload["total"])
            state = str(event.payload["state"])
            name = Path(str(event.payload["path"])).name
            role = "Template" if event.payload["role"] == "template" else "Specimen"
            action = {
                "hashing": "Verifying file content",
                "checking": "Running deep mesh validation (no reusable check)",
                "reused": "Saved mesh check verified and reused",
                "checked": "Deep mesh validation completed",
            }[state]
            message = f"{completed} of {total} meshes checked · {role}: {name} · {action}"
            self.run_progress_bar.setRange(0, total)
            self.run_progress_bar.setValue(completed)
            self.run_progress_bar.setFormat("%p% of input checks")
            self.run_stage_label.setText("Check atlas inputs")
            self.run_state_label.setText(message)
            self.run_optimizer_label.setText(
                "Cancel stops after the current mesh check."
            )
        elif event.kind == "resources":
            self._latest_reference_resource_text = self._reference_resource_text(event.payload)
            self.run_optimizer_label.setToolTip(self._latest_reference_resource_text)
            return
        elif event.kind == "morphospace_progress":
            from diffeoforge.desktop.convergence_advice import morphospace_text

            if self.run_stability_windows.isHidden():
                self.run_live_optimizer_plot.attachment_checkbox.setChecked(True)
            detail = morphospace_text(event.payload)
            self.run_stability_windows.show_measurement(event.payload, detail)
            self.run_stop_rule_label.setText(detail)
            self.run_stop_rule_label.hide()
            return
        elif event.kind == "activity":
            elapsed = float(event.payload["elapsed_seconds"])
            state = str(event.payload["state"])
            latest_message = str(event.payload["latest_message"])
            source = event.payload["log_source"]
            self._latest_reference_resource_text = self._reference_resource_text(
                event.payload.get("resources")
            )
            if state == "exporting":
                message = latest_message
                self.run_stage_label.setText("Export atlas meshes")
                self.run_progress_bar.setRange(0, 0)
                self.run_progress_bar.setFormat("Writing meshes and trajectories")
                self.run_optimizer_label.setText(f"Elapsed: {self._format_duration(elapsed)}")
            elif "DiffeoForge initialization" in latest_message:
                detail = latest_message.split("DiffeoForge initialization", 1)[1].lstrip(": ")
                message = detail[:1].upper() + detail[1:]
                self.run_stage_label.setText("Initialize full cohort")
                self.run_progress_bar.setRange(0, 0)
                self.run_progress_bar.setFormat("Fit specimens on the fixed starting basis")
                self.run_optimizer_label.setText(
                    f"Elapsed: {self._format_duration(elapsed)}. Joint optimization follows."
                )
            elif "DiffeoForge initial fit screen:" in latest_message:
                message = latest_message.split("DiffeoForge initial fit screen:", 1)[1].strip()
                self.run_stage_label.setText("Check starting fits")
                self.run_progress_bar.setRange(0, 0)
                self.run_progress_bar.setFormat("Check for missing or extra surface")
                self.run_optimizer_label.setText(
                    f"Elapsed: {self._format_duration(elapsed)}. Joint fitting has not started."
                )
            elif state == "computing_first_iteration":
                message = (
                    "Computing the first objective and gradient."
                )
                self.run_stage_label.setText(
                    "Optimize atlas"
                )
                self.run_progress_bar.setRange(0, 0)
                self.run_progress_bar.setFormat(
                    f"First iteration active | {self._format_duration(elapsed)} elapsed"
                )
                self.run_optimizer_label.setText(
                    f"Elapsed: {self._format_duration(elapsed)}. No complete iteration logged yet."
                )
            else:
                last_iteration = event.payload["last_iteration"]
                maximum = event.payload["maximum_iterations"]
                limit = " · no iteration limit" if maximum is None else f" of {maximum}"
                message = f"Last logged iteration {last_iteration}{limit}"
                self.run_stage_label.setText(
                    "Optimize atlas"
                )
                self.run_optimizer_label.setText(
                    f"Elapsed: {self._format_duration(elapsed)}"
                )
            self.run_optimizer_label.setToolTip(
                f"{latest_message}\n{self._latest_reference_resource_text}"
            )
            self.run_state_label.setText(message)
            source_text = "Deformetrica log" if source is None else str(source)
            message = f"{message} Elapsed {self._format_duration(elapsed)}; source {source_text}."
        elif event.kind == "progress":
            iteration = int(event.payload["iteration"])
            maximum = event.payload["maximum_iterations"]
            objective = float(event.payload["log_likelihood"])
            tolerance = event.payload.get("optimizer_convergence_tolerance")
            if tolerance is not None:
                self.run_stability_windows.hide()
                self.run_stop_rule_label.setText(f"Optimizer convergence tolerance {tolerance:g}")
                self.run_stop_rule_label.show()
            self.run_live_optimizer_plot.show()
            elapsed = float(event.payload["elapsed_seconds"])
            self.run_live_optimizer_plot.add_sample(
                iteration,
                objective,
                float(event.payload["attachment"]),
                float(event.payload["regularity"]),
                elapsed_text=self._format_duration(elapsed),
            )
            eta_value = event.payload["eta_to_iteration_cap_seconds"]
            eta_text = (
                "estimating from observed iterations…"
                if eta_value is None
                else self._format_duration(float(eta_value))
            )
            rate_value = event.payload["seconds_per_iteration"]
            rate_text = (
                "warming up" if rate_value is None else f"{float(rate_value):.2f} s/iteration"
            )
            if maximum is None:
                message = f"Iteration {iteration} · objective {objective:.6g}"
                self.run_progress_bar.setRange(0, 0)
                self.run_progress_bar.setFormat(f"Iteration {iteration} · no iteration limit")
                self.run_stage_label.setText("Optimize atlas")
                self.run_optimizer_label.setText(
                    f"Elapsed: {self._format_duration(elapsed)} · {rate_text}\n"
                    "Running until morphospace stability · no iteration limit"
                )
                self.run_optimizer_label.setToolTip(self._latest_reference_resource_text)
                if not getattr(self, "_reference_cancel_pending", False):
                    self.run_state_label.setText(message)
                self.run_event_log.appendPlainText(f"#{event.sequence} {event.kind}: {message}")
                return
            likely_lower = event.payload.get("likely_convergence_iteration_lower")
            likely_upper = event.payload.get("likely_convergence_iteration_upper")
            likely_eta_lower = event.payload.get("eta_to_likely_convergence_lower_seconds")
            likely_eta_upper = event.payload.get("eta_to_likely_convergence_upper_seconds")
            if (
                likely_lower is not None
                and likely_upper is not None
                and likely_eta_lower is not None
                and likely_eta_upper is not None
            ):
                estimate = None if self._review is None else self._review.runtime_estimate
                if estimate is None:
                    convergence_text = (
                        "Estimated optimizer time remaining: "
                        f"{self._format_duration(float(likely_eta_lower))}–"
                        f"{self._format_duration(float(likely_eta_upper))} "
                        f"(likely stop around iterations {int(likely_lower)}–"
                        f"{int(likely_upper)}; later verification and PCA are not included)"
                    )
                else:
                    workflow_lower = float(likely_eta_lower) + estimate.postprocessing_lower_seconds
                    workflow_upper = float(likely_eta_upper) + estimate.postprocessing_upper_seconds
                    convergence_text = (
                        "Estimated complete-workflow time remaining: "
                        f"{self._format_duration(workflow_lower)}–"
                        f"{self._format_duration(workflow_upper)} "
                        f"(likely optimizer stop around iterations {int(likely_lower)}–"
                        f"{int(likely_upper)}, followed by output inventory, verification, "
                        "registration-QC preparation, and PCA; broad trend estimate)"
                    )
            else:
                convergence_text = (
                    "Estimated complete-workflow time remaining: not reliable yet; "
                    "DiffeoForge is still learning the convergence trend"
                )
            contention_text = (
                " · Resource contention detected; recent iterations are slower than "
                "the earlier baseline"
                if bool(event.payload.get("resource_contention_detected", False))
                else ""
            )
            message = (
                f"Iteration {iteration} of {maximum}; objective {objective:.6g}"
            )
            self.run_progress_bar.setRange(0, maximum)
            self.run_progress_bar.setValue(min(iteration, maximum))
            self.run_progress_bar.setFormat("%p% of iteration budget")
            self.run_stage_label.setText(
                "Optimize atlas"
            )
            self.run_optimizer_label.setText(
                f"Elapsed: {self._format_duration(elapsed)} · {rate_text}\n"
                f"To iteration limit: {eta_text} "
                f"(estimate, not a convergence forecast){contention_text}"
            )
            self.run_optimizer_label.setToolTip(
                f"{convergence_text}\n{self._latest_reference_resource_text}"
            )
            self.run_state_label.setText(message)
        else:
            message = str(event.payload["message"])
            self.run_state_label.setText(
                "Reference worker reported its terminal outcome; independent parent "
                "verification is running."
            )
        self.run_event_log.appendPlainText(f"#{event.sequence} {event.kind}: {message}")
        if getattr(self, "_reference_cancel_pending", False) and event.kind != "terminal":
            self.run_state_label.setText(
                "Cancellation requested — waiting for confirmed backend shutdown."
            )

    @Slot(object)
    def _atlas_succeeded(
        self,
        result: (
            DesktopWorkerControllerResult
            | DesktopRemoteAtlasResult
            | ReferenceExecutionControllerResult
        ),
    ) -> None:
        self._worker = None
        self.delete_remote_server_copy_button.hide()
        self.cancel_atlas_button.setEnabled(False)
        self.refresh_run_readiness_button.setEnabled(True)
        self.run_back_button.setEnabled(True)
        if isinstance(result, ReferenceExecutionControllerResult):
            self._reference_atlas_succeeded(result)
            return
        if isinstance(result, DesktopRemoteAtlasResult):
            self._remote_atlas_succeeded(result)
            return
        terminal = result.terminal_event
        if result.completed:
            notify(self, "Atlas finished", "The atlas and PCA are saved and verified.")
            self._run_result = result
            self.run_state_label.setObjectName("statusSuccess")
            self.run_state_label.setStyleSheet("")
            self.run_state_label.setText(
                "Atlas and PCA were published and independently verified by the parent. "
                "Optimizer convergence has not yet been reviewed."
            )
            self.run_result_label.setText(
                f"Destination: {self._wrappable_path(Path(terminal.payload['destination']))}\n"
                f"Subjects: {terminal.payload['subject_count']}\n"
                f"Manifest SHA-256: {terminal.payload['manifest_sha256']}\n"
                f"Result bundle: {terminal.payload['bundle_path']}\n"
                f"Process exit code: {result.exit_code}"
            )
            self.run_result_card.show()
            self.start_atlas_button.setEnabled(False)
        else:
            self.run_state_label.setObjectName("status")
            self.run_state_label.setStyleSheet("")
            notify(self, "Atlas cancelled", "The atlas worker has stopped.")
            self.run_state_label.setText(
                "Cancelled safely: no destination was published. This Modern run has no "
                "checkpoint and must be restarted if needed."
            )
            self.start_atlas_button.setEnabled(True)
        self._sync_ready_state()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
        elif result.completed:
            self._review_run_result()

    @Slot()
    def _delete_remote_server_copy(self) -> None:
        result = self._run_result
        if not isinstance(result, DesktopRemoteAtlasResult) or self._worker is not None:
            return
        token_text = self.remote_token_edit.text().strip()
        if not token_text:
            self.run_state_label.setObjectName("statusError")
            self.run_state_label.setStyleSheet("")
            self.run_state_label.setText(
                "Select the bearer-token file before deleting the terminal server copy."
            )
            return
        choice = QMessageBox.warning(
            self,
            "Delete remote atlas server copy?",
            "This permanently deletes the terminal request, server-side workflow state, "
            "events, and result archive for this job. The verified local session, request, "
            "and downloaded result remain unchanged.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        worker = _RemoteAtlasDeletionWorker(
            DesktopRemoteAtlasDeletionController(
                result.session_directory,
                token_file=Path(token_text),
            )
        )
        worker.signals.succeeded.connect(self._remote_server_copy_deleted)
        worker.signals.failed.connect(self._remote_server_copy_delete_failed)
        self._worker = worker
        self.delete_remote_server_copy_button.setText("Deleting server copy…")
        self.delete_remote_server_copy_button.setEnabled(False)
        self.run_state_label.setObjectName("status")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText(
            "Authenticated terminal-data deletion is running on the exact bound server."
        )
        self._sync_ready_state()
        self._thread_pool.start(worker)

    @Slot(object)
    def _remote_server_copy_deleted(
        self,
        result: DesktopRemoteAtlasDeletionResult,
    ) -> None:
        self._worker = None
        self.delete_remote_server_copy_button.setText("Server copy deleted")
        self.delete_remote_server_copy_button.setEnabled(False)
        self.run_state_label.setObjectName("statusSuccess")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText(
            f"Server copy deletion recorded at {result.deleted_at}. The verified local "
            "session, request, and downloaded result were retained."
        )
        self._sync_ready_state()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    @Slot(str)
    def _remote_server_copy_delete_failed(self, message: str) -> None:
        self._worker = None
        self.delete_remote_server_copy_button.setText("Delete server copy")
        self.delete_remote_server_copy_button.setEnabled(True)
        self.run_state_label.setObjectName("statusError")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText(
            f"Server copy deletion was not confirmed: {message} Local evidence was retained."
        )
        self._sync_ready_state()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    def _remote_atlas_succeeded(self, result: DesktopRemoteAtlasResult) -> None:
        if result.detached:
            notify(self, "Remote monitoring stopped", "Reconnect to check the remote atlas.")
            self._run_result = None
            self.run_state_label.setObjectName("status")
            self.run_state_label.setStyleSheet("")
            self.run_state_label.setText(
                "Local monitoring stopped. The remote job was not cancelled; reopen the "
                "persistent session to reconnect."
            )
        elif result.completed:
            state = verify_desktop_remote_atlas_session(result.session_directory)
            deleted_at = state["remote"].get("server_deleted_at")
            notify(self, "Remote atlas finished", "The atlas and PCA are downloaded and verified.")
            self._run_result = result
            self.run_state_label.setObjectName("statusSuccess")
            self.run_state_label.setStyleSheet("")
            self.run_state_label.setText(
                "Remote atlas and PCA were downloaded, request-bound, and independently "
                + (
                    f"verified. Server-copy deletion was recorded at {deleted_at}."
                    if deleted_at is not None
                    else "verified. The server copy remains until explicit deletion."
                )
            )
            self.run_result_label.setText(
                f"Destination: {self._wrappable_path(result.destination)}\n"
                f"Subjects: {state['request']['subjects']}\n"
                f"Workflow manifest SHA-256: "
                f"{state['result']['workflow_manifest_sha256']}\n"
                f"Remote job ID: {result.submission_id}\n"
                f"Persistent session: {self._wrappable_path(result.session_directory)}"
            )
            self.run_result_card.show()
            self.delete_remote_server_copy_button.setText(
                "Server copy deleted" if deleted_at is not None else "Delete server copy"
            )
            self.delete_remote_server_copy_button.setEnabled(deleted_at is None)
            self.delete_remote_server_copy_button.show()
            self.start_atlas_button.setEnabled(False)
        else:
            self._run_result = None
            self.run_state_label.setObjectName("status" if result.cancelled else "statusError")
            self.run_state_label.setStyleSheet("")
            notify(self, f"Remote atlas {result.status}", "Open the run for details.",
                   warning=not result.cancelled)
            error = None if result.remote_state is None else result.remote_state.get("error")
            detail = ""
            if isinstance(error, dict):
                detail = f" Server message: {error.get('message', 'unspecified failure')}"
            self.run_state_label.setText(
                f"Remote job ended as {result.status}.{detail} The persistent session "
                "was preserved; clear its field only when deliberately starting a new job."
            )
            self.start_atlas_button.setEnabled(True)
        self._sync_ready_state()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
        elif result.completed:
            self._review_run_result()

    def _reference_atlas_succeeded(
        self,
        result: ReferenceExecutionControllerResult,
    ) -> None:
        terminal = result.terminal_event
        self.review_early_atlas_button.hide()
        outcome = result.outcome
        destination_exists = bool(terminal.payload["destination_exists"])
        if destination_exists:
            self._run_result = result
            result_hash = terminal.payload["result_sha256"] or "not created"
            self.run_result_label.setText(
                f"Destination: "
                f"{self._wrappable_path(Path(terminal.payload['destination']))}\n"
                f"Outcome: {outcome}\n"
                f"Result SHA-256: {result_hash}\n"
                f"Process exit code: {result.exit_code}\n"
                f"Worker message: {terminal.payload['message']}"
            )
            self.run_result_card.show()
        else:
            self._run_result = None
            self.run_result_card.hide()

        if result.completed:
            notify(self, "Atlas finished", "The atlas is saved and verified. Preparing results.")
            self.run_stage_label.setText("Atlas saved")
            self.run_state_label.setObjectName("statusSuccess")
            self.run_state_label.setText(
                "Deformetrica completed and the result was independently verified. "
                "Its momenta will now be imported into a source-bound deformation-kernel "
                "PCA snapshot."
            )
            if self.run_progress_bar.maximum() == 0:
                self.run_progress_bar.setRange(0, 1)
                self.run_progress_bar.setFormat("Atlas saved")
            self.run_progress_bar.setValue(self.run_progress_bar.maximum())
        elif result.interrupted:
            from diffeoforge.reference_atlas_handoff import EARLY_CHECK, is_initial_fit_review

            destination = Path(terminal.payload["destination"])
            early = (destination / "output" / EARLY_CHECK).is_file()
            initial = early and is_initial_fit_review(destination)
            if early:
                notify(self, "Atlas review needed",
                       "Review the flagged starting fits." if initial else
                       "Open the early atlas check to decide how to continue.")
            else:
                notify(self, "Atlas interrupted", "Open the run to inspect its saved state.")
            self.review_early_atlas_button.setText(
                "Review flagged starting fits…" if initial else "Review early atlas check"
            )
            self.review_early_atlas_button.setVisible(early)
            self.run_stage_label.setText("Awaiting visual review" if early else "Atlas stopped")
            self.run_state_label.setObjectName("status")
            self.run_state_label.setText(
                "Joint fitting has not started. Review the flagged starting fits before continuing."
                if initial else
                "Optional early atlas check ready. Review now or continue from the saved "
                "checkpoint without the optional check. The full mesh export has not started."
                if early else
                "Deformetrica was interrupted safely. Terminal evidence and any checkpoint "
                "reported by the run were preserved and independently verified."
            )
            self.run_optimizer_label.setText(
                "Execution stopped; the previous live activity timer is no longer running. "
                "The saved checkpoint is ready for explicit continuation."
            )
        elif outcome == "prepared_not_executed":
            notify(self, "Atlas start cancelled", "Preparation was saved.")
            self.run_state_label.setObjectName("status")
            self.run_state_label.setText(
                "Cancelled after immutable preparation. Deformetrica was not started; the "
                "prepared run directory was verified and preserved."
            )
        else:
            self.run_state_label.setObjectName("status")
            notify(self, "Atlas start cancelled", "The launch was cancelled before preparation.")
            self.run_state_label.setText(
                "Cancelled before preparation. No run directory was created or modified."
            )
        self.run_state_label.setStyleSheet("")
        if self.run_progress_bar.maximum() == 0:
            self.run_progress_bar.setRange(0, 1)
            self.run_progress_bar.setValue(0)
            self.run_progress_bar.setFormat("Stopped")
        self._reference_run_request = None
        self._refresh_convergence_advice(
            Path(terminal.payload["destination"])
            if result.completed or result.interrupted else None
        )
        self._sync_ready_state()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
        elif result.completed:
            self._review_run_result()

    @Slot(str)
    def _atlas_failed(self, message: str) -> None:
        notify(self, "Atlas needs attention", "Open the run to inspect the failure.", warning=True)
        remote = isinstance(self._worker, _RemoteAtlasWorker)
        reference = (
            self._reference_run_request if isinstance(self._worker, _ReferenceAtlasWorker) else None
        )
        self._worker = None
        self.cancel_atlas_button.setEnabled(False)
        self.refresh_run_readiness_button.setEnabled(True)
        self.run_back_button.setEnabled(True)
        self.run_state_label.setObjectName("statusError")
        self.run_state_label.setStyleSheet("")
        suffix = (
            " The persistent remote session was preserved for inspection or reconnection."
            if remote
            else ""
        )
        self.run_state_label.setText(f"Atlas run failed or was rejected: {message}{suffix}")
        if reference is not None and self.run_progress_bar.maximum() == 0:
            self.run_progress_bar.setRange(0, 1)
            self.run_progress_bar.setValue(0)
            self.run_progress_bar.setFormat("Atlas failed")
        self.run_event_log.appendPlainText(f"Parent: error: {message}")
        if reference is not None and (reference.destination / "result.json").is_file():
            self._refresh_convergence_advice(reference.destination)
        self.start_atlas_button.setEnabled(True)
        self._sync_ready_state()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    @Slot()
    def _review_run_result(self) -> None:
        if (
            not isinstance(
                self._run_result,
                (
                    DesktopWorkerControllerResult,
                    DesktopRemoteAtlasResult,
                    ReferenceExecutionControllerResult,
                ),
            )
            or not self._run_result.completed
            or self._worker is not None
        ):
            return
        destination = (
            self._run_result.destination
            if isinstance(self._run_result, DesktopRemoteAtlasResult)
            else Path(self._run_result.terminal_event.payload["destination"])
        )
        reference = isinstance(self._run_result, ReferenceExecutionControllerResult)
        worker = _ResultReviewWorker(destination, reference=reference)
        worker.signals.succeeded.connect(self._result_review_succeeded)
        worker.signals.failed.connect(self._result_review_failed)
        self._worker = worker
        self.run_back_button.setEnabled(False)
        self.run_state_label.setObjectName("status")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText(
            "Importing results · verifying reconstructions"
            if reference
            else "Workflow, bundle, inventory, mesh QC, and static SVGs are being "
            "fully reverified before the results view is enabled."
        )
        self._dispatch_result_review(worker, self._result_review_failed)

    @Slot(object)
    def _result_review_succeeded(self, review: ModernResultReview) -> None:
        self._worker = None
        save_library_preference(opened=review.run_directory)
        identity = review.run_directory, review.bundle_manifest_sha256
        if identity not in self._visualization_media_by_run:
            self.visualization_panel.clear()
            previews = self.reference_pca_sd_previews.layout()
            while previews.count():
                previews.takeAt(0).widget().deleteLater()
            self.reference_pca_sd_previews.setProperty("media", None)
        self._result_review = review
        if (review.engine_route == "deformetrica_reference"
                and not review.pca_pending and not review.pca_excluded_subjects):
            self.method_results_panel.load_saved(review)
        else:
            self.method_results_panel.clear()
        self._refresh_convergence_advice(
            review.run_directory if review.engine_route == "deformetrica_reference" else None
        )
        method_label = review.pca_method_label
        self.result_pca_short_help.setText(shape_method_description(review.pca_method_id))
        self.result_pca_title.setText(method_label)
        self.result_pca_plots_title.setText(f"{method_label} plots")
        self.result_pca_scree_title.setText(f"{method_label}: explained variance")
        self.result_pc1_pc2_title.setText(f"{method_label}: PC1 vs PC2")
        self.result_pc2_pc3_title.setText(f"{method_label}: PC2 vs PC3")
        self.result_pca_method_disclosure.content_widget.setText(
            f"Active verified method: {method_label} (ID: {review.pca_method_id}). "
            + (
                (
                    'PCA uses the fitted LDDMM tangent metric. Axis shapes use geodesic '
                    'shooting. This is a tangent approximation; methods and citations are in '
                    'the report.'
                )
                if review.pca_method_id == "lddmm_deformation_kernel_pca"
                else (
                    "This is linear PCA of flattened Cartesian initial momenta. It does not "
                    "apply a nonlinear RBF kernel."
                )
            )
        )
        draft_warning: str | None = None
        self._registration_visual_inspections = {}
        self._loaded_qc_subject = None
        try:
            self._registration_qc_decisions = load_registration_qc_draft(review)
            self._registration_visual_inspections = load_visual_inspections(review)
            legacy_passes = {
                name
                for name, decision in self._registration_qc_decisions.items()
                if decision == "pass" and name not in self._registration_visual_inspections
            }
            if legacy_passes:
                self._registration_qc_decisions = {
                    name: decision
                    for name, decision in self._registration_qc_decisions.items()
                    if name not in legacy_passes
                }
                draft_warning = (
                    "Older plausible decisions without visual acknowledgements were not "
                    "counted as approvals. Only flagged cases require fresh inspection."
                )
        except ModernResultReviewError as error:
            self._registration_qc_decisions = {}
            draft_warning = str(error)
        self._populate_review_rows(self.result_overview_layout, review.overview)
        self._populate_review_rows(self.result_optimization_layout, review.optimization)
        self._populate_review_rows(self.result_pca_layout, review.pca)
        self._populate_review_rows(self.result_quality_layout, review.quality)
        if review.engine_route == "deformetrica_reference":
            self.result_optimizer_convergence_hint.setText(
                "The upper panel shows Deformetrica's logged objective and attachment; the "
                "lower panel shows its regularity term. The final accepted step that triggers "
                "Deformetrica 4.3's tolerance test is not printed in the terminal history."
            )
        else:
            self.result_optimizer_convergence_hint.setText(
                "The upper panel shows committed objective components; the lower panel shows "
                "block-gradient norms against the configured tolerance. A completed curve is "
                "not automatically a converged curve."
            )
        try:
            self._load_verified_optimizer_plot(review)
            self._load_verified_pca_plots(review)
        except ModernResultReviewError as error:
            self._result_review_failed(f"Verified result plots could not be displayed: {error}")
            return
        self._populate_atlas_viewer(review)
        self.result_boundary_label.setText(
            "Numerical convergence and anatomical approval are separate."
        )
        self.result_boundary_label.setToolTip("\n".join(review.scientific_boundaries))
        run_label = (
            "Deformetrica run" if review.engine_route == "deformetrica_reference" else "Workflow"
        )
        self.result_summary_label.setText(
            f"Project: {review.project_name}\n"
            f"Created: {review.created_at}\n"
            f"{run_label}: {self._wrappable_path(review.run_directory)}\n"
            f"Run/Workflow manifest SHA-256: {review.workflow_manifest_sha256}\n"
            f"Bundle-Manifest SHA-256: {review.bundle_manifest_sha256}"
        )
        if review.optimizer_max_cycles is None:
            self.result_completion_label.setObjectName("statusWarning")
            self.result_completion_label.setStyleSheet("")
            self.result_completion_label.setText("Joint fitting had no iteration limit.")
        elif review.optimizer_converged is True:
            self.result_completion_label.setObjectName("statusSuccess")
            self.result_completion_label.setStyleSheet("")
            self.result_completion_label.setText(
                "Workflow complete and independently verified. The optimizer converged "
                f"({review.optimizer_termination_reason}; "
                f"{review.optimizer_cycles_completed} cycles). This still does not establish "
                "scientific validity."
            )
        elif review.optimizer_converged is False:
            self.result_completion_label.setObjectName("statusWarning")
            self.result_completion_label.setStyleSheet("")
            self.result_completion_label.setText(
                "Workflow complete and independently verified, but the optimizer did not "
                f"converge (termination: {review.optimizer_termination_reason}; "
                f"{review.optimizer_cycles_completed} of {review.optimizer_max_cycles} cycles). "
                "Inspect the convergence plot before selecting a longer convergence attempt. "
                "Treat this as a technical pilot result, not a converged scientific atlas."
            )
        elif (
            review.engine_route == "deformetrica_reference"
            and review.optimizer_termination_reason == "tolerance_threshold"
        ):
            self.result_completion_label.setObjectName("statusSuccess")
            self.result_completion_label.setStyleSheet("")
            duration = (
                self._format_result_duration(review.execution_duration_seconds)
                if review.execution_duration_seconds is not None
                else "an unreported duration"
            )
            self.result_completion_label.setText(
                f"Deformetrica completed in {duration} and reported that its configured "
                "numerical tolerance criterion was met. "
                f"{review.optimizer_cycles_completed} was the last visible logged iteration "
                f"of maximum {review.optimizer_max_cycles}; Deformetrica 4.3 does not print "
                "the final accepted step that triggers this test. This is technical "
                "convergence by the configured stopping rule, not proof of adequate "
                "registration or scientific validity."
            )
        else:
            self.result_completion_label.setObjectName("statusWarning")
            self.result_completion_label.setStyleSheet("")
            duration = (
                self._format_result_duration(review.execution_duration_seconds)
                if review.execution_duration_seconds is not None
                else "an unreported duration"
            )
            stop = review.optimizer_termination_reason.replace("_", " ")
            self.result_completion_label.setText(
                f"Deformetrica completed in {duration}; {review.optimizer_cycles_completed} "
                f"was the last logged iteration of maximum {review.optimizer_max_cycles}. "
                f"Reported stop signal: {stop}. This is independently verified execution "
                "evidence, not proof of adequate registration or scientific convergence."
            )
        self.result_completion_label.setToolTip(self.result_completion_label.text())
        stop = review.optimizer_termination_reason.replace("_", " ")
        logged = getattr(review, "optimizer_last_logged_iteration", None)
        state = f"last logged iteration {review.optimizer_cycles_completed}"
        if logged is not None:
            state = f"accepted iteration {review.optimizer_cycles_completed}"
            stop = {
                "morphospace_stable": "Morphospace thresholds met",
                "native_tolerance": "Native tolerance met",
                "iteration_limit": "Iteration limit reached",
                "line_search_exhausted": "Line search exhausted",
            }.get(review.optimizer_termination_reason, stop.capitalize())
            self.result_completion_label.setObjectName(
                "statusSuccess" if review.optimizer_termination_reason in {
                    "morphospace_stable", "native_tolerance",
                } else "statusWarning"
            )
            self.result_completion_label.setStyleSheet("")
            self.result_completion_label.setToolTip(
                f"{stop} at accepted iteration {review.optimizer_cycles_completed}. "
                f"The last printed iteration was {logged}. "
                "Review the final reconstructions for anatomical plausibility."
            )
        elif review.optimizer_converged is False:
            stop = f"Optimizer did not converge ({stop})"
        elif review.optimizer_converged is True:
            stop = f"Converged ({stop})"
        elif review.optimizer_termination_reason == "tolerance_threshold":
            stop = "Native tolerance met"
        else:
            stop += "; convergence not established"
        unit = "iteration" if review.engine_route == "deformetrica_reference" else "cycle"
        if logged is None:
            state = f"last logged {unit} {review.optimizer_cycles_completed}"
        duration = (
            " · " + self._format_result_duration(review.execution_duration_seconds)
            if review.execution_duration_seconds is not None else ""
        )
        budget = (" · no iteration limit" if review.optimizer_max_cycles is None
                  else f" / {review.optimizer_max_cycles}")
        self.result_completion_label.setText(
            f"Stop: {stop} · {state}{budget}{duration}. Review atlas fit next."
        )
        self._populate_result_artifacts(review)
        self.open_validation_lab_button.setEnabled(review.engine_route == "deformetrica_reference")
        self.create_scientific_report_button.setEnabled(True)
        self.create_publication_bundle_button.setEnabled(True)
        self.create_pca_metadata_button.setEnabled(True)
        self.compare_atlas_groups_button.setEnabled(True)
        self.scientific_report_status_label.setObjectName("status")
        self.scientific_report_status_label.setStyleSheet("")
        self.scientific_report_status_label.setText(

                'Ready to save the report beside this run. Missing scientific evidence remains '
                'unassessed.'

        )
        self.publication_status_label.setObjectName("status")
        self.publication_status_label.setStyleSheet("")
        self.publication_status_label.setText(
            'Ready to export verified artifacts and a scientific report beside this run.'
        )
        self.pca_metadata_status_label.setObjectName("status")
        self.pca_metadata_status_label.setStyleSheet("")
        self.pca_metadata_status_label.setText(
            "Ready for an exact-ID CSV join. Metadata will be applied after PCA only."
        )
        reference_result = (review.engine_route == "deformetrica_reference"
                            and not review.pca_pending and not review.pca_excluded_subjects)
        self._shape_space_comparison_result = None
        self.open_shape_space_pdf_button.hide()
        self.open_shape_space_html_button.hide()
        self.shape_space_comparison_details.clear()
        self.shape_space_comparison_disclosure.hide()
        self.shape_space_comparison_card.setVisible(reference_result)
        self.create_shape_space_comparison_button.setEnabled(reference_result)
        if reference_result:
            comparison = review.run_directory / DEFAULT_COMPARISON_DIRECTORY
            self.create_shape_space_comparison_button.setText(
                "Configure or open method comparison…"
                if comparison.exists()
                else "Choose shape-space methods…"
            )
            self.shape_space_comparison_status_label.setObjectName("status")
            self.shape_space_comparison_status_label.setStyleSheet("")
            self.shape_space_comparison_status_label.setText(
                'Saved method selections are available below.'
                if comparison.exists()
                else (
                    'Choose methods to calculate and display below.'
                )
            )
        self._sync_reference_pca_deformation_action(review)
        self.result_status_label.setObjectName("statusSuccess")
        self.result_status_label.setStyleSheet("")
        self.result_status_label.setText(
            'Results loaded.'
            + (
                f" Existing registration-QC autosave was ignored: {draft_warning}"
                if draft_warning is not None
                else ""
            )
        )
        self.run_back_button.setEnabled(True)
        self._update_registration_qc_summary()
        self._set_result_controls_enabled(True)
        self._sync_ready_state()
        released = self._registration_results_released()
        step = 5 if released else 4
        notify(self, "Results ready" if released else "Visual review needed",
               "Open the verified results." if released else
               "The specimen fits are ready. Open Visual quality review to record your decisions.")
        self.run_stage_label.setText("Atlas ready" if released else "Awaiting visual review")
        self.run_state_label.setText(
            "Atlas results are available."
            if released else "Check the flagged specimen fits in Visual quality review."
        )
        if getattr(self, "_pca_media_finalizing", False) and self._active_step in (5, 6):
            step = self._active_step
        self._pca_media_finalizing = False
        self._set_active_step(step)
        self.page_stack.setCurrentIndex(step)
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    @Slot(str)
    def _completed_result_review_failed(self, message: str) -> None:
        notify(self, "Result review needs attention", "Open the results for details.", warning=True)
        self._worker = None
        self._result_review = None
        self.open_validation_lab_button.setEnabled(False)
        self.create_scientific_report_button.setEnabled(False)
        self.create_publication_bundle_button.setEnabled(False)
        self.create_pca_metadata_button.setEnabled(False)
        self.compare_atlas_groups_button.setEnabled(False)
        self.create_shape_space_comparison_button.setEnabled(False)
        self._shape_space_comparison_result = None
        self.open_shape_space_pdf_button.hide()
        self.open_shape_space_html_button.hide()
        self.shape_space_comparison_card.hide()
        self._sync_reference_pca_deformation_action(None)
        visible_message = (
            f"Completed run could not be opened because full verification failed: {message}"
        )
        for label in (self.status_label, self.data_status_label):
            label.setObjectName("statusError")
            label.setStyleSheet("")
            label.setText(visible_message)
        self._sync_ready_state()
        self.data_status_label.setObjectName("statusError")
        self.data_status_label.setStyleSheet("")
        self.data_status_label.setText(visible_message)

    def _populate_atlas_viewer(self, review: ModernResultReview) -> None:
        vtk_artifacts = tuple(artifact for artifact in review.artifacts if artifact.kind == "vtk")
        summary_count = sum(
            1
            for artifact in vtk_artifacts
            if not artifact.key.startswith(("subject-original-", "subject-reconstruction-"))
        )
        specimen_count = (
            len(review.registration_qc)
            if review.registration_qc
            else sum(
                1
                for artifact in vtk_artifacts
                if artifact.key.startswith("subject-reconstruction-")
            )
        )
        self.result_atlas_mesh_group_combo.blockSignals(True)
        self.result_atlas_mesh_group_combo.clear()
        if summary_count and self._registration_results_released():
            self.result_atlas_mesh_group_combo.addItem(
                f"Template & PCA end forms ({summary_count})",
                "summary",
            )
        if review.registration_qc:
            required = required_registration_inspections(review, self._registration_qc_decisions)
            self.result_atlas_mesh_group_combo.addItem(
                f"Required review ({len(required)})", "flagged"
            )
        if specimen_count:
            self.result_atlas_mesh_group_combo.addItem(
                f"All {specimen_count} specimens (optional)",
                "specimens",
            )
            if (review.engine_route == "deformetrica_reference"
                    and self._registration_results_released()):
                self.result_atlas_mesh_group_combo.setCurrentIndex(
                    self.result_atlas_mesh_group_combo.findData("specimens")
                )
        self.result_atlas_mesh_group_combo.blockSignals(False)
        self.result_atlas_mesh_group_combo.setEnabled(
            self.result_atlas_mesh_group_combo.count() > 1
        )
        self.result_atlas_mesh_search_edit.clear()
        self._populate_selected_atlas_mesh_group()

    @Slot()
    def _populate_selected_atlas_mesh_group(self, _unused: object = None) -> None:
        review = self._result_review
        if review is None:
            return
        group = self.result_atlas_mesh_group_combo.currentData()
        is_specimen_group = group in {"specimens", "flagged"}
        self.result_atlas_mesh_search_label.setVisible(is_specimen_group)
        self.result_atlas_mesh_search_edit.setVisible(is_specimen_group)
        self.result_qc_export_button.setVisible(is_specimen_group and bool(review.registration_qc))
        self.result_qc_finalize_button.setVisible(bool(review.registration_qc))
        self.result_qc_summary_label.setVisible(is_specimen_group and bool(review.registration_qc))
        self.result_qc_last_action_label.setVisible(
            is_specimen_group
            and bool(review.registration_qc)
            and bool(self._registration_qc_decisions)
        )
        self._update_registration_qc_summary()
        current_key = self.result_atlas_mesh_combo.currentData()
        entries: list[tuple[str, str]] = []
        if is_specimen_group and review.registration_qc:
            required = required_registration_inspections(review, self._registration_qc_decisions)
            for item in review.registration_qc:
                if group == "flagged" and item.subject_name not in required:
                    continue
                decision = self._registration_qc_decisions.get(
                    item.subject_name,
                    "unreviewed",
                )
                entries.append(
                    (
                        (f"#{item.rank} · {item.subject_name} · {decision}"),
                        f"registration-qc:{item.subject_name}",
                    )
                )
        else:
            artifacts = tuple(
                artifact
                for artifact in review.artifacts
                if artifact.kind == "vtk"
                and (
                    artifact.key.startswith("subject-reconstruction-")
                    if is_specimen_group
                    else not artifact.key.startswith(
                        ("subject-original-", "subject-reconstruction-")
                    )
                )
            )
            artifacts = tuple(
                sorted(
                    artifacts,
                    key=lambda artifact: (
                        0 if artifact.key.startswith("estimated-template") else 1,
                        0 if artifact.key == "pca-mean-shape" else 1,
                        artifact.label.casefold(),
                    ),
                )
            )
            entries.extend((artifact.label, artifact.key) for artifact in artifacts)

        self._result_atlas_mesh_total = len(entries)
        query = (
            self.result_atlas_mesh_search_edit.text().strip().casefold()
            if is_specimen_group
            else ""
        )
        if query:
            entries = [entry for entry in entries if query in entry[0].casefold()]
        self._result_atlas_mesh_filtered = len(entries)

        self.result_atlas_mesh_combo.blockSignals(True)
        self.result_atlas_mesh_combo.clear()
        for label, key in entries:
            self.result_atlas_mesh_combo.addItem(label, key)
        selected_index = next(
            (
                index
                for index in range(self.result_atlas_mesh_combo.count())
                if self.result_atlas_mesh_combo.itemData(index) == current_key
            ),
            0,
        )
        if entries:
            self.result_atlas_mesh_combo.setCurrentIndex(selected_index)
        self.result_atlas_mesh_combo.blockSignals(False)
        if self.result_atlas_mesh_combo.count() == 0:
            self._result_mesh_loader.cancel()
            self._loaded_qc_subject = None
            self.result_qc_inspected_check.setChecked(False)
            self._sync_visual_decision_controls()
            self.result_atlas_canvas.set_model(None)
            self.result_registration_qc_canvas.clear()
            self.result_atlas_canvas.hide()
            self.result_registration_qc_canvas.hide()
            self.result_qc_inspected_check.hide()
            for button in (
                self.result_qc_pass_button,
                self.result_qc_uncertain_button,
                self.result_qc_fail_button,
            ):
                button.hide()
            self.result_atlas_mesh_combo.setEnabled(False)
            self._update_atlas_mesh_counter()
            self.result_atlas_status_label.setObjectName("statusWarning")
            self.result_atlas_status_label.setStyleSheet("")
            self.result_atlas_status_label.setText(
                "No specimen mesh matches the current search."
                if query
                else (
                    "No flagged cases require review. You may inspect All specimens (optional), "
                    "or explicitly release results. No specimen has been visually "
                    "approved automatically."
                    if group == "flagged"
                    else "No verified VTK mesh is available in this result section."
                )
            )
            return
        self.result_atlas_mesh_combo.setEnabled(True)
        self._load_selected_atlas_mesh(selected_index)

    def _open_atlas_retention(self) -> None:
        from functools import partial

        from diffeoforge.anatomy_retention import prepare_atlas_retention
        from diffeoforge.desktop.anatomy_retention_dialog import open_retention

        review = self._result_review
        target = self._loaded_qc_subject
        if review and target in review.anatomy_retention_targets:
            open_retention(
                self, target, partial(prepare_atlas_retention, review.run_directory, target)
            )

    def _update_atlas_mesh_counter(self) -> None:
        current = self.result_atlas_mesh_combo.currentIndex() + 1
        if self._result_atlas_mesh_filtered == 0:
            current = 0
        if self._result_atlas_mesh_filtered < self._result_atlas_mesh_total:
            text = (
                f"{current} of {self._result_atlas_mesh_filtered} matches · "
                f"{self._result_atlas_mesh_total} total"
            )
        else:
            text = f"{current} of {self._result_atlas_mesh_total}"
        self.result_atlas_mesh_counter_label.setText(text)
        specimens = self.result_atlas_mesh_group_combo.currentData() in {"specimens", "flagged"}
        self.result_next_specimen_button.setVisible(specimens)
        self.result_next_specimen_button.setEnabled(
            specimens and 0 < current < self.result_atlas_mesh_combo.count()
        )

    @Slot()
    def _show_next_registration_specimen(self) -> None:
        if self.result_atlas_mesh_group_combo.currentData() not in {"specimens", "flagged"}:
            return
        index = self.result_atlas_mesh_combo.currentIndex()
        if 0 <= index < self.result_atlas_mesh_combo.count() - 1:
            self.result_atlas_mesh_combo.setCurrentIndex(index + 1)

    @Slot(int)
    def _load_selected_atlas_mesh(self, _index: int) -> None:
        self._loaded_qc_subject = None
        self.result_qc_inspected_check.setChecked(False)
        self._sync_visual_decision_controls()
        self.result_atlas_mesh_combo.setToolTip(self.result_atlas_mesh_combo.currentText())
        self._update_atlas_mesh_counter()
        self._result_mesh_loader.cancel()
        self.result_atlas_canvas.set_model(None)
        self.result_registration_qc_canvas.clear()
        self.result_atlas_canvas.hide()
        self.result_registration_qc_canvas.hide()
        review = self._result_review
        key = self.result_atlas_mesh_combo.currentData()
        if review is None or not isinstance(key, str):
            return
        if not key.startswith("registration-qc:") and not self._registration_results_released():
            self.result_atlas_status_label.setText(
                "Atlas and PCA forms remain locked until Step 5 visual approval."
            )
            return
        self.result_atlas_status_label.setObjectName("status")
        self.result_atlas_status_label.setStyleSheet("")
        self.result_atlas_status_label.setText(
            "Verifying and loading full-resolution meshes in background… "
            "You can change the selection; only the latest case will be displayed."
        )
        self._result_mesh_loader.request(review, key)

    @Slot(object, str, str)
    def _atlas_mesh_load_failed(self, review: ModernResultReview, key: str, error: str) -> None:
        if review is not self._result_review or key != self.result_atlas_mesh_combo.currentData():
            return
        self._loaded_qc_subject = None
        self.result_atlas_canvas.hide()
        self.result_registration_qc_canvas.clear()
        self.result_registration_qc_canvas.hide()
        self._sync_visual_decision_controls()
        self.result_atlas_status_label.setObjectName("statusError")
        self.result_atlas_status_label.setStyleSheet("")
        self.result_atlas_status_label.setText(
            f"Internal mesh viewer locked because verification or loading failed: {error}"
        )

    @Slot(object, str, object)
    def _atlas_mesh_loaded(self, review: ModernResultReview, key: str, models: tuple) -> None:
        if review is not self._result_review or key != self.result_atlas_mesh_combo.currentData():
            return
        if key.startswith("registration-qc:"):
            subject_name = key.split(":", 1)[1]
            item = review.registration_qc_item(subject_name)
            try:
                self.result_registration_qc_canvas.set_models(*models)
            except (TypeError, ValueError) as error:
                self._atlas_mesh_load_failed(review, key, str(error))
                return
            self.result_atlas_canvas.hide()
            preset = self.result_atlas_view_combo.currentData()
            if isinstance(preset, str):
                self.result_registration_qc_canvas.set_view_preset(preset)
            self.result_registration_qc_canvas.show()
            self._loaded_qc_subject = subject_name
            self.result_qc_inspected_check.show()
            self.result_show_original_check.setChecked(True)
            self.result_show_reconstruction_check.setChecked(True)
            self.result_registration_qc_canvas.set_show_original(True)
            self.result_registration_qc_canvas.set_show_reconstruction(True)
            self._sync_visual_decision_controls()
            self.result_show_original_check.show()
            self.result_show_reconstruction_check.show()
            self.result_qc_pass_button.show()
            self.result_qc_uncertain_button.show()
            self.result_qc_fail_button.show()
            decision = self._registration_qc_decisions.get(subject_name, "unreviewed")
            if decision == "fail":
                decision_style = "statusError"
            elif decision in {"unreviewed", "uncertain"}:
                decision_style = "statusWarning"
            else:
                decision_style = "statusSuccess"
            self.result_atlas_status_label.setObjectName(decision_style)
            self.result_atlas_status_label.setStyleSheet("")
            reason = required_registration_inspections(
                self._result_review, self._registration_qc_decisions
            ).get(
                subject_name,
                f"Not flagged: {self._result_review.registration_qc_metric_label} "
                f"{item.residual_p95:.6g}. Visual inspection is optional.",
            )
            self.result_atlas_status_label.setText(
                f"{item.subject_name}\nDecision: {decision}.\nReview reason: {reason}\n"
                "Orange = original in atlas coordinates; blue = reconstruction."
            )
            return
        if not self._registration_results_released():
            return
        artifact = review.artifact(key)
        model = models[0]
        self.result_atlas_canvas.set_model(model)
        self.result_registration_qc_canvas.hide()
        self.result_qc_inspected_check.hide()
        self.result_show_original_check.hide()
        self.result_show_reconstruction_check.hide()
        self.result_qc_pass_button.hide()
        self.result_qc_uncertain_button.hide()
        self.result_qc_fail_button.hide()
        preset = self.result_atlas_view_combo.currentData()
        if isinstance(preset, str):
            self.result_atlas_canvas.set_view_preset(preset)
        else:
            self.result_atlas_canvas.reset_view()
        self.result_atlas_canvas.show()
        self.result_atlas_status_label.setObjectName("statusSuccess")
        self.result_atlas_status_label.setStyleSheet("")
        self.result_atlas_status_label.setText(
            f"Verified and loaded internally: {artifact.label} | "
            f"{model.point_count} points | {model.triangle_count} triangles | "
            f"SHA-256 {artifact.sha256}"
        )

    @Slot(int)
    def _set_atlas_view_preset(self, _index: int) -> None:
        preset = self.result_atlas_view_combo.currentData()
        if isinstance(preset, str):
            self.result_atlas_canvas.set_view_preset(preset)
            self.result_registration_qc_canvas.set_view_preset(preset)

    @Slot()
    def _reset_atlas_view(self) -> None:
        self.result_atlas_view_combo.setCurrentIndex(0)
        self.result_atlas_canvas.reset_view()
        self.result_registration_qc_canvas.reset_view()

    @Slot(bool)
    def _set_registration_qc_original_visible(self, visible: bool) -> None:
        self.result_registration_qc_canvas.set_show_original(visible)

    @Slot(bool)
    def _set_registration_qc_reconstruction_visible(self, visible: bool) -> None:
        self.result_registration_qc_canvas.set_show_reconstruction(visible)

    @Slot(str)
    def _record_registration_qc_decision(self, decision: str) -> None:
        key = self.result_atlas_mesh_combo.currentData()
        if not isinstance(key, str) or not key.startswith("registration-qc:"):
            return
        subject_name = key.split(":", 1)[1]
        if (
            self._worker is not None
            or self._result_review is None
            or self._loaded_qc_subject != subject_name
            or not self.result_registration_qc_canvas.full_resolution_ready
            or not self.result_qc_inspected_check.isChecked()
        ):
            return
        proposed_decisions = dict(self._registration_qc_decisions)
        proposed_decisions[subject_name] = decision
        proposed_inspections = dict(self._registration_visual_inspections)
        proposed_inspections[subject_name] = inspection_binding(self._result_review, subject_name)
        if self._result_review is not None:
            try:
                selected_item = self._result_review.registration_qc_item(subject_name)
                for artifact_key in (
                    selected_item.original_artifact_key,
                    selected_item.reconstruction_artifact_key,
                ):
                    verify_result_artifact(self._result_review, artifact_key)
                save_registration_qc_draft(
                    self._result_review,
                    proposed_decisions,
                    visual_inspections=proposed_inspections,
                )
            except (ModernResultReviewError, OSError, TypeError, ValueError) as error:
                self.result_qc_last_action_label.show()
                self.result_qc_last_action_label.setObjectName("statusWarning")
                self.result_qc_last_action_label.setStyleSheet("")
                self.result_qc_last_action_label.setText(
                    f"Could not save {subject_name} = {decision}. Nothing changed and "
                    f"the review did not advance: {error}"
                )
                self.result_atlas_status_label.setObjectName("statusWarning")
                self.result_atlas_status_label.setStyleSheet("")
                self.result_atlas_status_label.setText(
                    "QC decision was not saved. The same specimen remains open; fix the "
                    "reported storage problem and try again."
                )
                return
        self._registration_qc_decisions = proposed_decisions
        self._registration_visual_inspections = proposed_inspections
        index = self.result_atlas_mesh_combo.currentIndex()
        item = (
            self._result_review.registration_qc_item(subject_name) if self._result_review else None
        )
        if item is not None:
            self.result_atlas_mesh_combo.setItemText(
                index,
                (f"#{item.rank} · {item.subject_name} · {decision}"),
            )
        self._update_registration_qc_summary()
        self._set_result_controls_enabled(True)
        self._sync_navigation_state()
        self._sync_run_primary_action()
        reviewed_count = len(self._registration_qc_decisions)
        self.result_qc_last_action_label.show()
        self.result_qc_last_action_label.setObjectName("statusSuccess")
        self.result_qc_last_action_label.setStyleSheet("")
        self.result_qc_last_action_label.setText(
            f"Saved immediately: {subject_name} = {decision} "
            f"({reviewed_count} of {len(self._result_review.registration_qc)} reviewed)."
        )

        qc_items = self._result_review.registration_qc if self._result_review else ()
        required = required_registration_inspections(
            self._result_review, self._registration_qc_decisions
        )
        required_only = self.result_atlas_mesh_group_combo.currentData() == "flagged"
        subject_order = [
            item.subject_name
            for item in qc_items
            if (
                not required_only
                or item.subject_name in required
                or item.subject_name == subject_name
            )
        ]
        current_position = subject_order.index(subject_name)
        unreviewed_subjects = [
            candidate
            for candidate in subject_order[current_position + 1 :]
            if candidate not in self._registration_visual_inspections
        ]
        wrapped = False
        if not unreviewed_subjects:
            unreviewed_subjects = [
                candidate
                for candidate in subject_order[:current_position]
                if candidate not in self._registration_visual_inspections
            ]
            wrapped = bool(unreviewed_subjects)
        next_subject = unreviewed_subjects[0] if unreviewed_subjects else None
        if next_subject is not None:
            next_key = f"registration-qc:{next_subject}"
            next_index = self.result_atlas_mesh_combo.findData(next_key)
            if next_index < 0 and self.result_atlas_mesh_search_edit.text():
                self.result_atlas_mesh_search_edit.clear()
                next_index = self.result_atlas_mesh_combo.findData(next_key)
            if next_index < 0:
                raise RuntimeError("The next verified registration-QC mesh is not selectable")
            self.result_atlas_mesh_combo.setCurrentIndex(next_index)
            if wrapped:
                self.result_atlas_status_label.setText(
                    self.result_atlas_status_label.text()
                    + " Continuing with an earlier item that is still unreviewed; this is "
                    "an explicit finite review pass, not a silent restart."
                )
        else:
            if required_only and subject_name not in required:
                self._populate_selected_atlas_mesh_group()
            else:
                self._load_selected_atlas_mesh(index)
            all_plausible = all(
                value == "pass" for value in self._registration_qc_decisions.values()
            )
            self.result_atlas_status_label.setObjectName(
                "statusSuccess" if all_plausible else "statusWarning"
            )
            self.result_atlas_status_label.setStyleSheet("")
            self.result_atlas_status_label.setText(
                f"All {len(subject_order)} registration-QC meshes in this queue have a decision. "
                "The review will not restart automatically. The current draft is saved; "
                + (
                    "use Finish review & compute PCA when all required cases are reviewed."
                    if self._result_review.registration_manifest_path is not None
                    else "use Finish review & view results to continue."
                    if all_plausible
                    else "use Finish review & view with QC warnings to continue. "
                    "Negative decisions remain recorded; no mesh has been excluded."
                )
            )

    @Slot()
    def _prepare_qc_recalibration(self) -> None:
        review = self._result_review
        if review is None or self._worker is not None:
            return
        concerns = recalibration_concerns(review, self._registration_qc_decisions)
        if not concerns:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Recalibrate QC concerns")
        layout = QVBoxLayout(dialog)
        info = QLabel(
            f"Include all {len(concerns)} QC concern(s), previous pilot cases and controls.\n"
            "11 bounded comparisons around the previous settings; up to 150 iterations each.\n"
            "Visual review after each stage. Then a new full-cohort atlas and QC.\n"
            "The old atlas/PCA stay unchanged. No calculation starts at Prepare."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        reason = QPlainTextEdit()
        reason.setPlaceholderText("What does not fit? e.g. an extra protrusion or a missing region")
        reason.setMaximumHeight(95)
        layout.addWidget(reason)
        checked = QCheckBox("I checked orientation, coordinate scale and input quality")
        layout.addWidget(checked)
        prepare = QPushButton("Prepare separate pilot")
        prepare.setObjectName("primary")
        prepare.setEnabled(False)
        for signal in (checked.toggled, reason.textChanged):
            signal.connect(
                lambda *_args: prepare.setEnabled(
                    checked.isChecked() and bool(reason.toPlainText().strip())
                )
            )
        prepare.clicked.connect(dialog.accept)
        cancel = QPushButton("Back to QC")
        cancel.clicked.connect(dialog.reject)
        row = QHBoxLayout()
        row.addWidget(cancel)
        row.addWidget(prepare)
        layout.addLayout(row)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        destination = review.run_directory.parent / f"qc-recalibration-{uuid.uuid4().hex[:12]}"
        worker = _QcRecalibrationWorker(
            review,
            self._registration_qc_decisions,
            self._registration_visual_inspections,
            destination,
            reason.toPlainText().strip(),
        )
        worker.signals.succeeded.connect(self._qc_recalibration_prepared)
        worker.signals.failed.connect(self._qc_recalibration_failed)
        worker.signals.progress.connect(
            lambda data: self.result_atlas_status_label.setText(f"{data[2]}: {data[0]} / {data[1]}")
        )
        self._worker = worker
        self._set_result_controls_enabled(False)
        self.result_atlas_status_label.setText(
            "Preparing separate QC follow-up; source results are unchanged…"
        )
        self._thread_pool.start(worker)

    @Slot(str)
    def _qc_recalibration_failed(self, message: str) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        self.result_atlas_status_label.setText(
            f"QC follow-up could not be prepared: {message}. Source results are unchanged."
        )
        QMessageBox.warning(self, "QC follow-up unavailable", message)

    @Slot(object)
    def _qc_recalibration_prepared(self, result: ProjectSetupResult) -> None:
        self._worker = None
        try:
            config = load_config(result.config_path)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self._qc_recalibration_failed(str(error))
            return
        self._clear_engine_project_state()
        self.engine_combo.setCurrentIndex(
            self.engine_combo.findData(DesktopEngine.DEFORMETRICA_REFERENCE)
        )
        self._invalidate_reference_recommendation(sync=False)
        for widget, value in (
            (self.mesh_edit, config["input"]["directory"]),
            (self.template_edit, config["input"]["template"]),
            (self.pattern_edit, "*.vtk"),
            (self.project_edit, str(result.config_path.parent)),
            (self.landmarks_edit, ""),
            (self.name_edit, config["project"]["name"]),
        ):
            widget.blockSignals(True)
            widget.setText(value)
            widget.blockSignals(False)
        self.already_gpa_check.setChecked(True)
        self.procrustes_apply_check.setChecked(False)
        self.units_combo.setCurrentIndex(self.units_combo.findData(config["input"]["units"]))
        profile_index = self.reference_parameter_profile_combo.findData("data_assisted")
        self.reference_parameter_profile_combo.setCurrentIndex(profile_index)
        self.reference_parameter_profile_combo.setItemText(
            profile_index, "Guided pilot calibration (recommended)"
        )
        self._guided_reference_calibration_requested = True
        self._project_succeeded(result)

    @Slot()
    def _export_registration_qc_status(self) -> None:
        if self._result_review is None:
            return
        try:
            exported = export_registration_qc_review(
                self._result_review,
                self._registration_qc_decisions,
            )
        except (ModernResultReviewError, OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "QC export failed", str(error))
            return
        self.result_atlas_status_label.setObjectName("statusSuccess")
        self.result_atlas_status_label.setStyleSheet("")
        self.result_atlas_status_label.setText(
            f"QC status exported without replacing prior reviews: {exported.path} · "
            f"SHA-256 {exported.sha256}"
        )

    def _update_registration_qc_summary(self) -> None:
        review = self._result_review
        can_recalibrate = bool(
            review is not None
            and review.engine_route == "deformetrica_reference"
            and any(
                value in {"fail", "uncertain"} for value in self._registration_qc_decisions.values()
            )
        )
        self.result_qc_recalibrate_button.setVisible(can_recalibrate)
        self.result_qc_recalibrate_button.setEnabled(can_recalibrate and self._worker is None)
        self.result_qc_warning_label.hide()
        if review is None or not review.registration_qc:
            self.result_qc_summary_label.setText("QC review is unavailable.")
            self.registration_release_status_label.setText(
                (review.pca_blocked_reason if review is not None else None)
                or "Results locked: the full-cohort visual review could not be prepared. "
                "Reload the completed run to reverify its original/reconstruction pairs."
            )
            self.result_qc_finalize_button.setEnabled(False)
            self.registration_results_button.setEnabled(False)
            return
        counts = {"pass": 0, "uncertain": 0, "fail": 0, "unreviewed": 0}
        current: dict[str, str] = {}
        for item in review.registration_qc:
            decision = self._registration_qc_decisions.get(item.subject_name, "unreviewed")
            counts[decision] += 1
            current[item.subject_name] = decision
        status = "Draft not finalized."
        status_style = "statusWarning"
        has_concerns = bool(counts["uncertain"] or counts["fail"])
        self.result_qc_warning_label.setText(
            f"Exploratory results — QC concerns: {counts['fail']} implausible, "
            f"{counts['uncertain']} uncertain; {counts['unreviewed']} not visually reviewed. "
            + (
                "Implausible specimens are excluded from PCA. Uncertain specimens remain "
                "included. The atlas retains all specimens."
                if review.registration_manifest_path is not None
                else "All specimens remain in the atlas and PCA. Review completion is not "
                "scientific approval. Share QC status alongside exported plots."
            )
        )
        self.result_qc_warning_label.setVisible(has_concerns)
        released = self._registration_results_released()
        try:
            finalized = load_finalized_registration_qc_review(review)
        except ModernResultReviewError as error:
            status = f"Finalized-review verification failed: {error}"
            status_style = "statusError"
        else:
            if finalized is not None and dict(finalized.decisions) == current:
                status = (
                    "Finalized and bound to scientific reports; required review complete."
                    if released
                    else "Saved QC snapshot exists; current visual result release is still pending."
                )
                status_style = "statusSuccess" if released and not has_concerns else "statusWarning"
            elif finalized is not None:
                status = (
                    "Draft differs from the finalized review; finalize again to rebind reports."
                )
        self.result_qc_summary_label.setObjectName(status_style)
        self.result_qc_summary_label.setStyleSheet("")
        self.result_qc_summary_label.setText(
            f"QC decisions: {counts['pass']} plausible · {counts['uncertain']} uncertain · "
            f"{counts['fail']} implausible · {counts['unreviewed']} unreviewed · "
            f"{len(review.registration_qc)} total. {status}"
        )
        self.registration_results_button.setEnabled(released and self._worker is None)
        try:
            plan = registration_inspection_plan(review)
            required = required_registration_inspections(review, self._registration_qc_decisions)
        except ModernResultReviewError as error:
            self.registration_release_status_label.setText(f"Screening unavailable: {error}")
            self.result_qc_finalize_button.setEnabled(False)
            return
        flagged_group = self.result_atlas_mesh_group_combo.findData("flagged")
        if flagged_group >= 0:
            self.result_atlas_mesh_group_combo.setItemText(
                flagged_group, f"Required review ({len(required)})"
            )
        try:
            require_visual_review(
                review, self._registration_qc_decisions, self._registration_visual_inspections
            )
            eligible = True
            release_hint = (
                "All required decisions recorded. Finish review to continue."
                if required
                else "No cases flagged by this screen. Optional inspection is available; "
                "release results when ready."
            )
        except (ModernResultReviewError, KeyError) as error:
            eligible = False
            release_hint = str(error)
        if (eligible and review.registration_manifest_path is not None
                and len(review.registration_qc) - counts["fail"] < 2):
            eligible = False
            release_hint = "PCA needs at least two included specimens. The QC decisions are saved."
        self.result_qc_finalize_button.setText(
            "Finish review && compute PCA"
            if review.registration_manifest_path is not None
            else "Finish review && view with QC warnings"
            if has_concerns
            else (
                "Finish review && view results" if required else "View results (no flagged cases)"
            )
        )
        self.result_qc_finalize_button.setEnabled(
            eligible and not released and self._worker is None
        )
        self.registration_release_status_label.setObjectName(
            "statusSuccess" if released and not has_concerns else "statusWarning"
        )
        self.registration_release_status_label.setStyleSheet("")
        reviewed_required = sum(
            name in self._registration_qc_decisions
            and name in self._registration_visual_inspections
            for name in required
        )
        screening = (
            f"Relative residual screen: Q3 + 1.5 x IQR = {plan['threshold']:.6g}. "
            if plan["threshold"] is not None
            else "Fewer than 4 specimens: screening unavailable, manual review required. "
        )
        self.registration_release_status_label.setText(
            f"Required review: {reviewed_required} / {len(required)} reviewed; "
            f"{len(review.registration_qc) - len(self._registration_visual_inspections)} "
            "specimens not visually reviewed. "
            + screening
            + (
                f"Results available. PCA excludes {len(review.pca_excluded_subjects)} "
                "Implausible specimens. The atlas retains all specimens."
                if released and review.registration_manifest_path is not None
                else "Exploratory results available with QC concerns. The full cohort is included."
                if released and has_concerns
                else "Results available; every specimen remains included."
                if released
                else release_hint
            )
        )

    @Slot()
    def _finalize_registration_qc_review(self) -> None:
        review = self._result_review
        if review is None or not review.registration_qc or self._worker is not None:
            return
        try:
            if review.pca_review_sha256 is not None:
                from dataclasses import replace

                review = replace(review, pca_review_sha256=None)
            release_registration_results(
                review,
                self._registration_qc_decisions,
                self._registration_visual_inspections,
            )
        except (ModernResultReviewError, OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Results could not be released", str(error))
            return
        if review.registration_manifest_path is not None:
            worker = _ResultReviewWorker(review.run_directory, reference=True)
            worker.signals.succeeded.connect(self._result_review_succeeded)
            worker.signals.failed.connect(self._qc_pca_preparation_failed)
            self._worker = worker
            self._set_result_controls_enabled(False)
            self.registration_release_status_label.setText(
                "Preparing PCA from the reviewed cohort…"
            )
            self._dispatch_result_review(worker, self._qc_pca_preparation_failed)
            return
        self._update_registration_qc_summary()
        has_concerns = any(
            value in {"uncertain", "fail"} for value in self._registration_qc_decisions.values()
        )
        self.result_atlas_status_label.setObjectName(
            "statusWarning" if has_concerns else "statusSuccess"
        )
        self.result_atlas_status_label.setStyleSheet("")
        self.result_atlas_status_label.setText(
            (
                "Review completed with QC concerns; results are exploratory. "
                if has_concerns
                else "Required review completed. "
            )
            + "Atlas, PCA and all specimen decisions are unchanged. "
            "Scientific reports now bind to this exact finalized review."
        )
        self._set_result_controls_enabled(True)
        self._populate_atlas_viewer(review)
        self._sync_ready_state()
        self._navigate_to_step(5)
        self._sync_reference_pca_deformation_action(review)

    @Slot(str)
    def _qc_pca_preparation_failed(self, message: str) -> None:
        notify(self, "Result review needs attention", "Open the results for details.", warning=True)
        self._worker = None
        self._set_result_controls_enabled(True)
        self.registration_release_status_label.setText(
            f"PCA could not be prepared: {message}. The visual decisions are saved."
        )
        self._sync_ready_state()

    def _registration_results_released(self) -> bool:
        if self._result_review is None or self._result_review.pca_pending:
            return False
        try:
            require_registration_release(
                self._result_review,
                self._registration_qc_decisions,
                self._registration_visual_inspections,
            )
        except (ModernResultReviewError, OSError, KeyError, TypeError, ValueError):
            return False
        return True

    def _ensure_results_released(self) -> bool:
        if self._registration_results_released():
            return True
        self._update_registration_qc_summary()
        self._navigate_to_step(4)
        return False

    @Slot()
    def _sync_visual_decision_controls(self) -> None:
        review = self._result_review
        self.result_retention_button.setVisible(
            bool(review and self._loaded_qc_subject in review.anatomy_retention_targets)
        )
        canvas = self.result_registration_qc_canvas
        self.result_registration_surface_review.sync_selection()
        enabled = bool(
            self._worker is None
            and self._loaded_qc_subject is not None
            and self.result_registration_qc_canvas.full_resolution_ready
            and self.result_qc_inspected_check.isChecked()
        )
        if self._worker is not None:
            hint = "Please wait for the current operation to finish."
        elif self._loaded_qc_subject is None:
            hint = "Select a case and wait for both verified meshes to load."
        elif not canvas.full_resolution_ready:
            hint = (
                "Ratings need both meshes in Original detail. Enable Original detail above, "
                "show both layers and wait for the render to finish after rotating."
            )
        elif not self.result_qc_inspected_check.isChecked():
            hint = "To enable ratings, confirm below that you inspected both meshes."
        else:
            hint = (
                "Choose a decision. Uncertain and implausible ratings also allow review completion."
            )
        self.result_qc_decision_hint.setText(hint)
        self.result_qc_inspected_check.setEnabled(
            self._worker is None
            and self._loaded_qc_subject is not None
            and self.result_registration_qc_canvas.full_resolution_ready
        )
        for button in (
            self.result_qc_pass_button,
            self.result_qc_uncertain_button,
            self.result_qc_fail_button,
        ):
            button.setEnabled(enabled)
            button.setToolTip(hint)

    def _require_current_finalized_registration_qc(self) -> None:
        review = self._result_review
        if review is None:
            raise ModernResultReviewError("Load and visually review a completed atlas first")
        require_registration_release(
            review, self._registration_qc_decisions, self._registration_visual_inspections
        )
        finalized = load_finalized_registration_qc_review(review)
        if finalized is None:
            raise ModernResultReviewError(
                "Finalize the registration-QC review before creating a scientific or "
                "publication report. This explicitly binds the report to one review."
            )
        current = {
            item.subject_name: self._registration_qc_decisions.get(
                item.subject_name,
                "unreviewed",
            )
            for item in review.registration_qc
        }
        if dict(finalized.decisions) != current:
            raise ModernResultReviewError(
                "The QC draft changed after finalization. Finalize it again before "
                "creating a scientific or publication report."
            )

    @Slot()
    def _create_scientific_report(self) -> None:
        review = self._result_review
        if review is None or self._worker is not None:
            return
        try:
            self._require_current_finalized_registration_qc()
            destination = default_scientific_report_directory(review.run_directory)
            if destination.exists():
                timestamp = time.strftime("%Y%m%d-%H%M%S")
                destination = destination.with_name(
                    f"{destination.name}-{timestamp}-{uuid.uuid4().hex[:6]}"
                )
        except (ModernResultReviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Scientific report could not start", str(error))
            return
        worker = _ScientificReportWorker(review.run_directory, destination)
        worker.signals.succeeded.connect(self._scientific_report_succeeded)
        worker.signals.failed.connect(self._scientific_report_failed)
        self._worker = worker
        self._set_result_controls_enabled(False)
        self.scientific_report_status_label.setObjectName("status")
        self.scientific_report_status_label.setStyleSheet("")
        self.scientific_report_status_label.setText(
            "Reverifying atlas, PCA, subject residuals, user decisions, and report bytes…"
        )
        self._thread_pool.start(worker)

    @Slot(object)
    def _scientific_report_succeeded(self, artifact: ScientificReportArtifact) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        self.scientific_report_status_label.setObjectName("statusSuccess")
        self.scientific_report_status_label.setStyleSheet("")
        self.scientific_report_status_label.setText(
            f"Scientific report created and independently reverified: {artifact.directory}"
        )
        report_path = artifact.directory / SCIENTIFIC_REPORT_HTML
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(report_path)))
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    @Slot(str)
    def _scientific_report_failed(self, message: str) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        self.scientific_report_status_label.setObjectName("statusError")
        self.scientific_report_status_label.setStyleSheet("")
        self.scientific_report_status_label.setText(f"Scientific report was not created: {message}")
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    @Slot()
    def _create_publication_bundle(self) -> None:
        review = self._result_review
        if review is None or self._worker is not None:
            return
        try:
            self._require_current_finalized_registration_qc()
            destination = default_publication_bundle_directory(review.run_directory)
            if destination.exists():
                timestamp = time.strftime("%Y%m%d-%H%M%S")
                destination = destination.with_name(
                    f"{destination.name}-{timestamp}-{uuid.uuid4().hex[:6]}"
                )
        except (ModernResultReviewError, OSError, RuntimeError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Publication export could not start", str(error))
            return
        worker = _PublicationBundleWorker(review.run_directory, destination)
        worker.signals.succeeded.connect(self._publication_bundle_succeeded)
        worker.signals.failed.connect(self._publication_bundle_failed)
        self._worker = worker
        self._set_result_controls_enabled(False)
        self.publication_status_label.setObjectName("status")
        self.publication_status_label.setStyleSheet("")
        self.publication_status_label.setText(
            "Reverifying the atlas and packaging exact report, figure, table, and PCA "
            "endpoint bytes…"
        )
        self._thread_pool.start(worker)

    @Slot(object)
    def _publication_bundle_succeeded(self, artifact: PublicationBundleArtifact) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        copied = artifact.manifest["selection"]["copied_artifacts"]
        self.publication_status_label.setObjectName("statusSuccess")
        self.publication_status_label.setStyleSheet("")
        self.publication_status_label.setText(
            f"Publication bundle created and independently reverified with "
            f"{len(copied)} atlas artifacts: {artifact.directory}"
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(artifact.directory / PUBLICATION_INDEX)))
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    @Slot(str)
    def _publication_bundle_failed(self, message: str) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        self.publication_status_label.setObjectName("statusError")
        self.publication_status_label.setStyleSheet("")
        self.publication_status_label.setText(f"Publication bundle was not created: {message}")
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    @Slot()
    def _create_pca_metadata(self) -> None:
        if not self._ensure_results_released():
            return
        review = self._result_review
        if review is None or self._worker is not None:
            return
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Select subject metadata CSV",
            str(review.run_directory),
            "CSV files (*.csv);;All files (*)",
        )
        if not selected:
            return
        id_column, accepted = QInputDialog.getText(
            self,
            "Metadata subject ID",
            "CSV column that exactly matches the PCA specimen labels:",
            text="subject",
        )
        if not accepted:
            return
        id_column = id_column.strip()
        if not id_column:
            QMessageBox.warning(
                self,
                "Metadata analysis could not start",
                "The subject-ID column cannot be empty.",
            )
            return
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        destination = review.run_directory.parent / (
            f"{review.run_directory.name}-pca-metadata-{timestamp}-{uuid.uuid4().hex[:6]}"
        )
        worker = _PCAMetadataWorker(
            review.bundle_manifest_path.parent,
            Path(selected).resolve(),
            destination,
            id_column,
        )
        worker.signals.succeeded.connect(self._pca_metadata_succeeded)
        worker.signals.failed.connect(self._pca_metadata_failed)
        self._worker = worker
        self._set_result_controls_enabled(False)
        self.pca_metadata_status_label.setObjectName("status")
        self.pca_metadata_status_label.setStyleSheet("")
        self.pca_metadata_status_label.setText(
            "Reverifying PCA and exact subject IDs, then creating post-PCA tables and figures…"
        )
        self._thread_pool.start(worker)

    @Slot()
    def _compare_atlas_groups(self) -> None:
        if self._worker is not None or not self._ensure_results_released():
            return
        review = self._result_review
        if review is None:
            return
        from diffeoforge.desktop.group_atlas_comparison_dialog import GroupAtlasComparisonDialog

        dialog = GroupAtlasComparisonDialog(review.run_directory, self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    @Slot(object)
    def _pca_metadata_succeeded(self, artifact: PCAMetadataArtifact) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        self.pca_metadata_status_label.setObjectName("statusSuccess")
        self.pca_metadata_status_label.setStyleSheet("")
        self.pca_metadata_status_label.setText(
            f"Post-PCA metadata analysis created and reverified: {artifact.artifact_directory}"
        )
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(artifact.artifact_directory / PCA_METADATA_HTML))
        )

    @Slot(str)
    def _pca_metadata_failed(self, message: str) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        self.pca_metadata_status_label.setObjectName("statusError")
        self.pca_metadata_status_label.setStyleSheet("")
        self.pca_metadata_status_label.setText(f"Metadata analysis was not created: {message}")

    def _load_verified_optimizer_plot(self, review: ModernResultReview) -> None:
        try:
            review.artifact("optimizer-convergence-plot")
        except KeyError:
            self.result_optimizer_convergence_plot.hide()
            self.result_optimizer_convergence_plot_status.setObjectName("statusWarning")
            self.result_optimizer_convergence_plot_status.setStyleSheet("")
            reason = review.optimizer_convergence_plot_unavailable_reason or (
                "This result does not contain a verified optimizer-convergence plot."
            )
            self.result_optimizer_convergence_plot_status.setText(
                f"Optimizer convergence plot unavailable: {reason}"
            )
            return

        path = verify_result_artifact(review, "optimizer-convergence-plot")
        self.result_optimizer_convergence_plot.load(str(path))
        if not self.result_optimizer_convergence_plot.renderer().isValid():
            raise ModernResultReviewError("The verified optimizer-convergence SVG is invalid")
        self.result_optimizer_convergence_plot.show()
        self.result_optimizer_convergence_plot_status.setObjectName("statusSuccess")
        self.result_optimizer_convergence_plot_status.setStyleSheet("")
        self.result_optimizer_convergence_plot_status.setText(
            "Verified Deformetrica objective, attachment, and regularity history from "
            "the versioned result-analysis bundle."
            if review.engine_route == "deformetrica_reference"
            else "Verified objective components and block-gradient norms from the bound "
            "optimizer history."
        )

    def _load_verified_pca_plots(self, review: ModernResultReview) -> None:
        if review.pca_pending:
            self.result_pca_scree_plot.hide()
            self.result_pc1_pc2_plot.hide()
            self.result_pc2_pc3_plot.hide()
            self.result_pca_scree_plot_status.setText("PCA is awaiting visual review.")
            return
        scree = verify_result_artifact(review, "pca-scree")
        self.result_pca_scree_plot.load(str(scree))
        if not self.result_pca_scree_plot.renderer().isValid():
            raise ModernResultReviewError("The verified PCA scree SVG is invalid")
        self.result_pca_scree_plot.show()
        self.result_pca_scree_plot_status.setObjectName("statusSuccess")
        self.result_pca_scree_plot_status.setStyleSheet("")
        self.result_pca_scree_plot_status.setText(
            "Verified explained variance for all retained principal components."
        )

        primary = verify_result_artifact(review, "pca-score-plot")
        self.result_pc1_pc2_plot.load(str(primary))
        if not self.result_pc1_pc2_plot.renderer().isValid():
            raise ModernResultReviewError("The verified PC1-versus-PC2 SVG is invalid")
        self.result_pc1_pc2_plot.show()
        self.result_pc1_pc2_plot_status.setObjectName("statusSuccess")
        self.result_pc1_pc2_plot_status.setStyleSheet("")
        self.result_pc1_pc2_plot_status.setText(
            "Verified PC1-versus-PC2 scores from the bound result bundle. "
            "Hover over a point to identify the specimen."
        )

        try:
            review.artifact("pca-score-plot-pc2-pc3")
        except KeyError:
            self.result_pc2_pc3_plot.hide()
            self.result_pc2_pc3_plot_status.setObjectName("statusWarning")
            self.result_pc2_pc3_plot_status.setStyleSheet("")
            reason = review.pca_pc2_pc3_unavailable_reason or (
                "This result does not contain the mandatory PC2-versus-PC3 artifact."
            )
            self.result_pc2_pc3_plot_status.setText(f"PC2 versus PC3 unavailable: {reason}")
            return

        secondary = verify_result_artifact(review, "pca-score-plot-pc2-pc3")
        self.result_pc2_pc3_plot.load(str(secondary))
        if not self.result_pc2_pc3_plot.renderer().isValid():
            raise ModernResultReviewError("The verified PC2-versus-PC3 SVG is invalid")
        self.result_pc2_pc3_plot.show()
        self.result_pc2_pc3_plot_status.setObjectName("statusSuccess")
        self.result_pc2_pc3_plot_status.setStyleSheet("")
        self.result_pc2_pc3_plot_status.setText(
            "Verified PC2-versus-PC3 scores from the same score matrix and subject order. "
            "Hover over a point to identify the specimen."
        )

    @Slot(str)
    def _result_review_failed(self, message: str) -> None:
        notify(self, "Result review needs attention", "Open the results for details.", warning=True)
        self._worker = None
        self._result_review = None
        self.open_validation_lab_button.setEnabled(False)
        self.create_scientific_report_button.setEnabled(False)
        self.create_publication_bundle_button.setEnabled(False)
        self.create_pca_metadata_button.setEnabled(False)
        self.compare_atlas_groups_button.setEnabled(False)
        self._sync_reference_pca_deformation_action(None)
        self.run_back_button.setEnabled(True)
        self.run_state_label.setObjectName("statusError")
        self.run_state_label.setStyleSheet("")
        self.run_state_label.setText(
            f"Results view locked: the complete snapshot did not verify: {message}"
        )
        self._sync_ready_state()
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    def _populate_result_artifacts(self, review: ModernResultReview) -> None:
        while self.result_artifacts_layout.count():
            child = self.result_artifacts_layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()
        self.result_artifact_buttons.clear()
        for artifact in review.artifacts:
            if artifact.kind == "vtk":
                continue
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(12)
            description = QLabel(
                f"{artifact.label}\n{artifact.description}\n"
                f"{artifact.kind.upper()} · {artifact.bytes} Bytes · SHA-256 {artifact.sha256}"
            )
            description.setObjectName("reviewDetail")
            description.setWordWrap(True)
            description.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            button = QPushButton("Recheck & open")
            button.setObjectName("secondary")
            button.clicked.connect(
                lambda checked=False, key=artifact.key: self._open_result_artifact(key)
            )
            row_layout.addWidget(description, 1)
            row_layout.addWidget(button)
            self.result_artifacts_layout.addWidget(row)
            self.result_artifact_buttons.append(button)

    @Slot(str)
    def _open_result_artifact(self, key: str) -> None:
        if not self._ensure_results_released():
            return
        if self._result_review is None or self._worker is not None:
            return
        try:
            artifact = self._result_review.artifact(key)
        except KeyError:
            self.result_status_label.setObjectName("statusError")
            self.result_status_label.setStyleSheet("")
            self.result_status_label.setText("Unknown artifact; nothing was opened.")
            return
        worker = _ArtifactWorker(self._result_review, key)
        worker.signals.succeeded.connect(self._artifact_succeeded)
        worker.signals.failed.connect(self._artifact_failed)
        self._worker = worker
        self._set_result_controls_enabled(False)
        self.result_status_label.setObjectName("status")
        self.result_status_label.setStyleSheet("")
        self.result_status_label.setText(
            f"{artifact.label} is being rechecked immediately before handoff…"
        )
        self._thread_pool.start(worker)

    @Slot(object)
    def _artifact_succeeded(self, path: Path) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()
            return
        self.result_status_label.setObjectName("statusSuccess")
        self.result_status_label.setStyleSheet("")
        self.result_status_label.setText(
            f"Hash and size checks passed: {path.name}. Opening the local application."
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    @Slot(str)
    def _artifact_failed(self, message: str) -> None:
        self._worker = None
        self._set_result_controls_enabled(True)
        self.result_status_label.setObjectName("statusError")
        self.result_status_label.setStyleSheet("")
        self.result_status_label.setText(f"Artifact was not opened: {message}")
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    def _set_result_controls_enabled(self, enabled: bool) -> None:
        self.result_back_button.setEnabled(enabled)
        available = self._registration_results_released()
        view_review = self._result_review if available else None
        if self.results_explorer.review is not view_review:
            self.results_explorer.set_review(view_review)
        released = enabled and available
        self.pca_workflow_details.setEnabled(released)
        self.page_stack.widget(5).setEnabled(released)
        if isinstance(self._worker, _ReferencePCADeformationWorker):
            self.page_stack.widget(5).setEnabled(self._registration_results_released())
        self.page_stack.widget(6).setEnabled(self._registration_results_released())
        self.create_scientific_report_button.setEnabled(released)
        self.create_publication_bundle_button.setEnabled(released)
        self.create_pca_metadata_button.setEnabled(released)
        self.compare_atlas_groups_button.setEnabled(released)
        for button in self.result_artifact_buttons:
            button.setEnabled(released)
        self.open_shape_space_pdf_button.setEnabled(released)
        self.open_shape_space_html_button.setEnabled(released)
        self._sync_visual_decision_controls()
        self.result_qc_export_button.setEnabled(enabled)
        self._update_registration_qc_summary()
        self.registration_review_back_button.setEnabled(enabled)
        reference = (
            self._result_review is not None
            and self._result_review.engine_route == "deformetrica_reference"
        )
        self.open_validation_lab_button.setEnabled(released and reference)
        self.create_shape_space_comparison_button.setEnabled(
            released and reference and not self._result_review.pca_excluded_subjects
            and self._shape_space_comparison_worker is None
        )
        if released:
            self._sync_reference_pca_deformation_action(self._result_review)
        else:
            self.generate_reference_pca_deformations_button.setEnabled(False)

    @Slot()
    def _show_run_page_from_results(self) -> None:
        self._navigate_to_step(3 if self._run_result is not None else 0)

    @staticmethod
    def _wrappable_path(path: Path) -> str:
        return str(path).replace("\\", "\\\u200b").replace("/", "/\u200b")

    @staticmethod
    def _format_duration(seconds: float) -> str:
        whole_seconds = max(0, round(seconds))
        hours, remainder = divmod(whole_seconds, 3600)
        minutes, remaining_seconds = divmod(remainder, 60)
        if hours:
            return f"{hours} h {minutes:02d} min {remaining_seconds:02d} s"
        if minutes:
            return f"{minutes} min {remaining_seconds:02d} s"
        return f"{remaining_seconds} s"

    def _reference_runtime_estimate_text(
        self,
        review: ProjectReviewResult | None,
    ) -> str:
        if review is not None and review.atlas_stop_mode == MORPHOSPACE_STABILITY_UNLIMITED:
            return "Joint fitting has no iteration limit. Live timing reports the observed rate."
        estimate = None if review is None else review.runtime_estimate
        if estimate is None:
            return (
                "Pre-run runtime estimate unavailable. Live timing begins when "
                "Deformetrica reports activity."
            )
        evidence = (
            f"calibrated from {estimate.pilot_observation_count} completed pilot runs"
            if estimate.basis == "same-project_pilot_observations"
            else "engineering heuristic; no same-project pilot timing was available"
        )
        return (
            "Pre-run complete-workflow planning estimate "
            f"({estimate.confidence.replace('_', ' ')}): typically about "
            f"{self._format_duration(estimate.typical_seconds)}; broad range "
            f"{self._format_duration(estimate.lower_seconds)} to "
            f"{self._format_duration(estimate.upper_seconds)}. Based on mesh faces, "
            "cohort size, time points, control spacing, threads, and iteration cap; "
            f"{evidence}. This includes a broad allowance for final inventory, "
            "verification, registration-QC preparation, and PCA. Live observations "
            "will refine it."
        )

    @staticmethod
    def _format_result_duration(seconds: float) -> str:
        normalized = max(0.0, float(seconds))
        hours, remainder = divmod(normalized, 3600.0)
        minutes, remaining_seconds = divmod(remainder, 60.0)
        if hours >= 1:
            return f"{int(hours)} h {int(minutes):02d} min {remaining_seconds:04.1f} s"
        if minutes >= 1:
            return f"{int(minutes)} min {remaining_seconds:.1f} s"
        return f"{remaining_seconds:.1f} s"

    @Slot(str)
    def _review_failed(self, message: str) -> None:
        self._worker = None
        self._guided_reference_calibration_requested = False
        self.status_label.setObjectName("statusError")
        self.status_label.setStyleSheet("")
        self.status_label.setText(f"Parameter review failed: {message}")
        self._sync_ready_state()

    def _populate_review_rows(self, layout: QVBoxLayout, items: tuple) -> None:
        while layout.count():
            child = layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()
        for item in items:
            row = QWidget()
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(2)
            value = QLabel(f"{item.label}:  {item.value}")
            value.setObjectName("reviewValue")
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            detail = QLabel(item.explanation)
            detail.setObjectName("reviewDetail")
            detail.setWordWrap(True)
            detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row_layout.addWidget(value)
            row_layout.addWidget(detail)
            layout.addWidget(row)

    def _set_active_step(self, active: int) -> None:
        self._active_step = active
        self._sync_navigation_state()

    @Slot()
    def _continue_to_parameter_setting(self) -> None:
        """Open an existing reference project or continue one new-project form."""

        if self._worker is not None or self._input_preflight_worker is not None:
            self._sync_ready_state()
            return
        config_path = self._existing_configuration_path_from_form()
        if (
            self.engine_combo.currentData() != DesktopEngine.DEFORMETRICA_REFERENCE
            or config_path is None
            or not config_path.is_file()
        ):
            if not self._data_inputs_ready():
                self._sync_ready_state()
                return
            self._navigate_to_step(1)
            return
        try:
            result = load_existing_reference_project(config_path)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.data_status_label.setObjectName("statusError")
            self.data_status_label.setStyleSheet("")
            self.data_status_label.setText(
                f"The existing DiffeoForge project could not be resumed safely: {error}"
            )
            self._sync_navigation_state()
            return

        self._clear_engine_project_state()
        self._project_succeeded(result)
        self.status_label.setObjectName("statusSuccess")
        self.status_label.setStyleSheet("")
        self.status_label.setText(
            "Existing project found. Its stored GPA-aligned inputs and pilot evidence "
            "are being verified; no GPA or pilot candidate is being rerun."
        )
        self._review_project()

    @Slot()
    def _continue_new_project_to_parameter_setting(self) -> None:
        """Choose the new-project route without touching an existing configuration."""

        if self._worker is not None or not self._data_inputs_ready():
            self._sync_ready_state()
            return
        self.status_label.setObjectName("statusWarning")
        self.status_label.setStyleSheet("")
        self.status_label.setText(
            "New-project route selected. The existing project remains unchanged. "
            "Choose a different project folder to preserve it, or DiffeoForge will ask "
            "for explicit confirmation before replacing its generated configuration."
        )
        self._navigate_to_step(1)

    @Slot()
    def _begin_new_project_from_current_inputs(self) -> None:
        """Leave loaded project evidence intact and return to a fresh setup route."""

        if self._worker is not None:
            return
        self._guided_reference_calibration_requested = False
        self._reference_calibrated_config_path = None
        self._reference_calibration_study_directory = None
        self._result = None
        self._review = None
        self._reference_readiness = None
        self._reference_preparation_status = None
        self._run_readiness = None
        self._reference_run_request = None
        self._run_result = None
        self._result_review = None
        self.result_card.hide()
        self.template_preview_card.hide()
        self.reference_preparation_status_card.hide()
        self.run_result_card.hide()
        self._set_active_step(0)
        self.page_stack.setCurrentIndex(0)
        self._sync_ready_state()
        self.data_status_label.setObjectName("statusWarning")
        self.data_status_label.setStyleSheet("")
        self.data_status_label.setText(
            "Existing project and pilot evidence were left unchanged. Choose a new "
            "Project folder for a separate analysis, then continue to parameter setting."
        )

    @Slot(int)
    def _navigate_to_step(self, step: int) -> None:
        if not self._step_is_unlocked(step):
            self._sync_navigation_state()
            return
        resume_request = bool(
            self._reference_run_request is not None
            and self._reference_run_request.resume_source is not None
        )
        if step == 3 and self._run_result is None and not resume_request:
            self._refresh_run_readiness()
        if step == 4:
            self._update_registration_qc_summary()
            self._set_result_controls_enabled(True)
        self._set_active_step(step)
        self.page_stack.setCurrentIndex(step)

    @Slot()
    def _show_setup_page(self) -> None:
        self._navigate_to_step(0)

    @Slot()
    def _open_review_report(self) -> None:
        if self._review is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._review.report_path)))

    @Slot()
    def _open_config(self) -> None:
        if self._result is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._result.config_path)))

    @Slot()
    def _open_project_directory(self) -> None:
        if self._result is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._result.config_path.parent)))

    @Slot()
    def _open_run_result(self) -> None:
        if not self._ensure_results_released():
            return
        if self._run_result is None:
            return
        if isinstance(self._run_result, DesktopRemoteAtlasResult):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._run_result.destination)))
            return
        payload = self._run_result.terminal_event.payload
        if not bool(payload.get("destination_exists", True)):
            return
        destination = Path(payload["destination"])
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination)))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API name
        if self._reference_calibration_dialog is not None:
            QMessageBox.information(
                self,
                "Pilot window is open",
                "Close the pilot window first. A running pilot must be cancelled safely "
                "before closing; minimizing either window does not stop it.",
            )
            event.ignore()
            return
        if isinstance(self._worker, _RemoteAtlasWorker):
            self._close_after_worker = True
            self._worker.request_detach()
            self.run_state_label.setText(
                "Stopping local monitoring. The remote job will continue and can be "
                "reconnected from the persistent session folder."
            )
            event.ignore()
            return
        if isinstance(self._worker, _RemoteAtlasDeletionWorker):
            self._close_after_worker = True
            self.run_state_label.setText(
                "The window will remain open until the authenticated server-copy deletion "
                "is confirmed or rejected."
            )
            event.ignore()
            return
        if isinstance(self._worker, (_AtlasWorker, _ReferenceAtlasWorker)):
            self._close_after_worker = True
            self._cancel_atlas()
            self.run_state_label.setText(
                "The window will remain open until safe worker termination is confirmed. "
                "Cancellation was requested."
            )
            event.ignore()
            return
        if isinstance(
            self._worker,
            (
                _ResultReviewWorker,
                _ScientificReportWorker,
                _PublicationBundleWorker,
                _PCAMetadataWorker,
                _ReferencePCADeformationWorker,
                _ArtifactWorker,
                _ReferenceCalibrationOpenWorker,
            ),
        ):
            self._close_after_worker = True
            if isinstance(self._worker, _ResultReviewWorker):
                self.run_state_label.setText(
                    "The window will remain open until result verification finishes."
                )
            elif isinstance(self._worker, _ReferencePCADeformationWorker):
                self._worker.request_cancel()
                self.reference_pca_deformation_status_label.setText(
                    "The window will remain open until Deformetrica Shooting stops and "
                    "the atomic result is either verified or rejected."
                )
            elif isinstance(self._worker, _ScientificReportWorker):
                self.scientific_report_status_label.setText(
                    "The window will remain open until report verification finishes."
                )
            elif isinstance(self._worker, _PublicationBundleWorker):
                self.publication_status_label.setText(
                    "The window will remain open until publication-bundle verification finishes."
                )
            elif isinstance(self._worker, _PCAMetadataWorker):
                self.pca_metadata_status_label.setText(
                    "The window will remain open until metadata-analysis verification finishes."
                )
            elif isinstance(self._worker, _ReferenceCalibrationOpenWorker):
                self.status_label.setText(
                    "Closing after the saved-pilot verification finishes. No fit is running."
                )
            else:
                self.result_status_label.setText(
                    "The window will remain open until the artifact check finishes."
                )
            event.ignore()
            return
        if self._shape_space_comparison_worker is not None:
            self._close_after_shape_space_comparison = True
            self._cancel_shape_space_comparison()
            self.shape_space_comparison_status_label.setText(
                "The window will remain open until the current numerical method finishes "
                "safely. Cancellation was requested; completed method caches are retained."
            )
            event.ignore()
            return
        self.result_registration_surface_review.cancel()
        self._result_mesh_loader.cancel()
        self._pilot_status_loader.cancel()
        self.result_atlas_canvas.set_model(None)
        self.result_registration_qc_canvas.clear()
        super().closeEvent(event)
