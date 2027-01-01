"""Resumable execution and reporting for DiffeoForge Validation Lab."""

from __future__ import annotations

import copy
import errno
import hashlib
import html
import json
import math
import os
import shutil
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import lru_cache, partial
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import yaml

from diffeoforge.atomic_io import write_text_safely
from diffeoforge.config import (
    ConfigurationError,
    InputSummary,
    load_config,
    validate_input_paths,
    validate_schema,
)
from diffeoforge.desktop.reference_execution_controller import (
    ReferenceExecutionController,
    ReferenceExecutionControllerResult,
)
from diffeoforge.desktop.reference_prelaunch import DesktopReferenceLaunchRequest
from diffeoforge.desktop.reference_worker_protocol import DesktopReferenceWorkerEvent
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_handoff import learned_seed
from diffeoforge.reference_calibration_metrics import _safe_staged_input_path
from diffeoforge.reference_calibration_study import (
    STUDY_MANIFEST as CALIBRATION_MANIFEST,
)
from diffeoforge.reference_calibration_study import (
    ReferenceCalibrationStudyError,
    calibration_candidate_run_directory,
    reviewed_width_stage,
)
from diffeoforge.reference_runtime import launcher_identity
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
from diffeoforge.reference_validation import (
    VALIDATION_ASSESSMENT_VERSION,
    ReferenceValidationAssessment,
    ReferenceValidationError,
    ReferenceValidationPlan,
    ValidationFinalist,
    ValidationRunEvidence,
    _extended_validation_plan,
    _parameter_values,
    _plan_and_inputs,
    assess_reference_validation,
    extend_reference_validation_plan,
    reference_validation_plan_from_manifest,
    require_valid_validation_design,
)
from diffeoforge.reference_validation_metrics import (
    LEGACY_METRIC_VERSION,
    VALIDATION_METRIC_VERSION,
    collect_legacy_validation_run_evidence,
    collect_reference_validation_run_evidence,
    metric_description,
    metric_fields,
    metric_fields_match,
    study_metric_version,
    verify_staged_subjects,
)
from diffeoforge.result_report import collect_run_report
from diffeoforge.run_ownership import claim_run
from diffeoforge.runs import _read_manifest, _verify_protected_artifacts, effective_reference_config
from diffeoforge.validation_progress import backend_status, ledger_start

VALIDATION_STUDY_VERSION = "0.2"
VALIDATION_EVENT_VERSION = "0.1"
VALIDATION_MANIFEST = "validation-study.json"
VALIDATION_DIGEST = "validation-study.sha256"
VALIDATION_EVENTS = "events.jsonl"
VALIDATION_REPORT_JSON = "report/validation-report.json"
VALIDATION_REPORT_HTML = "report/validation-report.html"
ValidationEventCallback = Callable[[Mapping[str, object]], None]
_INHERITED_RUN_CORE_ARTIFACTS = (
    "manifest.json",
    "result.json",
    "output-inventory.json",
)


class ReferenceValidationStudyError(ReferenceValidationError):
    """Raised when a Validation Lab study is invalid or cannot progress."""


class _ValidationEvidenceError(ReferenceValidationStudyError, StudyEvidenceError):
    """A saved validation result or report cannot be verified."""


class _LedgerWriteFailure(ReferenceValidationStudyError):
    """Do not append a second, possibly contradictory, terminal event."""


def _resource_failure(error: Exception) -> str | None:
    if isinstance(error, MemoryError):
        return "Insufficient memory. Free memory before resuming the study."
    if isinstance(error, OSError) and (
        error.errno in {errno.ENOSPC, errno.ENOMEM, getattr(errno, "EDQUOT", -1)}
        or getattr(error, "winerror", None) in {8, 14, 39, 112, 1455}
    ):
        return f"Insufficient resources. Check free disk space and memory before resuming. {error}"
    return None


class _Controller(Protocol):
    def run(
        self,
        *,
        event_callback: Callable[[DesktopReferenceWorkerEvent], None] | None = None,
    ) -> ReferenceExecutionControllerResult: ...

    def request_cancel(self) -> bool: ...


ControllerFactory = Callable[[DesktopReferenceLaunchRequest], _Controller]


@contextmanager
def validation_study_writer_lock(
    root: Path, *, error_type: type[ConfigurationError] = ReferenceValidationStudyError,
) -> Iterator[None]:
    """Lease the append-only study journal from state load through finalization."""
    with ExitStack() as stack:
        try:
            # The journal has a stable file identity. The OS releases ownership
            # on process death, even when Python cannot run a finally block.
            stack.enter_context(claim_run(root))
        except ConfigurationError as error:
            raise error_type(
                f"Another validation writer may own this study. {error}"
            ) from error
        # A previous release may still hold its marker without a journal lease.
        if os.path.lexists(root / ".validation-writer.lock"):
            raise error_type(
                "Another validation writer left a legacy lock. Verify that the original "
                "process has stopped before clearing its lock."
            )
        yield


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
    return hashlib.sha256(_canonical_json(value).encode()).hexdigest()


def _write_json(path: Path, value: object, *, overwrite: bool) -> None:
    write_text_safely(path, _canonical_json(value, indent=2), overwrite=overwrite)


def _write_yaml(path: Path, value: Mapping[str, Any], *, overwrite: bool) -> None:
    write_text_safely(
        path,
        yaml.safe_dump(dict(value), sort_keys=False, allow_unicode=True),
        overwrite=overwrite,
    )


def _relative(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as error:
        raise ReferenceValidationStudyError(
            f"Validation path escapes its study directory: {path}"
        ) from error


def _safe_path(root: Path, value: object) -> Path:
    relative = Path(str(value))
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ReferenceValidationStudyError(f"Unsafe validation-study path: {relative}")
    path = root.joinpath(*relative.parts).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ReferenceValidationStudyError(
            f"Validation-study path escapes its root: {relative}"
        )
    return path


def _copy_bound(source: Path, destination: Path, expected_sha256: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ReferenceValidationStudyError(
            f"Validation input destination already exists: {destination}"
        )
    shutil.copy2(source, destination)
    if sha256_file(destination) != expected_sha256:
        destination.unlink(missing_ok=True)
        raise ReferenceValidationStudyError(
            f"Validation input copy did not preserve bytes: {source}"
        )


def _link_or_copy_bound(source: Path, destination: Path, expected_sha256: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)
    if sha256_file(destination) != expected_sha256:
        destination.unlink(missing_ok=True)
        raise ReferenceValidationStudyError(
            f"Validation cohort copy did not preserve bytes: {source}"
        )


def _load_events(root: Path) -> tuple[dict[str, Any], ...]:
    path = root / VALIDATION_EVENTS
    try:
        # A filename or error string may contain Unicode line separators.
        # In a JSONL ledger only an actual newline ends a record.
        lines = path.read_text(encoding="utf-8").removesuffix("\n").split("\n")
    except (OSError, UnicodeError) as error:
        raise ReferenceValidationStudyError(
            f"Could not read validation event ledger: {error}"
        ) from error
    previous_hash: str | None = None
    events: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ReferenceValidationStudyError(
                f"Invalid validation event JSON at line {index + 1}"
            ) from error
        if not isinstance(record, dict) or not isinstance(record.get("event"), str):
            raise ReferenceValidationStudyError(f"Invalid event at line {index + 1}")
        recorded_hash = record.pop("event_hash", None)
        if (
            type(record.get("sequence")) is not int or record["sequence"] != index
            or record.get("previous_hash") != previous_hash
        ):
            raise ReferenceValidationStudyError(
                f"Validation event chain is broken at line {index + 1}"
            )
        try:
            expected = _canonical_hash(record)
        except ValueError as exc:
            raise ReferenceValidationStudyError(f"Invalid event at line {index + 1}") from exc
        record["event_hash"] = recorded_hash
        if recorded_hash != expected:
            raise ReferenceValidationStudyError(
                f"Validation event hash differs at line {index + 1}"
            )
        previous_hash = str(recorded_hash)
        events.append(record)
    if not events or events[0].get("event") != "study_created":
        raise ReferenceValidationStudyError(
            "Validation event ledger does not start with study_created"
        )
    return tuple(events)


def _append_event(root: Path, event: str, payload: Mapping[str, object]) -> dict[str, Any]:
    path = root / VALIDATION_EVENTS
    creating = event == "study_created"
    events = () if creating else _load_events(root)
    record: dict[str, Any] = {
        "event_version": VALIDATION_EVENT_VERSION,
        "sequence": len(events),
        "previous_hash": events[-1]["event_hash"] if events else None,
        "event": event,
        **dict(payload),
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    record["event_hash"] = _canonical_hash(record)
    try:
        # The writer lease is bound to the identity of this file. Keep its
        # inode and roll back only this append if storage fails. Unbuffered
        # writes prevent a second flush on close from restoring a partial row.
        data = (_canonical_json(record) + "\n").encode()
        with path.open("x+b" if creating else "r+b", buffering=0) as handle:
            start = handle.seek(0, os.SEEK_END)
            if start:
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":
                    data = b"\n" + data
            try:
                if handle.write(data) != len(data):
                    raise OSError("Short validation journal write")
                os.fsync(handle.fileno())
            except BaseException:
                handle.truncate(start)
                os.fsync(handle.fileno())
                raise
    except (OSError, MemoryError) as error:
        detail = _resource_failure(error) or str(error)
        raise _LedgerWriteFailure(f"Could not append validation event: {detail}") from error
    return record


def _freeze_explicit_initialization(
    root: Path, source: Path, config: dict[str, Any], inputs: InputSummary,
) -> dict[str, dict[str, str]]:
    """Keep the original full-cohort starting field separate from the spacing trials."""
    if learned_seed(config) or inputs.initial_control_points is None:
        # A learned pilot already carries the expected hashes in the sealed source YAML.
        return {}
    records = {}
    frozen = copy.deepcopy(config)
    for key in ("initial_control_points", "initial_momenta"):
        path = getattr(inputs, key)
        if path is None:
            continue
        target = root / "source" / f"{key}.txt"
        digest = sha256_file(path)
        _copy_bound(path, target, digest)
        frozen["model"]["deformation"][key] = str(target)
        records[key] = {"copy": _relative(root, target), "sha256": digest}

    # Check the copied pair together, including the original subject row order.
    # Without momenta the general path validator only checks the grid file's size.
    validate_input_paths(frozen, source)
    if inputs.initial_momenta is None:
        from diffeoforge.reference_pca import ReferencePCAError, read_deformetrica_control_points

        controls = root / records["initial_control_points"]["copy"]
        try:
            with controls.open(encoding="utf-8") as handle:
                count = sum(bool(line.strip()) for line in handle)
            read_deformetrica_control_points(controls, expected_count=count)
        except (OSError, ValueError, ReferencePCAError) as error:
            raise ReferenceValidationStudyError(
                f"Invalid initial control points: {error}"
            ) from error
    return records


def _validation_configuration(
    source: Mapping[str, Any],
    *,
    root: Path,
    config_directory: Path,
    template_copy: Path,
    cohort_directory: Path,
    finalist_values: Mapping[str, float],
    run_id: str,
    maximum_iterations: int,
    template_diagonal: float,
) -> dict[str, Any]:
    config = copy.deepcopy(dict(source))
    config["project"]["name"] = f"{source['project']['name']} validation {run_id}"
    config["input"]["directory"] = os.path.relpath(
        cohort_directory, config_directory
    ).replace("\\", "/")
    config["input"]["template"] = os.path.relpath(
        template_copy, config_directory
    ).replace("\\", "/")
    config["input"]["subject_pattern"] = "*.vtk"
    config["output"]["directory"] = "./runs"
    set_study_iteration_budget(config, maximum_iterations)
    recommendation = config["project"]["parameter_provenance"]["recommendation"]
    # A supplied grid overrides the finalist's spacing, even without a pilot handoff.
    # Full-cohort momentum rows also cannot be used for a resampled cohort.
    if _parameter_values(source) == finalist_values:
        recommendation["calibration_result"].pop("full_cohort_initialization", None)
    else:
        # Changed widths are prospective training comparisons. The original
        # selection remains available in the study's immutable source YAML.
        recommendation.pop("calibration_result", None)
    deformation = config["model"]["deformation"]
    for key in ("initial_momenta", "initial_momenta_subjects", "initial_control_points"):
        deformation.pop(key, None)
    targets = {
        "attachment_kernel_width": ("attachment", "kernel_width"),
        "deformation_kernel_width": ("deformation", "kernel_width"),
        "initial_control_point_spacing": (
            "deformation",
            "initial_control_point_spacing",
        ),
    }
    for name, raw_value in finalist_values.items():
        value = float(raw_value)
        if name == "noise_std":
            config["model"]["noise_std"] = value
        elif name == "timepoints":
            config["model"]["deformation"]["timepoints"] = int(value)
        else:
            group, key = targets[name]
            config["model"][group][key] = value
        if name != "timepoints":
            config["project"]["parameter_provenance"]["ratios"][name] = (
                value / template_diagonal
            )
            config["project"]["parameter_provenance"]["sources"][name] = (
                "absolute_override"
            )
    validate_schema(config)
    return config


@dataclass(frozen=True)
class ValidationStudyRunState:
    run_id: str
    finalist_id: str
    cohort_id: str
    status: str
    config_path: Path
    run_directory: Path | None
    attempts: int
    evidence: ValidationRunEvidence | None
    error: str | None
    backend_status: str = "unknown"
    terminal_event: str | None = None


@dataclass(frozen=True)
class ReferenceValidationStudySnapshot:
    study_directory: Path
    study_id: str
    plan: ReferenceValidationPlan
    status: str
    runs: tuple[ValidationStudyRunState, ...]
    event_count: int
    assessment: ReferenceValidationAssessment | None
    report_json_path: Path | None
    report_html_path: Path | None
    first_started_at: str | None = None
    completed_at: str | None = None
    metric_version: str = VALIDATION_METRIC_VERSION

    @property
    def completed_run_count(self) -> int:
        return sum(run.status == "completed" for run in self.runs)

    def require_executable_design(self) -> None:
        """Old studies with mutable starting fields remain available for inspection."""
        require_valid_validation_design(self.plan)
        for run in self.runs:
            deformation = load_config(run.config_path)["model"]["deformation"]
            if deformation.get("initial_control_points") or deformation.get("initial_momenta"):
                raise ReferenceValidationStudyError(
                    f"Validation run {run.run_id} uses an external starting field. "
                    "Create a new study to compare the declared grid spacings."
                )


def _archived_parent_for_verification(
    snapshot: ReferenceValidationStudySnapshot,
) -> ReferenceValidationStudySnapshot:
    """Reconstruct only the decision used by a pre-0.2 derived artifact."""
    if snapshot.report_json_path is None or snapshot.assessment is None:
        return snapshot
    report = json.loads(snapshot.report_json_path.read_bytes())
    if report.get("report_version") != "0.1":
        return snapshot
    recorded = report["assessment"]
    return replace(snapshot, assessment=replace(
        snapshot.assessment,
        status=recorded["status"],
        recommended_finalist_id=recorded["recommended_finalist_id"],
    ))


def create_reference_validation_study(
    config_path: Path | str,
    study_directory: Path | str,
    *,
    holdout_fraction: float = 0.20,
    resample_count: int = 5,
    resample_fraction: float = 0.80,
    maximum_iterations: int | None = None,
) -> ReferenceValidationStudySnapshot:
    """Freeze the complete Validation Lab design without starting a process."""

    source_path = Path(config_path).expanduser().resolve()
    source_config = load_config(source_path)
    plan, inputs = _plan_and_inputs(
        source_path,
        source_config,
        holdout_fraction=holdout_fraction,
        resample_count=resample_count,
        resample_fraction=resample_fraction,
    )
    iterations = (
        int(source_config["optimization"]["max_iterations"])
        if maximum_iterations is None
        else maximum_iterations
    )
    if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 1:
        raise ReferenceValidationStudyError("maximum_iterations must be positive")
    root = Path(study_directory).expanduser().resolve()
    if root.exists():
        raise ReferenceValidationStudyError(
            f"Validation study destination already exists: {root}"
        )
    root.mkdir(parents=True)
    try:
        source_copy = root / "source" / "atlas-calibrated.yaml"
        _copy_bound(source_path, source_copy, plan.source_config_sha256)
        initialization = _freeze_explicit_initialization(root, source_path, source_config, inputs)
        template_copy = root / "inputs" / "template" / inputs.template.name
        _copy_bound(inputs.template, template_copy, plan.template_sha256)
        source_subjects = {path.name: path for path in inputs.subjects}
        subject_records: list[dict[str, object]] = []
        master_directory = root / "inputs" / "subjects"
        for subject in plan.subjects:
            source_subject = source_subjects.get(subject.filename)
            if source_subject is None or sha256_file(source_subject) != subject.sha256:
                raise ReferenceValidationStudyError(
                    f"Validation subject changed after planning: {subject.filename}"
                )
            destination = master_directory / subject.filename
            _copy_bound(source_subject, destination, subject.sha256)
            subject_records.append(
                {
                    "filename": subject.filename,
                    "copy": _relative(root, destination),
                    "sha256": subject.sha256,
                    "role": subject.role,
                }
            )

        cohort_directories: dict[str, Path] = {}
        for cohort in plan.cohorts:
            cohort_directory = root / "cohorts" / cohort.cohort_id
            cohort_directories[cohort.cohort_id] = cohort_directory
            for name in cohort.subject_filenames:
                record = next(item for item in subject_records if item["filename"] == name)
                _link_or_copy_bound(
                    _safe_path(root, record["copy"]),
                    cohort_directory / name,
                    str(record["sha256"]),
                )

        finalist_by_id = {item.finalist_id: item for item in plan.finalists}
        run_records: list[dict[str, object]] = []
        for spec in plan.run_specs:
            config_directory = root / "run-specs" / spec.run_id
            config_directory.mkdir(parents=True)
            config = _validation_configuration(
                source_config,
                root=root,
                config_directory=config_directory,
                template_copy=template_copy,
                cohort_directory=cohort_directories[spec.cohort_id],
                finalist_values=finalist_by_id[spec.finalist_id].values,
                run_id=spec.run_id,
                maximum_iterations=iterations,
                template_diagonal=plan.template_diagonal,
            )
            candidate_config = config_directory / "atlas.yaml"
            validate_input_paths(config, candidate_config)
            _write_yaml(candidate_config, config, overwrite=False)
            run_records.append(
                {
                    **spec.as_manifest(),
                    "config": _relative(root, candidate_config),
                    "config_sha256": sha256_file(candidate_config),
                }
            )
        manifest = {
            "study_version": VALIDATION_STUDY_VERSION,
            **metric_fields(),
            "study_id": f"reference-validation-{uuid4().hex[:12]}",
            "plan_fingerprint": plan.fingerprint,
            "plan": plan.as_manifest(),
            "maximum_iterations": iterations,
            "launcher": launcher_identity(source_config["runtime"]["launcher"]),
            "source_config": {
                "original_path": str(source_path),
                "copy": _relative(root, source_copy),
                "sha256": sha256_file(source_copy),
            },
            "inputs": {
                "initialization": initialization,
                "template": {
                    "copy": _relative(root, template_copy),
                    "sha256": sha256_file(template_copy),
                },
                "subjects": subject_records,
            },
            "runs": run_records,
            "scientific_boundary": (
                "A robust result means stable preference within the frozen finalist "
                "search space. It is not a universal optimum and does not replace "
                "heldout registration or anatomy-specific validation."
            ),
        }
        _write_json(root / VALIDATION_MANIFEST, manifest, overwrite=False)
        write_text_safely(
            root / VALIDATION_DIGEST,
            sha256_file(root / VALIDATION_MANIFEST) + "\n",
            overwrite=False,
        )
        _append_event(
            root,
            "study_created",
            {
                "study_id": manifest["study_id"],
                "plan_fingerprint": plan.fingerprint,
                "manifest_sha256": sha256_file(root / VALIDATION_MANIFEST),
                "run_count": len(plan.run_specs),
            },
        )
    except BaseException:
        if root.is_dir():
            shutil.rmtree(root)
        raise
    return load_reference_validation_study(root)


def _run_core_artifact_hashes(run_directory: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for relative in _INHERITED_RUN_CORE_ARTIFACTS:
        path = run_directory / relative
        if path.resolve() != path or not path.is_file():
            raise _ValidationEvidenceError(
                f"Validation run lacks a local {relative}: {run_directory}"
            )
        hashes[relative] = sha256_file(path)
    return hashes


def _refinement_finalist(
    parent: ReferenceValidationStudySnapshot,
    refinement_study_directory: Path | str,
) -> tuple[ValidationFinalist, dict[str, object]]:
    from diffeoforge.reference_width_refinement import (
        WIDTH_PARAMETERS,
        ReferenceWidthRefinementError,
        verify_width_proposal,
    )

    if parent.status != "completed" or parent.assessment is None:
        raise ReferenceValidationStudyError("Width refinement requires a completed parent")
    base = next((
        item for item in parent.plan.finalists
        if item.finalist_id == parent.assessment.recommended_finalist_id
    ), None)
    if base is None or any(run.status != "completed" for run in parent.runs):
        raise ReferenceValidationStudyError("Parent Validation Lab has no completed preference")
    try:
        refinement, assessment, choice = reviewed_width_stage(refinement_study_directory)
        width_digest = verify_width_proposal(parent, refinement, base.values)
        options = {c.candidate_id: c for c in refinement.current_stage.candidates}
        candidate = options[choice["candidate_id"]]
        if (
            set(candidate.values) != set(WIDTH_PARAMETERS)
            or choice["parameter_values"] != candidate.values
        ):
            raise ReferenceValidationStudyError("Selected width values differ from the pilot")
        for fit in refinement.candidates:
            run = _read_manifest(calibration_candidate_run_directory(fit))
            for config in (load_config(fit.config_path), run["effective_config"]):
                expected = base.values | options[fit.candidate_id].values
                if _parameter_values(config) != expected:
                    raise ReferenceValidationStudyError("Executed widths differ from the pilot")
    except (
        ReferenceCalibrationStudyError, ReferenceWidthRefinementError, OSError, ValueError,
        KeyError, TypeError, AttributeError, IndexError, AssertionError,
    ) as error:
        raise ReferenceValidationStudyError(f"Cannot verify width refinement: {error}") from error

    values = base.values | candidate.values
    if any(
        all(math.isclose(values[k], v, rel_tol=1e-12, abs_tol=1e-15)
            for k, v in item.parameter_values)
        for item in parent.plan.finalists
    ):
        raise ReferenceValidationStudyError("Width choice duplicates a parent finalist")
    # The numerical leader's boundary is not the manual choice's boundary.
    # A local neighbor can be bracketed by an already tested parent value.
    tested = [item.values for item in (*parent.plan.finalists, *options.values())]
    for name in WIDTH_PARAMETERS:
        limits = [item[name] for item in tested]
        if any(math.isclose(values[name], end, rel_tol=1e-12, abs_tol=1e-15)
               for end in (min(limits), max(limits))):
            raise ReferenceValidationStudyError(f"Width choice is at the tested boundary: {name}")
    finalist = ValidationFinalist(
        finalist_id="width-refined",
        label="Axis-refined width finalist",
        parameter_values=tuple(sorted(values.items())),
        relationship_to_pilot=(
            f"Pilot candidate {candidate.candidate_id} from a bounded, axis-separated "
            f"width refinement of parent finalist {base.finalist_id}."
        ),
    )
    refinement_root = refinement.study_directory
    source = {
        "study_directory": str(refinement_root),
        "study_id": refinement.study_id,
        "plan_fingerprint": refinement.plan.fingerprint,
        "assessment_fingerprint": assessment.fingerprint,
        "stage_id": choice["stage_id"],
        "selected_candidate_id": candidate.candidate_id,
        "stage_selection_event_hash": choice["event_hash"],
        "review_event_hash": refinement.visual_review_revisions[candidate.candidate_id],
        "width_manifest_sha256": width_digest,
        "candidate_values": dict(sorted(candidate.values.items())),
        "manifest_sha256": sha256_file(refinement_root / CALIBRATION_MANIFEST),
    }
    return finalist, source


def create_reference_validation_width_refinement_extension_study(
    parent_study_directory: Path | str,
    refinement_study_directory: Path | str,
    study_directory: Path | str,
    *,
    maximum_iterations: int | None = None,
) -> ReferenceValidationStudySnapshot:
    """Reuse a completed Validation Lab and add only one pilot-refined finalist."""

    parent = load_reference_validation_study(parent_study_directory)
    if parent.status != "completed" or parent.assessment is None:
        raise ReferenceValidationStudyError(
            "Width-refinement validation requires a completed parent Validation Lab"
        )
    parent.require_executable_design()
    parent_root = parent.study_directory
    parent_manifest = _verify_manifest(parent_root)
    parent_events = _load_events(parent_root)
    finalist, refinement_source = _refinement_finalist(
        parent, refinement_study_directory
    )
    plan = extend_reference_validation_plan(parent.plan, finalist)
    iterations = (
        int(parent_manifest["maximum_iterations"])
        if maximum_iterations is None
        else maximum_iterations
    )
    if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 1:
        raise ReferenceValidationStudyError("maximum_iterations must be positive")
    root = Path(study_directory).expanduser().resolve()
    if root.exists():
        raise ReferenceValidationStudyError(
            f"Validation study destination already exists: {root}"
        )
    root.mkdir(parents=True)
    try:
        source_record = parent_manifest["source_config"]
        source_path = _safe_path(parent_root, source_record["copy"])
        source_copy = root / "source" / "atlas-calibrated.yaml"
        _copy_bound(source_path, source_copy, str(source_record["sha256"]))
        source_config = load_config(source_copy)

        template_record = parent_manifest["inputs"]["template"]
        template_path = _safe_path(parent_root, template_record["copy"])
        template_copy = root / "inputs" / "template" / template_path.name
        _copy_bound(template_path, template_copy, str(template_record["sha256"]))

        subject_records: list[dict[str, object]] = []
        for record in parent_manifest["inputs"]["subjects"]:
            source_subject = _safe_path(parent_root, record["copy"])
            destination = root / "inputs" / "subjects" / str(record["filename"])
            _copy_bound(source_subject, destination, str(record["sha256"]))
            subject_records.append(
                {
                    "filename": record["filename"],
                    "copy": _relative(root, destination),
                    "sha256": record["sha256"],
                    "role": record["role"],
                }
            )

        subject_by_name = {
            str(record["filename"]): record for record in subject_records
        }
        cohort_directories: dict[str, Path] = {}
        for cohort in plan.cohorts:
            cohort_directory = root / "cohorts" / cohort.cohort_id
            cohort_directories[cohort.cohort_id] = cohort_directory
            for name in cohort.subject_filenames:
                record = subject_by_name[name]
                _link_or_copy_bound(
                    _safe_path(root, record["copy"]),
                    cohort_directory / name,
                    str(record["sha256"]),
                )

        parent_run_records = {
            str(record["run_id"]): record for record in parent_manifest["runs"]
        }
        parent_run_states = {run.run_id: run for run in parent.runs}
        parent_completion_events = {
            str(event["run_id"]): event
            for event in parent_events
            if event["event"] == "run_completed"
        }
        finalist_by_id = {item.finalist_id: item for item in plan.finalists}
        run_records: list[dict[str, object]] = []
        inherited_runs: list[dict[str, object]] = []
        for spec in plan.run_specs:
            config_directory = root / "run-specs" / spec.run_id
            config_directory.mkdir(parents=True)
            candidate_config = config_directory / "atlas.yaml"
            if spec.run_id in parent_run_records:
                parent_record = parent_run_records[spec.run_id]
                _copy_bound(
                    _safe_path(parent_root, parent_record["config"]),
                    candidate_config,
                    str(parent_record["config_sha256"]),
                )
                state = parent_run_states[spec.run_id]
                completion = parent_completion_events[spec.run_id]
                if state.run_directory is None or state.evidence is None:
                    raise ReferenceValidationStudyError(
                        f"Parent validation run is not reusable: {spec.run_id}"
                    )
                inherited_runs.append(
                    {
                        "run_id": spec.run_id,
                        "source_run_directory": str(state.run_directory),
                        "source_event_hash": completion["event_hash"],
                        "core_artifact_sha256": _run_core_artifact_hashes(
                            state.run_directory
                        ),
                        "evidence": state.evidence.as_manifest(),
                    }
                )
            else:
                config = _validation_configuration(
                    source_config,
                    root=root,
                    config_directory=config_directory,
                    template_copy=template_copy,
                    cohort_directory=cohort_directories[spec.cohort_id],
                    finalist_values=finalist_by_id[spec.finalist_id].values,
                    run_id=spec.run_id,
                    maximum_iterations=iterations,
                    template_diagonal=plan.template_diagonal,
                )
                _write_yaml(candidate_config, config, overwrite=False)
            run_records.append(
                {
                    **spec.as_manifest(),
                    "config": _relative(root, candidate_config),
                    "config_sha256": sha256_file(candidate_config),
                }
            )

        manifest = {
            "study_version": parent_manifest["study_version"],
            **metric_fields(parent.metric_version),
            "study_id": f"reference-validation-extension-{uuid4().hex[:12]}",
            "plan_fingerprint": plan.fingerprint,
            "plan": plan.as_manifest(),
            "maximum_iterations": iterations,
            "launcher": parent_manifest["launcher"],
            "source_config": {
                "original_path": str(source_path),
                "copy": _relative(root, source_copy),
                "sha256": sha256_file(source_copy),
            },
            "inputs": {
                "template": {
                    "copy": _relative(root, template_copy),
                    "sha256": sha256_file(template_copy),
                },
                "subjects": subject_records,
            },
            "runs": run_records,
            "extension_source": {
                "study_directory": str(parent_root),
                "study_id": parent.study_id,
                "plan_fingerprint": parent.plan.fingerprint,
                "manifest_sha256": sha256_file(parent_root / VALIDATION_MANIFEST),
                "events_sha256": sha256_file(parent_root / VALIDATION_EVENTS),
            },
            "pilot_refinement_source": refinement_source,
            "inherited_runs": inherited_runs,
            "scientific_boundary": (
                "This successor compares one bounded pilot-derived width finalist "
                "against the unchanged parent finalists on the identical frozen "
                "training and resampling cohorts. Heldout confirmation remains separate."
            ),
        }
        _write_json(root / VALIDATION_MANIFEST, manifest, overwrite=False)
        write_text_safely(
            root / VALIDATION_DIGEST,
            sha256_file(root / VALIDATION_MANIFEST) + "\n",
            overwrite=False,
        )
        _append_event(
            root,
            "study_created",
            {
                "study_id": manifest["study_id"],
                "plan_fingerprint": plan.fingerprint,
                "manifest_sha256": sha256_file(root / VALIDATION_MANIFEST),
                "run_count": len(plan.run_specs),
                "inherited_run_count": len(inherited_runs),
            },
        )
        for inherited in inherited_runs:
            _append_event(
                root,
                "run_inherited",
                {
                    "run_id": inherited["run_id"],
                    "source_event_hash": inherited["source_event_hash"],
                },
            )
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return load_reference_validation_study(root)


def _cohort_hashes(plan: ReferenceValidationPlan) -> dict[str, dict[str, str]]:
    training = set(plan.training_subjects)
    hashes = {subject.filename: subject.sha256 for subject in plan.subjects}
    cohorts = {}
    for cohort in plan.cohorts:
        names = set(cohort.subject_filenames)
        if (
            not names
            or not names <= training
            or not names <= hashes.keys()
            or len(names) != len(cohort.subject_filenames)
            or cohort.cohort_id in cohorts
            or not cohort.cohort_id
            or Path(cohort.cohort_id).name != cohort.cohort_id
            or cohort.cohort_id == ".."
        ):
            raise ReferenceValidationStudyError(f"Invalid training cohort: {cohort.cohort_id}")
        cohorts[cohort.cohort_id] = {name: hashes[name] for name in cohort.subject_filenames}
    return cohorts


def _verify_frozen_cohort(
    directory: Path,
    expected: Mapping[str, str],
    *,
    error: type[ConfigurationError] = ReferenceValidationStudyError,
) -> None:
    """Require the exact mesh inventory. The worker expands *.vtk at launch."""
    try:
        if directory.resolve() != directory:
            raise error(f"Frozen cohort directory is redirected: {directory}")
        names = {
            entry.name for entry in directory.iterdir()
            if entry.name.casefold().endswith(".vtk") and entry.is_file()
        }
        if names != expected.keys():
            raise error(
                f"Frozen cohort {directory.name} differs: "
                f"missing={sorted(expected.keys() - names)}, "
                f"unexpected={sorted(names - expected.keys())}"
            )
        for name, digest in expected.items():
            path = directory / name
            if path.is_symlink() or sha256_file(path) != digest:
                raise error(f"Frozen cohort input changed: {path}")
    except OSError as exc:
        raise error(f"Could not verify frozen cohort {directory}: {exc}") from exc


def _verify_manifest(root: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((root / VALIDATION_MANIFEST).read_text(encoding="utf-8"))
        expected = (root / VALIDATION_DIGEST).read_text(encoding="utf-8").strip()
    except (OSError, json.JSONDecodeError) as error:
        raise ReferenceValidationStudyError(
            f"Could not read validation study manifest: {error}"
        ) from error
    if sha256_file(root / VALIDATION_MANIFEST) != expected:
        raise ReferenceValidationStudyError("Validation study manifest SHA-256 differs")
    try:
        metric_version = study_metric_version(manifest)
    except ConfigurationError as exc:
        raise ReferenceValidationStudyError(str(exc)) from exc
    plan = reference_validation_plan_from_manifest(manifest["plan"])
    if manifest.get("plan_fingerprint") != plan.fingerprint:
        raise ReferenceValidationStudyError("Validation study plan binding differs")
    specs = [spec.as_manifest() for spec in plan.run_specs]
    if len(manifest["runs"]) != len(specs) or any(
        any(record.get(key) != value for key, value in spec.items())
        for record, spec in zip(manifest["runs"], specs, strict=True)
    ):
        raise ReferenceValidationStudyError("Training runs differ from the frozen validation plan")
    bound = [
        manifest["source_config"],
        *manifest["inputs"].get("initialization", {}).values(),
        manifest["inputs"]["template"],
        *manifest["inputs"]["subjects"],
        *manifest["runs"],
    ]
    for record in bound:
        key = "config" if "config" in record else "copy"
        path = _safe_path(root, record[key])
        digest_key = "config_sha256" if key == "config" else "sha256"
        if not path.is_file() or sha256_file(path) != record[digest_key]:
            raise ReferenceValidationStudyError(
                f"Validation study bound file changed or is absent: {path}"
            )
    subject_hashes = {
        str(record["filename"]): str(record["sha256"])
        for record in manifest["inputs"]["subjects"]
    }
    if subject_hashes != {subject.filename: subject.sha256 for subject in plan.subjects}:
        raise ReferenceValidationStudyError("Validation cohort input hashes differ from the plan")
    for cohort_id, hashes in _cohort_hashes(plan).items():
        _verify_frozen_cohort(root / "cohorts" / cohort_id, hashes)
    extension_source = manifest.get("extension_source")
    refinement_source = manifest.get("pilot_refinement_source")
    inherited = manifest.get("inherited_runs")
    extension_fields = (extension_source, refinement_source, inherited)
    if any(value is not None for value in extension_fields):
        if (
            not isinstance(extension_source, Mapping)
            or not isinstance(refinement_source, Mapping)
            or not isinstance(inherited, list)
        ):
            raise ReferenceValidationStudyError(
                "Validation extension provenance is incomplete"
            )
        parent_root = Path(
            str(extension_source.get("study_directory", ""))
        ).expanduser().resolve()
        if parent_root == root:
            raise ReferenceValidationStudyError(
                "Validation extension cannot inherit from itself"
            )
        parent = load_reference_validation_study(parent_root)
        if parent.metric_version != metric_version:
            raise ReferenceValidationStudyError("Parent and extension surface metrics differ")
        expected_extension_source = {
            "study_directory": str(parent.study_directory),
            "study_id": parent.study_id,
            "plan_fingerprint": parent.plan.fingerprint,
            "manifest_sha256": sha256_file(parent_root / VALIDATION_MANIFEST),
            "events_sha256": sha256_file(parent_root / VALIDATION_EVENTS),
        }
        if dict(extension_source) != expected_extension_source:
            raise ReferenceValidationStudyError(
                "Parent Validation Lab provenance differs from the frozen extension"
            )
        expected_finalist, expected_refinement_source = _refinement_finalist(
            _archived_parent_for_verification(parent),
            str(refinement_source.get("study_directory", "")),
        )
        if dict(refinement_source) != expected_refinement_source:
            raise ReferenceValidationStudyError(
                "Width-refinement pilot provenance differs from the frozen extension"
            )
        if plan != _extended_validation_plan(parent.plan, expected_finalist):
            raise ReferenceValidationStudyError(
                "Validation extension plan differs from its verified parent and pilot"
            )
        parent_runs = {run.run_id: run for run in parent.runs}
        parent_events = {
            str(event["run_id"]): event
            for event in _load_events(parent_root)
            if event["event"] == "run_completed"
        }
        inherited_by_id = {
            str(record.get("run_id")): record
            for record in inherited
            if isinstance(record, Mapping)
        }
        if len(inherited_by_id) != len(inherited) or set(inherited_by_id) != set(
            parent_runs
        ):
            raise ReferenceValidationStudyError(
                "Inherited validation-run set differs from the completed parent"
            )
        for run_id, record in inherited_by_id.items():
            parent_state = parent_runs[run_id]
            parent_event = parent_events.get(run_id)
            if (
                parent_state.status != "completed"
                or parent_state.evidence is None
                or parent_state.run_directory is None
                or parent_event is None
                or record.get("source_event_hash") != parent_event["event_hash"]
                or _canonical_json(record.get("evidence"))
                != _canonical_json(parent_state.evidence.as_manifest())
                or Path(str(record.get("source_run_directory", ""))).resolve()
                != parent_state.run_directory.resolve()
            ):
                raise ReferenceValidationStudyError(
                    f"Inherited validation evidence differs for {run_id}"
                )
            recorded_hashes = record.get("core_artifact_sha256")
            if (
                not isinstance(recorded_hashes, Mapping)
                or dict(recorded_hashes)
                != _run_core_artifact_hashes(parent_state.run_directory)
            ):
                raise _ValidationEvidenceError(
                    f"Inherited validation run artifacts changed for {run_id}"
                )
    return manifest


def _verify_attempts(
    events: tuple[dict[str, Any], ...],
    manifest: Mapping[str, Any],
    *,
    error: type[ReferenceValidationError],
) -> None:
    """Bind each transition to one planned attempt, including postprocessing recovery."""
    records = {record["run_id"]: record for record in manifest["runs"]}
    inherited = {record["run_id"]: record for record in manifest.get("inherited_runs", [])}
    last: dict[str, dict[str, Any]] = {}
    finished: set[str] = set()
    for event in events[1:]:
        kind = event["event"]
        if kind == "study_completed":
            if event is not events[-1] or finished != records.keys():
                raise error("Study ledger has an invalid completion")
            continue
        run_id = event.get("run_id")
        if not isinstance(run_id, str) or run_id not in records or run_id in finished:
            raise error("Study ledger contains an unknown or finished run")
        if run_id in inherited:
            if (
                kind != "run_inherited"
                or event.get("source_event_hash") != inherited[run_id]["source_event_hash"]
            ):
                raise error(f"Inherited validation ledger differs for {run_id}")
            finished.add(run_id)
            continue

        record = records[run_id]
        previous = last.get(run_id)
        attempt = previous["attempt"] if previous else 0
        if kind == "run_started":
            # A writer may have died before it recorded a terminal event.
            attempt += 1
        elif kind not in {"run_completed", "run_interrupted", "run_failed"} or not previous:
            raise error(f"Invalid study ledger transition for frozen cohort run {run_id}")
        elif kind == "run_completed" and "recovery_sha256" in event:
            origin = {"run_failed": "failed", "run_started": "started"}.get(previous["event"])
            if not origin or (
                event.get(f"recovered_from_{origin}_event_hash") != previous["event_hash"]
            ):
                raise error(f"Recovery differs from the original attempt for {run_id}")
        elif previous["event"] != "run_started":
            raise error(f"Study ledger repeats a terminal event for {run_id}")

        directory = Path(record["config"]).parent / "runs" / f"attempt-{attempt:02d}"
        required = kind in {"run_started", "run_completed"}
        recorded = event.get("run_directory")
        if (
            type(event.get("attempt")) is not int or event["attempt"] != attempt
            or ((required or recorded is not None) and recorded != directory.as_posix())
            or any(
                event.get(key) != record[key]
                for key in ("finalist_id", "cohort_id") if required or key in event
            )
        ):
            raise error(f"Study ledger differs from frozen cohort or attempt for {run_id}")
        if kind == "run_completed":
            finished.add(run_id)
        last[run_id] = event
    if not inherited.keys() <= finished:
        raise error("Inherited validation event ledger differs from its manifest")


@lru_cache(maxsize=128)
def _expected_run_config(path: Path, digest: str) -> Mapping[str, Any]:
    """Resolve the same frozen paths as preparation, without re-reading every YAML on refresh."""
    config = load_config(path)
    if sha256_file(path) != digest:
        raise ValueError("Frozen run configuration changed during verification")
    inputs = validate_input_paths(config, path)
    return effective_reference_config(
        config, inputs.input_directory, inputs.template, path.parent / "runs",
        inputs.initial_control_points, inputs.initial_momenta,
    )


def _measurement_digests(run: Path, hashes: Mapping[str, str]) -> tuple[str, ...]:
    # The backend report rechecks outputs against the inventory, but older
    # receipts need not contain the digests of the log and CSV.
    logs = ("events.jsonl", "logs/convergence.csv", "logs/deformetrica.log")
    return (*hashes.values(), *(sha256_file(run / name) for name in logs))


@lru_cache(maxsize=256)
def _measure_attempt(
    run: Path,
    run_id: str,
    finalist_id: str,
    cohort_id: str,
    subjects: tuple[tuple[str, str], ...],
    collect: Callable[..., ValidationRunEvidence],
    digests: tuple[str, ...],
) -> ValidationRunEvidence:
    """Reuse only measurements of reverified bytes, never values from the ledger."""
    measured = collect(
        run, run_id=run_id, finalist_id=finalist_id, cohort_id=cohort_id,
        expected_subjects=dict(subjects),
    )
    if digests != _measurement_digests(run, _run_core_artifact_hashes(run)):
        raise ValueError("Local artifacts changed during measurement")
    return measured


def _verified_run_evidence(
    root: Path,
    manifest: Mapping[str, Any],
    record: Mapping[str, Any],
    run: Path,
    expected: Mapping[str, str],
    *,
    collect: Callable[..., ValidationRunEvidence],
    error: type[ReferenceValidationError],
    completion: Mapping[str, Any] | None = None,
) -> tuple[ValidationRunEvidence, dict[str, str]]:
    """Measure the local attempt before publishing or trusting a completion."""
    try:
        if run.resolve() != run or not run.is_dir():
            raise ValueError(f"Missing or redirected attempt: {run}")
        backend_status(run, verified=True, error_type=error)
        hashes = _run_core_artifact_hashes(run)
        if completion is not None and completion.get("core_artifact_sha256", hashes) != hashes:
            raise ValueError("Core artifacts differ from the frozen run")
        report = collect_run_report(run)
        source = report.manifest["source_config"]
        effective = report.manifest["effective_config"]
        config_path = root / record["config"]
        from diffeoforge.reference_surface_blocks import reconcile_prepared_surface

        frozen = _expected_run_config(config_path, record["config_sha256"])
        frozen = reconcile_prepared_surface(run, frozen, effective)
        maximum = verify_study_iteration_budget(effective, manifest["maximum_iterations"])
        if (
            report.manifest["run_id"] != run.name
            or report.result.get("run_id") != run.name
            or report.result["outputs"].get("inventory_path") != "output-inventory.json"
            or any(check.status != "pass" for check in report.checks)
            or source["sha256"] != record["config_sha256"]
            or Path(source["path"]) != config_path
            or any(effective[k] != frozen[k] for k in ("input", "model", "optimization", "runtime"))
            or report.max_iterations != maximum
            or any(row.iteration > maximum for row in report.convergence)
        ):
            raise ValueError("Backend result differs from the frozen configuration or inventory")
        _verify_protected_artifacts(run, report.manifest)
        verify_staged_subjects(run, report.manifest, expected)
        (template,) = (item for item in report.manifest["inputs"] if item["role"] == "template")
        if "trained_models" in manifest:
            (model,) = (
                m for m in manifest["trained_models"] if m["finalist_id"] == record["finalist_id"]
            )
            frozen_template = model["template"]
            points = run / "input/control-points" / Path(model["control_points"]["copy"]).name
            optimization = effective["optimization"]
            if (
                not optimization["freeze_template"] or not optimization["freeze_control_points"]
                or sha256_file(points) != model["control_points"]["sha256"]
            ):
                raise ValueError("Backend inputs differ from the frozen trained model")
        else:
            frozen_template = manifest["inputs"]["template"]
        if (
            _safe_staged_input_path(run, template).name != Path(frozen_template["copy"]).name
            or template["geometry"]["sha256"] != frozen_template["sha256"]
        ):
            raise ValueError("Backend template differs from the frozen study")

        version_key = "holdout_study_version" if "trained_models" in manifest else "study_version"
        version = study_metric_version(manifest, version_key)
        if version == LEGACY_METRIC_VERSION:
            collect = collect_legacy_validation_run_evidence
        measured = _measure_attempt(
            run, record["run_id"], record["finalist_id"], record["cohort_id"],
            tuple(expected.items()), collect, _measurement_digests(run, hashes),
        )
        if measured.metric_version != version or (
            completion is not None and completion.get("metric_version", version) != version
        ):
            raise ValueError("Surface metric differs from the frozen study")
        if completion is not None:
            _check_measurements(completion.get("evidence"), measured)
        return measured, hashes
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise error(f"Cannot verify completed run {record['run_id']}: {exc}") from exc


def _check_measurements(recorded: object, measured: ValidationRunEvidence) -> None:
    # Plain Python equality also equates True with 1 and False with 0.
    if _canonical_json(recorded) != _canonical_json(measured.as_manifest()):
        raise _ValidationEvidenceError("Stored measurements differ from the local run")


def _evidence_from_manifest(value: Mapping[str, object]) -> ValidationRunEvidence:
    raw_subjects = value.get("subject_residual_p95", {})
    return ValidationRunEvidence(
        run_id=str(value["run_id"]),
        finalist_id=str(value["finalist_id"]),
        cohort_id=str(value["cohort_id"]),
        completed=bool(value["completed"]),
        converged=bool(value["converged"]),
        invalid_face_count=int(value["invalid_face_count"]),
        external_residual_p95=(
            None
            if value.get("external_residual_p95") is None
            else float(value["external_residual_p95"])
        ),
        distortion_p95=(
            None if value.get("distortion_p95") is None else float(value["distortion_p95"])
        ),
        runtime_seconds=(
            None
            if value.get("runtime_seconds") is None
            else float(value["runtime_seconds"])
        ),
        atlas_path=(None if value.get("atlas_path") is None else str(value["atlas_path"])),
        subject_residual_p95=tuple(
            sorted((str(name), float(metric)) for name, metric in raw_subjects.items())
        ),
        metric_version=str(value.get("metric_version", LEGACY_METRIC_VERSION)),
    )


def load_reference_validation_study(
    study_directory: Path | str,
) -> ReferenceValidationStudySnapshot:
    root = Path(study_directory).expanduser().resolve()
    if not root.is_dir():
        raise ReferenceValidationStudyError(
            f"Validation study directory does not exist: {root}"
        )
    manifest = _verify_manifest(root)
    plan = reference_validation_plan_from_manifest(manifest["plan"])
    events = _load_events(root)
    if (
        events[0].get("study_id") != manifest["study_id"]
        or events[0].get("plan_fingerprint") != plan.fingerprint
        or events[0].get("manifest_sha256")
        != sha256_file(root / VALIDATION_MANIFEST)
    ):
        raise ReferenceValidationStudyError(
            "Validation event ledger is bound to a different manifest"
        )
    inherited_by_id = {
        str(record["run_id"]): record
        for record in manifest.get("inherited_runs", [])
    }
    _verify_attempts(events, manifest, error=ReferenceValidationStudyError)
    cohorts = _cohort_hashes(plan)
    run_states: list[ValidationStudyRunState] = []
    for record in manifest["runs"]:
        run_id = str(record["run_id"])
        expected = cohorts.get(record["cohort_id"])
        if expected is None or list(expected) != record["subject_filenames"]:
            raise ReferenceValidationStudyError(f"Run differs from frozen cohort: {run_id}")
        starts = [
            event
            for event in events
            if event["event"] == "run_started" and event["run_id"] == run_id
        ]
        terminals = [
            event
            for event in events
            if event["event"] in {"run_completed", "run_failed", "run_interrupted"}
            and event["run_id"] == run_id
        ]
        completed = [event for event in terminals if event["event"] == "run_completed"]
        latest_terminal = terminals[-1] if terminals else None
        orphaned = bool(
            starts
            and (
                not terminals
                or starts[-1]["sequence"] > terminals[-1]["sequence"]
            )
        )
        inherited_record = inherited_by_id.get(run_id)
        if inherited_record is not None:
            status = "completed"
            evidence = _evidence_from_manifest(inherited_record["evidence"])
            error = None
            run_directory = Path(
                str(inherited_record["source_run_directory"])
            ).resolve()
        elif completed:
            status = "completed"
            error = None
            run_directory = root / completed[-1]["run_directory"]
            evidence, _ = _verified_run_evidence(
                root, manifest, record, run_directory, expected,
                collect=collect_reference_validation_run_evidence,
                error=_ValidationEvidenceError, completion=completed[-1],
            )
        elif orphaned:
            status = "orphaned"
            evidence = None
            error = "Previous process ended before recording a terminal event"
            run_directory = _safe_path(root, starts[-1]["run_directory"])
        elif latest_terminal is not None:
            status = "failed"
            evidence = None
            error = str(latest_terminal.get("error", "Validation run failed"))
            relative_run = latest_terminal.get("run_directory")
            run_directory = _safe_path(root, relative_run) if relative_run else None
        else:
            status = "pending"
            evidence = None
            error = None
            run_directory = None
        if evidence is not None and (
            evidence.cohort_id != record["cohort_id"]
            or dict(evidence.subject_residual_p95).keys() != expected.keys()
        ):
            raise ReferenceValidationStudyError(f"Evidence differs from frozen cohort: {run_id}")
        run_states.append(
            ValidationStudyRunState(
                run_id=run_id,
                finalist_id=str(record["finalist_id"]),
                cohort_id=str(record["cohort_id"]),
                status=status,
                config_path=_safe_path(root, record["config"]),
                run_directory=run_directory,
                attempts=len(starts),
                evidence=evidence,
                error=error,
                backend_status="completed" if evidence is not None else backend_status(
                    run_directory, verified=False,
                    error_type=_ValidationEvidenceError,
                ),
                terminal_event=latest_terminal["event"] if latest_terminal else None,
            )
        )
    completion = next(
        (event for event in reversed(events) if event["event"] == "study_completed"),
        None,
    )
    assessment = None
    report_json = None
    report_html = None
    if completion is not None:
        report_json, report_html, report = read_study_reports(
            root, completion, resolve=_safe_path, label="Validation",
            error_type=_ValidationEvidenceError,
        )
        if report.get("study_id") != manifest["study_id"] or (
            report.get("plan_fingerprint") != plan.fingerprint
        ):
            raise _ValidationEvidenceError("Validation report differs from the frozen study")
        assessment = assess_reference_validation(
            plan,
            tuple(
                run.evidence for run in run_states if run.evidence is not None
            ),
        )
        if not metric_fields_match(report, study_metric_version(manifest)):
            raise _ValidationEvidenceError("Validation report surface metric differs")
        if report.get("report_version") == "0.1" and manifest["study_version"] == "0.1":
            recorded = report["assessment"]
            if (
                recorded["status"] != assessment.status
                or recorded["recommended_finalist_id"] != assessment.recommended_finalist_id
            ):
                assessment = replace(assessment, warnings=(*assessment.warnings, (
                    "The archived 0.1 report used earlier decision rules. Its preference "
                    "differs from the current assessment. The archive is unchanged."
                )))
        elif (
            report.get("report_version") != VALIDATION_ASSESSMENT_VERSION
            or report.get("assessment") != assessment.as_manifest()
        ):
            raise _ValidationEvidenceError("Validation report differs from the run evidence")
        status = "completed"
    elif any(run.status == "orphaned" for run in run_states):
        status = "interrupted"
    elif all(run.status == "completed" for run in run_states):
        status = "awaiting_report"
    elif any(run.status == "failed" for run in run_states):
        status = "ready_to_retry"
    else:
        status = "ready"
    return ReferenceValidationStudySnapshot(
        study_directory=root,
        study_id=str(manifest["study_id"]),
        plan=plan,
        status=status,
        runs=tuple(run_states),
        event_count=len(events),
        assessment=assessment,
        report_json_path=report_json,
        report_html_path=report_html,
        first_started_at=ledger_start(events),
        metric_version=study_metric_version(manifest),
        completed_at=completion.get("recorded_at") if completion else None,
    )
def _report_payload(
    snapshot: ReferenceValidationStudySnapshot,
    assessment: ReferenceValidationAssessment,
) -> dict[str, object]:
    finalists = {item.finalist_id: item for item in snapshot.plan.finalists}
    return {
        "report_version": VALIDATION_ASSESSMENT_VERSION,
        **metric_fields(snapshot.metric_version),
        "study_id": snapshot.study_id,
        "plan_fingerprint": snapshot.plan.fingerprint,
        "status": assessment.status,
        "claim_scope": (
            "Robustness within the predeclared finalist search space; not a universal "
            "or automatically biologically optimal parameter claim."
        ),
        "recommended_finalist": (
            None
            if assessment.recommended_finalist_id is None
            else finalists[assessment.recommended_finalist_id].as_manifest()
        ),
        "assessment": assessment.as_manifest(),
        "design": {
            "subject_count": snapshot.plan.subject_count,
            "training_subject_count": len(snapshot.plan.training_subjects),
            "reserved_holdout_subject_count": len(snapshot.plan.heldout_subjects),
            "resample_count": snapshot.plan.resample_count,
            "distinct_resample_count": len({
                frozenset(c.subject_filenames) for c in snapshot.plan.cohorts
                if c.phase == "resampling_stability"
            }),
            "run_count": len(snapshot.plan.run_specs),
            "external_metric": metric_description(snapshot.metric_version),
            "selection_rule": list(snapshot.plan.selection_rule),
        },
        "finalists": [item.as_manifest() for item in assessment.finalists],
        "warnings": list(assessment.warnings),
        "required_next_gates": list(assessment.next_gates),
        "limitations": list(snapshot.plan.limitations),
    }


def _report_html(report: Mapping[str, object]) -> str:
    assessment = report["assessment"]
    # An interrupted publication can already have an immutable legacy HTML file.
    # Its exact bytes must still agree when publishing the missing peer.
    metric_note = (
        f"<p>{html.escape(str(report['design']['external_metric']))}</p>\n"
        if "metric_version" in report else ""
    )
    recommended = report["recommended_finalist"]
    winner = "No unique robust finalist"
    if recommended is not None:
        winner = f"{recommended['label']} ({recommended['finalist_id']})"
    finalist_rows = "".join(
        "<tr>"
        f"<td>{html.escape(str(item['finalist_id']))}</td>"
        f"<td>{float(item['group_win_fraction']):.1%}</td>"
        f"<td>{html.escape(str(item['median_external_residual_p95']))}</td>"
        f"<td>{html.escape(str(item['median_distortion_p95']))}</td>"
        f"<td>{html.escape('; '.join(item['rejection_reasons']) or 'none')}</td>"
        "</tr>"
        for item in report["finalists"]
    )
    next_steps = "".join(
        f"<li>{html.escape(str(item))}</li>" for item in report["required_next_gates"]
    )
    limitations = "".join(
        f"<li>{html.escape(str(item))}</li>" for item in report["limitations"]
    )
    warnings = "".join(
        f"<li>{html.escape(str(item))}</li>" for item in report["warnings"]
    ) or "<li>No additional numerical warning was triggered.</li>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>DiffeoForge Validation Lab report</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:1100px;margin:36px auto;
padding:0 24px;color:#103b3b;line-height:1.45}}h1,h2{{color:#073c3b}}
.notice{{background:#e3f6ef;border-left:5px solid #13856f;padding:14px 18px}}
table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #c8d9d7;
padding:10px;text-align:left;vertical-align:top}}th{{background:#eef5f4}}
code{{background:#eef5f4;padding:2px 5px}}</style></head><body>
<h1>DiffeoForge Validation Lab report</h1>
<p class="notice"><strong>Evidence status:</strong>
{html.escape(str(assessment['confidence']))}.<br><strong>Preferred finalist:</strong>
{html.escape(winner)}</p>
<p><strong>Claim boundary:</strong> {html.escape(str(report['claim_scope']))}</p>
<h2>Frozen design</h2><p>{report['design']['training_subject_count']} training subjects;
{report['design']['reserved_holdout_subject_count']} untouched heldout subjects;
{report['design']['distinct_resample_count']} distinct training subsets and
{report['design']['run_count']} atlas runs.</p>
{metric_note}<p>Practical error margin: {assessment['practical_error_margin']}
({html.escape(str(assessment['practical_error_margin_basis']))}).</p>
<h2>Finalist comparison</h2><table><thead><tr><th>Finalist</th><th>Cohort wins</th>
<th>Median external p95</th><th>Median distortion p95</th><th>Rejections</th></tr></thead>
<tbody>{finalist_rows}</tbody></table>
<h2>Warnings</h2><ul>{warnings}</ul><h2>Evidence still required</h2><ol>{next_steps}</ol>
<h2>Limitations</h2><ul>{limitations}</ul>
<p>Study: <code>{html.escape(str(report['study_id']))}</code><br>Plan:
<code>{html.escape(str(report['plan_fingerprint']))}</code></p></body></html>"""


def _finalize_study(root: Path) -> ReferenceValidationStudySnapshot:
    snapshot = load_reference_validation_study(root)
    if snapshot.status == "completed":
        return snapshot
    snapshot.require_executable_design()
    if any(run.evidence is None for run in snapshot.runs):
        raise ReferenceValidationStudyError(
            "Validation report requires every predeclared run to complete"
        )
    assessment = assess_reference_validation(
        snapshot.plan, tuple(run.evidence for run in snapshot.runs if run.evidence is not None)
    )
    report = _report_payload(snapshot, assessment)
    reports = publish_study_reports(
        root,
        json_name=VALIDATION_REPORT_JSON,
        json_text=_canonical_json(report, indent=2),
        html_name=VALIDATION_REPORT_HTML,
        html_text=_report_html(report),
        error_type=_ValidationEvidenceError,
    )
    _append_event(
        root,
        "study_completed",
        {
            "assessment_status": assessment.status,
            "recommended_finalist_id": assessment.recommended_finalist_id,
            **reports,
        },
    )
    return load_reference_validation_study(root)


def _launch_request(
    root: Path,
    manifest: Mapping[str, Any],
    state: ValidationStudyRunState,
) -> DesktopReferenceLaunchRequest:
    return study_launch_request(
        request_id=f"validation-{uuid4().hex}",
        config_path=state.config_path,
        manifest=manifest,
        attempts=state.attempts,
        previous_run=state.run_directory,
        orphaned=state.status == "orphaned",
        error_type=ReferenceValidationStudyError,
        expected_config_sha256=next(
            item["config_sha256"] for item in manifest["runs"] if item["run_id"] == state.run_id
        ),
    )


class _ReferenceStudyRunner:
    """Keep a cancellation request across launch, execution and candidate changes."""

    def __init__(
        self,
        study_directory: Path | str,
        *,
        controller_factory: ControllerFactory = ReferenceExecutionController,
    ) -> None:
        self.study_directory = Path(study_directory).expanduser().resolve()
        self._controller_factory = controller_factory
        self._active_controller: _Controller | None = None
        self._cancel_lock = threading.Lock()
        self._cancelled = False

    @property
    def _cancel_requested(self) -> bool:
        with self._cancel_lock:
            return self._cancelled

    def request_cancel(self) -> bool:
        with self._cancel_lock:
            if self._cancelled:
                return False
            self._cancelled = True
            controller = self._active_controller
        if controller is not None:
            controller.request_cancel()
        return True

    def _run_controller(
        self,
        request: DesktopReferenceLaunchRequest,
        started: Mapping[str, object],
        event_callback: ValidationEventCallback | None,
        *,
        verify_inputs: Callable[[], None] | None = None,
    ) -> ReferenceExecutionControllerResult | None:
        """Return None if the recorded attempt was stopped before dispatch."""
        key = "arm_id" if "arm_id" in started else "run_id"
        identity = started[key]

        def forward(event: DesktopReferenceWorkerEvent) -> None:
            if event_callback is not None:
                event_callback({
                    "event": "worker_event", key: identity, "worker_event": event.as_dict(),
                })

        controller = self._controller_factory(request)
        with self._cancel_lock:
            self._active_controller = controller
        try:
            # Callbacks can cancel synchronously. Never hold the lock over a
            # callback, input checks, or a potentially long controller call.
            if event_callback is not None:
                event_callback(started)
            if verify_inputs is not None and not self._cancel_requested:
                verify_inputs()
            if self._cancel_requested:
                return None
            # A request racing this call reaches the registered controller,
            # which queues cancellation even while idle or starting its worker.
            result = controller.run(event_callback=forward)
            if not result.completed:
                with self._cancel_lock:
                    self._cancelled = True
            return result
        finally:
            with self._cancel_lock:
                self._active_controller = None


class ReferenceValidationStudyRunner(_ReferenceStudyRunner):
    """Execute every missing frozen run sequentially and resume safely."""

    def run_all(
        self,
        *,
        event_callback: ValidationEventCallback | None = None,
    ) -> ReferenceValidationStudySnapshot:
        with validation_study_writer_lock(self.study_directory):
            return self._run_all(event_callback=event_callback)

    def _run_all(
        self,
        *,
        event_callback: ValidationEventCallback | None = None,
    ) -> ReferenceValidationStudySnapshot:
        snapshot = load_reference_validation_study(self.study_directory)
        if snapshot.status == "completed":
            return snapshot
        snapshot.require_executable_design()
        cohorts = _cohort_hashes(snapshot.plan)
        manifest = _verify_manifest(self.study_directory)
        recovery_required: list[str] = []
        for state in snapshot.runs:
            if state.status == "completed" or self._cancel_requested:
                continue
            if state.backend_status == "completed":
                recovery_required.append(state.run_id)
                if event_callback is not None:
                    event_callback({"event": "evidence_recovery_required", "run_id": state.run_id})
                continue
            request = _launch_request(self.study_directory, manifest, state)
            if self._cancel_requested:
                break
            started = _append_event(
                self.study_directory,
                "run_started",
                {
                    "run_id": state.run_id,
                    "finalist_id": state.finalist_id,
                    "cohort_id": state.cohort_id,
                    "attempt": state.attempts + 1,
                    "request_id": request.request_id,
                    "run_directory": _relative(self.study_directory, request.destination),
                },
            )
            try:
                directory = self.study_directory / "cohorts" / state.cohort_id
                expected = cohorts[state.cohort_id]
                result = self._run_controller(
                    request, started, event_callback,
                    verify_inputs=partial(_verify_frozen_cohort, directory, expected),
                )
                if result is not None and result.completed:
                    backend_status(
                        request.destination, verified=True,
                        error_type=ReferenceValidationStudyError,
                    )
                    if event_callback is not None:
                        event_callback({"event": "backend_completed", "run_id": state.run_id})
                    _verify_frozen_cohort(directory, expected)
                    record = next(r for r in manifest["runs"] if r["run_id"] == state.run_id)
                    evidence, hashes = _verified_run_evidence(
                        self.study_directory, manifest, record, request.destination, expected,
                        collect=collect_reference_validation_run_evidence,
                        error=_ValidationEvidenceError,
                    )
                    terminal = _append_event(
                        self.study_directory,
                        "run_completed",
                        {
                            "run_id": state.run_id,
                            "finalist_id": state.finalist_id,
                            "cohort_id": state.cohort_id,
                            "attempt": state.attempts + 1,
                            "run_directory": _relative(
                                self.study_directory, request.destination
                            ),
                            "evidence": evidence.as_manifest(),
                            "core_artifact_sha256": hashes,
                        },
                    )
                else:
                    terminal = _append_event(
                        self.study_directory,
                        "run_interrupted",
                        {
                            "run_id": state.run_id,
                            "attempt": state.attempts + 1,
                            "run_directory": (
                                None if result is None
                                or getattr(result, "outcome", None) == "stopped_before_prepare"
                                else _relative(self.study_directory, request.destination)
                            ),
                            "error": "Validation execution was cancelled safely.",
                        },
                    )
            except _LedgerWriteFailure:
                raise
            except Exception as error:
                resource = _resource_failure(error)
                terminal = _append_event(
                    self.study_directory,
                    "run_failed",
                    {
                        "run_id": state.run_id,
                        "attempt": state.attempts + 1,
                        "run_directory": (
                            _relative(self.study_directory, request.destination)
                            if request.destination.exists()
                            else None
                        ),
                        "error": resource or str(error),
                    },
                )
                if resource or isinstance(error, ReferenceValidationStudyError):
                    if event_callback is not None:
                        event_callback(terminal)
                    if resource:
                        raise ReferenceValidationStudyError(resource) from error
                    raise
            if event_callback is not None:
                event_callback(terminal)
        updated = load_reference_validation_study(self.study_directory)
        if recovery_required and not self._cancel_requested:
            raise ReferenceValidationStudyError(
                f"Backend already completed for {', '.join(recovery_required)}; recover evidence "
                "with reference-validation-evidence-export/adopt. These atlases were not "
                "restarted; any other pending runs were allowed to proceed."
            )
        if not self._cancel_requested and all(
            run.status == "completed" for run in updated.runs
        ):
            updated = _finalize_study(self.study_directory)
            if event_callback is not None:
                event_callback(
                    {
                        "event": "validation_completed",
                        "status": updated.assessment.status if updated.assessment else None,
                        "completed_run_count": updated.completed_run_count,
                    }
                )
        return updated
