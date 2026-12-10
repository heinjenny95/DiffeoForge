"""Qt-independent parameter and workload review for desktop projects."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from diffeoforge.desktop.project_setup import DesktopEngine, verified_surface_conversion_evidence
from diffeoforge.desktop.reference_production_readiness import (
    ReferenceProductionReadiness,
    assess_reference_production_readiness,
)
from diffeoforge.desktop.reference_runtime_estimate import (
    ReferenceRuntimeEstimate,
    estimate_reference_runtime,
)
from diffeoforge.desktop.worker_protocol import sha256_file
from diffeoforge.mesh_scaling_contract import scaling_mode_label
from diffeoforge.report import (
    collect_preflight,
    default_preflight_report_path,
    write_preflight_report,
)


@dataclass(frozen=True)
class ReviewItem:
    """One effective value and the reason it matters to a researcher."""

    label: str
    value: str
    explanation: str


@dataclass(frozen=True)
class ProjectReviewResult:
    """Display-ready evidence collected through shared validated core services."""

    engine: DesktopEngine
    project_name: str
    config_path: Path
    config_sha256: str
    report_path: Path
    report_label: str
    subject_count: int
    parameters: tuple[ReviewItem, ...]
    workload: tuple[ReviewItem, ...]
    warnings: tuple[str, ...]
    scientific_boundary: str
    runtime_estimate: ReferenceRuntimeEstimate | None = None
    production_readiness: ReferenceProductionReadiness | None = None
    preserved_pilot_atlas: bool = False
    direct_pilot_atlas: bool = False
    pilot_initial_fit_review: bool = False
    pilot_early_review: bool = False
    cold_individual_atlas: bool = False
    atlas_stop_available: bool = False
    atlas_stop_mode: str | None = None
    atlas_project_tolerance: float = 1e-6


def _number(value: int | float) -> str:
    if isinstance(value, int):
        return f"{value:,}".replace(",", " ")
    return f"{value:.6g}"


def _bytes(value: int | None) -> str:
    if value is None:
        return "unknown"
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    amount = float(value)
    unit = units[0]
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            break
        amount /= 1024
    return f"{amount:.3g} {unit}"


def _duration(seconds: float) -> str:
    rounded = max(0, int(round(float(seconds))))
    if rounded < 60:
        return f"{rounded} s"
    minutes = rounded // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, remaining_minutes = divmod(minutes, 60)
    if hours < 24:
        return (
            f"{hours} h"
            if remaining_minutes == 0
            else f"{hours} h {remaining_minutes} min"
        )
    days, remaining_hours = divmod(hours, 24)
    return f"{days} d" if remaining_hours == 0 else f"{days} d {remaining_hours} h"


def _setting(value: Any, *, none: str = "automatic maximum") -> str:
    if value is None:
        return none
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _number(value)
    if isinstance(value, (list, tuple)):
        return " → ".join(str(item) for item in value)
    return str(value)


def _reference_alignment_items(preflight) -> tuple[ReviewItem, ...]:
    """Verify and summarize any recorded input preparation."""

    conversion = verified_surface_conversion_evidence(
        preflight.config, preflight.inputs,
    )
    if conversion is not None:
        return (ReviewItem(
            "Surface conversion",
            "Existing alignment preserved in VTK",
            "Verified VTK copies and their source checksums are recorded with the project.",
        ),)

    directory = preflight.inputs.input_directory
    evidence_path = directory / "procrustes.json"
    if not evidence_path.exists() and directory.name == "aligned-vtk":
        evidence_path = directory.parent / "procrustes.json"
    if not evidence_path.exists():
        return ()
    try:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        version = evidence.get("preprocessing_version")
        settings = evidence["settings"]
        records = evidence["meshes"]
        labels = evidence["landmark_labels"]
        fingerprint = evidence["fingerprint"]
        expected_names = (
            (preflight.inputs.cohort_template or preflight.inputs.template).name,
            *(path.name for path in preflight.inputs.subjects),
        )
        if version not in {"0.1", "0.2", "0.3"}:
            raise ValueError("unsupported preprocessing evidence version")
        if evidence.get("method") != "generalized_procrustes":
            raise ValueError("unexpected alignment method")
        if evidence.get("converged") is not True:
            raise ValueError("alignment is not recorded as converged")
        if not isinstance(fingerprint, str) or len(fingerprint) != 64:
            raise ValueError("invalid alignment fingerprint")
        root = directory if version == "0.1" else directory.parent
        if version in {"0.2", "0.3"} and (
            (root / "raw").is_symlink() or (root / "aligned-vtk").is_symlink()
        ):
            raise ValueError("alignment raw or aligned directory is a symbolic link")
        prefix = root.name.removeprefix("aligned-")
        if root.name.startswith("aligned-") and not fingerprint.startswith(prefix):
            raise ValueError("alignment directory does not match its fingerprint")
        if not isinstance(records, list) or tuple(
            record.get("filename") for record in records
        ) != expected_names:
            raise ValueError("alignment evidence lists a different mesh cohort")
        for record in records:
            aligned_path = (
                directory / record["filename"]
                if version == "0.1"
                else root / "aligned-vtk" / record["filename"]
            )
            if version in {"0.2", "0.3"} and record.get("aligned_path") != (
                f"aligned-vtk/{record['filename']}"
            ):
                raise ValueError("aligned mesh path does not match its canonical filename")
            if (
                not aligned_path.is_file()
                or aligned_path.is_symlink()
                or sha256_file(aligned_path) != record.get("aligned_sha256")
            ):
                raise ValueError(f"aligned mesh no longer matches: {aligned_path.name}")
            if version in {"0.2", "0.3"}:
                source_filename = record.get("source_filename")
                if (
                    not isinstance(source_filename, str)
                    or not source_filename
                    or Path(source_filename).name != source_filename
                    or record.get("raw_copy_path") != f"raw/{source_filename}"
                ):
                    raise ValueError("raw mesh path or source filename is unsafe")
                raw_path = root / "raw" / source_filename
                if (
                    not raw_path.is_file()
                    or raw_path.is_symlink()
                    or sha256_file(raw_path) != record.get("raw_copy_sha256")
                    or record.get("raw_copy_sha256") != record.get("source_sha256")
                ):
                    raise ValueError(
                        f"raw mesh copy no longer matches: {record.get('source_filename')}"
                    )
        landmark_copy = root / "landmarks.csv"
        if (
            not landmark_copy.is_file()
            or landmark_copy.is_symlink()
            or sha256_file(landmark_copy) != evidence.get("landmark_copy_sha256")
        ):
            raise ValueError("landmark copy no longer matches its evidence")
        if not isinstance(labels, list) or len(labels) < 3:
            raise ValueError("fewer than three landmark labels are recorded")
        scale = settings["scale_to_unit_centroid_size"]
        reflection = settings["allow_reflection"]
        tolerance = settings["tolerance"]
        max_iterations = settings["max_iterations"]
        if not isinstance(scale, bool) or not isinstance(reflection, bool):
            raise ValueError("invalid Procrustes boolean settings")
        if isinstance(tolerance, bool) or float(tolerance) <= 0:
            raise ValueError("invalid Procrustes tolerance")
        if (
            isinstance(max_iterations, bool)
            or not isinstance(max_iterations, int)
            or max_iterations < 1
        ):
            raise ValueError("invalid Procrustes iteration limit")
        scaling_label = (
            scaling_mode_label(settings["scaling_mode"])
            if version == "0.3"
            else (
                "legacy landmark-centroid-size similarity scaling"
                if scale
                else "legacy size-preserving landmark GPA"
            )
        )
        target_size = float(settings.get("target_size", 1.0))
        if not math.isfinite(target_size) or target_size <= 0:
            raise ValueError("invalid Procrustes target size")
        if version == "0.3":
            sensitivity = evidence.get("scaling_sensitivity")
            sensitivity_path = root / "scaling-sensitivity.csv"
            if (
                not isinstance(sensitivity, dict)
                or sensitivity.get("csv_path") != sensitivity_path.name
                or not sensitivity_path.is_file()
                or sensitivity_path.is_symlink()
                or sha256_file(sensitivity_path) != sensitivity.get("csv_sha256")
            ):
                raise ValueError("scaling-sensitivity evidence does not verify")
    except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise RuntimeError(
            f"Landmark-alignment evidence cannot be verified: {evidence_path}: {error}"
        ) from error
    return (
        ReviewItem(
            "Landmark alignment",
            f"generalized Procrustes · {len(labels)} landmarks · {len(records)} meshes",
            (
                "Verified content-addressed aligned VTK copies are used as atlas input. "
                "Byte-identical raw source copies and original formats remain recorded."
                if version in {"0.2", "0.3"}
                else "Verified content-addressed aligned copies are used as atlas input. "
                "The raw source meshes remain unchanged."
            ),
        ),
        ReviewItem(
            "Procrustes settings",
            (
                f"size treatment {scaling_label} · target {_number(target_size)} · "
                f"reflections {_setting(reflection)} · "
                f"tolerance {_number(float(tolerance))} · max. {max_iterations} iterations"
            ),
            "These are the effective alignment settings recorded in the verified "
            "preprocessing evidence.",
        ),
        *(
            (
                ReviewItem(
                    "Scaling sensitivity",
                    (
                        f"{len(evidence['scaling_sensitivity']['modes'])} policies assessed · "
                        f"{len(evidence['scaling_sensitivity']['warnings'])} warning(s)"
                    ),
                    "A deterministic preprocessing-only comparison is verified. It does "
                    "not replace complete atlas reruns when conclusions depend on size treatment.",
                ),
            )
            if version == "0.3"
            else ()
        ),
    )


def _reference_review(config_path: Path, config_sha256: str) -> ProjectReviewResult:
    from diffeoforge.config import load_config
    from diffeoforge.mesh_inspection_cache import desktop_locations
    from diffeoforge.reference_atlas_handoff import (
        COLD_INDIVIDUAL_METHOD,
        METHOD,
        direct_joint_source_path,
        direct_joint_start_enabled,
        early_review_enabled,
        initialization,
    )
    from diffeoforge.reference_atlas_stop import (
        ITERATION_TARGET,
        MORPHOSPACE_STABILITY,
        MORPHOSPACE_STABILITY_UNLIMITED,
        atlas_stop_available,
        atlas_stop_choice,
        project_tolerance,
    )

    shared, sources = desktop_locations()
    preflight = collect_preflight(config_path, cache_project=config_path.parent,
                                 shared_cache=shared, cache_sources=sources)
    production_readiness = assess_reference_production_readiness(preflight)
    config = preflight.config
    stop_mode = atlas_stop_choice(config)
    unlimited = stop_mode == MORPHOSPACE_STABILITY_UNLIMITED
    runtime_estimate = None if unlimited else estimate_reference_runtime(preflight)
    model = config["model"]
    deformation = model["deformation"]
    optimization = config["optimization"]
    runtime = config["runtime"]
    diagonal = preflight.template.bounding_box_diagonal
    ratios = preflight.parameter_ratios
    provenance = config["project"].get("parameter_provenance")
    start_plan = initialization(config)
    preserved = bool(start_plan and start_plan["method"] == METHOD)
    cold_individual = bool(start_plan and start_plan["method"] == COLD_INDIVIDUAL_METHOD)
    direct = preserved and direct_joint_start_enabled(start_plan)
    serial_plan = start_plan
    if direct:
        source = direct_joint_source_path(config_path, start_plan["direct_joint_start"])
        serial_plan = initialization(load_config(source))
    fit_review = preserved and bool(serial_plan and serial_plan.get("initial_fit_screen"))
    early_review = preserved and serial_plan is not None and early_review_enabled(serial_plan)
    provenance_profile = (
        str(provenance["profile"]).replace("_", " ")
        if provenance is not None
        else "legacy configuration"
    )
    recommendation = (
        provenance.get("recommendation") if provenance is not None else None
    )
    recommendation_items: tuple[ReviewItem, ...] = ()
    recommendation_warnings: tuple[str, ...] = ()
    if recommendation is not None:
        measurements = recommendation["measurements"]
        calibration_plan = recommendation.get("calibration_plan")
        calibration_result = recommendation.get("calibration_result")
        alignment_basis = str(recommendation["alignment_basis"])
        alignment_value = (
            "DiffeoForge GPA evidence"
            if alignment_basis == "diffeoforge_gpa"
            else "researcher-declared external GPA"
        )
        expected_disparity = str(
            recommendation.get("expected_shape_disparity", "moderate")
        ).replace("_", " ")
        recommendation_items = (
            ReviewItem(
                "Recommendation evidence",
                (
                    f"{alignment_value} · {recommendation['subject_count']} subjects · "
                    f"fingerprint {str(recommendation['fingerprint'])[:12]}…"
                ),
                "Binds the displayed proposal to the analyzed aligned cohort and the "
                "recorded alignment basis.",
            ),
            ReviewItem(
                "Measured geometry",
                (
                    f"median diagonal {_number(measurements['cohort_median_diagonal'])} · "
                    f"size CV {measurements['cohort_diagonal_cv']:.2%} · centroid "
                    f"dispersion {measurements['normalized_centroid_dispersion']:.2%}"
                ),
                "Read-only cohort measurements; they diagnose scale and gross residual "
                "translation but cannot prove anatomical correspondence.",
            ),
            ReviewItem(
                "Researcher decisions",
                (
                    f"{str(recommendation['surface_detail_intent']).replace('_', ' ')} "
                    "surface detail · "
                    f"{str(recommendation['deformation_scale_intent']).replace('_', ' ')} "
                    "deformation reach · "
                    f"{expected_disparity} "
                    "expected difference amplitude"
                ),
                "These biological scale choices are not inferred from mesh geometry.",
            ),
            ReviewItem(
                "Sampling diagnostic",
                f"conservative four-edge scale {measurements['sampling_floor_ratio']:.3%}",
                "Derived from sampled triangle-edge lengths. It expands the pilot search "
                "but no longer excludes finer attachment widths before they are tested.",
            ),
            ReviewItem(
                (
                    "Pilot calibration result"
                    if calibration_result is not None
                    else "Pilot calibration"
                ),
                (
                    "predeclared · not executed · "
                    f"{calibration_plan['pilot_subject_count']} selected subjects · "
                    f"fingerprint {str(calibration_plan['fingerprint'])[:12]}…"
                    if calibration_result is None and calibration_plan is not None
                    else (
                        "completed / researcher-selected staged pilot / "
                        f"decision {str(calibration_result['decision_event_hash'])[:12]}..."
                        if calibration_result is not None
                        else "required"
                    )
                ),
                (
                    "The bound plan records a deterministic pilot cohort, neighboring "
                    "values, evidence requirements, and decision rules. It is not an "
                    "execution result or parameter approval."
                    if calibration_plan is not None
                    else "Noise, registration residuals, visual correspondence, "
                    "convergence, and neighboring kernel widths still require a "
                    "representative pilot."
                ),
            ),
        )
        if calibration_result is not None:
            selection_modes = calibration_result.get("selection_modes", {})
            automatic_count = sum(
                str(mode).startswith("automatic_provisional")
                for mode in selection_modes.values()
            )
            researcher_count = len(selection_modes) - automatic_count
            automatic_calibration = automatic_count > 0
            if automatic_count and researcher_count:
                calibration_label = (
                    "completed / mixed staged pilot "
                    f"({automatic_count} automatic provisional, "
                    f"{researcher_count} researcher-authorized)"
                )
                calibration_explanation = (
                    "The displayed values combine transparent automatic provisional "
                    "selections with explicit researcher decisions. Per-stage provenance "
                    "is retained; a separate full-cohort confirmation is still required."
                )
            elif automatic_count:
                calibration_label = "completed / automatic provisional staged pilot"
                calibration_explanation = (
                    "The selected values are bound to a completed staged pilot and a "
                    "transparent automatic provisional recommendation. They still "
                    "require researcher review and a separate full-cohort confirmation."
                )
            else:
                calibration_label = "completed / researcher-selected staged pilot"
                calibration_explanation = (
                    "The selected values are bound to a completed staged pilot and "
                    "explicit researcher decisions. They still require a separate "
                    "full-cohort confirmation."
                )
            recommendation_items = tuple(
                (
                    ReviewItem(
                        "Pilot calibration result",
                        (
                            f"{calibration_label} / "
                            f"decision "
                            f"{str(calibration_result['decision_event_hash'])[:12]}..."
                        ),
                        calibration_explanation,
                    )
                    if item.label == "Pilot calibration result"
                    else item
                )
                for item in recommendation_items
            )
            handoff = calibration_result.get("full_cohort_initialization", {})
            if (preflight.inputs.cohort_template is not None and handoff.get("method")
                    == "learned_pilot_template_and_controls_zero_full_cohort_momenta"):
                recommendation_items += (ReviewItem(
                    "Atlas initialization",
                    "verified learned pilot template and control points",
                    "The full cohort uses the saved pilot geometry. The original cohort template "
                    "remains the alignment reference.",
                ),)
        recommendation_warnings = tuple(
            str(warning) for warning in recommendation["warnings"]
        )
        if calibration_result is not None:
            recommendation_warnings = (
                *recommendation_warnings,
                (
                    "The staged calibration contains an automatic provisional "
                    "recommendation, but the selected settings still require researcher "
                    "review and a full-cohort confirmation run."
                    if automatic_calibration
                    else "The staged calibration has an explicit researcher selection, "
                    "but the selected settings still require a full-cohort confirmation "
                    "run."
                ),
            )
        elif calibration_plan is not None:
            recommendation_warnings = (
                *recommendation_warnings,
                "The stored calibration plan has status planned-not-executed; no "
                "candidate has been validated or approved.",
                *(str(item) for item in calibration_plan["limitations"]),
            )
    report_path = default_preflight_report_path(config_path)
    write_preflight_report(preflight, report_path, overwrite=report_path.exists())

    if preflight.inputs.initial_control_points is not None:
        from diffeoforge.reference_pca import read_deformetrica_control_points

        with preflight.inputs.initial_control_points.open(encoding="utf-8") as handle:
            expected_count = sum(bool(line.strip()) for line in handle)
        count = len(read_deformetrica_control_points(
            preflight.inputs.initial_control_points, expected_count=expected_count,
        ))
        controls = ReviewItem(
            "Control-point count", f"{count:,} supplied points (verified)",
            "Actual count in the verified initial control-point file. The spacing value "
            "does not regenerate or replace this supplied basis.",
        )
    else:
        bounds = [item.bounds for item in (preflight.template, *preflight.subjects)]
        spacing = float(deformation["initial_control_point_spacing"])
        count = math.prod(
            max(1, math.ceil((max(b[2 * axis + 1] for b in bounds)
                             - min(b[2 * axis] for b in bounds)) / spacing) + 1)
            for axis in range(3)
        )
        controls = ReviewItem(
            "Control-point count", f"approximately {count:,} initial points (grid estimate)",
            "Pre-run estimate from the measured cohort bounds and spacing; the native "
            "initialization can differ. No grid or fit has been computed. Updated when "
            "the template, cohort, spacing or supplied seed changes.",
        )

    parameters = (
        ReviewItem(
            "Parameter source",
            provenance_profile,
            "Identifies the visible starter profile or manual mode used to derive the "
            "effective values; it is not a claim of scientific suitability.",
        ),
        *recommendation_items,
        *((ReviewItem(
            "Atlas initialization",
            "Direct joint start" if direct else "Individual fits before joint optimization",
            "The saved pilot fits are reused. Other specimens start with zero deformation."
            if direct else
            "The saved pilot fits are reused. Other specimens are fitted on the fixed pilot "
            "template and control points before joint optimization.",
        ),) if preserved else ()),
        *((ReviewItem(
            "Atlas initialization",
            "Individual fits before joint optimization",
            "Each specimen starts from zero deformation and fits on the fixed starting "
            "template and control points. These fits initialize the joint atlas.",
        ),) if cold_individual else ()),
        *((ReviewItem(
            "Atlas stopping rule",
            {
                ITERATION_TARGET: "Run to iteration limit",
                MORPHOSPACE_STABILITY: "Run until morphospace stabilizes",
                MORPHOSPACE_STABILITY_UNLIMITED: "Run until morphospace stabilizes · no limit",
            }.get(stop_mode, f"Optimizer convergence at {optimization['convergence_tolerance']:g}"),
            (
                "Joint fitting has no iteration limit. Cancel and technical stops stay available. "
                if unlimited else "The configured iteration budget applies. "
            ) + ("Compare the cohort and each specimen over the joint atlas iterations."
                 if stop_mode in (MORPHOSPACE_STABILITY, MORPHOSPACE_STABILITY_UNLIMITED)
                 else "The native optimizer tests the latest change in its objective."
                 if stop_mode != ITERATION_TARGET else "The accepted iteration sets the endpoint."),
        ),) if stop_mode else ()),
        ReviewItem(
            "Coordinate unit",
            str(config["input"]["units"]),
            "Determines the physical interpretation of all lengths and distances.",
        ),
        ReviewItem(
            "Attachment",
            (
                "Automatic · compare Current and Varifold · 6 pilot trials"
                if config["project"].get("parameter_provenance", {}).get(
                    "attachment_selection", {}).get("state") == "pending"
                else f"{model['attachment']['type']} · width "
                     f"{_number(model['attachment']['kernel_width'])}"
            ),
            "Compares template and subject surfaces; the width controls the spatial scale.",
        ),
        ReviewItem(
            "Deformation kernel",
            _number(deformation["kernel_width"]),
            "Controls the spatial smoothness of the diffeomorphic deformation.",
        ),
        ReviewItem(
            "Control-point spacing",
            _number(deformation["initial_control_point_spacing"]),
            "Controls the density of the initial deformation parameters.",
        ),
        controls,
        ReviewItem(
            "Time discretization",
            f"{deformation['timepoints']} time points · RK2 {_setting(deformation['use_rk2'])}",
            "Defines the numerical discretization of the deformation trajectory.",
        ),
        ReviewItem(
            "Noise standard deviation",
            _number(model["noise_std"]),
            "Weights the data-attachment term in the atlas model.",
        ),
        ReviewItem(
            "Optimization",
            (
                ("No joint iteration limit" if unlimited else
                 f"max. {optimization['max_iterations']} iterations")
                + f" · step {_number(optimization['initial_step_size'])}"
            ),
            "Starter values for gradient ascent; convergence and biological "
            "plausibility must be reviewed.",
        ),
        ReviewItem(
            "Optimizer safeguards",
            (
                f"tolerance {_number(optimization['convergence_tolerance'])} · "
                f"line search {optimization['max_line_search_iterations']} · "
                f"scale step {_setting(optimization['scale_initial_step_size'])}"
            ),
            "Controls stopping and step selection; these settings do not themselves prove "
            "scientific convergence.",
        ),
        ReviewItem(
            "Regularization and updates",
            (
                f"Sobolev {_setting(optimization['use_sobolev_gradient'])} "
                f"(ratio {_number(optimization['sobolev_kernel_width_ratio'])}) · "
                f"freeze template {_setting(optimization['freeze_template'])} · "
                f"freeze control points {_setting(optimization['freeze_control_points'])}"
            ),
            "Expert controls for the optimized parameter blocks and gradient smoothing.",
        ),
        ReviewItem(
            "Output cadence",
            (
                f"save every {optimization['save_every_n_iterations']} · "
                f"log every {optimization['print_every_n_iterations']} iterations"
            ),
            "Controls checkpoint and log frequency, not mathematical convergence.",
        ),
        ReviewItem(
            "Reproducibility",
            (
                (
                    "NVIDIA KeOps GPU kernels"
                    if runtime["device"] == "cuda"
                    else "CPU only"
                )
                + f" · Seed {runtime['random_seed']} · {runtime['threads']} CPU Threads · "
                + f"{runtime['precision']}"
            ),
            "Explicit acceleration and engine-execution settings for the external "
            "reference route.",
        ),
        *_reference_alignment_items(preflight),
    )
    subject_points = [subject.points for subject in preflight.subjects]
    subject_faces = [subject.cells for subject in preflight.subjects]
    workload = (
        ReviewItem(
            "Dataset",
            f"{len(preflight.subjects)} subjects + 1 template",
            "Fully parsed and validated VTK surfaces.",
        ),
        ReviewItem(
            "Template scale",
            _number(diagonal),
            "Template bounding-box diagonal; reference scale for generated starter values.",
        ),
        ReviewItem(
            "Attachment / template scale",
            f"{ratios['Attachment kernel width / template diagonal']:.3%}",
            "Dimensionless ratio from the effective preflight.",
        ),
        ReviewItem(
            "Deformation / template scale",
            f"{ratios['Deformation kernel width / template diagonal']:.3%}",
            "Dimensionless ratio from the effective preflight.",
        ),
        ReviewItem(
            "Mesh resolution",
            (
                f"{min(subject_points):,}–{max(subject_points):,} points · "
                f"{min(subject_faces):,}–{max(subject_faces):,} faces"
            ).replace(",", " "),
            "Observed subject-mesh range, not a quality assessment of the shape "
            "representation.",
        ),
        ReviewItem(
            "Source data",
            _bytes(preflight.total_input_bytes),
            "File size of the reviewed meshes; not a RAM or computation-time forecast.",
        ),
        ReviewItem(
            "Compute cost",
            (
                f"roughly {_duration(runtime_estimate.typical_seconds)} typical "
                f"({_duration(runtime_estimate.lower_seconds)} to "
                f"{_duration(runtime_estimate.upper_seconds)} broad range)"
                if runtime_estimate is not None else "Open-ended joint optimization"
            ),
            (
                "Live progress shows elapsed time, observed rate, and stability measurements."
                if unlimited else
                "Low-confidence engineering planning estimate from mesh faces, cohort size, "
                "time points, control spacing, acceleration, threads, and an expected early-stop "
                "window. It is replaced by observed timing during the run."
            ),
        ),
        ReviewItem(
            "Storage and recovery check",
            (
                "ready"
                if production_readiness.ready
                else "blocked"
            )
            + (
                f" · checkpoint every {production_readiness.checkpoint_interval} "
                f"· {production_readiness.projected_vtk_file_count} projected VTK files"
                if production_readiness.production_scale
                else f" · {production_readiness.projected_vtk_file_count} projected VTK files"
            ),
            "Every cohort needs enough free disk for its complete export and one resume "
            "successor. Production-scale cohorts additionally require frequent checkpoints.",
        ),
        ReviewItem(
            "Disk space for run and continuation",
            production_readiness.storage_summary,
            "The requirement includes staged inputs, projected retained flow "
            "meshes, one immutable resume successor, and a fixed free-space reserve.",
        ),
    )
    warnings = (
        *recommendation_warnings,
        (
            "Geometry-scaled starter values are exploratory and are not scientifically "
            "validated presets."
        ),
        *preflight.notices,
        *((
            "The computation-time range is an uncalibrated planning heuristic. Actual runtime "
            "depends on GPU/CPU hardware, line search, stopping behavior, and numerical workload.",
        ) if not unlimited else ()),
        *production_readiness.blockers,
        *production_readiness.warnings,
    )
    return ProjectReviewResult(
        engine=DesktopEngine.DEFORMETRICA_REFERENCE,
        project_name=str(config["project"]["name"]),
        config_path=config_path,
        config_sha256=config_sha256,
        report_path=report_path,
        report_label="Preflight-Report",
        subject_count=len(preflight.subjects),
        parameters=parameters,
        workload=workload,
        warnings=warnings,
        scientific_boundary=(
            "This view confirms the schema, paths, mesh geometry, and effective parameters. "
            "It confirms neither parameter suitability nor biological validity and does not "
            "execute the external Deformetrica engine."
        ),
        runtime_estimate=runtime_estimate,
        production_readiness=production_readiness,
        preserved_pilot_atlas=preserved,
        direct_pilot_atlas=direct,
        pilot_initial_fit_review=fit_review,
        pilot_early_review=early_review,
        cold_individual_atlas=cold_individual,
        atlas_stop_available=len(preflight.subjects) >= 2 and atlas_stop_available(config),
        atlas_stop_mode=stop_mode,
        atlas_project_tolerance=project_tolerance(config),
    )


def review_project(
    config_path: Path | str,
    engine: DesktopEngine | str,
) -> ProjectReviewResult:
    """Review a generated Deformetrica project without starting an atlas."""

    source = Path(config_path).expanduser().resolve()
    if engine != DesktopEngine.DEFORMETRICA_REFERENCE:
        raise ValueError(f"Unsupported desktop engine: {engine!r}")
    hash_before = sha256_file(source)
    result = _reference_review(source, hash_before)
    if sha256_file(source) != hash_before:
        raise RuntimeError("Project configuration changed while it was being reviewed")
    return result
