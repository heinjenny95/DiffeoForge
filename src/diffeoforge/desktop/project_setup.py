"""Create and reopen Deformetrica projects independently of the desktop UI."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from diffeoforge.preprocessing import LandmarkAlignmentPreview

from diffeoforge.config import ConfigurationError, InputSummary, load_config, validate_input_paths
from diffeoforge.desktop.alignment_evidence import verified_procrustes_evidence
from diffeoforge.initialization import (
    SUPPORTED_UNITS,
    detect_template,
    ensure_generated_configuration_replaceable,
    initialize_project,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.mesh_scaling_contract import (
    MeshScalingMode,
    normalize_mesh_scaling_mode,
    scaling_mode_label,
    validate_target_size,
)
from diffeoforge.reference_parameters import REFERENCE_PARAMETER_PROFILES
from diffeoforge.reference_runtime import (
    MANAGED_WSL_DISTRIBUTION,
    launcher_label,
    select_preferred_reference_launcher,
)
from diffeoforge.reference_runtime import (
    project_gpu_probe as probe_reference_gpu,
)
from diffeoforge.report import (
    default_preflight_report_path,
    ensure_preflight_report_replaceable,
    write_preflight_report,
)
from diffeoforge.surface_io import surface_subjects


class DesktopEngine(StrEnum):
    """Engine identifier shared by project setup, review and launch checks."""

    DEFORMETRICA_REFERENCE = "deformetrica_reference"


@dataclass(frozen=True)
class ProjectSetupRequest:
    """Explicit, serializable inputs for creating one desktop project."""

    mesh_directory: Path
    project_directory: Path
    units: str
    engine: DesktopEngine = DesktopEngine.DEFORMETRICA_REFERENCE
    template: Path | None = None
    project_name: str | None = None
    subject_pattern: str = "*.vtk"
    landmarks_file: Path | None = None
    reference_parameter_profile: str = "recommended"
    reference_parameter_ratios: dict[str, float] | None = None
    reference_parameter_recommendation: dict[str, object] | None = None
    reference_max_iterations: int | None = None
    reference_initial_step_size: float | None = None
    reference_convergence_tolerance: float | None = None
    reference_attachment_type: str = "current"
    reference_timepoints: int = 10
    reference_use_rk2: bool = False
    reference_max_line_search_iterations: int = 10
    reference_save_every_n_iterations: int = 5
    reference_print_every_n_iterations: int = 1
    reference_scale_initial_step_size: bool = True
    reference_use_sobolev_gradient: bool = True
    reference_sobolev_kernel_width_ratio: float = 1.0
    reference_freeze_template: bool = False
    reference_freeze_control_points: bool = False
    reference_acceleration: str = "cpu"
    reference_threads: int | None = None
    reference_random_seed: int = 20260715
    procrustes_scale_to_unit_centroid_size: bool | None = None
    procrustes_scaling_mode: str | None = None
    procrustes_target_size: float = 1.0
    procrustes_allow_reflection: bool = False
    procrustes_tolerance: float = 1e-10
    procrustes_max_iterations: int = 100
    approved_procrustes_fingerprint: str | None = None
    overwrite_existing_configuration: bool = False
    use_existing_alignment: bool = False
    existing_alignment_sources: tuple[tuple[str, str], ...] | None = None


@dataclass(frozen=True)
class ProjectSetupResult:
    """User-facing evidence returned after project creation succeeds."""

    engine: DesktopEngine
    config_path: Path
    template_path: Path
    subject_count: int
    report_path: Path | None
    notices: tuple[str, ...]
    preprocessing_report_path: Path | None = None
    warnings: tuple[str, ...] = ()
    acceleration_fallback: str | None = None
    reopened: bool = False

    @property
    def engine_label(self) -> str:
        """Return a stable label suitable for the desktop result summary."""

        return "Deformetrica 4.3"


def verified_surface_conversion_evidence(
    config: Mapping[str, Any], inputs: InputSummary,
) -> Path | None:
    """Check the recorded conversion against the full cohort used by this configuration."""
    conversion = config.get("preprocessing", {}).get("surface_conversion")
    directory = inputs.input_directory
    # Pilot candidates inherit upstream provenance but run on their own staged subsets.
    if conversion is None or directory.name != "vtk" or not directory.parent.name.startswith(
        "converted-"
    ):
        return None

    from diffeoforge.preprocessing import verify_existing_aligned_conversion

    evidence = directory.parent / conversion["evidence_file"]
    if (
        evidence.is_symlink()
        or not evidence.is_file()
        or sha256_file(evidence) != conversion["evidence_sha256"]
    ):
        raise ConfigurationError("The VTK conversion report differs from the project configuration")
    verify_existing_aligned_conversion(
        evidence,
        template=inputs.cohort_template or inputs.template,
        subjects=inputs.subjects,
        expected_fingerprint=conversion["fingerprint"],
    )
    return evidence


def load_existing_reference_project(config_path: Path | str) -> ProjectSetupResult:
    """Verify and reopen one generated reference project without recreating it."""

    source = Path(config_path).expanduser()
    # This ownership check is read-only.  It rejects symlinks and configurations
    # that were not generated by DiffeoForge before any existing project state is
    # accepted by the desktop application.
    resolved = ensure_generated_configuration_replaceable(source, overwrite=True)
    config = load_config(resolved)
    if config["runtime"]["backend"] != "deformetrica_reference":
        raise ConfigurationError(
            "The existing configuration is not a Deformetrica reference project: "
            f"{resolved}"
        )
    inputs = validate_input_paths(config, resolved)
    report_candidate = default_preflight_report_path(resolved)
    report_path = report_candidate if report_candidate.is_file() else None
    preprocessing_report_path = verified_surface_conversion_evidence(config, inputs)
    if preprocessing_report_path is None:
        alignment = verified_procrustes_evidence(resolved, config, inputs)
        if alignment is not None:
            preprocessing_report_path = alignment.path
    return ProjectSetupResult(
        engine=DesktopEngine.DEFORMETRICA_REFERENCE,
        config_path=resolved,
        reopened=True,
        template_path=inputs.template,
        subject_count=inputs.subject_count,
        report_path=report_path,
        preprocessing_report_path=preprocessing_report_path,
        notices=(
            "Existing DiffeoForge project opened without recreating its configuration, "
            "alignment, pilot study, or atlas inputs.",
            "Stored aligned inputs and calibration evidence will be verified before "
            "the workflow continues.",
        ),
    )


def _normalize_request(request: ProjectSetupRequest) -> ProjectSetupRequest:
    if not isinstance(request, ProjectSetupRequest):
        raise TypeError("request must be a ProjectSetupRequest")
    try:
        engine = DesktopEngine(request.engine)
    except (TypeError, ValueError) as error:
        raise ConfigurationError(f"Unsupported desktop engine: {request.engine!r}") from error
    if request.units not in SUPPORTED_UNITS:
        raise ConfigurationError(f"Unsupported coordinate unit: {request.units!r}")
    if not isinstance(request.overwrite_existing_configuration, bool):
        raise ConfigurationError("overwrite_existing_configuration must be a boolean")
    pattern = request.subject_pattern.strip()
    if not pattern:
        raise ConfigurationError("Subject filename pattern must not be empty")
    name = request.project_name.strip() if request.project_name else None
    profile = str(request.reference_parameter_profile).strip().lower()
    if profile not in {*REFERENCE_PARAMETER_PROFILES, "advanced", "data_assisted"}:
        raise ConfigurationError(f"Unsupported Deformetrica parameter profile: {profile!r}")
    ratios = request.reference_parameter_ratios
    if ratios is not None:
        ratios = dict(ratios)
        expected = {
            "attachment_kernel_width",
            "deformation_kernel_width",
            "initial_control_point_spacing",
            "noise_std",
        }
        if set(ratios) != expected:
            raise ConfigurationError(
                "Deformetrica parameter ratios must define attachment, deformation, "
                "control-point spacing, and noise"
            )
    recommendation = (
        None
        if request.reference_parameter_recommendation is None
        else deepcopy(dict(request.reference_parameter_recommendation))
    )
    if profile == "data_assisted":
        if recommendation is None:
            raise ConfigurationError(
                "The data-assisted profile requires bound recommendation provenance"
            )
        fingerprint = recommendation.get("fingerprint")
        if (
            not isinstance(fingerprint, str)
            or len(fingerprint) != 64
            or any(character not in "0123456789abcdef" for character in fingerprint)
        ):
            raise ConfigurationError(
                "Recommendation provenance requires a SHA-256 fingerprint"
            )
        if recommendation.get("parameter_ratios") != ratios:
            raise ConfigurationError(
                "Recommendation provenance parameter ratios do not match the request"
            )
        calibration_plan = recommendation.get("calibration_plan")
        if calibration_plan is not None:
            if not isinstance(calibration_plan, dict):
                raise ConfigurationError(
                    "Calibration-plan provenance must be an object"
                )
            from diffeoforge.reference_calibration import (
                verify_reference_calibration_plan_provenance,
            )

            verify_reference_calibration_plan_provenance(calibration_plan)
            if calibration_plan.get("recommendation_fingerprint") != fingerprint:
                raise ConfigurationError(
                    "Calibration plan is not bound to the active recommendation"
                )
            if calibration_plan.get("status") != "planned_not_executed":
                raise ConfigurationError(
                    "Only an explicitly non-executed calibration plan can be stored "
                    "with project setup"
                )
            if calibration_plan.get("template_sha256") != recommendation.get(
                "template_sha256"
            ):
                raise ConfigurationError(
                    "Calibration plan template does not match the recommendation"
                )
            if calibration_plan.get("coordinate_unit") != request.units:
                raise ConfigurationError(
                    "Calibration plan coordinate unit does not match the project"
                )
    elif recommendation is not None:
        raise ConfigurationError(
            "Recommendation provenance is allowed only for the data-assisted profile"
        )
    attachment_type = str(request.reference_attachment_type).strip().lower()
    if attachment_type not in {"current", "varifold", "auto"}:
        raise ConfigurationError("Deformetrica attachment type must be auto, current or varifold")
    if attachment_type == "auto" and request.reference_parameter_profile != "data_assisted":
        raise ConfigurationError("Automatic matching comparison requires guided pilot calibration")
    for label, value, minimum in (
        ("reference_timepoints", request.reference_timepoints, 2),
        (
            "reference_max_line_search_iterations",
            request.reference_max_line_search_iterations,
            1,
        ),
        ("reference_save_every_n_iterations", request.reference_save_every_n_iterations, 1),
        (
            "reference_print_every_n_iterations",
            request.reference_print_every_n_iterations,
            1,
        ),
        ("reference_random_seed", request.reference_random_seed, 0),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ConfigurationError(f"{label} must be an integer >= {minimum}")
    if request.reference_threads is not None and (
        isinstance(request.reference_threads, bool)
        or not isinstance(request.reference_threads, int)
        or request.reference_threads < 1
    ):
        raise ConfigurationError("reference_threads must be null or a positive integer")
    acceleration = str(request.reference_acceleration).strip().lower()
    if acceleration not in {"auto", "gpu", "cpu"}:
        raise ConfigurationError(
            "reference_acceleration must be 'auto', 'gpu', or 'cpu'"
        )
    for label, value in (
        ("reference_use_rk2", request.reference_use_rk2),
        ("reference_scale_initial_step_size", request.reference_scale_initial_step_size),
        ("reference_use_sobolev_gradient", request.reference_use_sobolev_gradient),
        ("reference_freeze_template", request.reference_freeze_template),
        ("reference_freeze_control_points", request.reference_freeze_control_points),
    ):
        if not isinstance(value, bool):
            raise ConfigurationError(f"{label} must be a boolean")
    if request.procrustes_scale_to_unit_centroid_size is not None and not isinstance(
        request.procrustes_scale_to_unit_centroid_size, bool
    ):
        raise ConfigurationError(
            "procrustes_scale_to_unit_centroid_size must be a boolean or null"
        )
    if request.procrustes_scaling_mode is None:
        if request.procrustes_scale_to_unit_centroid_size is None:
            procrustes_scaling_mode = MeshScalingMode.PAMS_AREA_WEIGHTED
        else:
            procrustes_scaling_mode = (
                MeshScalingMode.LANDMARK_CENTROID_LEGACY
                if request.procrustes_scale_to_unit_centroid_size
                else MeshScalingMode.LANDMARK_RIGID_LEGACY
            )
    else:
        try:
            procrustes_scaling_mode = normalize_mesh_scaling_mode(
                request.procrustes_scaling_mode
            )
        except ValueError as error:
            raise ConfigurationError(str(error)) from error
        removes_size = procrustes_scaling_mode not in {
            MeshScalingMode.PRESERVE_SIZE,
            MeshScalingMode.LANDMARK_RIGID_LEGACY,
        }
        if (
            request.procrustes_scale_to_unit_centroid_size is not None
            and removes_size != request.procrustes_scale_to_unit_centroid_size
        ):
            raise ConfigurationError(
                "procrustes_scaling_mode conflicts with the legacy scaling boolean"
            )
    try:
        procrustes_target_size = validate_target_size(request.procrustes_target_size)
    except (TypeError, ValueError) as error:
        raise ConfigurationError(str(error)) from error
    if not isinstance(request.procrustes_allow_reflection, bool):
        raise ConfigurationError("procrustes_allow_reflection must be a boolean")
    if (
        isinstance(request.procrustes_max_iterations, bool)
        or not isinstance(request.procrustes_max_iterations, int)
        or request.procrustes_max_iterations < 1
    ):
        raise ConfigurationError("procrustes_max_iterations must be a positive integer")
    if (
        isinstance(request.procrustes_tolerance, bool)
        or not isinstance(request.procrustes_tolerance, (int, float))
        or not math.isfinite(float(request.procrustes_tolerance))
        or request.procrustes_tolerance <= 0
    ):
        raise ConfigurationError("procrustes_tolerance must be a positive number")
    approved_fingerprint = request.approved_procrustes_fingerprint
    if approved_fingerprint is not None:
        approved_fingerprint = str(approved_fingerprint).strip().lower()
        if len(approved_fingerprint) != 64 or any(
            character not in "0123456789abcdef" for character in approved_fingerprint
        ):
            raise ConfigurationError(
                "approved_procrustes_fingerprint must contain 64 hexadecimal characters"
            )
        if request.landmarks_file is None:
            raise ConfigurationError(
                "A Procrustes preview fingerprint requires a landmark file"
            )
    if not isinstance(request.use_existing_alignment, bool):
        raise ConfigurationError("use_existing_alignment must be a boolean")
    if request.use_existing_alignment and request.landmarks_file is not None:
        raise ConfigurationError("Choose existing alignment or landmark GPA")
    if request.existing_alignment_sources is not None and not request.use_existing_alignment:
        raise ConfigurationError("A source inventory requires the existing mesh alignment option")
    return ProjectSetupRequest(
        mesh_directory=Path(request.mesh_directory).expanduser().resolve(),
        project_directory=Path(request.project_directory).expanduser().resolve(),
        units=request.units,
        engine=engine,
        template=(
            None if request.template is None else Path(request.template).expanduser().resolve()
        ),
        project_name=name,
        subject_pattern=pattern,
        landmarks_file=(
            None
            if request.landmarks_file is None
            else Path(request.landmarks_file).expanduser().resolve()
        ),
        reference_parameter_profile=profile,
        reference_parameter_ratios=ratios,
        reference_parameter_recommendation=recommendation,
        reference_max_iterations=request.reference_max_iterations,
        reference_initial_step_size=request.reference_initial_step_size,
        reference_convergence_tolerance=request.reference_convergence_tolerance,
        reference_attachment_type=attachment_type,
        reference_timepoints=request.reference_timepoints,
        reference_use_rk2=request.reference_use_rk2,
        reference_max_line_search_iterations=request.reference_max_line_search_iterations,
        reference_save_every_n_iterations=request.reference_save_every_n_iterations,
        reference_print_every_n_iterations=request.reference_print_every_n_iterations,
        reference_scale_initial_step_size=request.reference_scale_initial_step_size,
        reference_use_sobolev_gradient=request.reference_use_sobolev_gradient,
        reference_sobolev_kernel_width_ratio=(
            request.reference_sobolev_kernel_width_ratio
        ),
        reference_freeze_template=request.reference_freeze_template,
        reference_freeze_control_points=request.reference_freeze_control_points,
        reference_acceleration=acceleration,
        reference_threads=request.reference_threads,
        reference_random_seed=request.reference_random_seed,
        procrustes_scale_to_unit_centroid_size=procrustes_scaling_mode
        not in {MeshScalingMode.PRESERVE_SIZE, MeshScalingMode.LANDMARK_RIGID_LEGACY},
        procrustes_scaling_mode=procrustes_scaling_mode.value,
        procrustes_target_size=procrustes_target_size,
        procrustes_allow_reflection=request.procrustes_allow_reflection,
        procrustes_tolerance=float(request.procrustes_tolerance),
        procrustes_max_iterations=request.procrustes_max_iterations,
        approved_procrustes_fingerprint=approved_fingerprint,
        overwrite_existing_configuration=request.overwrite_existing_configuration,
        use_existing_alignment=request.use_existing_alignment,
        existing_alignment_sources=request.existing_alignment_sources,
    )


def _create_reference_project(
    request: ProjectSetupRequest,
    approved_procrustes_preview: LandmarkAlignmentPreview | None = None,
    progress_callback: Callable[[int, int, Path], None] | None = None,
    *,
    convert_existing_alignment: bool = False,
) -> ProjectSetupResult:
    config_path = request.project_directory / "atlas.yaml"
    report_path = default_preflight_report_path(config_path)
    ensure_generated_configuration_replaceable(
        config_path,
        overwrite=request.overwrite_existing_configuration,
    )
    if report_path.exists() and not request.overwrite_existing_configuration:
        raise ConfigurationError(
            f"Preflight report already exists and will not be overwritten: {report_path}"
        )
    if report_path.exists() and request.overwrite_existing_configuration:
        ensure_preflight_report_replaceable(report_path)

    input_directory = request.mesh_directory
    input_template = request.template
    input_subject_pattern = request.subject_pattern
    parameter_recommendation = request.reference_parameter_recommendation
    preprocessing_record: dict[str, object] | None = None
    preprocessing_report_path: Path | None = None
    effective_project_name = request.project_name
    published_subjects: tuple[Path, ...] | None = None
    converted = None
    if request.landmarks_file is not None:
        try:
            from diffeoforge.preprocessing import prepare_landmark_aligned_inputs
        except ImportError as error:
            raise ConfigurationError(
                "Landmark Procrustes dependencies are missing; install diffeoforge[analysis]."
            ) from error
        from diffeoforge.mesh_inspection_cache import desktop_locations

        inspection_cache, cache_projects = desktop_locations()
        aligned = prepare_landmark_aligned_inputs(
            request.mesh_directory,
            project_directory=request.project_directory,
            landmarks_file=request.landmarks_file,
            template=request.template,
            subject_pattern=request.subject_pattern,
            scale_to_unit_centroid_size=(
                request.procrustes_scale_to_unit_centroid_size
            ),
            scaling_mode=request.procrustes_scaling_mode,
            target_size=request.procrustes_target_size,
            allow_reflection=request.procrustes_allow_reflection,
            tolerance=request.procrustes_tolerance,
            max_iterations=request.procrustes_max_iterations,
            expected_fingerprint=request.approved_procrustes_fingerprint,
            approved_preview=approved_procrustes_preview,
            progress_callback=progress_callback,
            inspection_cache=inspection_cache, cache_projects=cache_projects,
        )
        input_directory = aligned.aligned_directory
        input_template = aligned.template
        input_subject_pattern = "*.vtk"
        preprocessing_report_path = aligned.evidence
        published_subjects = aligned.subjects
        preprocessing_record = {
            "procrustes": {
                "enabled": True,
                "evidence_file": aligned.evidence.relative_to(
                    config_path.parent
                ).as_posix(),
                "evidence_sha256": sha256_file(aligned.evidence),
                "fingerprint": aligned.fingerprint,
                "scale_to_unit_centroid_size": (
                    request.procrustes_scale_to_unit_centroid_size
                ),
                "scaling_mode": request.procrustes_scaling_mode,
                "target_size": request.procrustes_target_size,
                "allow_reflection": request.procrustes_allow_reflection,
                "tolerance": request.procrustes_tolerance,
                "max_iterations": request.procrustes_max_iterations,
            }
        }
    elif convert_existing_alignment:
        from diffeoforge.preprocessing import prepare_existing_aligned_inputs

        converted = prepare_existing_aligned_inputs(
            request.mesh_directory,
            project_directory=request.project_directory,
            template=request.template,
            subject_pattern=request.subject_pattern,
            expected_sources=request.existing_alignment_sources,
            progress_callback=progress_callback,
        )
        input_directory = converted.vtk_directory
        input_template = converted.template
        input_subject_pattern = "*.vtk"
        published_subjects = converted.subjects
        preprocessing_report_path = converted.evidence
        preprocessing_record = {
            "surface_conversion": {
                "evidence_file": converted.evidence.name,
                "evidence_sha256": sha256_file(converted.evidence),
                "fingerprint": converted.fingerprint,
            }
        }

    if published_subjects is not None:
        if effective_project_name is None:
            source = request.mesh_directory
            name_source = (
                source.parent.name
                if source.name.casefold() in {"mesh", "meshes", "data"}
                else source.name
            )
            effective_project_name = f"{name_source}-atlas"
        if parameter_recommendation is not None:
            calibration_record = parameter_recommendation.get("calibration_plan")
            if converted is not None and (
                parameter_recommendation.get("alignment_basis") != "declared_gpa"
                or parameter_recommendation.get("template_filename")
                != converted.source_paths[0].name
                or parameter_recommendation.get("template_sha256") != converted.source_hashes[0]
                or parameter_recommendation.get("subject_count") != len(published_subjects)
            ):
                raise ConfigurationError("The original meshes changed after parameter analysis")
            if calibration_record is not None:
                from diffeoforge.reference_calibration import (
                    bind_reference_calibration_plan_to_inputs,
                    reference_calibration_plan_from_provenance,
                )

                plan = reference_calibration_plan_from_provenance(calibration_record)
                if converted is not None:
                    source_hashes = {
                        path.name: digest for path, digest in zip(
                            converted.source_paths[1:], converted.source_hashes[1:], strict=True,
                        )
                    }
                    if plan.template_sha256 != converted.source_hashes[0] or any(
                        source_hashes.get(subject.filename) != subject.sha256
                        for subject in plan.selected_pilot_subjects
                    ):
                        raise ConfigurationError("The original meshes changed after pilot planning")
                rebound = bind_reference_calibration_plan_to_inputs(
                    plan, template=input_template, subjects=published_subjects,
                )
                parameter_recommendation = deepcopy(parameter_recommendation)
                parameter_recommendation["calibration_plan"] = rebound.provenance
    launcher = select_preferred_reference_launcher()
    gpu_probe = None
    if request.reference_acceleration in {"auto", "gpu"}:
        gpu_probe = probe_reference_gpu(launcher)
        if gpu_probe.available:
            launcher = dict(gpu_probe.launcher)
    if request.reference_acceleration == "gpu" and (
        gpu_probe is None or not gpu_probe.available
    ):
        guidance = gpu_probe.guidance if gpu_probe is not None else None
        raise ConfigurationError(
            "Deformetrica GPU kernels were requested but are unavailable: "
            f"{gpu_probe.summary if gpu_probe is not None else 'probe unavailable'}"
            + (f" {guidance}" if guidance else "")
        )
    reference_device = (
        "cuda"
        if request.reference_acceleration in {"auto", "gpu"}
        and gpu_probe is not None
        and gpu_probe.available
        else "cpu"
    )
    from diffeoforge.mesh_inspection_cache import desktop_locations

    shared, old_projects = desktop_locations()
    initialized = initialize_project(
        input_directory,
        units=request.units,
        config_path=config_path,
        template=input_template,
        subject_pattern=input_subject_pattern,
        inspection_cache_roots=(request.project_directory, shared, *old_projects),
        project_name=effective_project_name,
        launcher=launcher,
        parameter_profile=request.reference_parameter_profile,
        parameter_ratios=request.reference_parameter_ratios,
        parameter_recommendation=parameter_recommendation,
        # Conversion already checked the originals before publishing the VTK copies.
        expected_vtk_sources=(
            request.existing_alignment_sources if converted is None else None
        ),
        preprocessing=preprocessing_record,
        max_iterations=request.reference_max_iterations,
        initial_step_size=request.reference_initial_step_size,
        convergence_tolerance=request.reference_convergence_tolerance,
        attachment_type=request.reference_attachment_type,
        timepoints=request.reference_timepoints,
        use_rk2=request.reference_use_rk2,
        max_line_search_iterations=request.reference_max_line_search_iterations,
        save_every_n_iterations=request.reference_save_every_n_iterations,
        print_every_n_iterations=request.reference_print_every_n_iterations,
        scale_initial_step_size=request.reference_scale_initial_step_size,
        use_sobolev_gradient=request.reference_use_sobolev_gradient,
        sobolev_kernel_width_ratio=request.reference_sobolev_kernel_width_ratio,
        freeze_template=request.reference_freeze_template,
        freeze_control_points=request.reference_freeze_control_points,
        device=reference_device,
        threads=request.reference_threads,
        random_seed=request.reference_random_seed,
        overwrite=request.overwrite_existing_configuration,
    )
    write_preflight_report(
        initialized.preflight,
        report_path,
        overwrite=request.overwrite_existing_configuration,
    )
    notices = list(initialized.preflight.notices)
    if reference_device == "cuda":
        assert gpu_probe is not None
        notices.insert(
            0,
            "Deformetrica KeOps GPU kernels selected and verified: "
            f"{gpu_probe.device_name or gpu_probe.summary}. Model tensors remain on CPU; "
            "the run manifest records gpu-mode=kernel and the controlled CUDA environment.",
        )
    elif request.reference_acceleration == "auto" and gpu_probe is not None:
        notices.insert(
            0,
            "Automatic acceleration selected CPU because GPU kernels were unavailable: "
            f"{gpu_probe.summary}",
        )
    else:
        notices.insert(0, "Deformetrica CPU-only execution selected explicitly.")
    notices.insert(0, f"Deformetrica installation: {launcher_label(launcher)}.")
    if (
        launcher.get("type") == "wsl"
        and launcher.get("distribution") != MANAGED_WSL_DISTRIBUTION
    ):
        notices.insert(
            1,
            "This same-owner alpha project reuses an existing verified Deformetrica 4.3 "
            "execution environment read-only; released installers will use a separate "
            "DiffeoForge-managed environment.",
        )
    if initialized.derived_parameters:
        notices.insert(
            0,
            "Geometry-scaled starter values are exploratory and require scientific review.",
        )
    if converted is not None:
        notices.insert(
            0,
            "The existing mesh alignment was used. VTK copies preserve the source surface "
            "coordinates and triangle connectivity, with source and output checksums recorded.",
        )
    elif preprocessing_report_path is not None:
        notices.insert(
            0,
            "Homologous landmarks were validated and generalized Procrustes was applied "
            f"with {scaling_mode_label(request.procrustes_scaling_mode)}. "
            "Byte-identical raw copies and canonical aligned VTK meshes were published "
            "separately. Raw meshes were not modified.",
        )
    notices.append(
        "Project creation did not execute Deformetrica; prepare and run are separate "
        "reviewed steps."
    )
    return ProjectSetupResult(
        engine=DesktopEngine.DEFORMETRICA_REFERENCE,
        config_path=initialized.config_path,
        template_path=initialized.preflight.inputs.template,
        subject_count=len(initialized.preflight.subjects),
        report_path=report_path,
        preprocessing_report_path=preprocessing_report_path,
        notices=tuple(notices),
        warnings=tuple(initialized.preflight.notices),
        acceleration_fallback=(
            gpu_probe.summary if reference_device == "cpu" and gpu_probe is not None
            and request.reference_acceleration == "auto" else None
        ),
    )


def create_project(
    request: ProjectSetupRequest,
    *,
    approved_procrustes_preview: LandmarkAlignmentPreview | None = None,
    progress_callback: Callable[[int, int, Path], None] | None = None,
) -> ProjectSetupResult:
    """Validate inputs and create or explicitly replace one generated starter project."""

    normalized = _normalize_request(request)
    if normalized.project_directory.exists() and not normalized.project_directory.is_dir():
        raise ConfigurationError(
            f"Project directory path is not a directory: {normalized.project_directory}"
        )
    convert_existing_alignment = False
    if normalized.landmarks_file is None:
        template = normalized.template or detect_template(normalized.mesh_directory)
        selected = surface_subjects(normalized.mesh_directory, normalized.subject_pattern, template)
        if (
            (template is not None and template.suffix.casefold() != ".vtk")
            or any(path.suffix.casefold() != ".vtk" for path in selected)
        ):
            convert_existing_alignment = normalized.use_existing_alignment
            if not convert_existing_alignment:
                raise ConfigurationError(
                    "PLY, OBJ, and STL sources require an alignment choice. "
                    "Confirm the existing mesh alignment to import "
                    "VTK copies, or review and approve a landmark GPA."
                )
    return _create_reference_project(
        normalized,
        approved_procrustes_preview,
        progress_callback,
        convert_existing_alignment=convert_existing_alignment,
    )
