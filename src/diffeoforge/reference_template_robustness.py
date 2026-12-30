"""Frozen, resumable multi-start template robustness for reference atlases."""

from __future__ import annotations

import copy
import hashlib
import html
import json
import math
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import yaml

from diffeoforge.analysis.pca_stability import compare_pca_stability
from diffeoforge.atomic_io import write_text_safely
from diffeoforge.backends.deformetrica_reference import validate_reference_config
from diffeoforge.config import (
    ConfigurationError,
    load_config,
    validate_input_paths,
    validate_schema,
)
from diffeoforge.desktop.reference_prelaunch import DesktopReferenceLaunchRequest
from diffeoforge.mesh import read_vtk_topology, sha256_file
from diffeoforge.reference_atlas_handoff import initialization, learned_seed
from diffeoforge.reference_calibration_metrics import _safe_staged_input_path
from diffeoforge.reference_pca import (
    ReferencePCAError,
    load_reference_momenta,
    read_deformetrica_control_points,
)
from diffeoforge.reference_recommendation import recommend_reference_parameters
from diffeoforge.reference_runtime import launcher_identity
from diffeoforge.reference_sensitivity_assessment import (
    compare_ordered_atlas_templates,
    identity_bound_momenta_pca,
    verified_atlas_from_momenta_input,
)
from diffeoforge.reference_study_budget import (
    set_study_iteration_budget,
    study_launch_request,
    verify_study_iteration_budget,
)
from diffeoforge.reference_study_report import (
    StudyEvidenceError,
    publish_study_reports,
    read_study_reports,
)
from diffeoforge.reference_validation import ValidationRunEvidence
from diffeoforge.reference_validation_metrics import (
    LEGACY_METRIC_VERSION,
    StagedSubjectError,
    collect_legacy_validation_run_evidence,
    collect_reference_validation_run_evidence,
    metric_fields,
    study_metric_version,
    verify_staged_subjects,
)
from diffeoforge.reference_validation_study import (
    _ReferenceStudyRunner,
    _verify_frozen_cohort,
    validation_study_writer_lock,
)
from diffeoforge.runs import _read_manifest

TEMPLATE_ROBUSTNESS_VERSION = "0.2"
TEMPLATE_ROBUSTNESS_EVENT_VERSION = "0.1"
TEMPLATE_ROBUSTNESS_MANIFEST = "template-robustness-study.json"
TEMPLATE_ROBUSTNESS_DIGEST = "template-robustness-study.sha256"
TEMPLATE_ROBUSTNESS_EVENTS = "events.jsonl"
TEMPLATE_ROBUSTNESS_REPORT_JSON = "report/template-robustness-report.json"
TEMPLATE_ROBUSTNESS_REPORT_HTML = "report/template-robustness-report.html"


class ReferenceTemplateRobustnessError(ConfigurationError):
    """Raised when a multi-start study is invalid or cannot progress."""


class _TemplateEvidenceError(ReferenceTemplateRobustnessError, StudyEvidenceError):
    """A saved template-robustness result or report cannot be verified."""


StudyEventCallback = Callable[[Mapping[str, object]], None]


@dataclass(frozen=True)
class TemplateRobustnessRunState:
    arm_id: str
    status: str
    config_path: Path
    run_directory: Path | None
    attempts: int
    evidence: ValidationRunEvidence | None
    error: str | None


@dataclass(frozen=True)
class ReferenceTemplateRobustnessSnapshot:
    study_directory: Path
    study_id: str
    status: str
    runs: tuple[TemplateRobustnessRunState, ...]
    event_count: int
    assessment: Mapping[str, Any] | None
    report_json_path: Path | None
    report_html_path: Path | None

    @property
    def completed_run_count(self) -> int:
        return sum(run.status == "completed" for run in self.runs)


def _canonical_json(value: object, *, indent: int | None = None) -> str:
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":") if indent is None else None,
            indent=indent,
            ensure_ascii=False,
            allow_nan=False,
        )
        + ("\n" if indent is not None else "")
    )


def _canonical_hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _write_json(path: Path, value: object, *, overwrite: bool) -> None:
    write_text_safely(path, _canonical_json(value, indent=2), overwrite=overwrite)


def _safe_path(root: Path, value: object) -> Path:
    relative = Path(str(value))
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ReferenceTemplateRobustnessError(
            f"Unsafe template-robustness path: {relative}"
        )
    path = root.joinpath(*relative.parts).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ReferenceTemplateRobustnessError(
            f"Template-robustness path escapes its root: {relative}"
        )
    return path


def _relative(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as error:
        raise ReferenceTemplateRobustnessError(
            f"Template-robustness path escapes its study: {path}"
        ) from error


def _link_or_copy(source: Path, destination: Path, expected_sha256: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ReferenceTemplateRobustnessError(
            f"Template-robustness destination already exists: {destination}"
        )
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)
    if sha256_file(destination) != expected_sha256:
        destination.unlink(missing_ok=True)
        raise ReferenceTemplateRobustnessError(
            f"Template-robustness copy changed bytes: {source}"
        )


def _load_events(root: Path) -> tuple[dict[str, Any], ...]:
    try:
        lines = (root / TEMPLATE_ROBUSTNESS_EVENTS).read_text(
            encoding="utf-8"
        ).splitlines()
    except OSError as error:
        raise ReferenceTemplateRobustnessError(
            f"Could not read template-robustness event ledger: {error}"
        ) from error
    previous_hash: str | None = None
    events: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ReferenceTemplateRobustnessError(
                f"Invalid template-robustness event at line {index + 1}"
            ) from error
        recorded_hash = record.pop("event_hash", None)
        if record.get("sequence") != index or record.get("previous_hash") != previous_hash:
            raise ReferenceTemplateRobustnessError(
                f"Template-robustness event chain broke at line {index + 1}"
            )
        if recorded_hash != _canonical_hash(record):
            raise ReferenceTemplateRobustnessError(
                f"Template-robustness event hash differs at line {index + 1}"
            )
        record["event_hash"] = recorded_hash
        previous_hash = str(recorded_hash)
        events.append(record)
    if not events or events[0].get("event") != "study_created":
        raise ReferenceTemplateRobustnessError(
            "Template-robustness ledger does not start with study_created"
        )
    return tuple(events)


def _append_event(root: Path, event: str, payload: Mapping[str, object]) -> dict[str, Any]:
    events = _load_events(root) if (root / TEMPLATE_ROBUSTNESS_EVENTS).exists() else ()
    record: dict[str, Any] = {
        "event_version": TEMPLATE_ROBUSTNESS_EVENT_VERSION,
        "sequence": len(events),
        "previous_hash": events[-1]["event_hash"] if events else None,
        "event": event,
        **dict(payload),
    }
    record["event_hash"] = _canonical_hash(record)
    try:
        with (root / TEMPLATE_ROBUSTNESS_EVENTS).open(
            "a", encoding="utf-8", newline="\n"
        ) as handle:
            handle.write(_canonical_json(record) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as error:
        raise ReferenceTemplateRobustnessError(
            f"Could not append template-robustness event: {error}"
        ) from error
    return record


def _diverse_subject_starts(config: Mapping[str, Any], inputs, count: int) -> tuple[Path, ...]:
    recommendation_record = (
        config.get("project", {})
        .get("parameter_provenance", {})
        .get("recommendation", {})
    )
    recommendation = recommend_reference_parameters(
        (inputs.template, *inputs.subjects),
        alignment_basis="declared_gpa",
        surface_detail_intent=str(
            recommendation_record.get("surface_detail_intent", "balanced")
        ),
        deformation_scale_intent=str(
            recommendation_record.get("deformation_scale_intent", "balanced")
        ),
        expected_shape_disparity=str(
            recommendation_record.get("expected_shape_disparity", "moderate")
        ),
    )
    observations = recommendation.observations[1:]
    raw = np.asarray(
        [
            (
                math.log(item.bounding_box_diagonal),
                math.log(item.rms_radius),
                math.log(item.median_sampled_edge_length),
                math.log(float(item.triangles)),
            )
            for item in observations
        ],
        dtype=np.float64,
    )
    median = np.median(raw, axis=0)
    scale = np.median(np.abs(raw - median), axis=0)
    scale[scale <= np.finfo(float).eps] = 1.0
    matrix = (raw - median) / scale
    selected: list[int] = []
    while len(selected) < count:
        if not selected:
            distances = np.sum(matrix**2, axis=1)
        else:
            distances = np.min(
                np.sum((matrix[:, None, :] - matrix[selected][None, :, :]) ** 2, axis=2),
                axis=1,
            )
        distances[selected] = -1.0
        maximum = float(np.max(distances))
        tied = np.flatnonzero(np.isclose(distances, maximum, rtol=1e-12, atol=1e-15))
        selected.append(
            min(tied.tolist(), key=lambda index: observations[index].filename.casefold())
        )
    paths = {path.name: path for path in inputs.subjects}
    return tuple(paths[observations[index].filename] for index in selected)


def _validate_starting_topologies(paths: tuple[Path, ...]) -> tuple[str, ...]:
    """Bind each start to the bytes checked for compare_ordered_atlas_templates."""

    digests = []
    for index, path in enumerate(paths):
        try:
            metadata, faces = read_vtk_topology(path)
        except ConfigurationError as error:
            raise ReferenceTemplateRobustnessError(
                f"Cannot verify starting template {path.name}: {error}"
            ) from error
        digests.append(metadata.sha256)
        if index == 0:
            baseline, ordered_faces = metadata, faces
            continue
        if metadata.points != baseline.points:
            difference = f"{metadata.points} vertices instead of {baseline.points}"
        elif metadata.cells != baseline.cells:
            difference = f"{metadata.cells} triangles instead of {baseline.cells}"
        elif faces != ordered_faces:
            difference = "triangle connectivity, order or winding differs"
        else:
            del faces
            continue
        raise ReferenceTemplateRobustnessError(
            f"Starting template {path.name} does not share ordered topology with "
            f"{paths[0].name}: {difference}. For direct vertex displacement, prepare "
            "a study with corresponding vertex indices and identical ordered triangles."
        )
    return tuple(digests)


def _arm_configuration(
    source: Mapping[str, Any],
    *,
    config_directory: Path,
    subjects_directory: Path,
    template_path: Path,
    arm_id: str,
    maximum_iterations: int,
) -> dict[str, Any]:
    config = copy.deepcopy(dict(source))
    config["project"]["name"] = f"{source['project']['name']} template robustness {arm_id}"
    config["input"]["directory"] = os.path.relpath(
        subjects_directory, config_directory
    ).replace("\\", "/")
    config["input"]["template"] = os.path.relpath(
        template_path, config_directory
    ).replace("\\", "/")
    # Match the full frozen inventory on case-sensitive workers too.
    config["input"]["subject_pattern"] = "*.[vV][tT][kK]"
    config["output"]["directory"] = "./runs"
    set_study_iteration_budget(config, maximum_iterations)
    # A learned basis belongs to its original template. Keep that handoff in
    # the archived source only. All starts (including baseline) use the same
    # spacing rule on their own geometry and zero initial momenta.
    config["project"].pop("cold_individual_initialization", None)
    provenance = config["project"].get("parameter_provenance", {})
    result = provenance.get("recommendation", {}).get("calibration_result", {})
    result.pop("full_cohort_initialization", None)
    for key in ("initial_control_points", "initial_momenta", "initial_momenta_subjects"):
        config["model"]["deformation"].pop(key, None)
    validate_schema(config)
    return config


def _validate_arm_configurations(root: Path, manifest: Mapping[str, Any]) -> None:
    """Resolve the actual saved YAML for every arm before allowing any fit."""
    subjects = _subject_hashes(manifest)
    for arm in manifest["arms"]:
        path = _safe_path(root, arm["config"])
        try:
            config = load_config(path)
            deformation = config["model"]["deformation"]
            if (
                learned_seed(config) or initialization(config)
                or "initial_control_points" in deformation or "initial_momenta" in deformation
            ):
                raise ConfigurationError(
                    "This arm uses an external starting field. Create a new study for "
                    "per-template uniform grids and zero initial momenta."
                )
            validate_reference_config(config)
            verify_study_iteration_budget(config, manifest["maximum_iterations"])
            if launcher_identity(config["runtime"]["launcher"]) != manifest["launcher"]:
                raise ConfigurationError("Launcher differs from the frozen study.")
            inputs = validate_input_paths(config, path)
            if inputs.template != _safe_path(root, arm["template_copy"]):
                raise ConfigurationError("Configuration points to another starting template.")
            if (
                inputs.input_directory != root / "inputs" / "subjects"
                or {p.name for p in inputs.subjects} != subjects.keys()
            ):
                raise ConfigurationError("Configuration selects a different frozen cohort.")
        except (OSError, ConfigurationError) as error:
            raise ReferenceTemplateRobustnessError(
                f"Invalid template-robustness arm {arm['arm_id']}: {error}"
            ) from error


def create_reference_template_robustness_study(
    config_path: Path | str,
    study_directory: Path | str,
    *,
    start_count: int = 3,
    maximum_iterations: int | None = None,
    template_p95_margin: float | None = None,
    minimum_pca_similarity: float = 0.95,
    pca_variance_target: float = 0.90,
) -> ReferenceTemplateRobustnessSnapshot:
    """Freeze baseline plus diverse subject-derived starts without launching work."""

    source_path = Path(config_path).expanduser().resolve()
    source = load_config(source_path)
    source_digest = sha256_file(source_path)
    inputs = validate_input_paths(source, source_path)
    # With momenta the general path validator already checks the paired grid.
    # A controls-only source must also be valid before discarding its field.
    if inputs.initial_control_points is not None and inputs.initial_momenta is None:
        try:
            with inputs.initial_control_points.open(encoding="utf-8") as handle:
                count = sum(bool(line.strip()) for line in handle)
            read_deformetrica_control_points(inputs.initial_control_points, expected_count=count)
        except (OSError, ValueError, ReferencePCAError) as error:
            raise ReferenceTemplateRobustnessError(
                f"Invalid initial control points: {error}"
            ) from error
    if source["runtime"]["backend"] != "deformetrica_reference":
        raise ReferenceTemplateRobustnessError(
            "Template robustness currently requires the Deformetrica reference backend"
        )
    if isinstance(start_count, bool) or not isinstance(start_count, int):
        raise ReferenceTemplateRobustnessError("start_count must be an integer")
    if start_count < 2 or start_count > min(4, inputs.subject_count + 1):
        raise ReferenceTemplateRobustnessError(
            "start_count must be between 2 and 4 and cannot exceed subjects plus baseline"
        )
    iterations = (
        int(source["optimization"]["max_iterations"])
        if maximum_iterations is None
        else maximum_iterations
    )
    if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 1:
        raise ReferenceTemplateRobustnessError("maximum_iterations must be positive")
    if not 0.0 < float(minimum_pca_similarity) <= 1.0:
        raise ReferenceTemplateRobustnessError(
            "minimum_pca_similarity must be in (0, 1]"
        )
    if not 0.0 < float(pca_variance_target) <= 1.0:
        raise ReferenceTemplateRobustnessError("pca_variance_target must be in (0, 1]")
    observations = recommend_reference_parameters(
        (inputs.template, *inputs.subjects),
        alignment_basis="declared_gpa",
        surface_detail_intent="balanced",
        deformation_scale_intent="balanced",
    )
    margin = (
        0.005 * observations.template_diagonal
        if template_p95_margin is None
        else float(template_p95_margin)
    )
    if not math.isfinite(margin) or margin <= 0.0:
        raise ReferenceTemplateRobustnessError(
            "template_p95_margin must be finite and positive"
        )
    alternatives = _diverse_subject_starts(source, inputs, start_count - 1)
    selected = (inputs.template, *alternatives)
    root = Path(study_directory).expanduser().resolve()
    if root.exists():
        raise ReferenceTemplateRobustnessError(
            f"Template-robustness destination already exists: {root}"
        )
    template_digests = _validate_starting_topologies(selected)
    basis = learned_seed(source) or initialization(source)
    if basis and basis["template_sha256"] != template_digests[0]:
        raise ReferenceTemplateRobustnessError(
            "Source template changed after starting-field verification."
        )
    root.mkdir(parents=True)
    try:
        source_copy = root / "source" / "atlas.yaml"
        source_copy.parent.mkdir(parents=True)
        shutil.copy2(source_path, source_copy)
        if sha256_file(source_copy) != source_digest or load_config(source_copy) != source:
            raise ReferenceTemplateRobustnessError(
                "Source configuration changed during preparation."
            )
        subjects_directory = root / "inputs" / "subjects"
        subject_records = []
        for subject in inputs.subjects:
            digest = sha256_file(subject)
            copy_path = subjects_directory / subject.name
            _link_or_copy(subject, copy_path, digest)
            subject_records.append(
                {
                    "filename": subject.name,
                    "source_path": str(subject),
                    "copy": _relative(root, copy_path),
                    "sha256": digest,
                }
            )
        arms = []
        for index, template in enumerate(selected):
            arm_id = "baseline" if index == 0 else f"diverse-start-{index:02d}"
            template_copy = root / "starting-templates" / f"{arm_id}.vtk"
            digest = template_digests[index]
            _link_or_copy(template, template_copy, digest)
            config_directory = root / "run-specs" / arm_id
            config_directory.mkdir(parents=True)
            config = _arm_configuration(
                source,
                config_directory=config_directory,
                subjects_directory=subjects_directory,
                template_path=template_copy,
                arm_id=arm_id,
                maximum_iterations=iterations,
            )
            arm_config = config_directory / "atlas.yaml"
            write_text_safely(
                arm_config,
                yaml.safe_dump(config, sort_keys=False, allow_unicode=True),
                overwrite=False,
            )
            arms.append(
                {
                    "arm_id": arm_id,
                    "label": (
                        "Configured baseline template"
                        if index == 0
                        else f"Diverse subject-derived start {index}"
                    ),
                    "source_template_path": str(template),
                    "source_template_filename": template.name,
                    "template_copy": _relative(root, template_copy),
                    "template_sha256": digest,
                    "selection_role": (
                        "configured_baseline"
                        if index == 0
                        else "deterministic_geometry_diverse_initialization"
                    ),
                    "config": _relative(root, arm_config),
                    "config_sha256": sha256_file(arm_config),
                }
            )
        manifest = {
            "study_version": TEMPLATE_ROBUSTNESS_VERSION,
            **metric_fields(),
            "study_id": f"reference-template-robustness-{uuid4().hex[:12]}",
            "source_config": {
                "original_path": str(source_path),
                "copy": _relative(root, source_copy),
                "sha256": source_digest,
            },
            "launcher": launcher_identity(source["runtime"]["launcher"]),
            "maximum_iterations": iterations,
            "subjects": subject_records,
            "arms": arms,
            "thresholds": {
                "template_ordered_vertex_p95_margin": margin,
                "template_margin_basis": (
                    "explicit CLI value"
                    if template_p95_margin is not None
                    else "0.5% of the configured template bounding-box diagonal; a "
                    "numerical engineering gate, not a biological effect threshold"
                ),
                "minimum_pca_similarity": float(minimum_pca_similarity),
                "pca_variance_target": float(pca_variance_target),
            },
            "design": {
                "same_subject_cohort_across_arms": True,
                "same_model_and_optimizer_parameters_across_arms": True,
                "only_intended_difference": "initial template geometry",
                "initialization": {
                    "control_points": "uniform_grid_per_template",
                    "momenta": "zero",
                },
                "subject_derived_starts_remain_in_subject_cohort": True,
            },
            "scientific_boundary": (
                "Stability across these deterministic starts supports limited initialization "
                "robustness. It does not prove global optimality, bootstrap stability, or "
                "biological validity."
            ),
        }
        _validate_arm_configurations(root, manifest)
        _write_json(root / TEMPLATE_ROBUSTNESS_MANIFEST, manifest, overwrite=False)
        write_text_safely(
            root / TEMPLATE_ROBUSTNESS_DIGEST,
            sha256_file(root / TEMPLATE_ROBUSTNESS_MANIFEST) + "\n",
            overwrite=False,
        )
        _append_event(
            root,
            "study_created",
            {
                "study_id": manifest["study_id"],
                "manifest_sha256": sha256_file(root / TEMPLATE_ROBUSTNESS_MANIFEST),
                "arm_count": len(arms),
            },
        )
        return load_reference_template_robustness_study(root)
    except BaseException:
        if root.is_dir():
            shutil.rmtree(root)
        raise


def _subject_hashes(manifest: Mapping[str, Any]) -> dict[str, str]:
    records = manifest["subjects"]
    expected = {record["filename"]: record["sha256"] for record in records}
    if not expected or len(expected) != len(records) or any(
        record["copy"] != f"inputs/subjects/{record['filename']}" for record in records
    ):
        raise ReferenceTemplateRobustnessError("Invalid frozen template cohort")
    return expected


def _verify_staged_arm(
    run: Path, arm: Mapping[str, Any], expected_subjects: Mapping[str, str] | None = None,
) -> None:
    """Bind the staged template even if the original was restored after launch."""
    try:
        manifest = _read_manifest(run)
        if manifest["source_config"]["sha256"] != arm["config_sha256"]:
            raise ConfigurationError("Run does not belong to the frozen arm")
        templates = [record for record in manifest["inputs"] if record["role"] == "template"]
        if len(templates) != 1 or templates[0]["geometry"]["sha256"] != arm["template_sha256"]:
            raise ConfigurationError("Staged starting template differs from the frozen arm")
        _safe_staged_input_path(run, templates[0])
        # Metric collection already checks subjects. Reload and retry need their own check.
        if expected_subjects is not None:
            verify_staged_subjects(run, manifest, expected_subjects)
    except (OSError, ConfigurationError) as error:
        raise ReferenceTemplateRobustnessError(
            f"Cannot verify staged template cohort in {run}: {error}"
        ) from error


def _verify_manifest(root: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(
            (root / TEMPLATE_ROBUSTNESS_MANIFEST).read_text(encoding="utf-8")
        )
        expected = (root / TEMPLATE_ROBUSTNESS_DIGEST).read_text(
            encoding="ascii"
        ).strip()
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ReferenceTemplateRobustnessError(
            f"Could not read template-robustness manifest: {error}"
        ) from error
    if sha256_file(root / TEMPLATE_ROBUSTNESS_MANIFEST) != expected:
        raise ReferenceTemplateRobustnessError(
            "Template-robustness manifest SHA-256 differs"
        )
    try:
        study_metric_version(manifest)
    except ConfigurationError as error:
        raise ReferenceTemplateRobustnessError(
            f"Invalid template-robustness metric or study version: {error}"
        ) from error
    _verify_frozen_inputs(root, manifest)
    return manifest


def _verify_frozen_inputs(root: Path, manifest: Mapping[str, Any]) -> None:
    _verify_frozen_cohort(
        root / "inputs" / "subjects", _subject_hashes(manifest),
        error=ReferenceTemplateRobustnessError,
    )
    for record in (manifest["source_config"], *manifest["arms"]):
        if "config" in record:
            path = _safe_path(root, record["config"])
            digest = record["config_sha256"]
        else:
            path = _safe_path(root, record["copy"])
            digest = record["sha256"]
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ReferenceTemplateRobustnessError(
                f"Bound template-robustness file changed or is absent: {path}"
            )
    for arm in manifest["arms"]:
        template = _safe_path(root, arm["template_copy"])
        if (
            template != root / arm["template_copy"] or not template.is_file()
            or sha256_file(template) != arm["template_sha256"]
        ):
            raise ReferenceTemplateRobustnessError(
                f"Starting-template copy changed or is absent: {template}"
            )


def _evidence_from_manifest(value: Mapping[str, object]) -> ValidationRunEvidence:
    subjects = value.get("subject_residual_p95", {})
    return ValidationRunEvidence(
        metric_version=value.get("metric_version", LEGACY_METRIC_VERSION),
        run_id=str(value["run_id"]),
        finalist_id=str(value["finalist_id"]),
        cohort_id=str(value["cohort_id"]),
        completed=bool(value["completed"]),
        converged=bool(value["converged"]),
        invalid_face_count=int(value["invalid_face_count"]),
        external_residual_p95=float(value["external_residual_p95"]),
        distortion_p95=float(value["distortion_p95"]),
        runtime_seconds=float(value["runtime_seconds"]),
        atlas_path=str(value["atlas_path"]),
        subject_residual_p95=tuple(
            sorted((str(name), float(metric)) for name, metric in subjects.items())
        ),
    )


def _check_residual_metric(evidence: ValidationRunEvidence, version: str) -> None:
    if evidence.metric_version != version:
        raise _TemplateEvidenceError(
            f"Residual metric differs from the frozen template study: {evidence.run_id}"
        )


def _run_states(
    root: Path,
    manifest: Mapping[str, Any],
    events: tuple[dict[str, Any], ...],
) -> tuple[TemplateRobustnessRunState, ...]:
    states = []
    expected = _subject_hashes(manifest)
    metric_version = study_metric_version(manifest)
    for arm in manifest["arms"]:
        arm_id = str(arm["arm_id"])
        starts = [
            event
            for event in events
            if event["event"] == "run_started" and event["arm_id"] == arm_id
        ]
        terminals = [
            event
            for event in events
            if event["event"] in {"run_completed", "run_failed", "run_interrupted"}
            and event["arm_id"] == arm_id
        ]
        completed = [event for event in terminals if event["event"] == "run_completed"]
        latest = terminals[-1] if terminals else None
        orphaned = bool(
            starts
            and (not terminals or starts[-1]["sequence"] > terminals[-1]["sequence"])
        )
        if completed:
            status = "completed"
            event = completed[-1]
            run_directory = _safe_path(root, event["run_directory"])
            evidence = _evidence_from_manifest(event["evidence"])
            _check_residual_metric(evidence, metric_version)
            if (
                evidence.run_id != arm_id or evidence.finalist_id != arm_id
                or evidence.cohort_id != "full-cohort"
                or dict(evidence.subject_residual_p95).keys() != expected.keys()
            ):
                raise ReferenceTemplateRobustnessError(
                    f"Evidence differs from frozen template cohort: {arm_id}"
                )
            _verify_staged_arm(run_directory, arm, expected)
            error = None
        elif orphaned:
            status = "orphaned"
            run_directory = _safe_path(root, starts[-1]["run_directory"])
            evidence = None
            error = "Previous process ended before recording a terminal event"
        elif latest is not None:
            status = "failed"
            relative = latest.get("run_directory")
            run_directory = _safe_path(root, relative) if relative else None
            evidence = None
            error = str(latest.get("error", "Template-robustness run failed"))
        else:
            status = "pending"
            run_directory = None
            evidence = None
            error = None
        states.append(
            TemplateRobustnessRunState(
                arm_id=arm_id,
                status=status,
                config_path=_safe_path(root, arm["config"]),
                run_directory=run_directory,
                attempts=len(starts),
                evidence=evidence,
                error=error,
            )
        )
    return tuple(states)


def _outlier_set(evidence: ValidationRunEvidence, fraction: float = 0.10) -> set[str]:
    count = max(1, int(math.ceil(len(evidence.subject_residual_p95) * fraction)))
    ranked = sorted(
        evidence.subject_residual_p95,
        key=lambda item: (-item[1], item[0].casefold()),
    )
    return {name for name, _ in ranked[:count]}


def _assess(
    snapshot: ReferenceTemplateRobustnessSnapshot,
    manifest: Mapping[str, Any],
) -> dict[str, object]:
    if any(run.evidence is None or run.run_directory is None for run in snapshot.runs):
        raise ReferenceTemplateRobustnessError(
            "Template-robustness assessment requires every frozen arm to complete"
        )
    expected = _subject_hashes(manifest)
    atlases = {}
    pcas = {}
    for run in snapshot.runs:
        inputs = load_reference_momenta(run.run_directory)
        if set(inputs.subject_labels) != expected.keys():
            raise ReferenceTemplateRobustnessError(
                f"Template arm {run.arm_id} differs from the frozen subject cohort"
            )
        atlas, _ = verified_atlas_from_momenta_input(
            inputs, str(run.evidence.atlas_path)
        )
        atlases[run.arm_id] = atlas
        pcas[run.arm_id] = identity_bound_momenta_pca(inputs)
    thresholds = manifest["thresholds"]
    margin = float(thresholds["template_ordered_vertex_p95_margin"])
    minimum_pca = float(thresholds["minimum_pca_similarity"])
    variance_target = float(thresholds["pca_variance_target"])
    comparisons = []
    arm_ids = sorted(atlases)
    for index, first_id in enumerate(arm_ids):
        for second_id in arm_ids[index + 1 :]:
            template = compare_ordered_atlas_templates(
                atlases[first_id], atlases[second_id]
            )
            pca = compare_pca_stability(
                pcas[first_id], pcas[second_id], variance_target=variance_target
            )
            first_run = next(run for run in snapshot.runs if run.arm_id == first_id)
            second_run = next(run for run in snapshot.runs if run.arm_id == second_id)
            left = _outlier_set(first_run.evidence)
            right = _outlier_set(second_run.evidence)
            comparisons.append(
                {
                    "first_arm_id": first_id,
                    "second_arm_id": second_id,
                    "template": {
                        **template,
                        "within_declared_margin": (
                            template["ordered_vertex_p95"] <= margin
                        ),
                    },
                    "pca_structure": {
                        **pca.as_manifest(),
                        "passes_engineering_gate": (
                            pca.score_linear_cka >= minimum_pca
                            and pca.score_distance_rank_correlation >= minimum_pca
                        ),
                    },
                    "high_residual_subject_jaccard": len(left & right) / len(left | right),
                }
            )
    valid = all(
        run.evidence.converged and run.evidence.invalid_face_count == 0
        for run in snapshot.runs
    )
    template_stable = all(
        comparison["template"]["within_declared_margin"]
        for comparison in comparisons
    )
    pca_stable = all(
        comparison["pca_structure"]["passes_engineering_gate"]
        for comparison in comparisons
    )
    if not valid:
        status = "failed_validity_gate"
    elif template_stable and pca_stable:
        status = "stable_across_tested_start_templates"
    else:
        status = "start_template_dependence_detected"
    warnings = []
    if not template_stable:
        warnings.append(
            "At least one estimated-template difference exceeds the frozen margin."
        )
    if not pca_stable:
        warnings.append("At least one paired PCA comparison misses the frozen gate.")
    if not valid:
        warnings.append(
            "At least one arm lacks explicit convergence or contains invalid output faces."
        )
    return {
        "assessment_version": "0.1",
        "status": status,
        "arm_count": len(snapshot.runs),
        "subject_count": len(expected),
        "gates": {
            "all_runs_valid": valid,
            "estimated_templates_stable": template_stable,
            "pca_structure_stable": pca_stable,
        },
        "thresholds": dict(thresholds),
        "pairwise_comparisons": comparisons,
        "warnings": warnings,
        "claim_scope": manifest["scientific_boundary"],
        "next_step": (
            "Add bootstrap-cohort starts or inspect failed arms before locking an atlas."
            if status != "stable_across_tested_start_templates"
            else "Retain this artifact with the final scientific report; bootstrap-cohort "
            "evidence remains a stronger optional next gate."
        ),
    }


def _report_payload(
    snapshot: ReferenceTemplateRobustnessSnapshot,
    manifest: Mapping[str, Any],
    assessment: Mapping[str, Any],
) -> dict[str, object]:
    return {
        "report_version": "0.1",
        **metric_fields(study_metric_version(manifest)),
        "study_id": snapshot.study_id,
        "source_manifest_sha256": sha256_file(
            snapshot.study_directory / TEMPLATE_ROBUSTNESS_MANIFEST
        ),
        "design": manifest["design"],
        "arms": manifest["arms"],
        "assessment": assessment,
        "scientific_boundary": manifest["scientific_boundary"],
    }


def _report_html(report: Mapping[str, Any]) -> str:
    assessment = report["assessment"]
    # Completed studies verify the original HTML exactly, including whitespace.
    metric_note = ""
    if "metric_version" in report:
        metric_note = (
            f"<p>Validation Lab metric v{html.escape(report['metric_version'])} ranks specimens "
            "by the largest P95 across both directions and both repeats. Each sample "
            "is measured against the complete opposite surface. Template P95 compares "
            "corresponding vertices.</p>"
        )
    rows = "".join(
        "<tr>"
        f"<td>{html.escape(item['first_arm_id'])} vs "
        f"{html.escape(item['second_arm_id'])}</td>"
        f"<td>{item['template']['ordered_vertex_p95']:.6g}</td>"
        f"<td>{item['pca_structure']['score_linear_cka']:.3f}</td>"
        f"<td>{item['pca_structure']['score_distance_rank_correlation']:.3f}</td>"
        f"<td>{item['high_residual_subject_jaccard']:.3f}</td></tr>"
        for item in assessment["pairwise_comparisons"]
    )
    warnings = "".join(
        f"<li>{html.escape(item)}</li>" for item in assessment["warnings"]
    ) or "<li>No additional numerical warning was triggered.</li>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>DiffeoForge template robustness</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:1100px;margin:36px auto;
padding:0 24px;color:#103b3b;line-height:1.45}}h1,h2{{color:#073c3b}}
.notice{{background:#e3f6ef;border-left:5px solid #13856f;padding:14px 18px}}
table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #c8d9d7;
padding:10px;text-align:left}}th{{background:#eef5f4}}</style></head><body>
<h1>DiffeoForge multi-start template robustness</h1>
<p class="notice"><strong>Status:</strong> {html.escape(assessment['status'])}<br>
{html.escape(report['scientific_boundary'])}</p>{metric_note}<table><thead><tr><th>Starts</th>
<th>Template p95</th><th>PCA CKA</th><th>PCA rank correlation</th>
<th>High-residual Jaccard</th></tr></thead><tbody>{rows}</tbody></table>
<h2>Warnings</h2><ul>{warnings}</ul><h2>Next step</h2>
<p>{html.escape(assessment['next_step'])}</p></body></html>"""


def load_reference_template_robustness_study(
    study_directory: Path | str,
) -> ReferenceTemplateRobustnessSnapshot:
    root = Path(study_directory).expanduser().resolve()
    if not root.is_dir() or root.is_symlink():
        raise ReferenceTemplateRobustnessError(
            f"Template-robustness study is missing or symbolic: {root}"
        )
    manifest = _verify_manifest(root)
    events = _load_events(root)
    if (
        events[0].get("study_id") != manifest["study_id"]
        or events[0].get("manifest_sha256") != sha256_file(root / TEMPLATE_ROBUSTNESS_MANIFEST)
    ):
        raise ReferenceTemplateRobustnessError(
            "Template-robustness event ledger is bound to a different manifest"
        )
    runs = _run_states(root, manifest, events)
    completion = next(
        (event for event in reversed(events) if event["event"] == "study_completed"),
        None,
    )
    # Finished older studies retain their recorded field policy and report.
    # Never rewrite their configurations or depend on old external seed paths.
    if completion is None or "initialization" in manifest["design"]:
        _validate_arm_configurations(root, manifest)
    assessment = None
    report_json = None
    report_html = None
    if completion is not None:
        report_json, report_html, stored = read_study_reports(
            root, completion, resolve=_safe_path, label="Template-robustness",
            error_type=_TemplateEvidenceError,
        )
        provisional = ReferenceTemplateRobustnessSnapshot(
            root,
            str(manifest["study_id"]),
            "completed",
            runs,
            len(events),
            None,
            report_json,
            report_html,
        )
        assessment = _assess(provisional, manifest)
        expected = _report_payload(provisional, manifest, assessment)
        if stored != expected or report_html.read_text(encoding="utf-8") != _report_html(expected):
            raise _TemplateEvidenceError(
                "Template-robustness report differs from exact recomputation"
            )
        status = "completed"
    elif any(run.status == "orphaned" for run in runs):
        status = "interrupted"
    elif all(run.status == "completed" for run in runs):
        status = "awaiting_report"
    elif any(run.status == "failed" for run in runs):
        status = "ready_to_retry"
    else:
        status = "ready"
    return ReferenceTemplateRobustnessSnapshot(
        root,
        str(manifest["study_id"]),
        status,
        runs,
        len(events),
        assessment,
        report_json,
        report_html,
    )


def _finalize(root: Path) -> ReferenceTemplateRobustnessSnapshot:
    snapshot = load_reference_template_robustness_study(root)
    if snapshot.status == "completed":
        return snapshot
    manifest = _verify_manifest(root)
    assessment = _assess(snapshot, manifest)
    report = _report_payload(snapshot, manifest, assessment)
    _verify_frozen_inputs(root, manifest)
    reports = publish_study_reports(
        root,
        json_name=TEMPLATE_ROBUSTNESS_REPORT_JSON,
        json_text=_canonical_json(report, indent=2),
        html_name=TEMPLATE_ROBUSTNESS_REPORT_HTML,
        html_text=_report_html(report),
        error_type=_TemplateEvidenceError,
    )
    _append_event(
        root,
        "study_completed",
        {
            "assessment_status": assessment["status"],
            **reports,
        },
    )
    return load_reference_template_robustness_study(root)


def _launch_request(
    root: Path,
    manifest: Mapping[str, Any],
    state: TemplateRobustnessRunState,
) -> DesktopReferenceLaunchRequest:
    return study_launch_request(
        request_id=f"template-robustness-{uuid4().hex}",
        config_path=state.config_path,
        manifest=manifest,
        attempts=state.attempts,
        previous_run=state.run_directory,
        orphaned=state.status == "orphaned",
        error_type=ReferenceTemplateRobustnessError,
        expected_config_sha256=next(
            item["config_sha256"] for item in manifest["arms"] if item["arm_id"] == state.arm_id
        ),
    )


class ReferenceTemplateRobustnessRunner(_ReferenceStudyRunner):
    """Execute missing multi-start arms sequentially and resume safely."""

    def run_all(
        self,
        *,
        event_callback: StudyEventCallback | None = None,
    ) -> ReferenceTemplateRobustnessSnapshot:
        with validation_study_writer_lock(
            self.study_directory, error_type=ReferenceTemplateRobustnessError,
        ):
            return self._run_all(event_callback=event_callback)

    def _run_all(
        self, *, event_callback: StudyEventCallback | None = None,
    ) -> ReferenceTemplateRobustnessSnapshot:
        snapshot = load_reference_template_robustness_study(self.study_directory)
        if snapshot.status == "completed":
            return snapshot
        manifest = _verify_manifest(self.study_directory)
        expected = _subject_hashes(manifest)
        metric_version = study_metric_version(manifest)
        collect = (
            collect_legacy_validation_run_evidence
            if metric_version == LEGACY_METRIC_VERSION
            else collect_reference_validation_run_evidence
        )
        verify_inputs = partial(_verify_frozen_inputs, self.study_directory, manifest)
        # Older studies could freeze incompatible starts. Check every arm before
        # recording the first attempt, including arms already completed on resume.
        if not self._cancel_requested and any(run.status != "completed" for run in snapshot.runs):
            templates = tuple(
                _safe_path(self.study_directory, arm["template_copy"]) for arm in manifest["arms"]
            )
            if _validate_starting_topologies(templates) != tuple(
                arm["template_sha256"] for arm in manifest["arms"]
            ):
                raise ReferenceTemplateRobustnessError(
                    "Starting-template copy changed during topology verification"
                )
        pending = [
            (state, arm) for state, arm in zip(snapshot.runs, manifest["arms"], strict=True)
            if state.status != "completed"
        ]

        def bind_request(state, arm):
            request = _launch_request(self.study_directory, manifest, state)
            if request.resume_source is not None:
                _verify_staged_arm(request.resume_source, arm, expected)
            return request

        # A bad later checkpoint must block the first launch too. Rebind at
        # dispatch because earlier arms may take a long time to finish.
        for state, arm in pending[1:]:
            if state.attempts and not self._cancel_requested:
                bind_request(state, arm)
        for state, arm in pending:
            if self._cancel_requested:
                break
            request = bind_request(state, arm)
            if self._cancel_requested:
                break
            started = _append_event(
                self.study_directory,
                "run_started",
                {
                    "arm_id": state.arm_id,
                    "attempt": state.attempts + 1,
                    "request_id": request.request_id,
                    "run_directory": _relative(
                        self.study_directory, request.destination
                    ),
                },
            )
            try:
                result = self._run_controller(
                    request, started, event_callback, verify_inputs=verify_inputs,
                )
                if result is not None and result.completed:
                    verify_inputs()
                    evidence = collect(
                        request.destination,
                        run_id=state.arm_id,
                        finalist_id=state.arm_id,
                        cohort_id="full-cohort",
                        expected_subjects=expected,
                    )
                    _check_residual_metric(evidence, metric_version)
                    # Incomplete backend output follows the normal retry path.
                    # Bind the actual start before recording any completed arm.
                    _verify_staged_arm(request.destination, arm)
                    terminal = _append_event(
                        self.study_directory,
                        "run_completed",
                        {
                            "arm_id": state.arm_id,
                            "attempt": state.attempts + 1,
                            "run_directory": _relative(
                                self.study_directory, request.destination
                            ),
                            "evidence": evidence.as_manifest(),
                        },
                    )
                else:
                    terminal = _append_event(
                        self.study_directory,
                        "run_interrupted",
                        {
                            "arm_id": state.arm_id,
                            "attempt": state.attempts + 1,
                            "run_directory": (
                                None if result is None
                                or getattr(result, "outcome", None) == "stopped_before_prepare"
                                else _relative(self.study_directory, request.destination)
                            ),
                            "error": "Template-robustness execution was cancelled safely.",
                        },
                    )
            except Exception as error:
                terminal = _append_event(
                    self.study_directory,
                    "run_failed",
                    {
                        "arm_id": state.arm_id,
                        "attempt": state.attempts + 1,
                        "run_directory": (
                            _relative(self.study_directory, request.destination)
                            if request.destination.exists()
                            else None
                        ),
                        "error": str(error),
                    },
                )
                if isinstance(error, (ReferenceTemplateRobustnessError, StagedSubjectError)):
                    if event_callback is not None:
                        event_callback(terminal)
                    if isinstance(error, StagedSubjectError):
                        raise ReferenceTemplateRobustnessError(str(error)) from error
                    raise
            if event_callback is not None:
                event_callback(terminal)
        updated = load_reference_template_robustness_study(self.study_directory)
        if not self._cancel_requested and all(
            run.status == "completed" for run in updated.runs
        ):
            updated = _finalize(self.study_directory)
            if event_callback is not None:
                event_callback(
                    {
                        "event": "template_robustness_completed",
                        "status": updated.assessment["status"],
                        "completed_run_count": updated.completed_run_count,
                    }
                )
        return updated
