"""Command-line entry point for the pre-alpha workflow scaffold."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from diffeoforge import __version__
from diffeoforge.atlas_comparison import (
    LEGACY_ATLAS_COMPARISON_VERSION,
    SURFACE_ATLAS_COMPARISON_VERSION,
    verify_atlas_comparison,
    write_atlas_comparison,
)
from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.diagnostics import DEFAULT_CONTAINER_IMAGE, run_doctor
from diffeoforge.initialization import (
    SUPPORTED_UNITS,
    detect_template,
    initialize_project,
)
from diffeoforge.pca_metadata import (
    verify_pca_metadata_analysis,
    write_pca_metadata_analysis,
)
from diffeoforge.publication_bundle import (
    PublicationBundleError,
    verify_publication_bundle,
    write_publication_bundle,
)
from diffeoforge.reference import compare_reference_run
from diffeoforge.reference_approved_preparation import prepare_approved_reference_run
from diffeoforge.reference_calibration import (
    build_reference_calibration_plan,
    read_pilot_subject_declarations,
)
from diffeoforge.reference_calibration_report import export_reference_calibration_plan
from diffeoforge.reference_calibration_study import (
    ReferenceCalibrationStudyRunner,
    create_reference_calibration_search_extension_study,
    create_reference_calibration_study,
    load_reference_calibration_study,
    record_reference_calibration_stage_review,
    verify_completed_calibration_results,
)
from diffeoforge.reference_holdout_study import (
    ReferenceHoldoutStudyRunner,
    create_reference_holdout_study,
    load_reference_holdout_study,
)
from diffeoforge.reference_preparation_approval import (
    create_reference_preparation_approval,
    serialize_reference_preparation_approval_verification,
    verify_saved_reference_preparation_approval,
    write_reference_preparation_approval,
    write_reference_preparation_approval_verification,
)
from diffeoforge.reference_preparation_plan import (
    plan_reference_preparation,
    write_reference_preparation_plan_report,
)
from diffeoforge.reference_preparation_reconciliation import (
    reconcile_reference_preparation,
    serialize_reference_preparation_reconciliation,
    write_reference_preparation_reconciliation,
)
from diffeoforge.reference_preparation_reconciliation_verification import (
    serialize_reference_preparation_reconciliation_verification,
    verify_saved_reference_preparation_reconciliation,
    write_reference_preparation_reconciliation_verification,
)
from diffeoforge.reference_preparation_verification import (
    serialize_reference_preparation_plan_verification,
    verify_saved_reference_preparation_plan,
    write_reference_preparation_plan_verification,
)
from diffeoforge.reference_recommendation import recommend_reference_parameters
from diffeoforge.reference_sensitivity_assessment import (
    verify_reference_sensitivity_assessment,
    write_reference_sensitivity_assessment,
)
from diffeoforge.reference_study_report import StudyEvidenceError
from diffeoforge.reference_template_robustness import (
    ReferenceTemplateRobustnessRunner,
    create_reference_template_robustness_study,
    load_reference_template_robustness_study,
)
from diffeoforge.reference_validation_study import (
    ReferenceValidationStudyRunner,
    create_reference_validation_study,
    create_reference_validation_width_refinement_extension_study,
    load_reference_validation_study,
)
from diffeoforge.reference_validation_synthetic import (
    evaluate_synthetic_correspondence_error,
    write_synthetic_validation_benchmark,
)
from diffeoforge.reference_width_refinement import (
    create_reference_width_refinement_study,
)
from diffeoforge.report import (
    collect_preflight,
    default_preflight_report_path,
    write_preflight_report,
)
from diffeoforge.result_report import collect_run_report, write_result_report
from diffeoforge.runs import (
    RESUME_PROVENANCE_PATH,
    execute_run,
    prepare_resume_run,
    prepare_run,
    recover_run,
    run_status,
)
from diffeoforge.scientific_report import (
    ScientificReportError,
    collect_scientific_atlas_report,
    verify_scientific_atlas_report,
    write_scientific_atlas_report,
)
from diffeoforge.surface_io import is_supported_surface_path

_AUTO_REPORT = Path("__diffeoforge_auto_report__")


def _write_stdout_bytes(payload: bytes) -> None:
    """Write exact machine-readable bytes when stdout exposes a binary buffer."""

    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(payload.decode("utf-8"))
        return
    buffer.write(payload)
    buffer.flush()


def _add_joint_stop_options(parser: argparse.ArgumentParser) -> None:
    from diffeoforge.reference_atlas_stop import INDEPENDENT_MODES

    parser.add_argument("--joint-stop", choices=INDEPENDENT_MODES,
                        help="Select the primary stopping rule for the joint atlas.")
    parser.add_argument("--joint-tolerance", type=float,
                        help="Tolerance for the selected gradient or Deformetrica rule.")
    budget = parser.add_mutually_exclusive_group()
    budget.add_argument("--iteration-limit", type=int, help="Absolute joint iteration limit.")
    budget.add_argument(
        "--unlimited", action="store_true",
        help="Remove the joint cap for convergence or stability. Stability defaults to no cap.",
    )


def _joint_policy_from_args(args: argparse.Namespace) -> dict | None:
    from diffeoforge.reference_atlas_stop import (
        ITERATION_TARGET,
        MORPHOSPACE_STABILITY,
        independent_policy,
    )

    mode = args.joint_stop
    if mode is None:
        if args.joint_tolerance is not None or (
            args.command == "resume" and (args.iteration_limit is not None or args.unlimited)
        ):
            raise ConfigurationError("Choose --joint-stop for a change of stopping policy.")
        if not args.unlimited:
            return None  # Keep the existing initialization or resume contract.
        mode = MORPHOSPACE_STABILITY
    if args.iteration_limit is None:
        if mode == ITERATION_TARGET:
            raise ConfigurationError("A fixed iteration target requires --iteration-limit.")
        if args.command == "resume" and mode != MORPHOSPACE_STABILITY and not args.unlimited:
            raise ConfigurationError("Choose --iteration-limit or --unlimited for convergence.")
    return independent_policy(
        mode, tolerance=args.joint_tolerance,
        unlimited_iterations=args.unlimited or (
            mode == MORPHOSPACE_STABILITY and args.iteration_limit is None
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diffeoforge",
        description="Reproducible diffeomorphic atlas workflows for 3D surface meshes.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)
    mesh_study_create = subparsers.add_parser(
        "mesh-resolution-study-create", help="Freeze approved mesh levels and stability tolerances."
    )
    mesh_study_create.add_argument("plan", type=Path)
    mesh_study_create.add_argument("--output", type=Path, required=True)
    mesh_study_assess = subparsers.add_parser(
        "mesh-resolution-study-assess", help="Compare completed prospective mesh-level runs."
    )
    mesh_study_assess.add_argument("study", type=Path)
    mesh_study_assess.add_argument(
        "assignments", type=Path, help="JSON mapping level IDs to run paths."
    )
    mesh_study_assess.add_argument("--output", type=Path, required=True)

    landmark_txt_parser = subparsers.add_parser(
        "landmarks-import-txt",
        help="Import one tagged landmark TXT per mesh into a canonical cohort CSV.",
    )
    landmark_txt_parser.add_argument(
        "mesh_directory",
        type=Path,
        help="Directory containing the exact mesh cohort to match by filename stem.",
    )
    landmark_txt_parser.add_argument(
        "txt_directory",
        type=Path,
        help="Directory containing one tagged TXT file per selected mesh.",
    )
    landmark_txt_parser.add_argument(
        "--mesh-pattern",
        default="*",
        help="Glob selecting the exact mesh cohort (default: all supported surfaces).",
    )
    landmark_txt_parser.add_argument(
        "--output",
        type=Path,
        default=Path("landmarks.csv"),
        help="Canonical landmark CSV to create (default: ./landmarks.csv).",
    )
    landmark_txt_parser.add_argument(
        "--force",
        action="store_true",
        help="Explicitly replace an existing generated CSV atomically.",
    )

    landmark_fcsv_parser = subparsers.add_parser(
        "landmarks-import-fcsv",
        help="Import one 3D Slicer FCSV per mesh into a canonical cohort CSV.",
    )
    landmark_fcsv_parser.add_argument(
        "mesh_directory",
        type=Path,
        help="Directory containing the exact mesh cohort to match by filename stem.",
    )
    landmark_fcsv_parser.add_argument(
        "fcsv_directory",
        type=Path,
        help="Directory containing one Slicer FCSV file per selected mesh.",
    )
    landmark_fcsv_parser.add_argument(
        "--mesh-pattern",
        default="*",
        help="Glob selecting the exact mesh cohort (default: all supported surfaces).",
    )
    landmark_fcsv_parser.add_argument(
        "--output",
        type=Path,
        default=Path("landmarks.csv"),
        help="Canonical landmark CSV to create (default: ./landmarks.csv).",
    )
    landmark_fcsv_parser.add_argument(
        "--force",
        action="store_true",
        help="Explicitly replace an existing generated CSV atomically.",
    )

    landmark_json_parser = subparsers.add_parser(
        "landmarks-import-json",
        help="Import one 3D Slicer Markups JSON per mesh into a canonical cohort CSV.",
    )
    landmark_json_parser.add_argument(
        "mesh_directory", type=Path,
        help="Directory containing the exact mesh cohort to match by filename stem.",
    )
    landmark_json_parser.add_argument(
        "json_directory", type=Path,
        help="Directory containing one Slicer .mrk.json (or .json) file per selected mesh.",
    )
    landmark_json_parser.add_argument(
        "--mesh-pattern", default="*",
        help="Glob selecting the exact mesh cohort (default: all supported surfaces).",
    )
    landmark_json_parser.add_argument(
        "--output", type=Path, default=Path("landmarks.csv"),
        help="Canonical landmark CSV to create (default: ./landmarks.csv).",
    )
    landmark_json_parser.add_argument(
        "--force", action="store_true",
        help="Explicitly replace an existing generated CSV atomically.",
    )

    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Check whether the host and frozen reference backend are ready.",
    )
    doctor_parser.add_argument(
        "--workspace",
        type=Path,
        default=Path.cwd(),
        help="Project directory whose write access and free space should be checked.",
    )
    doctor_parser.add_argument("--engine", default="docker", choices=("docker",))
    doctor_parser.add_argument("--image", default=DEFAULT_CONTAINER_IMAGE)
    doctor_parser.add_argument(
        "--json",
        action="store_true",
        help="Print the machine-readable doctor result.",
    )

    init_parser = subparsers.add_parser(
        "init",
        help="Inspect a mesh directory and create a transparent starter configuration.",
    )
    init_parser.add_argument(
        "mesh_directory",
        type=Path,
        help="Directory containing subject VTK files.",
    )
    init_parser.add_argument(
        "--template",
        type=Path,
        help="Initial template mesh. Auto-detected only when named template.vtk.",
    )
    init_parser.add_argument(
        "--units",
        choices=SUPPORTED_UNITS,
        help="Coordinate unit shared by every mesh; prompted when omitted interactively.",
    )
    init_parser.add_argument("--project-name", help="Human-readable atlas name.")
    init_parser.add_argument(
        "--subject-pattern",
        default="*.vtk",
        help="Glob selecting subjects inside the mesh directory (default: *.vtk).",
    )
    init_parser.add_argument(
        "--config",
        type=Path,
        default=Path("atlas.yaml"),
        help="Configuration to create (default: ./atlas.yaml).",
    )
    init_parser.add_argument(
        "--runs-directory",
        type=Path,
        help="Run root written to the configuration (default: ./runs).",
    )
    init_parser.add_argument(
        "--attachment-kernel-width",
        type=float,
        help="Explicit value; otherwise 0.10 times the template diagonal.",
    )
    init_parser.add_argument(
        "--deformation-kernel-width",
        type=float,
        help="Explicit value; otherwise 0.15 times the template diagonal.",
    )
    init_parser.add_argument(
        "--control-point-spacing",
        type=float,
        help="Explicit value; otherwise 0.15 times the template diagonal.",
    )
    init_parser.add_argument(
        "--noise-std",
        type=float,
        help="Explicit value; otherwise 0.025 times the template diagonal.",
    )
    init_parser.add_argument("--threads", type=int, help="CPU threads (default: at most 4).")
    _add_joint_stop_options(init_parser)
    init_parser.add_argument(
        "--device",
        choices=("cpu", "cuda"),
        default="cpu",
        help=(
            "Reference execution mode: CPU only or Deformetrica KeOps CUDA kernels (default: cpu)."
        ),
    )
    init_parser.add_argument(
        "--random-seed",
        type=int,
        default=20260715,
        help="Non-negative reproducibility seed (default: 20260715).",
    )
    init_parser.add_argument(
        "--image",
        default=DEFAULT_CONTAINER_IMAGE,
        help=f"Local reference image (default: {DEFAULT_CONTAINER_IMAGE}).",
    )
    init_parser.add_argument(
        "--no-report",
        action="store_true",
        help="Do not create the default HTML preflight report.",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        help="Explicitly replace an existing generated configuration and report.",
    )

    reference_pca_parser = subparsers.add_parser(
        "reference-pca",
        help="Create a verified deformation-aware PCA snapshot from Deformetrica momenta.",
    )
    reference_pca_parser.add_argument(
        "run_directory",
        type=Path,
        help="Completed immutable Deformetrica run directory.",
    )
    reference_pca_parser.add_argument(
        "--output",
        type=Path,
        help=(
            "New result-analysis bundle directory "
            "(default: RUN/analysis/reference-result-analysis-v0.3)."
        ),
    )
    reference_pca_parser.add_argument(
        "--components",
        type=int,
        help="Retain an explicit number of components (default: all available).",
    )
    reference_pca_parser.add_argument(
        "--method",
        choices=["lddmm_deformation_kernel_pca", "cartesian_momenta_pca"],
        default="lddmm_deformation_kernel_pca",
        help=(
            "Shape-space metric (default: deformation-kernel PCA; Cartesian is retained "
            "for legacy comparison)."
        ),
    )

    reference_pca_verify_parser = subparsers.add_parser(
        "reference-pca-verify",
        help="Verify and recompute one Deformetrica momenta PCA snapshot.",
    )
    reference_pca_verify_parser.add_argument("bundle_directory", type=Path)
    reference_pca_verify_parser.add_argument(
        "--source-run",
        type=Path,
        help="Also require an exact hash binding to this current Deformetrica run.",
    )

    reference_shape_space_parser = subparsers.add_parser(
        "reference-shape-space-comparison",
        help=(
            "Compare deformation-kernel PCA, Cartesian PCA, PCoA, RBF KernelPCA, "
            "Isomap, and diffusion maps for one completed Deformetrica atlas."
        ),
    )
    reference_shape_space_parser.add_argument(
        "run_directory",
        type=Path,
        help="Completed immutable Deformetrica run directory.",
    )
    reference_shape_space_parser.add_argument(
        "--output",
        type=Path,
        help=(
            "New immutable comparison directory (default: "
            "a selection-specific RUN/analysis/reference-shape-space-comparison-v0.4 path "
            "with a -kN suffix for a non-default effective export limit)."
        ),
    )
    reference_shape_space_parser.add_argument(
        "--preset",
        choices=("quick", "compatibility", "exploratory", "all"),
        default="quick",
        help=(
            "Method preset (default: quick = LDDMM metric PCA plus tangent PCoA). "
            "The all preset can take substantially longer."
        ),
    )
    reference_shape_space_parser.add_argument(
        "--method",
        action="append",
        choices=(
            "lddmm_deformation_kernel_pca",
            "lddmm_tangent_pcoa",
            "cartesian_momenta_pca",
            "roberts_2026_cartesian_momenta_rbf_kpca",
            "rbf_kpca_gamma_0.5",
            "rbf_kpca_gamma_1",
            "rbf_kpca_gamma_2",
            "isomap",
            "diffusion_map",
        ),
        help="Select an individual method; repeat to override --preset.",
    )
    reference_shape_space_parser.add_argument(
        "--exported-components",
        type=int,
        default=10,
        help="Maximum score axes exported per method (default: 10).",
    )

    reference_shape_space_verify_parser = subparsers.add_parser(
        "reference-shape-space-comparison-verify",
        help="Rebind source hashes and verify an immutable method comparison.",
    )
    reference_shape_space_verify_parser.add_argument("artifact_directory", type=Path)

    reference_pca_deformation_design_parser = subparsers.add_parser(
        "reference-pca-deformation-design",
        help=(
            "Freeze exact mean/±PC momenta and a no-execution Deformetrica "
            "Shooting design."
        ),
    )
    reference_pca_deformation_design_parser.add_argument(
        "run_directory",
        type=Path,
        help="Completed immutable Deformetrica run directory.",
    )
    reference_pca_deformation_design_parser.add_argument(
        "--pca-bundle",
        type=Path,
        help="Verified PCA bundle (default: RUN/analysis/reference-result-analysis-v0.3).",
    )
    reference_pca_deformation_design_parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New prospective Shooting design directory.",
    )
    reference_pca_deformation_design_parser.add_argument(
        "--components",
        type=int,
        default=3,
        help="Number of retained PCs to visualize (default: 3).",
    )
    reference_pca_deformation_design_parser.add_argument(
        "--standard-deviations",
        type=float,
        default=2.0,
        help="Endpoint distance from the mean along each PC (default: 2.0).",
    )

    reference_pca_deformation_verify_parser = subparsers.add_parser(
        "reference-pca-deformation-design-verify",
        help="Recompute and verify a prospective reference PCA Shooting design.",
    )
    reference_pca_deformation_verify_parser.add_argument(
        "design_directory",
        type=Path,
    )
    reference_pca_deformation_verify_parser.add_argument(
        "--source-run",
        type=Path,
        help="Override and verify against this exact current source run.",
    )

    reference_pca_deformation_run_parser = subparsers.add_parser(
        "reference-pca-deformation-run",
        help="Execute one verified reference PCA Shooting design exactly once.",
    )
    reference_pca_deformation_run_parser.add_argument(
        "design_directory",
        type=Path,
    )
    reference_pca_deformation_run_parser.add_argument(
        "--output",
        type=Path,
        help=(
            "New immutable Shooting result directory (default: the source run's "
            "analysis/reference-pca-deformations-v0.2-result)."
        ),
    )
    reference_pca_deformation_run_parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=7_200,
        help="Hard process timeout in seconds (default: 7200).",
    )

    reference_pca_deformation_result_verify_parser = subparsers.add_parser(
        "reference-pca-deformation-verify",
        help="Verify a completed Deformetrica PCA Shooting result.",
    )
    reference_pca_deformation_result_verify_parser.add_argument(
        "result_directory",
        type=Path,
    )
    reference_pca_deformation_result_verify_parser.add_argument(
        "--source-run",
        type=Path,
        help="Also bind verification to this exact current Deformetrica run.",
    )

    reference_pca_stability_parser = subparsers.add_parser(
        "reference-pca-stability",
        help="Create immutable sign/rotation-invariant evidence for two PCA bundles.",
    )
    reference_pca_stability_parser.add_argument("reference_bundle", type=Path)
    reference_pca_stability_parser.add_argument("comparison_bundle", type=Path)
    reference_pca_stability_parser.add_argument("--output", required=True, type=Path)
    reference_pca_stability_parser.add_argument(
        "--variance-target",
        type=float,
        default=0.90,
        help="Cumulative variance target per PCA (default: 0.90).",
    )
    reference_pca_stability_parser.add_argument(
        "--components",
        type=int,
        help="Use one explicit component count instead of target-selected counts.",
    )

    reference_pca_stability_verify_parser = subparsers.add_parser(
        "reference-pca-stability-verify",
        help="Reverify both source PCA bundles and recompute one stability artifact.",
    )
    reference_pca_stability_verify_parser.add_argument(
        "artifact_directory",
        type=Path,
    )

    pca_metadata_parser = subparsers.add_parser(
        "pca-metadata",
        help=(
            "Join a subject metadata CSV to an already verified PCA and export "
            "descriptive plots and statistical tables without refitting shape axes."
        ),
    )
    pca_metadata_parser.add_argument("pca_bundle", type=Path)
    pca_metadata_parser.add_argument("metadata_csv", type=Path)
    pca_metadata_parser.add_argument("--output", required=True, type=Path)
    pca_metadata_parser.add_argument(
        "--id-column",
        default="subject",
        help="CSV column exactly matching PCA subject labels (default: subject).",
    )
    pca_metadata_parser.add_argument(
        "--components",
        type=int,
        default=10,
        help="Maximum PCs used in descriptive tables (default: 10).",
    )
    pca_metadata_verify_parser = subparsers.add_parser(
        "pca-metadata-verify",
        help="Reverify and exactly recompute a post-PCA metadata artifact.",
    )
    pca_metadata_verify_parser.add_argument("analysis_directory", type=Path)

    reference_calibration_parser = subparsers.add_parser(
        "reference-calibration-plan",
        help=(
            "Analyze an already GPA-aligned cohort and export a transparent, "
            "non-executing Deformetrica pilot-calibration plan."
        ),
    )
    reference_calibration_parser.add_argument(
        "mesh_directory",
        type=Path,
        help="Folder containing the aligned template and subject meshes.",
    )
    reference_calibration_parser.add_argument(
        "--template",
        type=Path,
        help=(
            "Template mesh (default: the single supported file named template "
            "inside the mesh folder)."
        ),
    )
    reference_calibration_parser.add_argument(
        "--subject-pattern",
        default="*",
        help="Glob selecting subjects before supported-format filtering (default: *).",
    )
    reference_calibration_parser.add_argument(
        "--units",
        required=True,
        choices=SUPPORTED_UNITS,
        help="Coordinate unit of the aligned mesh coordinates.",
    )
    reference_calibration_parser.add_argument(
        "--surface-detail",
        required=True,
        choices=("fine", "balanced", "coarse"),
        help="Researcher-declared surface-detail intent.",
    )
    reference_calibration_parser.add_argument(
        "--deformation-scale",
        required=True,
        choices=("local", "balanced", "global"),
        help="Researcher-declared biological deformation scale.",
    )
    reference_calibration_parser.add_argument(
        "--expected-shape-disparity",
        choices=("low", "moderate", "high", "extreme"),
        default="moderate",
        help=(
            "Expected amplitude of real between-specimen differences, independently "
            "of local/global deformation reach (default: moderate)."
        ),
    )
    reference_calibration_parser.add_argument(
        "--smallest-relevant-feature",
        type=float,
        help=("Optional researcher-measured smallest feature to preserve, expressed in --units."),
    )
    reference_calibration_parser.add_argument(
        "--pilot-subjects",
        type=int,
        default=8,
        help="Requested deterministic pilot-cohort size (default: 8; minimum: 2).",
    )
    reference_calibration_parser.add_argument(
        "--pilot-declarations",
        type=Path,
        help=(
            "Optional CSV with exact filename,stratum,is_extreme columns. Every "
            "declared extreme and at least one member of each stratum must fit in "
            "--pilot-subjects."
        ),
    )
    reference_calibration_parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="Calibration-report output folder.",
    )
    reference_calibration_parser.add_argument(
        "--force",
        action="store_true",
        help="Explicitly replace an existing DiffeoForge calibration-plan export.",
    )

    calibration_study_init = subparsers.add_parser(
        "reference-calibration-study-init",
        help=(
            "Create a hash-bound staged pilot study from a project containing a "
            "transparent calibration plan."
        ),
    )
    calibration_study_init.add_argument(
        "config",
        type=Path,
        help="Reviewed Deformetrica atlas.yaml containing the calibration plan.",
    )
    calibration_study_init.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New calibration-study directory; it is never overwritten.",
    )
    calibration_study_init.add_argument(
        "--pilot-max-iterations",
        type=int,
        default=150,
        help="Iteration cap applied to every pilot candidate (default: 150).",
    )

    calibration_study_extend = subparsers.add_parser(
        "reference-calibration-study-extend",
        help=(
            "Create a hash-bound successor for an unbounded calibration winner; "
            "only new outward logarithmic neighbors remain pending."
        ),
    )
    calibration_study_extend.add_argument(
        "source_study_directory",
        type=Path,
        help="Completed source stage whose assessment reports search range not bounded.",
    )
    calibration_study_extend.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New successor-study directory; it is never overwritten.",
    )
    calibration_study_extend.add_argument(
        "--limit",
        action="append",
        required=True,
        metavar="PARAMETER=LOW:HIGH",
        help=(
            "Explicit positive feasibility interval for each reported boundary "
            "parameter; repeat once per parameter."
        ),
    )
    calibration_study_extend.add_argument(
        "--outward-steps",
        type=int,
        choices=(1, 2),
        default=2,
        help="Number of outward logarithmic neighbors per boundary (default: 2).",
    )

    calibration_study_run = subparsers.add_parser(
        "reference-calibration-study-run",
        help="Run the current calibration stage up to visual review.",
    )
    calibration_study_run.add_argument("study_directory", type=Path)
    calibration_study_run.add_argument(
        "--complete",
        action="store_true",
        help=(
            "Compatibility option for existing launchers. The pilot still pauses "
            "for visual review before advancing."
        ),
    )

    calibration_study_status = subparsers.add_parser(
        "reference-calibration-study-status",
        help="Verify and show the current state of a calibration study.",
    )
    calibration_study_status.add_argument("study_directory", type=Path)
    status_format = calibration_study_status.add_mutually_exclusive_group()
    status_format.add_argument("--json", action="store_true")
    status_format.add_argument("--yaml", action="store_true")

    calibration_study_review = subparsers.add_parser(
        "reference-calibration-study-review",
        help="Select an eligible candidate with recorded visual QC and prepare the next stage.",
    )
    calibration_study_review.add_argument("study_directory", type=Path)
    calibration_study_review.add_argument(
        "--approve",
        action="append",
        default=[],
        metavar="CANDIDATE_ID",
        help="Confirm an existing visual approval for every pilot specimen. Repeatable.",
    )
    calibration_study_review.add_argument(
        "--reject",
        action="append",
        default=[],
        metavar="CANDIDATE_ID",
        help="Veto an alternative candidate without changing stored reviews. Repeatable.",
    )
    calibration_study_review.add_argument(
        "--select",
        required=True,
        metavar="CANDIDATE_ID",
        help=("Choose an eligible candidate. For interrupted preparation, repeat the recorded "
              "candidate ID to finish preparation only. No fit starts."),
    )

    validation_study_init = subparsers.add_parser(
        "reference-validation-study-init",
        help=(
            "Create a frozen post-pilot finalist validation and resampling study "
            "without starting a process."
        ),
    )
    validation_study_init.add_argument(
        "config",
        type=Path,
        help="Completed pilot-calibrated Deformetrica atlas configuration.",
    )
    validation_study_init.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New Validation Lab directory; it is never overwritten.",
    )
    validation_study_init.add_argument(
        "--holdout-fraction",
        type=float,
        default=0.20,
        help="Untouched subject fraction reserved before validation (default: 0.20).",
    )
    validation_study_init.add_argument(
        "--resamples",
        type=int,
        default=5,
        help="Predeclared training-cohort resamples (default: 5).",
    )
    validation_study_init.add_argument(
        "--resample-fraction",
        type=float,
        default=0.80,
        help="Training subjects per resample (default: 0.80).",
    )
    validation_study_init.add_argument(
        "--max-iterations",
        type=int,
        help="Optional validation override; default is the calibrated config value.",
    )

    validation_width_extension = subparsers.add_parser(
        "reference-validation-width-refinement-extend",
        help=(
            "Add one bounded width-refinement finalist to a completed Validation Lab "
            "while reusing all verified parent runs."
        ),
    )
    validation_width_extension.add_argument(
        "parent_study_directory",
        type=Path,
        help="Completed parent Validation Lab directory.",
    )
    validation_width_extension.add_argument(
        "refinement_study_directory",
        type=Path,
        help="Completed bounded calibration search-extension study directory.",
    )
    validation_width_extension.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New Validation Lab extension directory; it is never overwritten.",
    )
    validation_width_extension.add_argument(
        "--max-iterations",
        type=int,
        help="Optional override for only the new finalist runs.",
    )

    validation_study_status = subparsers.add_parser(
        "reference-validation-study-status",
        help="Verify and show one Validation Lab study and report status.",
    )
    validation_study_status.add_argument("study_directory", type=Path)
    validation_study_status.add_argument("--json", action="store_true")

    sensitivity_assess = subparsers.add_parser(
        "reference-sensitivity-assess",
        help=(
            "Assess template, high-residual-subject, PCA, and search-boundary "
            "sensitivity from completed Validation Lab runs without starting an atlas."
        ),
    )
    sensitivity_assess.add_argument("study_directory", type=Path)
    sensitivity_assess.add_argument(
        "--output",
        type=Path,
        help="Absent output directory (default: sibling STUDY-sensitivity).",
    )
    sensitivity_assess.add_argument(
        "--template-margin-multiplier",
        type=float,
        default=1.0,
        help="Multiplier for the Validation Lab practical geometric margin (default: 1).",
    )
    sensitivity_assess.add_argument(
        "--outlier-fraction",
        type=float,
        default=0.10,
        help="Upper residual fraction compared between finalists (default: 0.10).",
    )
    sensitivity_assess.add_argument(
        "--minimum-outlier-jaccard",
        type=float,
        default=0.50,
        help="Engineering overlap gate for high-residual subjects (default: 0.50).",
    )
    sensitivity_assess.add_argument(
        "--pca-variance-target",
        type=float,
        default=0.90,
        help="Cumulative variance target used per paired PCA (default: 0.90).",
    )
    sensitivity_assess.add_argument(
        "--minimum-pca-similarity",
        type=float,
        default=0.95,
        help="Engineering gate for PCA CKA and distance-rank correlation (default: 0.95).",
    )

    sensitivity_verify = subparsers.add_parser(
        "reference-sensitivity-verify",
        help="Reverify and exactly recompute an existing sensitivity assessment.",
    )
    sensitivity_verify.add_argument("assessment_directory", type=Path)

    width_refinement_init = subparsers.add_parser(
        "reference-width-refinement-study-init",
        help=(
            "Freeze an axis-separated seven-candidate pilot around a preferred "
            "Validation Lab width boundary without starting an atlas."
        ),
    )
    width_refinement_init.add_argument("validation_study_directory", type=Path)
    width_refinement_init.add_argument("sensitivity_assessment_directory", type=Path)
    width_refinement_init.add_argument("--output", required=True, type=Path)
    width_refinement_init.add_argument(
        "--pilot-max-iterations",
        type=int,
        default=150,
        help="Iteration cap for each local pilot candidate (default: 150).",
    )

    template_robustness_init = subparsers.add_parser(
        "reference-template-robustness-init",
        help=(
            "Freeze baseline and geometry-diverse initial-template arms without "
            "starting an atlas."
        ),
    )
    template_robustness_init.add_argument("config", type=Path)
    template_robustness_init.add_argument("--output", required=True, type=Path)
    template_robustness_init.add_argument(
        "--starts",
        type=int,
        default=3,
        help="Total starts including the configured baseline (default: 3; maximum: 4).",
    )
    template_robustness_init.add_argument("--max-iterations", type=int)
    template_robustness_init.add_argument(
        "--template-p95-margin",
        type=float,
        help="Explicit template displacement gate; default is 0.5%% of template diagonal.",
    )
    template_robustness_init.add_argument(
        "--minimum-pca-similarity",
        type=float,
        default=0.95,
        help="Engineering gate for PCA CKA and distance-rank correlation (default: 0.95).",
    )
    template_robustness_status = subparsers.add_parser(
        "reference-template-robustness-status",
        help="Verify and show one frozen multi-start template study.",
    )
    template_robustness_status.add_argument("study_directory", type=Path)
    template_robustness_status.add_argument("--json", action="store_true")
    template_robustness_run = subparsers.add_parser(
        "reference-template-robustness-run",
        help="Run or safely resume every frozen multi-start arm sequentially.",
    )
    template_robustness_run.add_argument("study_directory", type=Path)

    validation_study_run = subparsers.add_parser(
        "reference-validation-study-run",
        help="Run or resume every frozen Validation Lab comparison.",
    )
    validation_study_run.add_argument("study_directory", type=Path)

    validation_recovery_export = subparsers.add_parser(
        "reference-validation-evidence-export",
        help=(
            "Re-evaluate one completed validation or holdout backend after an evaluation "
            "failure or an unclosed study start. Writes a separate evidence bundle."
        ),
    )
    validation_recovery_export.add_argument("study_directory", type=Path)
    validation_recovery_export.add_argument("--run-id", required=True)
    validation_recovery_export.add_argument("--output", required=True, type=Path)
    validation_recovery_adopt = subparsers.add_parser(
        "reference-validation-evidence-adopt",
        help="Adopt verified validation or holdout evidence after planned execution has ended.",
    )
    validation_recovery_adopt.add_argument("study_directory", type=Path)
    validation_recovery_adopt.add_argument("recovery", type=Path)
    validation_recovery_adopt.add_argument("--expect-sha256", required=True)

    holdout_study_init = subparsers.add_parser(
        "reference-holdout-study-init",
        help=(
            "Bind completed training-only finalist models and prepare fixed-template "
            "registration of the untouched Validation Lab holdout."
        ),
    )
    holdout_study_init.add_argument("validation_study_directory", type=Path)
    holdout_study_init.add_argument(
        "--max-iterations",
        type=int,
        help="Optional holdout override; default is the parent validation value.",
    )

    holdout_study_status = subparsers.add_parser(
        "reference-holdout-study-status",
        help="Verify and show one fixed-template holdout study and report status.",
    )
    holdout_study_status.add_argument("study_directory", type=Path)
    holdout_study_status.add_argument("--json", action="store_true")

    holdout_study_run = subparsers.add_parser(
        "reference-holdout-study-run",
        help="Run or resume every frozen fixed-template holdout registration.",
    )
    holdout_study_run.add_argument("study_directory", type=Path)

    validation_synthetic_create = subparsers.add_parser(
        "reference-validation-synthetic-create",
        help="Create independent analytic local/global/mixed ground-truth meshes.",
    )
    validation_synthetic_create.add_argument("template", type=Path)
    validation_synthetic_create.add_argument("--output", required=True, type=Path)
    validation_synthetic_create.add_argument(
        "--subjects-per-family",
        type=int,
        default=6,
        help="Known-correspondence subjects per deformation family (default: 6).",
    )

    validation_synthetic_evaluate = subparsers.add_parser(
        "reference-validation-synthetic-evaluate",
        help="Compare one recovered mesh with ordered synthetic ground truth.",
    )
    validation_synthetic_evaluate.add_argument("recovered", type=Path)
    validation_synthetic_evaluate.add_argument("truth", type=Path)

    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate an atlas configuration before any computation starts.",
    )
    validate_parser.add_argument("config", type=Path, help="Path to an atlas YAML file.")
    validate_parser.add_argument(
        "--schema-only",
        action="store_true",
        help="Validate parameter structure without requiring input files to exist.",
    )
    validate_parser.add_argument(
        "--report",
        nargs="?",
        type=Path,
        const=_AUTO_REPORT,
        help="Write a self-contained HTML report; optionally choose its path.",
    )
    validate_parser.add_argument(
        "--force-report",
        action="store_true",
        help="Explicitly replace an existing preflight report.",
    )
    reference_plan_parser = subparsers.add_parser(
        "reference-plan",
        help="Print the exact read-only preparation plan for one explicit run ID.",
    )
    reference_plan_parser.add_argument(
        "config", type=Path, help="Path to a reference atlas YAML file."
    )
    reference_plan_parser.add_argument(
        "--run-id",
        required=True,
        help="Explicit future run identifier; no destination is created.",
    )
    reference_plan_parser.add_argument(
        "--report",
        type=Path,
        help="Write a new self-contained HTML review page without replacing any file.",
    )
    reference_plan_verify_parser = subparsers.add_parser(
        "reference-plan-verify",
        help="Strictly verify saved reference preparation JSON and optional HTML.",
    )
    reference_plan_verify_parser.add_argument(
        "plan", type=Path, help="Saved reference preparation plan JSON file."
    )
    reference_plan_verify_parser.add_argument(
        "--report",
        type=Path,
        help="Optional saved HTML review page to compare with exact regeneration.",
    )
    reference_plan_verify_parser.add_argument(
        "--expect-fingerprint",
        help="Optional externally recorded canonical plan SHA-256.",
    )
    reference_plan_verify_parser.add_argument(
        "--output",
        type=Path,
        help=(
            "Write exact verification evidence to a new file; an existing path is never replaced."
        ),
    )
    reference_plan_approve_parser = subparsers.add_parser(
        "reference-plan-approve",
        help="Bind preparation-only approval to one freshly recomputed exact plan.",
    )
    reference_plan_approve_parser.add_argument(
        "config", type=Path, help="Path to the current reference atlas YAML file."
    )
    reference_plan_approve_parser.add_argument(
        "--run-id",
        required=True,
        help="Exact future run identifier reviewed in the approved plan.",
    )
    reference_plan_approve_parser.add_argument(
        "--approve-fingerprint",
        required=True,
        help="Canonical SHA-256 copied from the previously reviewed exact plan.",
    )
    reference_plan_approve_parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New immutable approval request JSON; an existing path is never replaced.",
    )
    reference_plan_approval_verify_parser = subparsers.add_parser(
        "reference-plan-approval-verify",
        help="Strictly verify a saved preparation-only approval without mutation.",
    )
    reference_plan_approval_verify_parser.add_argument(
        "request", type=Path, help="Saved reference preparation approval request JSON."
    )
    reference_plan_approval_verify_parser.add_argument(
        "--current-config",
        type=Path,
        help="Also require a fresh current plan to match the embedded approved plan exactly.",
    )
    reference_plan_approval_verify_parser.add_argument(
        "--output",
        type=Path,
        help=(
            "Write exact verification evidence to a new file; an existing path is never replaced."
        ),
    )
    reference_preparation_status_parser = subparsers.add_parser(
        "reference-preparation-status",
        help="Read-only classify exact state for one hash-bound preparation approval.",
    )
    reference_preparation_status_parser.add_argument(
        "request", type=Path, help="Saved reference preparation approval request JSON."
    )
    reference_preparation_status_parser.add_argument(
        "--current-config",
        type=Path,
        required=True,
        help="Current config that must still exactly reproduce the approved plan.",
    )
    reference_preparation_status_parser.add_argument(
        "--expect-request-sha256",
        required=True,
        help="Independently recorded SHA-256 of the complete approval-request file.",
    )
    reference_preparation_status_output = (
        reference_preparation_status_parser.add_mutually_exclusive_group()
    )
    reference_preparation_status_output.add_argument(
        "--json",
        action="store_true",
        help="Print the complete versioned machine-readable reconciliation report.",
    )
    reference_preparation_status_output.add_argument(
        "--output",
        type=Path,
        help="Write exact report bytes to a new file; an existing path is never replaced.",
    )
    reference_preparation_status_verify_parser = subparsers.add_parser(
        "reference-preparation-status-verify",
        help="Strictly verify one saved reconciliation report without external-state reads.",
    )
    reference_preparation_status_verify_parser.add_argument(
        "report", type=Path, help="Saved deterministic reconciliation report JSON."
    )
    reference_preparation_status_verify_parser.add_argument(
        "--expect-report-sha256",
        required=True,
        help="Independently recorded SHA-256 of the complete saved report file.",
    )
    reference_preparation_status_verify_parser.add_argument(
        "--output",
        type=Path,
        help=(
            "Write exact verification evidence to a new file; an existing path is never replaced."
        ),
    )
    reference_prepare_approved_parser = subparsers.add_parser(
        "reference-prepare-approved",
        help="Atomically prepare one externally hash-bound approval without execution.",
    )
    reference_prepare_approved_parser.add_argument(
        "request", type=Path, help="Saved preparation-only approval request JSON."
    )
    reference_prepare_approved_parser.add_argument(
        "--current-config",
        type=Path,
        required=True,
        help="Current reference atlas config that must exactly reproduce the approved plan.",
    )
    reference_prepare_approved_parser.add_argument(
        "--expect-request-sha256",
        required=True,
        help="Independently recorded SHA-256 of the complete approval-request file.",
    )
    prepare_parser = subparsers.add_parser(
        "prepare",
        help="Create a new immutable run directory without starting computation.",
    )
    prepare_parser.add_argument("config", type=Path, help="Path to an atlas YAML file.")
    prepare_parser.add_argument("--run-id", help="Explicit unique run identifier.")
    prepare_parser.add_argument(
        "--output-directory",
        type=Path,
        help="Override the configured run root for this preparation.",
    )

    execute_parser = subparsers.add_parser(
        "execute",
        help="Verify and execute a prepared run exactly once.",
    )
    execute_parser.add_argument("run_directory", type=Path)

    run_parser = subparsers.add_parser(
        "run",
        help="Prepare a new run directory and execute it immediately.",
    )
    run_parser.add_argument("config", type=Path, help="Path to an atlas YAML file.")
    run_parser.add_argument("--run-id", help="Explicit unique run identifier.")
    run_parser.add_argument(
        "--output-directory",
        type=Path,
        help="Override the configured run root for this run.",
    )

    snapshot_parser = subparsers.add_parser(
        "analyse-snapshot", help="Reconstruct and analyse an immutable joint atlas snapshot.",
    )
    snapshot_parser.add_argument("run_directory", type=Path)
    snapshot_parser.add_argument("--iteration", type=int, required=True)

    resume_parser = subparsers.add_parser(
        "resume",
        help="Create and execute an immutable successor from an inventoried checkpoint.",
    )
    resume_parser.add_argument("source_run", type=Path)
    resume_parser.add_argument("--run-id", help="Explicit unique successor run identifier.")
    _add_joint_stop_options(resume_parser)
    resume_parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="Prepare the successor without starting Deformetrica.",
    )

    recover_parser = subparsers.add_parser(
        "recover",
        help="Reconcile a saved terminal result or record an abandoned run as interrupted.",
    )
    recover_parser.add_argument("run_directory", type=Path)
    recover_parser.add_argument(
        "--reason",
        required=True,
        help="Human-readable explanation of the unclean stop.",
    )
    recover_parser.add_argument(
        "--confirm-process-stopped",
        action="store_true",
        help="Confirm that no Deformetrica process is still writing to this run.",
    )

    status_parser = subparsers.add_parser(
        "status",
        help="Read the latest append-only lifecycle state for a run.",
    )
    status_parser.add_argument("run_directory", type=Path)

    report_parser = subparsers.add_parser(
        "report",
        help="Create a self-contained HTML convergence and result report.",
    )
    report_parser.add_argument("run_directory", type=Path)
    report_parser.add_argument(
        "--output",
        type=Path,
        help="Report destination (default: RUN_DIRECTORY/result-report.html).",
    )
    report_parser.add_argument(
        "--force",
        action="store_true",
        help="Explicitly replace an existing DiffeoForge result report.",
    )

    scientific_report_parser = subparsers.add_parser(
        "scientific-report",
        help=(
            "Create an evidence-bound scientific atlas report with methods, claim matrix, "
            "subject QC, and optional robustness evidence."
        ),
    )
    scientific_report_parser.add_argument("run_directory", type=Path)
    scientific_report_parser.add_argument(
        "--validation-study",
        type=Path,
        help="Completed neighboring-parameter Validation Lab directory.",
    )
    scientific_report_parser.add_argument(
        "--sensitivity-assessment",
        type=Path,
        help="Verified automatic sensitivity assessment derived from the Validation Lab.",
    )
    scientific_report_parser.add_argument(
        "--template-robustness",
        type=Path,
        help="Completed multi-start initial-template robustness study.",
    )
    scientific_report_parser.add_argument(
        "--holdout-study",
        type=Path,
        help="Completed fixed-template heldout-confirmation directory.",
    )
    scientific_report_parser.add_argument(
        "--pca-stability",
        type=Path,
        help="Verified PCA-stability artifact directory.",
    )
    scientific_report_parser.add_argument(
        "--decision-review",
        type=Path,
        help=(
            "Source-bound registration-QC review JSON. If omitted, the latest review "
            "for the run is used when available."
        ),
    )
    scientific_report_parser.add_argument(
        "--output",
        type=Path,
        help="Absent output directory (default: sibling RUN-scientific-report).",
    )

    scientific_report_verify_parser = subparsers.add_parser(
        "scientific-report-verify",
        help="Reverify a scientific report, its exact inventory, and all source hashes.",
    )
    scientific_report_verify_parser.add_argument("report_directory", type=Path)

    publication_parser = subparsers.add_parser(
        "publication-export",
        help=(
            "Package verified figures, tables, template/PCA endpoint meshes, and a "
            "scientific report without rerunning the atlas."
        ),
    )
    publication_parser.add_argument("run_directory", type=Path)
    publication_parser.add_argument("--output", type=Path)
    publication_parser.add_argument("--validation-study", type=Path)
    publication_parser.add_argument("--sensitivity-assessment", type=Path)
    publication_parser.add_argument("--template-robustness", type=Path)
    publication_parser.add_argument("--holdout-study", type=Path)
    publication_parser.add_argument("--pca-stability", type=Path)
    publication_parser.add_argument("--decision-review", type=Path)
    publication_parser.add_argument(
        "--include-reconstructions",
        action="store_true",
        help="Also copy every verified subject reconstruction (can be large).",
    )
    publication_verify_parser = subparsers.add_parser(
        "publication-verify",
        help="Reverify a publication bundle, its nested report, source run, and hashes.",
    )
    publication_verify_parser.add_argument("publication_directory", type=Path)

    atlas_comparison_parser = subparsers.add_parser(
        "atlas-compare",
        help=(
            "Quantitatively compare two verified atlas/PCA results without selecting "
            "an automatic winner."
        ),
    )
    atlas_comparison_parser.add_argument("first_run", type=Path)
    atlas_comparison_parser.add_argument("second_run", type=Path)
    atlas_comparison_parser.add_argument("--output", required=True, type=Path)
    atlas_comparison_parser.add_argument("--first-label", default="first")
    atlas_comparison_parser.add_argument("--second-label", default="second")
    atlas_comparison_parser.add_argument(
        "--variance-target",
        type=float,
        default=0.90,
        help="Cumulative variance target per paired PCA (default: 0.90).",
    )
    atlas_comparison_verify_parser = subparsers.add_parser(
        "atlas-compare-verify",
        help="Reverify both source runs and exactly recompute an atlas comparison.",
    )
    atlas_comparison_verify_parser.add_argument("comparison_directory", type=Path)

    compare_parser = subparsers.add_parser(
        "compare-reference",
        help="Compare selected run outputs with a versioned numerical reference.",
    )
    compare_parser.add_argument("run_directory", type=Path)
    compare_parser.add_argument("reference_directory", type=Path)
    return parser


def _prompt_units() -> str:
    if not sys.stdin.isatty():
        raise ConfigurationError(
            "--units is required when diffeoforge init is not running interactively."
        )
    print("Choose the coordinate unit used by every mesh:")
    for index, unit in enumerate(SUPPORTED_UNITS, start=1):
        print(f"  {index}. {unit}")
    value = input("Unit number or name: ").strip()
    if value.isdigit() and 1 <= int(value) <= len(SUPPORTED_UNITS):
        return SUPPORTED_UNITS[int(value) - 1]
    if value in SUPPORTED_UNITS:
        return value
    raise ConfigurationError(f"Unsupported unit: {value!r}")


def _prompt_template(mesh_directory: Path) -> Path | None:
    detected = detect_template(mesh_directory)
    if detected is not None:
        return detected
    if not sys.stdin.isatty():
        return None
    value = input(
        "No template.vtk was found. Enter the template path relative to the mesh directory: "
    ).strip()
    return Path(value) if value else None


def _study_run_error(error: Exception, events: set[str]) -> int:
    """Keep preflight/configuration errors distinct from failed execution."""
    print(f"ERROR: {error}", file=sys.stderr)
    if events or isinstance(error, (StudyEvidenceError, OSError, RuntimeError)):
        return 1
    return 2


def _study_run_outcome(result, events: set[str], *, calibration: bool = False) -> int:
    """Check technical completion without interpreting the scientific verdict."""
    from diffeoforge import pilot_adaptive_run as adaptive

    bounded = calibration and adaptive.marker(getattr(result, "attachment_comparison", None) or {})
    # A safe cancellation and a failed run can both leave ready_to_retry.
    # A bounded action also interrupts candidates at an automatic deadline.
    if "adaptive_cancelled" in events or (
        not bounded and events.intersection({"run_interrupted", "candidate_interrupted"})
    ):
        print("Study execution cancelled. Completed work is preserved.", file=sys.stderr)
        return 130
    if bounded:
        # --complete can return an existing review snapshot without replaying
        # the adaptive callback. Always verify its journal and reservations.
        try:
            adaptive.verify_execution(result)
        except adaptive.EVIDENCE_ERRORS as error:
            print(f"ERROR: Adaptive execution failed or is incomplete. {error}", file=sys.stderr)
            return 1
        complete = result.status in {"ready", "awaiting_review"}
    elif calibration and result.status == "awaiting_review":
        # A stage ends at the visual review gate, including with --complete.
        states = {candidate.status for candidate in result.candidates}
        complete = "completed" in states and states <= {
            "completed", "superseded", "screened_out", "screen_deferred",
        }
    elif result.status == "completed":
        outputs = (result.report_json_path, result.report_html_path)
        if calibration:
            outputs += (result.final_config_path,)
        complete = all(path is not None and path.is_file() for path in outputs)
        if not calibration:
            complete = (
                complete and result.assessment is not None
                and result.completed_run_count == len(result.runs) > 0
            )
    else:
        complete = False
    if not complete or events.intersection({"run_failed", "candidate_failed"}):
        print(
            f"ERROR: Study execution failed or is incomplete (status: {result.status}).",
            file=sys.stderr,
        )
        return 1
    return 0


def _execution_outcome(run_directory: Path, return_code: int) -> int:
    snapshot = run_status(run_directory)
    if snapshot["status"] == "interrupted":
        result = snapshot.get("result") or {}
        checkpoint = result.get("checkpoint") or {}
        print("Run interrupted safely.", file=sys.stderr)
        if checkpoint.get("available"):
            print(
                "Checkpoint integrity matches the output inventory. Resume with: "
                f'diffeoforge resume "{run_directory}"',
                file=sys.stderr,
            )
        else:
            print(
                "No checkpoint was written before the interruption; this run cannot be resumed.",
                file=sys.stderr,
            )
        return 130
    if return_code != 0:
        print(f"ERROR: Deformetrica returned {return_code}.", file=sys.stderr)
        return 3
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    if argv is None:
        # Windows pipes can default to a code page that cannot represent a valid
        # project path. Keep terminals and streams supplied by embedders untouched.
        for stream, original in ((sys.stdout, sys.__stdout__), (sys.stderr, sys.__stderr__)):
            if stream is not original or not isinstance(stream, io.TextIOWrapper):
                continue
            if not stream.isatty() and stream.encoding != "utf-8":
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")

    args = build_parser().parse_args(argv)

    if args.command in {"mesh-resolution-study-create", "mesh-resolution-study-assess"}:
        try:
            from diffeoforge.mesh_resolution_study import assess_study, freeze_study
            from diffeoforge.strict_json import load_strict_json_object

            if args.command == "mesh-resolution-study-create":
                result = freeze_study(args.plan, args.output)
            else:
                assignments = load_strict_json_object(
                    args.assignments.read_bytes(), args.assignments, label="Mesh-level assignments"
                )
                result = assess_study(args.study, assignments, args.output)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(result)
        return 0

    if args.command == "landmarks-import-txt":
        try:
            from diffeoforge.analysis.landmarks import import_landmark_txt_folder

            mesh_directory = args.mesh_directory.expanduser().resolve()
            if not mesh_directory.is_dir():
                raise ConfigurationError(f"Mesh folder does not exist: {mesh_directory}")
            mesh_files = tuple(
                path.resolve()
                for path in sorted(
                    mesh_directory.glob(args.mesh_pattern),
                    key=lambda path: path.name.casefold(),
                )
                if path.is_file() and is_supported_surface_path(path)
            )
            if len(mesh_files) < 2:
                raise ConfigurationError(
                    "Landmark TXT import requires at least two supported meshes matching "
                    f"{args.mesh_pattern!r}"
                )
            result = import_landmark_txt_folder(
                args.txt_directory,
                mesh_files,
                args.output,
                overwrite=args.force,
            )
        except (OSError, ConfigurationError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Landmark CSV created: {result.csv_path}")
        print(f"Matched meshes/TXT files: {len(result.mesh_files)}")
        print(f"Ordered landmarks per mesh: {len(result.landmark_labels)}")
        if result.ignored_txt_files:
            print(f"Unmatched TXT files ignored: {len(result.ignored_txt_files)}")
        print("Coordinates were preserved exactly; no unit conversion or sliding was applied.")
        return 0

    if args.command == "landmarks-import-fcsv":
        try:
            from diffeoforge.analysis.landmarks import import_landmark_fcsv_folder

            mesh_directory = args.mesh_directory.expanduser().resolve()
            if not mesh_directory.is_dir():
                raise ConfigurationError(f"Mesh folder does not exist: {mesh_directory}")
            mesh_files = tuple(
                path.resolve()
                for path in sorted(
                    mesh_directory.glob(args.mesh_pattern),
                    key=lambda path: path.name.casefold(),
                )
                if path.is_file() and is_supported_surface_path(path)
            )
            if len(mesh_files) < 2:
                raise ConfigurationError(
                    "Landmark FCSV import requires at least two supported meshes matching "
                    f"{args.mesh_pattern!r}"
                )
            result = import_landmark_fcsv_folder(
                args.fcsv_directory,
                mesh_files,
                args.output,
                overwrite=args.force,
            )
        except (OSError, ConfigurationError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Landmark CSV created: {result.csv_path}")
        print(f"Matched meshes/FCSV files: {len(result.mesh_files)}")
        print(f"Ordered defined points per mesh: {len(result.landmark_labels)}")
        print(f"Declared coordinate system: {result.coordinate_system}")
        if result.ignored_fcsv_files:
            print(f"Unmatched FCSV files ignored: {len(result.ignored_fcsv_files)}")
        print(
            "Coordinates were preserved exactly; no RAS/LPS conversion, unit conversion, "
            "or semilandmark sliding was applied."
        )
        return 0

    if args.command == "landmarks-import-json":
        try:
            from diffeoforge.analysis.slicer_json import import_landmark_json_folder

            mesh_directory = args.mesh_directory.expanduser().resolve()
            if not mesh_directory.is_dir():
                raise ConfigurationError(f"Mesh folder does not exist: {mesh_directory}")
            mesh_files = tuple(
                path.resolve()
                for path in sorted(
                    mesh_directory.glob(args.mesh_pattern),
                    key=lambda path: path.name.casefold(),
                )
                if path.is_file() and is_supported_surface_path(path)
            )
            result = import_landmark_json_folder(
                args.json_directory, mesh_files, args.output, overwrite=args.force,
            )
        except (OSError, ConfigurationError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Landmark CSV created: {result.csv_path}")
        print(f"Matched meshes/JSON files: {len(result.mesh_files)}")
        print(f"Ordered defined points per mesh: {len(result.landmark_labels)}")
        print(f"Declared coordinate system: {result.coordinate_system}")
        print(f"Coordinate units: {result.units_label}")
        if result.ignored_json_files:
            print(f"Unmatched JSON files ignored: {len(result.ignored_json_files)}")
        print(
            "Coordinates were preserved exactly; no RAS/LPS conversion, unit conversion, "
            "or semilandmark sliding was applied. Point order defines homology. "
            "Confirm mesh coordinate frame and units in the GPA preview."
        )
        return 0

    if args.command == "doctor":
        report = run_doctor(args.workspace, engine=args.engine, image=args.image)
        if args.json:
            print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
        else:
            for check in report.checks:
                print(f"[{check.status.upper():4}] {check.label}: {check.summary}")
                if check.guidance:
                    print(f"       -> {check.guidance}")
            print(f"Overall status: {report.status}")
        return 0 if report.ready else 1

    if args.command == "init":
        try:
            joint_policy = _joint_policy_from_args(args)
            units = args.units or _prompt_units()
            template = args.template or _prompt_template(args.mesh_directory)
            report_path = default_preflight_report_path(args.config)
            if not args.no_report and report_path.exists() and not args.force:
                raise ConfigurationError(
                    f"Preflight report already exists and will not be overwritten: {report_path}"
                )
            result = initialize_project(
                args.mesh_directory,
                units=units,
                config_path=args.config,
                template=template,
                subject_pattern=args.subject_pattern,
                project_name=args.project_name,
                runs_directory=args.runs_directory,
                attachment_kernel_width=args.attachment_kernel_width,
                deformation_kernel_width=args.deformation_kernel_width,
                initial_control_point_spacing=args.control_point_spacing,
                noise_std=args.noise_std,
                joint_iteration_limit=args.iteration_limit,
                joint_policy=joint_policy,
                device=args.device,
                threads=args.threads,
                random_seed=args.random_seed,
                image=args.image,
                overwrite=args.force,
            )
            print(f"Configuration created: {result.config_path}")
            print(f"Template: {result.preflight.inputs.template}")
            print(f"Subject meshes: {len(result.preflight.subjects)}")
            if result.derived_parameters:
                print(
                    "WARNING: exploratory geometry-scaled values were generated for: "
                    + ", ".join(result.derived_parameters)
                )
                print("Review these values before scientific use.")
            if not args.no_report:
                written_report = write_preflight_report(
                    result.preflight,
                    report_path,
                    overwrite=args.force,
                )
                print(f"Preflight report: {written_report}")
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca":
        try:
            from diffeoforge.reference_pca import (
                verify_reference_pca_bundle,
                write_reference_pca_bundle,
            )

            bundle = write_reference_pca_bundle(
                args.run_directory,
                args.output,
                pca_components=args.components,
                method_id=args.method,
            )
            verified = verify_reference_pca_bundle(bundle, source_run=args.run_directory)
            print(f"Verified Deformetrica momenta PCA created: {bundle}")
            print(f"Subjects: {verified.manifest['inputs']['subjects']}")
            print(f"Control points: {verified.manifest['inputs']['control_point_count']}")
            print(f"Components: {verified.pca.number_of_components}")
            print(f"PCA method: {verified.manifest['pca']['method']}")
            print(f"PCA scores: {bundle / verified.manifest['pca']['scores_path']}")
            print(f"PCA scree plot: {bundle / verified.manifest['pca']['plots']['scree_path']}")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca-verify":
        try:
            from diffeoforge.reference_pca import verify_reference_pca_bundle

            verified = verify_reference_pca_bundle(
                args.bundle_directory,
                source_run=args.source_run,
            )
            print(f"Deformetrica momenta PCA verified: {verified.bundle_directory}")
            print(f"Subjects: {verified.manifest['inputs']['subjects']}")
            print(f"Components: {verified.pca.number_of_components}")
            print("Raw parameter hashes and recomputed PCA tables match.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-shape-space-comparison":
        try:
            from diffeoforge.reference_shape_space_comparison import (
                ALL_METHOD_IDS,
                COMPATIBILITY_METHOD_IDS,
                EXPLORATORY_METHOD_IDS,
                QUICK_METHOD_IDS,
                write_reference_shape_space_comparison,
            )

            presets = {
                "quick": QUICK_METHOD_IDS,
                "compatibility": COMPATIBILITY_METHOD_IDS,
                "exploratory": EXPLORATORY_METHOD_IDS,
                "all": ALL_METHOD_IDS,
            }
            method_ids = tuple(args.method) if args.method else presets[args.preset]
            artifact = write_reference_shape_space_comparison(
                args.run_directory,
                args.output,
                maximum_exported_components=args.exported_components,
                method_ids=method_ids,
            )
            print(f"Verified shape-space comparison created: {artifact}")
            print(f"Selected methods: {', '.join(method_ids)}")
            print("The quick preset is the validated default plus its essential PCoA check.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-shape-space-comparison-verify":
        try:
            from diffeoforge.reference_shape_space_comparison import (
                verify_reference_shape_space_comparison,
            )

            artifact = verify_reference_shape_space_comparison(args.artifact_directory)
            print(f"Shape-space comparison verified: {artifact.artifact_directory}")
            print(
                "Default decision: "
                f"{artifact.manifest['default_decision']['status']}"
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca-deformation-design":
        try:
            from diffeoforge.reference_pca_deformations import (
                create_reference_pca_deformation_design,
                verify_reference_pca_deformation_design,
            )

            destination = create_reference_pca_deformation_design(
                args.run_directory,
                args.output,
                pca_bundle=args.pca_bundle,
                components=args.components,
                standard_deviations=args.standard_deviations,
            )
            design = verify_reference_pca_deformation_design(
                destination,
                source_run=args.run_directory,
            )
            shooting = design["shooting"]
            print(f"Prospective reference PCA Shooting design created: {destination}")
            print(f"Endpoint momenta: {shooting['endpoint_count']}")
            print(f"Requested PCs: {shooting['requested_components']}")
            print(f"Endpoint distance: ±{shooting['standard_deviations']} SD")
            print("No Deformetrica process was started and no endpoint mesh exists yet.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca-deformation-design-verify":
        try:
            from diffeoforge.reference_pca_deformations import (
                verify_reference_pca_deformation_design,
            )

            design = verify_reference_pca_deformation_design(
                args.design_directory,
                source_run=args.source_run,
            )
            print(f"Reference PCA Shooting design verified: {args.design_directory.resolve()}")
            print(f"Endpoint momenta: {design['shooting']['endpoint_count']}")
            print("Exact PCA recomputation and source bindings match; no run is claimed.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca-deformation-run":
        try:
            from diffeoforge.reference_pca_deformations import (
                execute_reference_pca_deformation_design,
                verify_reference_pca_deformation_result,
            )

            result_directory = execute_reference_pca_deformation_design(
                args.design_directory,
                args.output,
                timeout_seconds=args.timeout_seconds,
            )
            result = verify_reference_pca_deformation_result(result_directory)
            print(f"Verified reference PCA deformation result: {result_directory}")
            print(f"Deformetrica Shooting endpoints: {len(result['endpoints'])}")
            print(f"Elapsed: {result['execution']['duration_seconds']:.1f} seconds")
            print("Endpoint meshes are structural visualizations, not biological validation.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca-deformation-verify":
        try:
            from diffeoforge.reference_pca_deformations import (
                verify_reference_pca_deformation_result,
            )

            result = verify_reference_pca_deformation_result(
                args.result_directory,
                source_run=args.source_run,
            )
            print(f"Reference PCA deformation result verified: {args.result_directory.resolve()}")
            print(f"Deformetrica Shooting endpoints: {len(result['endpoints'])}")
            print("Nested design, source bindings, inventory, hashes, and VTK topology match.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca-stability":
        try:
            from diffeoforge.reference_pca_stability import (
                verify_reference_pca_stability,
                write_reference_pca_stability,
            )

            artifact = write_reference_pca_stability(
                args.reference_bundle,
                args.comparison_bundle,
                args.output,
                variance_target=args.variance_target,
                component_count=args.components,
            )
            verified = verify_reference_pca_stability(artifact)
            print(f"Verified paired PCA stability evidence created: {artifact}")
            print(f"Score linear CKA: {verified.evidence.score_linear_cka:.9g}")
            print(
                "Score distance-rank correlation: "
                f"{verified.evidence.score_distance_rank_correlation:.9g}"
            )
            if verified.evidence.feature_subspace_available:
                print(
                    "Minimum principal cosine: "
                    f"{verified.evidence.minimum_principal_cosine:.9g}"
                )
            else:
                print(
                    "Feature-subspace comparison unavailable: "
                    f"{verified.evidence.feature_subspace_unavailable_reason}"
                )
            print("This is numerical stability evidence, not biological validation.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-pca-stability-verify":
        try:
            from diffeoforge.reference_pca_stability import (
                verify_reference_pca_stability,
            )

            verified = verify_reference_pca_stability(args.artifact_directory)
            print(f"Paired PCA stability evidence verified: {verified.artifact_directory}")
            print("Both PCA bundles and the exact stability calculation match.")
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "pca-metadata":
        try:
            artifact = write_pca_metadata_analysis(
                args.pca_bundle,
                args.metadata_csv,
                args.output,
                id_column=args.id_column,
                component_limit=args.components,
            )
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        analysis = artifact.manifest["analysis"]
        print(f"PCA metadata analysis created: {artifact.artifact_directory}")
        print(
            f"Matched subjects: {analysis['metadata']['subject_count']}; "
            f"metadata variables: {len(analysis['metadata']['columns'])}"
        )
        print("Metadata were joined after PCA; no atlas or shape axis was refitted.")
        return 0

    if args.command == "pca-metadata-verify":
        try:
            artifact = verify_pca_metadata_analysis(args.analysis_directory)
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"PCA metadata analysis verified: {artifact.artifact_directory}")
        print("Source PCA, metadata join, figures, tables, and hashes match.")
        return 0

    if args.command == "reference-validation-synthetic-create":
        try:
            manifest = write_synthetic_validation_benchmark(
                args.template,
                args.output,
                subjects_per_family=args.subjects_per_family,
            )
            print(f"Synthetic validation benchmark created: {manifest.parent}")
            print(f"Ground-truth manifest: {manifest}")
            print(
                "Ordered vertex correspondence is known; analytic anatomy is not a "
                "substitute for independent biological validation."
            )
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-validation-synthetic-evaluate":
        try:
            result = evaluate_synthetic_correspondence_error(args.recovered, args.truth)
            print(f"Known-correspondence vertices: {result.vertex_count}")
            print(f"Vertex RMSE: {result.vertex_rmse:.9g}")
            print(f"Vertex error p95: {result.vertex_p95:.9g}")
            print(f"Vertex error maximum: {result.vertex_maximum:.9g}")
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-validation-study-init":
        try:
            snapshot = create_reference_validation_study(
                args.config,
                args.output,
                holdout_fraction=args.holdout_fraction,
                resample_count=args.resamples,
                resample_fraction=args.resample_fraction,
                maximum_iterations=args.max_iterations,
            )
            print(f"Validation Lab study created: {snapshot.study_directory}")
            print(
                f"Frozen design: {len(snapshot.plan.finalists)} finalists; "
                f"{len(snapshot.plan.training_subjects)} training subjects; "
                f"{len(snapshot.plan.heldout_subjects)} untouched heldout subjects; "
                f"{len(snapshot.runs)} atlas runs."
            )
            print(f"Plan fingerprint: {snapshot.plan.fingerprint}")
            print("No process was started.")
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-validation-width-refinement-extend":
        try:
            snapshot = create_reference_validation_width_refinement_extension_study(
                args.parent_study_directory,
                args.refinement_study_directory,
                args.output,
                maximum_iterations=args.max_iterations,
            )
            inherited = sum(run.status == "completed" for run in snapshot.runs)
            pending = sum(run.status == "pending" for run in snapshot.runs)
            finalist = next(
                item
                for item in snapshot.plan.finalists
                if item.finalist_id == "width-refined"
            )
            print(f"Validation Lab extension created: {snapshot.study_directory}")
            print(
                f"Verified reuse: {inherited} parent runs; "
                f"new atlas runs pending: {pending}."
            )
            print(
                "Width-refined finalist: "
                + ", ".join(
                    f"{name}={value:.12g}"
                    for name, value in finalist.parameter_values
                )
            )
            print(f"Plan fingerprint: {snapshot.plan.fingerprint}")
            print("No process was started.")
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-validation-evidence-export":
        try:
            from diffeoforge.mesh import sha256_file
            from diffeoforge.reference_validation_recovery import (
                export_reference_validation_evidence_recovery,
            )

            def recovery_progress(label: str, completed: int, total: int) -> None:
                print(f"Evidence {completed}/{total}: {label}", flush=True)

            destination = export_reference_validation_evidence_recovery(
                args.study_directory, args.run_id, args.output,
                progress_callback=recovery_progress,
            )
            print(f"Recovered evidence: {destination}")
            print(f"SHA-256: {sha256_file(destination)}")
            print("No atlas was executed; source study and existing run artifacts are unchanged.")
        except (
            ConfigurationError, OSError, RuntimeError, TypeError, ValueError, KeyError
        ) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-validation-evidence-adopt":
        try:
            from diffeoforge.reference_validation_recovery import (
                adopt_reference_validation_evidence_recovery,
            )

            snapshot = adopt_reference_validation_evidence_recovery(
                args.study_directory, args.recovery, expected_sha256=args.expect_sha256,
            )
            print(
                f"Validation evidence adopted: {snapshot.completed_run_count}/{len(snapshot.runs)}"
            )
            print("No atlas was executed; historical events and run artifacts were preserved.")
        except (
            ConfigurationError, OSError, RuntimeError, TypeError, ValueError, KeyError
        ) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-validation-study-status":
        try:
            snapshot = load_reference_validation_study(args.study_directory)
            value = {
                "study_directory": str(snapshot.study_directory),
                "study_id": snapshot.study_id,
                "status": snapshot.status,
                "plan_fingerprint": snapshot.plan.fingerprint,
                "completed_run_count": snapshot.completed_run_count,
                "run_count": len(snapshot.runs),
                "runs": [
                    {
                        "run_id": run.run_id,
                        "finalist_id": run.finalist_id,
                        "cohort_id": run.cohort_id,
                        "status": run.status,
                        "attempts": run.attempts,
                        "error": run.error,
                    }
                    for run in snapshot.runs
                ],
                "assessment": (
                    None if snapshot.assessment is None else snapshot.assessment.as_manifest()
                ),
                "report_json_path": (
                    None if snapshot.report_json_path is None else str(snapshot.report_json_path)
                ),
                "report_html_path": (
                    None if snapshot.report_html_path is None else str(snapshot.report_html_path)
                ),
            }
            if args.json:
                print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))
            else:
                print(f"Validation Lab: {snapshot.study_directory}")
                print(f"Status: {snapshot.status}")
                print(f"Runs: {snapshot.completed_run_count}/{len(snapshot.runs)} complete")
                if snapshot.assessment is not None:
                    print(f"Evidence: {snapshot.assessment.confidence}")
                    print(
                        "Preferred finalist: "
                        f"{snapshot.assessment.recommended_finalist_id or 'none'}"
                    )
                if snapshot.report_html_path is not None:
                    print(f"Report: {snapshot.report_html_path}")
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-sensitivity-assess":
        try:
            artifact = write_reference_sensitivity_assessment(
                args.study_directory,
                args.output,
                template_margin_multiplier=args.template_margin_multiplier,
                outlier_fraction=args.outlier_fraction,
                minimum_outlier_jaccard=args.minimum_outlier_jaccard,
                variance_target=args.pca_variance_target,
                minimum_pca_similarity=args.minimum_pca_similarity,
            )
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Sensitivity status: {artifact.manifest['status']}")
        print(
            "Preferred parameter at tested boundary: "
            f"{artifact.manifest['gates']['preferred_parameter_at_tested_boundary']}"
        )
        print(f"Sensitivity assessment: {artifact.artifact_directory}")
        print("No atlas process was started.")
        return 0

    if args.command == "reference-sensitivity-verify":
        try:
            artifact = verify_reference_sensitivity_assessment(
                args.assessment_directory
            )
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Sensitivity assessment verified: {artifact.artifact_directory}")
        print(f"Sensitivity status: {artifact.manifest['status']}")
        print("All full-training source runs and metrics were exactly recomputed.")
        return 0

    if args.command == "reference-width-refinement-study-init":
        try:
            snapshot = create_reference_width_refinement_study(
                args.validation_study_directory,
                args.sensitivity_assessment_directory,
                args.output,
                pilot_max_iterations=args.pilot_max_iterations,
            )
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        assert snapshot.current_stage is not None
        print(f"Width-refinement pilot created: {snapshot.study_directory}")
        print(
            f"Frozen design: {len(snapshot.current_stage.candidates)} axis-separated "
            f"candidates; {snapshot.plan.pilot_subject_count} pilot subjects"
        )
        for candidate in snapshot.current_stage.candidates:
            values = ", ".join(
                f"{name}={value:.9g}"
                for name, value in candidate.parameter_values
            )
            print(f"  {candidate.candidate_id}: {values}")
        print(
            "No atlas process was started. Run the nested study with "
            "reference-calibration-study-run."
        )
        return 0

    if args.command == "reference-template-robustness-init":
        try:
            snapshot = create_reference_template_robustness_study(
                args.config,
                args.output,
                start_count=args.starts,
                maximum_iterations=args.max_iterations,
                template_p95_margin=args.template_p95_margin,
                minimum_pca_similarity=args.minimum_pca_similarity,
            )
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Template-robustness study created: {snapshot.study_directory}")
        print(f"Frozen initial-template arms: {len(snapshot.runs)}")
        print("No atlas process was started.")
        return 0

    if args.command == "reference-template-robustness-status":
        try:
            snapshot = load_reference_template_robustness_study(args.study_directory)
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        value = {
            "study_directory": str(snapshot.study_directory),
            "study_id": snapshot.study_id,
            "status": snapshot.status,
            "completed_run_count": snapshot.completed_run_count,
            "run_count": len(snapshot.runs),
            "runs": [
                {
                    "arm_id": run.arm_id,
                    "status": run.status,
                    "attempts": run.attempts,
                    "error": run.error,
                }
                for run in snapshot.runs
            ],
            "assessment": snapshot.assessment,
            "report_html_path": (
                None if snapshot.report_html_path is None else str(snapshot.report_html_path)
            ),
        }
        if args.json:
            print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))
        else:
            print(f"Template robustness: {snapshot.study_directory}")
            print(f"Status: {snapshot.status}")
            print(f"Runs: {snapshot.completed_run_count}/{len(snapshot.runs)} complete")
            if snapshot.assessment is not None:
                print(f"Evidence: {snapshot.assessment['status']}")
            if snapshot.report_html_path is not None:
                print(f"Report: {snapshot.report_html_path}")
        return 0

    if args.command == "reference-template-robustness-run":
        study_events = set()
        try:
            before = load_reference_template_robustness_study(args.study_directory)
            run_order = {run.arm_id: index for index, run in enumerate(before.runs, start=1)}

            def show_template_event(event) -> None:
                kind = str(event["event"])
                study_events.add(kind)
                arm_id = str(event.get("arm_id", ""))
                prefix = f"[arm {run_order.get(arm_id, '?')}/{len(before.runs)} {arm_id}]"
                if kind == "run_started":
                    print(f"{prefix} started", flush=True)
                elif kind == "run_completed":
                    print(f"{prefix} completed", flush=True)
                elif kind in {"run_failed", "run_interrupted"}:
                    print(f"{prefix} {kind}: {event['error']}", flush=True)

            result = ReferenceTemplateRobustnessRunner(
                args.study_directory
            ).run_all(event_callback=show_template_event)
        except KeyboardInterrupt:
            print("Template-robustness study interrupted.", file=sys.stderr)
            return 130
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            return _study_run_error(error, study_events)
        print(
            f"Template-robustness status: {result.status}; "
            f"{result.completed_run_count}/{len(result.runs)} runs complete"
        )
        if result.assessment is not None:
            print(f"Evidence: {result.assessment['status']}")
            print(f"Report: {result.report_html_path}")
        return _study_run_outcome(result, study_events)

    if args.command == "reference-validation-study-run":
        study_events = set()
        try:
            before = load_reference_validation_study(args.study_directory)
            run_order = {run.run_id: index for index, run in enumerate(before.runs, start=1)}

            def show_validation_event(event) -> None:
                kind = str(event["event"])
                study_events.add(kind)
                run_id = str(event.get("run_id", ""))
                prefix = f"[run {run_order.get(run_id, '?')}/{len(before.runs)} {run_id}]"
                if kind == "worker_event":
                    worker = event["worker_event"]
                    if worker["kind"] == "phase":
                        print(f"{prefix} {worker['payload']['message']}", flush=True)
                elif kind == "run_started":
                    print(f"{prefix} started", flush=True)
                elif kind == "run_completed":
                    evidence = event["evidence"]
                    print(
                        f"{prefix} completed; external surface p95 "
                        f"{float(evidence['external_residual_p95']):.6g}",
                        flush=True,
                    )
                elif kind in {"run_failed", "run_interrupted"}:
                    print(f"{prefix} {kind}: {event['error']}", flush=True)

            result = ReferenceValidationStudyRunner(args.study_directory).run_all(
                event_callback=show_validation_event
            )
            print(
                f"Validation status: {result.status}; "
                f"{result.completed_run_count}/{len(result.runs)} runs complete"
            )
            if result.assessment is not None:
                print(f"Evidence: {result.assessment.confidence}")
                print(f"Preferred finalist: {result.assessment.recommended_finalist_id or 'none'}")
                print(f"Report: {result.report_html_path}")
                print(
                    "Claim scope: robustness within the frozen finalist search space; "
                    "heldout and biological validation gates remain."
                )
        except KeyboardInterrupt:
            print(
                "Validation interrupted. Completed runs remain immutable; run this "
                "command again to continue.",
                file=sys.stderr,
            )
            return 130
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            return _study_run_error(error, study_events)
        return _study_run_outcome(result, study_events)

    if args.command == "reference-holdout-study-init":
        try:
            snapshot = create_reference_holdout_study(
                args.validation_study_directory,
                maximum_iterations=args.max_iterations,
            )
            print(f"Fixed-template holdout study created: {snapshot.study_directory}")
            print(
                f"Frozen design: {len(snapshot.finalist_ids)} trained finalists; "
                f"{len(snapshot.heldout_subjects)} untouched subjects; "
                f"{len(snapshot.runs)} registration runs."
            )
            print("No process was started. Template and control points are hash-bound.")
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-holdout-study-status":
        try:
            snapshot = load_reference_holdout_study(args.study_directory)
            value = {
                "study_directory": str(snapshot.study_directory),
                "study_id": snapshot.study_id,
                "parent_study_id": snapshot.parent_study_id,
                "status": snapshot.status,
                "heldout_subject_count": len(snapshot.heldout_subjects),
                "completed_run_count": snapshot.completed_run_count,
                "run_count": len(snapshot.runs),
                "runs": [
                    {
                        "run_id": run.run_id,
                        "finalist_id": run.finalist_id,
                        "status": run.status,
                        "attempts": run.attempts,
                        "error": run.error,
                    }
                    for run in snapshot.runs
                ],
                "assessment": (
                    None if snapshot.assessment is None else snapshot.assessment.as_manifest()
                ),
                "report_json_path": (
                    None if snapshot.report_json_path is None else str(snapshot.report_json_path)
                ),
                "report_html_path": (
                    None if snapshot.report_html_path is None else str(snapshot.report_html_path)
                ),
            }
            if args.json:
                print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))
            else:
                print(f"Fixed-template holdout: {snapshot.study_directory}")
                print(f"Status: {snapshot.status}")
                print(f"Runs: {snapshot.completed_run_count}/{len(snapshot.runs)} complete")
                if snapshot.assessment is not None:
                    print(f"Evidence: {snapshot.assessment.status}")
                    print(
                        f"Heldout preference: {snapshot.assessment.preferred_finalist_id or 'none'}"
                    )
                if snapshot.report_html_path is not None:
                    print(f"Report: {snapshot.report_html_path}")
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-holdout-study-run":
        study_events = set()
        try:
            before = load_reference_holdout_study(args.study_directory)
            run_order = {run.run_id: index for index, run in enumerate(before.runs, start=1)}

            def show_holdout_event(event) -> None:
                kind = str(event["event"])
                study_events.add(kind)
                run_id = str(event.get("run_id", ""))
                prefix = f"[run {run_order.get(run_id, '?')}/{len(before.runs)} {run_id}]"
                if kind == "worker_event":
                    worker = event["worker_event"]
                    if worker["kind"] == "phase":
                        print(f"{prefix} {worker['payload']['message']}", flush=True)
                    elif worker["kind"] == "progress":
                        payload = worker["payload"]
                        print(
                            f"{prefix} iteration {payload['iteration']}/"
                            f"{payload['maximum_iterations']}; elapsed "
                            f"{float(payload['elapsed_seconds']):.1f} s",
                            flush=True,
                        )
                elif kind == "run_started":
                    print(f"{prefix} started", flush=True)
                elif kind == "run_completed":
                    evidence = event["evidence"]
                    print(
                        f"{prefix} completed; heldout surface p95 "
                        f"{float(evidence['external_residual_p95']):.6g}",
                        flush=True,
                    )
                elif kind in {"run_failed", "run_interrupted"}:
                    print(f"{prefix} {kind}: {event['error']}", flush=True)

            result = ReferenceHoldoutStudyRunner(args.study_directory).run_all(
                event_callback=show_holdout_event
            )
            print(
                f"Holdout status: {result.status}; "
                f"{result.completed_run_count}/{len(result.runs)} runs complete"
            )
            if result.assessment is not None:
                print(f"Evidence: {result.assessment.status}")
                print(f"Heldout preference: {result.assessment.preferred_finalist_id or 'none'}")
                print(f"Report: {result.report_html_path}")
        except KeyboardInterrupt:
            print(
                "Holdout interrupted. Completed runs remain immutable; run this "
                "command again to continue.",
                file=sys.stderr,
            )
            return 130
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            return _study_run_error(error, study_events)
        return _study_run_outcome(result, study_events)

    if args.command == "reference-calibration-study-init":
        try:
            snapshot = create_reference_calibration_study(
                args.config,
                args.output,
                pilot_max_iterations=args.pilot_max_iterations,
            )
            assert snapshot.current_stage is not None
            print(f"Calibration study created: {snapshot.study_directory}")
            print(
                f"Pilot cohort: {snapshot.plan.pilot_subject_count} subjects; "
                f"plan {snapshot.plan.fingerprint}"
            )
            print(
                f"Current stage: {snapshot.current_stage.order}/"
                f"{len(snapshot.plan.stages)} — {snapshot.current_stage.title}"
            )
            print(f"Prepared candidates: {len(snapshot.candidates)}; no atlas run started.")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-calibration-study-extend":
        try:
            safety_limits: dict[str, tuple[float, float]] = {}
            for declared in args.limit:
                if "=" not in declared:
                    raise ValueError(
                        "Each --limit must use PARAMETER=LOW:HIGH syntax"
                    )
                parameter, rendered_bounds = declared.split("=", maxsplit=1)
                if not parameter or ":" not in rendered_bounds:
                    raise ValueError(
                        "Each --limit must use PARAMETER=LOW:HIGH syntax"
                    )
                lower_text, upper_text = rendered_bounds.split(":", maxsplit=1)
                if parameter in safety_limits:
                    raise ValueError(f"Duplicate --limit for {parameter}")
                safety_limits[parameter] = (float(lower_text), float(upper_text))
            snapshot = create_reference_calibration_search_extension_study(
                args.source_study_directory,
                args.output,
                safety_limits=safety_limits,
                outward_steps=args.outward_steps,
            )
            assert snapshot.current_stage is not None
            pending = [
                candidate
                for candidate in snapshot.candidates
                if candidate.status == "pending"
            ]
            print(f"Calibration search successor created: {snapshot.study_directory}")
            print(f"Successor plan: {snapshot.plan.fingerprint}")
            print(
                f"Preserved candidates: {len(snapshot.candidates) - len(pending)}; "
                f"new outward candidates: {len(pending)}"
            )
            for candidate in pending:
                planned = next(
                    item
                    for item in snapshot.current_stage.candidates
                    if item.candidate_id == candidate.candidate_id
                )
                values = ", ".join(
                    f"{name}={value:.9g}" for name, value in planned.parameter_values
                )
                print(f"  {candidate.candidate_id}: {values}")
            print("No process was started. Run the successor with reference-calibration-study-run.")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-calibration-study-status":
        try:
            snapshot = load_reference_calibration_study(args.study_directory)
            value = {
                "study_directory": str(snapshot.study_directory),
                "study_id": snapshot.study_id,
                "status": snapshot.status,
                "plan_fingerprint": snapshot.plan.fingerprint,
                "current_stage": (
                    None
                    if snapshot.current_stage is None
                    else {
                        "stage_id": snapshot.current_stage.stage_id,
                        "order": snapshot.current_stage.order,
                        "title": snapshot.current_stage.title,
                    }
                ),
                "candidates": [
                    {
                        "candidate_id": candidate.candidate_id,
                        "label": candidate.label,
                        "status": candidate.status,
                        "attempts": candidate.attempts,
                        "config_path": str(candidate.config_path),
                        "run_directory": (
                            None
                            if candidate.run_directory is None
                            else str(candidate.run_directory)
                        ),
                        "metrics": candidate.metrics,
                        "error": candidate.error,
                    }
                    for candidate in snapshot.candidates
                ],
                "selected_values": dict(snapshot.selected_values),
                "selected_candidate_ids": dict(snapshot.selected_candidate_ids),
                "event_count": snapshot.event_count,
                "final_config_path": (
                    None if snapshot.final_config_path is None else str(snapshot.final_config_path)
                ),
                "report_json_path": (
                    None if snapshot.report_json_path is None else str(snapshot.report_json_path)
                ),
                "report_html_path": (
                    None if snapshot.report_html_path is None else str(snapshot.report_html_path)
                ),
            }
            if snapshot.width_refinement:
                value["width_refinement"] = snapshot.width_refinement
            if args.json:
                print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))
            elif args.yaml:
                import yaml

                print(yaml.safe_dump(value, allow_unicode=True), end="")
            else:
                print(f"Calibration study: {snapshot.study_directory}")
                print(f"Status: {snapshot.status}")
                if snapshot.width_refinement:
                    print(snapshot.width_refinement["summary"])
                if snapshot.current_stage is not None:
                    if snapshot.status == "preparation_pending":
                        choice = snapshot.selected_candidate_ids[snapshot.current_stage.stage_id]
                        print(
                            f"Preparation stopped after selecting {choice}. To finish only this "
                            f"recorded choice, use reference-calibration-study-review "
                            f'"{snapshot.study_directory}" --select {choice}. No fit starts.'
                        )
                    print(
                        f"Stage {snapshot.current_stage.order}/"
                        f"{len(snapshot.plan.stages)}: "
                        f"{snapshot.current_stage.title}"
                    )
                    for candidate in snapshot.candidates:
                        detail = ""
                        if candidate.metrics is not None:
                            detail = (
                                f"; residual p95 "
                                f"{float(candidate.metrics['residual_p95']):.6g}; "
                                f"runtime "
                                f"{float(candidate.metrics['runtime_seconds']):.1f} s"
                            )
                        print(
                            f"  {candidate.candidate_id}: {candidate.status}"
                            f" (attempts {candidate.attempts}){detail}"
                        )
                if snapshot.final_config_path is not None:
                    print(f"Selected full-cohort config: {snapshot.final_config_path}")
                if snapshot.report_html_path is not None:
                    print(f"Pilot recommendation report: {snapshot.report_html_path}")
                print(f"Verified event records: {snapshot.event_count}")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-calibration-study-run":
        study_events = set()
        try:
            before = load_reference_calibration_study(args.study_directory)
            candidate_order = {
                candidate.candidate_id: index
                for index, candidate in enumerate(before.candidates, start=1)
            }

            def show_calibration_event(event) -> None:
                kind = str(event["event"])
                study_events.add(kind)
                if (kind == "adaptive_fit_finished"
                        and event.get("completion_reason") == "cancelled"):
                    study_events.add("adaptive_cancelled")
                candidate_id = str(event.get("candidate_id", ""))
                prefix = (
                    f"[candidate {candidate_order.get(candidate_id, '?')}/"
                    f"{len(before.candidates)} {candidate_id}]"
                )
                if kind == "candidate_worker_event":
                    worker = event["worker_event"]
                    worker_kind = worker["kind"]
                    payload = worker["payload"]
                    if worker_kind == "phase":
                        print(f"{prefix} {payload['message']}", flush=True)
                    elif worker_kind == "progress":
                        print(
                            f"{prefix} iteration {payload['iteration']}/"
                            f"{payload['maximum_iterations']}",
                            flush=True,
                        )
                    elif worker_kind == "activity":
                        print(
                            f"{prefix} active for {float(payload['elapsed_seconds']):.0f} s",
                            flush=True,
                        )
                elif kind == "candidate_started":
                    print(f"{prefix} started", flush=True)
                elif kind == "candidate_completed":
                    metrics = event["metrics"]
                    print(
                        f"{prefix} completed in "
                        f"{float(metrics['runtime_seconds']):.1f} s; "
                        f"surface-distance QC p95 "
                        f"{float(metrics['residual_p95']):.6g}",
                        flush=True,
                    )
                elif kind in {"candidate_failed", "candidate_interrupted"}:
                    print(f"{prefix} {kind}: {event['error']}", flush=True)
                elif kind == "stage_awaiting_review":
                    if not args.complete and "bounded_adaptive_progress" not in study_events:
                        print("All candidate attempts finished; researcher selection is required.")
                elif kind == "automatic_stage_selected":
                    print(
                        f"[stage {event['completed_stage_count']}/"
                        f"{event['stage_count']}] provisional automatic selection: "
                        f"{candidate_id}",
                        flush=True,
                    )

            if before.current_stage is None:
                if before.status != "completed":
                    raise ConfigurationError("Calibration study has no runnable stage")
                verify_completed_calibration_results(before)
                result = before
            else:
                runner = ReferenceCalibrationStudyRunner(args.study_directory)
                result = (
                    runner.run_complete_automatic_pilot(event_callback=show_calibration_event)
                    if args.complete
                    else runner.run_current_stage(event_callback=show_calibration_event)
                )
            print(f"Calibration status: {result.status}")
            outcome = _study_run_outcome(result, study_events, calibration=True)
            if outcome:
                return outcome
            if result.status == "completed":
                print(f"Recommended full-cohort config: {result.final_config_path}")
                print(f"Recommendation report: {result.report_html_path}")
                print(
                    "This is a provisional pilot recommendation; full-cohort "
                    "confirmation remains required."
                )
            elif result.status == "awaiting_review":
                print(
                    "No next stage was prepared automatically. Compare the completed "
                    "candidate evidence, record visual QC for each pilot specimen "
                    "and select one candidate explicitly."
                )
        except KeyboardInterrupt:
            print(
                "Calibration interrupted. Completed candidate runs remain immutable; "
                "run this command again to continue with a new attempt.",
                file=sys.stderr,
            )
            return 130
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            return _study_run_error(error, study_events)
        return 0

    if args.command == "reference-calibration-study-review":
        try:
            approved = set(args.approve)
            rejected = set(args.reject)
            overlap = approved & rejected
            if overlap:
                raise ValueError(
                    "The same candidate cannot pass and fail visual QC: "
                    + ", ".join(sorted(overlap))
                )
            if args.select in rejected:
                raise ValueError(f"Cannot reject and select the same candidate: {args.select}")
            approvals = {candidate_id: True for candidate_id in approved} | {
                candidate_id: False for candidate_id in rejected
            }
            result, assessment = record_reference_calibration_stage_review(
                args.study_directory,
                visual_approvals=approvals,
                selected_candidate_id=args.select,
            )
            print(f"Recorded assessment: {assessment.fingerprint}")
            print(f"Recorded selection: {args.select}")
            if result.current_stage is None:
                print(f"Calibration complete: {result.final_config_path}")
                print("The selected configuration still requires a full-cohort confirmation run.")
            else:
                print(
                    f"Prepared stage {result.current_stage.order}/"
                    f"{len(result.plan.stages)}: {result.current_stage.title}"
                )
                print(f"Pending candidate runs: {len(result.candidates)}")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-calibration-plan":
        try:
            mesh_directory = args.mesh_directory.expanduser().resolve()
            if not mesh_directory.is_dir():
                raise ConfigurationError(f"Mesh directory does not exist: {mesh_directory}")
            if args.template is None:
                template = detect_template(mesh_directory)
                if template is None:
                    raise ConfigurationError(
                        "No unambiguous supported file named template was found; "
                        "pass --template explicitly"
                    )
            else:
                template = args.template.expanduser()
                if not template.is_absolute():
                    template = mesh_directory / template
                template = template.resolve()
                if not template.is_file() or not is_supported_surface_path(template):
                    raise ConfigurationError(
                        f"Template is not a supported surface mesh: {template}"
                    )
            subjects = tuple(
                path.resolve()
                for path in sorted(
                    mesh_directory.glob(args.subject_pattern),
                    key=lambda candidate: candidate.name.casefold(),
                )
                if (
                    path.is_file()
                    and is_supported_surface_path(path)
                    and path.resolve() != template
                )
            )
            recommendation = recommend_reference_parameters(
                (template, *subjects),
                alignment_basis="declared_gpa",
                surface_detail_intent=args.surface_detail,
                deformation_scale_intent=args.deformation_scale,
                expected_shape_disparity=args.expected_shape_disparity,
            )
            plan = build_reference_calibration_plan(
                recommendation,
                coordinate_unit=args.units,
                requested_pilot_subject_count=args.pilot_subjects,
                smallest_relevant_feature=args.smallest_relevant_feature,
                pilot_subject_declarations=(
                    ()
                    if args.pilot_declarations is None
                    else read_pilot_subject_declarations(args.pilot_declarations)
                ),
            )
            exported = export_reference_calibration_plan(
                plan,
                args.output,
                recommendation=recommendation,
                overwrite=args.force,
            )
            print(plan.summary_text())
            print(f"Plan JSON: {exported.json_path}")
            print(f"Methods report: {exported.html_path}")
            print(f"Geometry evidence: {exported.recommendation_path}")
            print(f"JSON SHA-256: {exported.json_sha256}")
        except (
            ConfigurationError,
            FileExistsError,
            OSError,
            TypeError,
            ValueError,
        ) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "validate":
        try:
            load_config(args.config)
            print(f"Configuration schema valid: {args.config.resolve()}")
            if args.schema_only and args.report is not None:
                raise ConfigurationError("--report cannot be combined with --schema-only.")
            if not args.schema_only:
                preflight = collect_preflight(args.config)
                print(f"Input directory: {preflight.inputs.input_directory}")
                print(f"Template: {preflight.inputs.template}")
                print(f"Subject meshes: {preflight.inputs.subject_count}")
                print(
                    "Template geometry: "
                    f"{preflight.template.points} points, {preflight.template.cells} triangles"
                )
                point_counts = [subject.points for subject in preflight.subjects]
                print(
                    "Subject geometry: "
                    f"{min(point_counts)}-{max(point_counts)} points; all triangular VTK PolyData"
                )
                if args.report is not None:
                    destination = None if args.report == _AUTO_REPORT else args.report
                    report_path = write_preflight_report(
                        preflight,
                        destination,
                        overwrite=args.force_report,
                    )
                    print(f"Preflight report: {report_path}")
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "prepare":
        try:
            run_directory = prepare_run(
                args.config,
                run_id=args.run_id,
                output_directory=args.output_directory,
            )
            print(f"Prepared run: {run_directory}")
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-plan":
        try:
            plan = plan_reference_preparation(args.config, run_id=args.run_id)
            report_path = None
            if args.report is not None:
                report_path = write_reference_preparation_plan_report(plan, args.report)
            json.dump(plan, sys.stdout, indent=2, ensure_ascii=True, sort_keys=True)
            sys.stdout.write("\n")
            if report_path is not None:
                encoded_path = json.dumps(str(report_path), ensure_ascii=True)
                print(f"Reference preparation report: {encoded_path}", file=sys.stderr)
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-plan-verify":
        try:
            evidence = verify_saved_reference_preparation_plan(
                args.plan,
                report_path=args.report,
                expected_fingerprint=args.expect_fingerprint,
            )
            payload = serialize_reference_preparation_plan_verification(evidence)
            if args.output is None:
                _write_stdout_bytes(payload)
            else:
                written = write_reference_preparation_plan_verification(
                    evidence,
                    args.output,
                )
                if written.read_bytes() != payload:
                    raise ConfigurationError(
                        f"Saved plan verification evidence changed after writing: {written}"
                    )
                encoded_path = json.dumps(str(written), ensure_ascii=True)
                print(f"Saved plan verification evidence: {encoded_path}")
                print(f"Evidence SHA-256: {hashlib.sha256(payload).hexdigest()}")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-plan-approve":
        try:
            request = create_reference_preparation_approval(
                args.config,
                run_id=args.run_id,
                approved_fingerprint=args.approve_fingerprint,
            )
            written = write_reference_preparation_approval(request, args.output)
            json.dump(request, sys.stdout, indent=2, ensure_ascii=True, sort_keys=True)
            sys.stdout.write("\n")
            encoded_path = json.dumps(str(written), ensure_ascii=True)
            print(f"Reference preparation approval: {encoded_path}", file=sys.stderr)
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-plan-approval-verify":
        try:
            evidence = verify_saved_reference_preparation_approval(
                args.request,
                current_config_path=args.current_config,
            )
            payload = serialize_reference_preparation_approval_verification(evidence)
            if args.output is None:
                _write_stdout_bytes(payload)
            else:
                written = write_reference_preparation_approval_verification(
                    evidence,
                    args.output,
                )
                if written.read_bytes() != payload:
                    raise ConfigurationError(
                        f"Saved approval verification evidence changed after writing: {written}"
                    )
                encoded_path = json.dumps(str(written), ensure_ascii=True)
                print(f"Saved approval verification evidence: {encoded_path}")
                print(f"Evidence SHA-256: {hashlib.sha256(payload).hexdigest()}")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-preparation-status":
        try:
            report = reconcile_reference_preparation(
                args.request,
                current_config_path=args.current_config,
                expected_request_sha256=args.expect_request_sha256,
            )
            if args.json:
                _write_stdout_bytes(serialize_reference_preparation_reconciliation(report))
            elif args.output is not None:
                payload = serialize_reference_preparation_reconciliation(report)
                written = write_reference_preparation_reconciliation(
                    report,
                    args.output,
                )
                if written.read_bytes() != payload:
                    raise ConfigurationError(
                        f"Saved reconciliation report changed after writing: {written}"
                    )
                print(f"Saved reconciliation report: {written}")
                print(f"Report SHA-256: {hashlib.sha256(payload).hexdigest()}")
            else:
                print(f"Status: {report['status']}")
                print(f"Approved run: {report['approved_plan']['run_id']}")
                destination = report["destination"]
                print(f"Destination [{destination['status']}]: {destination['path']}")
                stages = report["private_stages"]
                print(f"Exact private stages: {len(stages)}")
                for stage in stages:
                    print(f"- [{stage['status']}] {stage['path']}: {stage['reason']}")
                print(
                    "No files were deleted, renamed, published, resumed, prepared, "
                    "executed, repaired, or rewritten."
                )
            return 1 if report["action_required"] else 0
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2

    if args.command == "reference-preparation-status-verify":
        try:
            evidence = verify_saved_reference_preparation_reconciliation(
                args.report,
                expected_report_sha256=args.expect_report_sha256,
            )
            payload = serialize_reference_preparation_reconciliation_verification(evidence)
            if args.output is None:
                _write_stdout_bytes(payload)
            else:
                written = write_reference_preparation_reconciliation_verification(
                    evidence,
                    args.output,
                )
                if written.read_bytes() != payload:
                    raise ConfigurationError(
                        f"Saved reconciliation verification evidence changed: {written}"
                    )
                print(f"Saved reconciliation verification evidence: {written}")
                print(f"Evidence SHA-256: {hashlib.sha256(payload).hexdigest()}")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "reference-prepare-approved":
        try:
            evidence = prepare_approved_reference_run(
                args.request,
                current_config_path=args.current_config,
                expected_request_sha256=args.expect_request_sha256,
            )
            json.dump(evidence, sys.stdout, indent=2, ensure_ascii=True, sort_keys=True)
            sys.stdout.write("\n")
        except (ConfigurationError, OSError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "execute":
        try:
            return_code = execute_run(args.run_directory)
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return _execution_outcome(args.run_directory.resolve(), return_code)

    if args.command == "run":
        try:
            run_directory = prepare_run(
                args.config,
                run_id=args.run_id,
                output_directory=args.output_directory,
            )
            print(f"Prepared run: {run_directory}")
            return_code = execute_run(run_directory)
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return _execution_outcome(run_directory, return_code)

    if args.command == "analyse-snapshot":
        from diffeoforge.reference_snapshot_analysis import analyse_snapshot

        try:
            path = analyse_snapshot(args.run_directory, args.iteration)
        except (ConfigurationError, RuntimeError, OSError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Saved joint snapshot analysis (visual review required): {path}")
        return 0

    if args.command == "resume":
        try:
            options = {}
            joint_policy = _joint_policy_from_args(args)
            if joint_policy is not None:
                options["joint_policy"] = joint_policy
                options["iteration_limit"] = args.iteration_limit
            run_directory = prepare_resume_run(args.source_run, run_id=args.run_id, **options)
            print(f"Prepared resume run: {run_directory}")
            receipt = json.loads((run_directory / RESUME_PROVENANCE_PATH).read_text("utf-8"))
            if receipt["semantics"]["trajectory_continuity"] == "optimizer_state_restored":
                print("The saved objective reference, gradient and step sizes carry forward.")
            else:
                print("The optimizer will recalculate its gradient and initialize its step sizes.")
            print(
                "SECURITY: Continue only with a trusted source run; Deformetrica loads "
                "the checkpoint as a Python Pickle."
            )
            if args.prepare_only:
                return 0
            return_code = execute_run(run_directory)
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        return _execution_outcome(run_directory, return_code)

    if args.command == "recover":
        try:
            result = recover_run(
                args.run_directory,
                reason=args.reason,
                confirm_process_stopped=args.confirm_process_stopped,
            )
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        status = str(result["status"])
        checkpoint = result["checkpoint"]
        if status == "completed":
            print(f"Reconciled completed terminal run: {args.run_directory.resolve()}")
        else:
            print(f"Recovered run as {status}: {args.run_directory.resolve()}")
        if status in {"failed", "interrupted"} and checkpoint["available"]:
            print(
                "Checkpoint integrity matches the output inventory. Resume with: "
                f'diffeoforge resume "{args.run_directory.resolve()}"'
            )
        elif status in {"failed", "interrupted"}:
            print("No checkpoint is available; this run cannot be resumed.")
        return 0

    if args.command == "status":
        try:
            status = run_status(args.run_directory)
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(json.dumps(status, indent=2, ensure_ascii=False))
        return 0

    if args.command == "report":
        try:
            report = collect_run_report(args.run_directory)
            report_path = write_result_report(
                report,
                args.output,
                overwrite=args.force,
            )
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Run status: {report.result['status']}")
        print(f"Convergence observations: {len(report.convergence)}")
        print(f"Result report: {report_path}")
        return 0

    if args.command == "scientific-report":
        try:
            report = collect_scientific_atlas_report(
                args.run_directory,
                validation_study=args.validation_study,
                sensitivity_assessment=args.sensitivity_assessment,
                template_robustness=args.template_robustness,
                holdout_study=args.holdout_study,
                pca_stability=args.pca_stability,
                decision_review=args.decision_review,
            )
            artifact = write_scientific_atlas_report(report, args.output)
        except (OSError, RuntimeError, TypeError, ValueError, ScientificReportError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        supported = sum(claim.status == "supported" for claim in report.claims)
        print(f"Scientific claims supported: {supported} of {len(report.claims)}")
        print(
            f"Subjects prioritized for inspection: "
            f"{sum(item.inspection_priority for item in report.subjects)}"
        )
        print(f"Scientific report: {artifact.directory}")
        return 0

    if args.command == "scientific-report-verify":
        try:
            artifact = verify_scientific_atlas_report(args.report_directory)
        except (OSError, RuntimeError, TypeError, ValueError, ScientificReportError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Scientific report verified: {artifact.directory}")
        return 0

    if args.command == "publication-export":
        try:
            artifact = write_publication_bundle(
                args.run_directory,
                args.output,
                validation_study=args.validation_study,
                sensitivity_assessment=args.sensitivity_assessment,
                template_robustness=args.template_robustness,
                holdout_study=args.holdout_study,
                pca_stability=args.pca_stability,
                decision_review=args.decision_review,
                include_reconstructions=args.include_reconstructions,
            )
        except (OSError, RuntimeError, TypeError, ValueError, PublicationBundleError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        copied = artifact.manifest["selection"]["copied_artifacts"]
        print(f"Publication bundle created and verified: {artifact.directory}")
        print(f"Verified atlas artifacts copied: {len(copied)}")
        print("No atlas, PCA, rasterization, or deformation animation was recomputed.")
        return 0

    if args.command == "publication-verify":
        try:
            artifact = verify_publication_bundle(args.publication_directory)
        except (OSError, RuntimeError, TypeError, ValueError, PublicationBundleError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Publication bundle verified: {artifact.directory}")
        return 0

    if args.command == "atlas-compare":
        try:
            directory = write_atlas_comparison(
                args.first_run,
                args.second_run,
                args.output,
                first_label=args.first_label,
                second_label=args.second_label,
                variance_target=args.variance_target,
            )
            report = verify_atlas_comparison(directory)
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Atlas comparison created and verified: {directory}")
        print(
            "Paired PCA stability: "
            + (
                f"CKA {report['pca_stability']['score_linear_cka']:.6g}; "
                "distance-rank correlation "
                f"{report['pca_stability']['score_distance_rank_correlation']:.6g}"
                if report["pca_stability"]["available"]
                else f"unavailable ({report['pca_stability']['unavailable_reason']})"
            )
        )
        print("No automatic winner was selected.")
        return 0

    if args.command == "atlas-compare-verify":
        try:
            report = verify_atlas_comparison(args.comparison_directory)
        except (ConfigurationError, OSError, RuntimeError, TypeError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Atlas comparison verified: {args.comparison_directory.resolve()}")
        print("Both source runs and every comparison field were exactly recomputed.")
        if report["comparison_version"] in (
            LEGACY_ATLAS_COMPARISON_VERSION, SURFACE_ATLAS_COMPARISON_VERSION,
        ):
            print(
                f"Legacy v{report['comparison_version']} comparison. "
                "Regenerate in a new directory before interpreting "
                "residual differences, tie counts or template distances."
            )
        return 0

    if args.command == "compare-reference":
        try:
            report = compare_reference_run(args.run_directory, args.reference_directory)
        except ConfigurationError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report["status"] == "passed" else 4

    raise AssertionError(f"Unhandled command: {args.command}")
