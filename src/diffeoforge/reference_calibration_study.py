"""Resumable execution of transparent Deformetrica pilot calibration.

Each stage batches its predeclared candidates, then requires recorded visual
acceptance of every pilot specimen before selection. Geometric stages rank
worst-specimen fit first; existing evidence and historical decisions remain bound.
"""

from __future__ import annotations

import copy
import hashlib
import html
import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import yaml

from diffeoforge.atomic_io import write_text_safely
from diffeoforge.config import (
    ConfigurationError,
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
from diffeoforge.mesh import read_vtk_points, sha256_file
from diffeoforge.reference_calibration import (
    CalibrationCandidate,
    CalibrationCandidateEvidence,
    CalibrationStage,
    CalibrationStageAssessment,
    ReferenceCalibrationPlan,
    assess_calibration_stage,
    bind_calibration_search_extension_plan,
    propose_calibration_fit_refinement,
    propose_calibration_search_extension,
    reference_calibration_plan_from_provenance,
)
from diffeoforge.reference_calibration_metrics import (
    CalibrationAtlas,
    atlas_rms_distance,
    collect_reference_calibration_run_metrics,
)
from diffeoforge.reference_runtime import launcher_identity
from diffeoforge.reference_study_budget import (
    set_study_iteration_budget,
    study_launch_request,
    verify_study_iteration_budget,
    verify_study_iteration_evidence,
)
from diffeoforge.reference_study_report import StudyEvidenceError

STUDY_VERSION = "0.1"
EVENT_VERSION = "0.1"
STUDY_MANIFEST = "study.json"
STUDY_DIGEST = "study.sha256"
STUDY_EVENTS = "events.jsonl"
_REVIEW_LOCK = threading.RLock()
_LOAD_CONTEXT = threading.local()
_CURRENT_REVIEW = object()
CALIBRATION_REPORT_JSON = "selected/pilot-calibration-report.json"
CALIBRATION_REPORT_HTML = "selected/pilot-calibration-report.html"
StudyEventCallback = Callable[[Mapping[str, object]], None]


class ReferenceCalibrationStudyError(ConfigurationError):
    """Raised when a calibration study is invalid or cannot progress."""


class _CalibrationEvidenceError(ReferenceCalibrationStudyError, StudyEvidenceError):
    """Recorded candidate or final calibration outputs cannot be verified."""


class CandidateReviewConflict(ReferenceCalibrationStudyError):
    """Another writer changed a viewed decision or the underlying fit."""


class _Controller(Protocol):
    def run(
        self,
        *,
        event_callback: Callable[[DesktopReferenceWorkerEvent], None] | None = None,
    ) -> ReferenceExecutionControllerResult: ...

    def request_cancel(self) -> bool: ...


ControllerFactory = Callable[[DesktopReferenceLaunchRequest], _Controller]


def _canonical_json(value: object, *, indent: int | None = None) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":") if indent is None else None,
        indent=indent,
        ensure_ascii=False,
        allow_nan=False,
    ) + ("\n" if indent is not None else "")


def _canonical_hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _relative_path(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as error:
        raise ReferenceCalibrationStudyError(
            f"Calibration path escapes its study directory: {path}"
        ) from error


def _safe_study_path(root: Path, relative_value: object) -> Path:
    relative = Path(str(relative_value))
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ReferenceCalibrationStudyError(f"Unsafe calibration-study path: {relative}")
    value = root.joinpath(*relative.parts).resolve()
    if not value.is_relative_to(root.resolve()):
        raise ReferenceCalibrationStudyError(f"Calibration-study path escapes its root: {relative}")
    return value


def _write_json(path: Path, value: object, *, overwrite: bool) -> None:
    write_text_safely(
        path,
        _canonical_json(value, indent=2),
        overwrite=overwrite,
    )


def _write_yaml(path: Path, value: Mapping[str, Any], *, overwrite: bool) -> None:
    rendered = yaml.safe_dump(
        dict(value),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    write_text_safely(path, rendered, overwrite=overwrite)


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ReferenceCalibrationStudyError(f"Could not read {label}: {path}: {error}") from error
    if not isinstance(value, dict):
        raise ReferenceCalibrationStudyError(f"{label} must be a JSON object")
    return value


def _copy_bound(source: Path, destination: Path, expected_sha256: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ReferenceCalibrationStudyError(
            f"Calibration input destination already exists: {destination}"
        )
    shutil.copy2(source, destination)
    if sha256_file(destination) != expected_sha256:
        destination.unlink(missing_ok=True)
        raise ReferenceCalibrationStudyError(
            f"Calibration input copy did not preserve bytes: {source}"
        )


@dataclass(frozen=True)
class CalibrationStudyCandidateState:
    candidate_id: str
    label: str
    status: str
    config_path: Path
    run_directory: Path | None
    metrics: Mapping[str, object] | None
    error: str | None
    attempts: int
    failure: Mapping[str, object] | None = None


@dataclass(frozen=True)
class ReferenceCalibrationStudySnapshot:
    study_directory: Path
    study_id: str
    plan: ReferenceCalibrationPlan
    status: str
    current_stage: CalibrationStage | None
    candidates: tuple[CalibrationStudyCandidateState, ...]
    selected_values: Mapping[str, float]
    selected_candidate_ids: Mapping[str, str]
    event_count: int
    final_config_path: Path | None
    report_json_path: Path | None
    report_html_path: Path | None
    search_extension_safety_limits: Mapping[str, tuple[float, float]] | None = None
    search_extension_round: int = 0
    visual_reviews: Mapping[str, bool] = field(default_factory=dict)
    visual_review_notes: Mapping[str, str] = field(default_factory=dict)
    subject_decisions: Mapping[str, dict[str, str]] = field(default_factory=dict)
    feature_observations: Mapping[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    problem_regions: Mapping[str, dict[str, list[dict]]] = field(default_factory=dict)
    region_edits: Mapping[str, dict] = field(default_factory=dict)
    visual_display_scopes: Mapping[str, dict[str, str]] = field(default_factory=dict)
    adaptive_search_status: Mapping[str, Any] = field(default_factory=dict)
    early_screening: Mapping[str, Any] = field(default_factory=dict)
    integration_tolerances: Mapping[str, float] = field(default_factory=dict)
    attachment_comparison: Mapping[str, Any] = field(default_factory=dict)
    visual_review_revisions: Mapping[str, str] = field(default_factory=dict)
    review_journal_hashes: Mapping[str, str] = field(default_factory=dict)
    width_refinement: Mapping[str, Any] = field(default_factory=dict)


def _width_stage_status(manifest, events, candidates=(), visual_reviews=None) -> dict[str, Any]:
    """Describe the width stage only. The immutable source receipt is never an approval."""
    history = manifest.get("width_refinement_history")
    if not history:
        return {}
    choice = next((
        row for row in events
        if row["event"] == "stage_selected" and row["stage_id"] == "attachment"
    ), None)
    selected = None
    reviews = dict(visual_reviews or {})
    states = {c.status for c in candidates}
    if choice:
        selected = choice["candidate_id"]
        reviews = choice["visual_approvals"]
        if (
            choice["selection_mode"] == "researcher_manual"
            and choice.get("researcher_decision") is True
            and reviews.get(selected) is True
            and choice["visual_review_status"].get(selected) == "passed"
            and any(c["candidate_id"] == selected and c["eligible"] is True
                    for c in choice["assessment"]["candidates"])
        ):
            status, label = "confirmed", f"{selected} confirmed for this pilot"
        else:
            status, label = "provisional", f"{selected} selected provisionally"
    elif "orphaned" in states:
        status, label = "running", "fit started, awaiting its result"
    elif "failed" in states or "interrupted" in states:
        status = "failed" if "failed" in states else "interrupted"
        label = f"calculation {status}, no selection"
    elif states == {"completed"}:
        if any(reviews.values()):
            status, label = "awaiting_selection", "visual QC recorded, manual selection required"
        elif len(reviews) == len(candidates):
            status, label = "rejected", "all candidates rejected"
        else:
            status, label = "awaiting_visual_review", "calculated, visual QC required"
    elif "completed" in states:
        status, label = "partially_computed", "some fits complete, no selection"
    else:
        status, label = "planned_not_executed", "planned, no fits completed"
    return {
        "status": status,
        "selected_candidate_id": selected,
        "visual_reviews": reviews,
        "history": history,
        "summary": (
            f"Width refinement — {label}. Earlier decision {history['decision_event_hash'][:12]} "
            "applies only to the source atlas. Full-cohort confirmation remains required."
        ),
    }


def _normalized_search_extension_safety_limits(
    extension_source: Mapping[str, object],
) -> dict[str, tuple[float, float]]:
    raw_limits = extension_source.get("safety_limits")
    if not isinstance(raw_limits, Mapping) or not raw_limits:
        raise ReferenceCalibrationStudyError(
            "Calibration search extension lacks explicit safety limits"
        )
    normalized: dict[str, tuple[float, float]] = {}
    for raw_parameter, raw_bounds in raw_limits.items():
        parameter = str(raw_parameter)
        if (
            not isinstance(raw_bounds, (tuple, list))
            or len(raw_bounds) != 2
            or isinstance(raw_bounds[0], bool)
            or isinstance(raw_bounds[1], bool)
        ):
            raise ReferenceCalibrationStudyError(
                f"Safety limits for {parameter} must contain two finite positive values"
            )
        lower, upper = float(raw_bounds[0]), float(raw_bounds[1])
        if not math.isfinite(lower) or not math.isfinite(upper) or lower <= 0 or upper <= lower:
            raise ReferenceCalibrationStudyError(
                f"Safety limits for {parameter} must be finite, positive, and ordered"
            )
        normalized[parameter] = (lower, upper)
    return normalized


def _search_extension_series(root: Path) -> tuple[Path, int]:
    """Return the immutable first study and the current successor depth."""

    current = root.resolve()
    visited: set[Path] = set()
    depth = 0
    while True:
        if current in visited:
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension lineage contains a cycle"
            )
        visited.add(current)
        manifest = _read_json(current / STUDY_MANIFEST, "calibration study manifest")
        extension_source = manifest.get("search_extension_source")
        if not isinstance(extension_source, Mapping):
            return current, depth
        source = Path(str(extension_source.get("study_directory", ""))).expanduser().resolve()
        if not source.is_dir():
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension source directory is absent"
            )
        current = source
        depth += 1


def next_reference_calibration_search_extension_destination(
    source_study_directory: Path | str,
) -> Path:
    """Return the deterministic non-overwriting sibling for the next extension."""

    source_root = Path(source_study_directory).expanduser().resolve()
    if not source_root.is_dir():
        raise ReferenceCalibrationStudyError(
            f"Calibration study directory does not exist: {source_root}"
        )
    _verify_manifest(source_root)
    series_root, depth = _search_extension_series(source_root)
    return series_root.with_name(f"{series_root.name}-extension-{depth + 1:02d}")


def latest_reference_calibration_search_extension_directory(
    study_directory: Path | str,
) -> Path:
    """Return the newest deterministic successor in one immutable study series.

    The returned path is only discovered here. Callers still load the study through
    :func:`load_reference_calibration_study`, which verifies its complete hash-bound
    lineage before any selected configuration is trusted.
    """

    root = Path(study_directory).expanduser().resolve()
    if not root.is_dir():
        raise ReferenceCalibrationStudyError(f"Calibration study directory does not exist: {root}")
    series_root, _depth = _search_extension_series(root)
    pattern = re.compile(rf"{re.escape(series_root.name)}-extension-(?P<round>[0-9]{{2,}})")
    successors: dict[int, Path] = {}
    try:
        siblings = tuple(series_root.parent.iterdir())
    except OSError as error:
        raise ReferenceCalibrationStudyError(
            f"Could not inspect calibration search-extension series: {error}"
        ) from error
    for sibling in siblings:
        if not sibling.is_dir():
            continue
        match = pattern.fullmatch(sibling.name)
        if match is None:
            continue
        round_number = int(match.group("round"))
        if round_number < 1 or round_number in successors:
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension series contains an ambiguous round"
            )
        successors[round_number] = sibling.resolve()
    if not successors:
        from diffeoforge.reference_sequential_fit import resume_directory

        return resume_directory(series_root)
    rounds = sorted(successors)
    if rounds != list(range(1, rounds[-1] + 1)):
        raise ReferenceCalibrationStudyError(
            "Calibration search-extension series contains a missing round"
        )
    from diffeoforge.reference_sequential_fit import resume_directory

    return resume_directory(successors[rounds[-1]])


def _load_events(root: Path) -> tuple[dict[str, Any], ...]:
    # Only the preparing thread sees the next stage before all of its
    # retained-fit references have passed the regular loader's checks.
    batch = getattr(_LOAD_CONTEXT, "stage_batch", None)
    if batch is not None and batch[0] == root:
        return tuple(batch[1])
    with _REVIEW_LOCK:
        return _load_events_unlocked(root)


def _load_events_unlocked(root: Path) -> tuple[dict[str, Any], ...]:
    path = root / STUDY_EVENTS
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ReferenceCalibrationStudyError(
            f"Could not read calibration event ledger: {error}"
        ) from error
    events: list[dict[str, Any]] = []
    previous_hash: str | None = None
    for index, line in enumerate(lines):
        try:
            event = json.loads(line)
        except json.JSONDecodeError as error:
            raise ReferenceCalibrationStudyError(
                f"Invalid calibration event JSON at line {index + 1}"
            ) from error
        if not isinstance(event, dict):
            raise ReferenceCalibrationStudyError(
                f"Calibration event line {index + 1} is not an object"
            )
        recorded_hash = event.pop("event_hash", None)
        if event.get("sequence") != index or event.get("previous_hash") != previous_hash:
            raise ReferenceCalibrationStudyError(
                f"Calibration event chain is broken at line {index + 1}"
            )
        expected_hash = _canonical_hash(event)
        event["event_hash"] = recorded_hash
        if recorded_hash != expected_hash:
            raise ReferenceCalibrationStudyError(
                f"Calibration event hash differs at line {index + 1}"
            )
        if "adaptive_checks_resume" in event:
            from diffeoforge.reference_qualification_resume import validate_adaptive_start

            validate_adaptive_start(events, event)
        previous_hash = str(recorded_hash)
        events.append(event)
    if not events or events[0].get("event") != "study_created":
        raise ReferenceCalibrationStudyError(
            "Calibration event ledger does not start with study_created"
        )
    return tuple(events)


@contextmanager
def _journal_writer(root):
    """Lock a stable directory identity, never the journal replaced at publication."""
    from diffeoforge.private_runs import _LeaseHeld

    root = Path(root).resolve()
    with _REVIEW_LOCK, ExitStack() as stack:
        held = getattr(_LOAD_CONTEXT, "writers", ())
        if root in held:
            yield
            return
        if os.name == "nt":
            from diffeoforge.run_ownership import _windows_lease

            identity = root.stat()
        else:
            import fcntl

            descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            stack.callback(os.close, descriptor)
        deadline = time.monotonic() + 10
        while True:
            try:
                if os.name == "nt":
                    stack.enter_context(_windows_lease(identity))
                else:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (_LeaseHeld, BlockingIOError) as error:
                if time.monotonic() >= deadline:
                    raise ReferenceCalibrationStudyError(
                        "Another process is saving this pilot. Reload and retry."
                    ) from error
                time.sleep(0.02)
        _LOAD_CONTEXT.writers = (*held, root)
        try:
            yield
        finally:
            _LOAD_CONTEXT.writers = held


@contextmanager
def _review_writer(root):
    """An extension owns its events and shares the first study's review chain."""
    series_root, _ = _search_extension_series(root)
    with _journal_writer(series_root), _journal_writer(root):
        yield series_root


def _publish_events(root, additions):
    """Under the writer lock, retain the exact verified prefix, including line endings."""
    path = root / STUDY_EVENTS
    if path.is_symlink():
        raise ReferenceCalibrationStudyError("Redirected calibration event ledger")
    prefix = path.read_bytes().decode("utf-8") if path.exists() else ""
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    suffix = "".join(_canonical_json(record) + "\n" for record in additions)
    write_text_safely(path, prefix + suffix, overwrite=True)


def _commit_stage_events(root, previous, additions):
    """Publish a staged batch only against the chain used to construct it."""
    with _journal_writer(root):
        if previous != _load_events_unlocked(root):
            raise ReferenceCalibrationStudyError("Stage ledger changed during preparation")
        _publish_events(root, additions)


@contextmanager
def _stage_publication(root, decision_hash):
    """Make stage_prepared and any retained fit visible in one ledger update."""
    previous = _load_events(root)
    if (
        previous[-1]["event"] != "stage_selected"
        or previous[-1]["event_hash"] != decision_hash
        or hasattr(_LOAD_CONTEXT, "stage_batch")
    ):
        raise ReferenceCalibrationStudyError("Expected a single pending stage decision")
    events = list(previous)
    _LOAD_CONTEXT.stage_batch = root, events
    try:
        yield
    finally:
        del _LOAD_CONTEXT.stage_batch
    _commit_stage_events(root, previous, events[len(previous):])


def _append_event(root: Path, event: str, payload: Mapping[str, object]) -> dict[str, Any]:
    with _journal_writer(root):
        return _append_event_unlocked(root, event, payload)


def _append_event_unlocked(root: Path, event: str, payload: Mapping[str, object]) -> dict[str, Any]:
    events = _load_events(root) if (root / STUDY_EVENTS).exists() else ()
    record: dict[str, Any] = {
        "event_version": EVENT_VERSION,
        "sequence": len(events),
        "previous_hash": events[-1]["event_hash"] if events else None,
        "event": event,
        **dict(payload),
    }
    record["event_hash"] = _canonical_hash(record)
    if "adaptive_checks_resume" in record:
        from diffeoforge.reference_qualification_resume import validate_adaptive_start

        validate_adaptive_start(events, record)
    try:
        batch = getattr(_LOAD_CONTEXT, "stage_batch", None)
        if batch is not None and batch[0] == root:
            batch[1].append(record)
            return record
        _publish_events(root, [record])
    except OSError as error:
        raise ReferenceCalibrationStudyError(
            f"Could not append calibration event: {error}"
        ) from error
    return record


def _validated_outward_safety_limits(
    limits: Mapping[str, tuple[float, float]] | None,
) -> dict[str, tuple[float, float]] | None:
    """Check the feasibility intervals an unattended outward search may explore.

    These intervals are the researcher's declaration that a parameter stops being
    anatomically meaningful beyond them.  They are the only thing that terminates
    an automatic outward search whose comparison score keeps preferring the
    outermost candidate, so they are validated strictly rather than coerced.
    """

    if limits is None:
        return None
    if not isinstance(limits, Mapping) or not limits:
        raise ValueError("Outward safety limits must be a non-empty mapping")
    validated: dict[str, tuple[float, float]] = {}
    for parameter, bounds in limits.items():
        if not isinstance(parameter, str) or not parameter:
            raise ValueError("Each outward safety limit must name a parameter")
        if isinstance(bounds, (str, bytes)) or len(tuple(bounds)) != 2:
            raise ValueError(f"Outward safety limit for {parameter!r} must be a (low, high) pair")
        low, high = (float(value) for value in bounds)
        if not math.isfinite(low) or not math.isfinite(high):
            raise ValueError(f"Outward safety limit for {parameter!r} must be finite")
        if low <= 0.0 or high <= 0.0:
            raise ValueError(f"Outward safety limit for {parameter!r} must be positive")
        if low >= high:
            raise ValueError(
                f"Outward safety limit for {parameter!r} must be an increasing interval"
            )
        validated[parameter] = (low, high)
    return validated


DEFAULT_OUTWARD_SAFETY_FACTOR = 4.0


def default_outward_safety_limits(
    plan: ReferenceCalibrationPlan,
    *,
    factor: float = DEFAULT_OUTWARD_SAFETY_FACTOR,
) -> dict[str, tuple[float, float]]:
    """Derive feasibility intervals from the tested grid, without inventing scale.

    Each interval spans ``factor`` times outward from the smallest and largest value
    the plan already tests for that parameter. The result is a deterministic
    starting proposal for an unattended outward search; it is displayed before the
    researcher authorizes it and is never applied silently.
    """

    if not isinstance(factor, (int, float)) or isinstance(factor, bool):
        raise TypeError("Outward safety factor must be a number")
    if not math.isfinite(float(factor)) or float(factor) <= 1.0:
        raise ValueError("Outward safety factor must be greater than one")
    observed: dict[str, list[float]] = {}
    for stage in plan.stages:
        for candidate in stage.candidates:
            for parameter, value in candidate.values.items():
                numeric = float(value)
                if not math.isfinite(numeric) or numeric <= 0.0:
                    continue
                observed.setdefault(parameter, []).append(numeric)
    limits: dict[str, tuple[float, float]] = {}
    for parameter, values in observed.items():
        if len(values) < 2:
            continue
        limits[parameter] = (min(values) / float(factor), max(values) * float(factor))
    return limits


def _outward_budget_exhausted_reason(
    boundary_parameters: tuple[str, ...],
    limits: Mapping[str, tuple[float, float]] | None,
) -> str:
    """Explain in the recorded selection why no further outward evidence exists."""

    declared = ", ".join(
        f"{parameter} in [{low:g}, {high:g}]"
        for parameter, (low, high) in sorted((limits or {}).items())
    )
    reached = ", ".join(boundary_parameters) or "the tested boundary"
    return (
        "Unattended outward search exhausted: the preferred candidate still sits on "
        f"{reached}, and the next outward neighbors would leave the feasibility "
        f"limits declared before the run ({declared}). The boundary candidate below "
        "was recorded so the pilot could finish; it is NOT an enclosed optimum. Treat "
        "a repeated boundary win as evidence that the comparison score, not the "
        "anatomy, is driving the result, and review the residuals and reconstructions "
        "before using these values. "
    )


def _find_plan(config: Mapping[str, Any]) -> ReferenceCalibrationPlan:
    try:
        provenance = config["project"]["parameter_provenance"]["recommendation"]["calibration_plan"]
    except (KeyError, TypeError) as error:
        raise ReferenceCalibrationStudyError(
            "The project has no transparent calibration plan. Analyze aligned "
            "meshes and create the plan first."
        ) from error
    if not isinstance(provenance, Mapping):
        raise ReferenceCalibrationStudyError("The stored calibration plan is not a mapping")
    return reference_calibration_plan_from_provenance(provenance)


def _candidate_configuration(
    source_config: Mapping[str, Any],
    *,
    root: Path,
    candidate_directory: Path,
    template_relative: str,
    subject_directory_relative: str,
    selected_values: Mapping[str, float],
    candidate: CalibrationCandidate,
    template_diagonal: float,
    pilot_max_iterations: int,
) -> dict[str, Any]:
    config = copy.deepcopy(dict(source_config))
    values = dict(selected_values)
    values.update(candidate.values)
    config["project"]["name"] = (
        f"{source_config['project']['name']} calibration {candidate.candidate_id}"
    )
    config["input"]["directory"] = os.path.relpath(
        root / subject_directory_relative,
        candidate_directory,
    ).replace("\\", "/")
    config["input"]["template"] = os.path.relpath(
        root / template_relative,
        candidate_directory,
    ).replace("\\", "/")
    config["input"]["subject_pattern"] = "*.vtk"
    config["output"]["directory"] = "./runs"
    set_study_iteration_budget(config, pilot_max_iterations)
    parameter_targets = {
        "attachment_kernel_width": ("attachment", "kernel_width"),
        "deformation_kernel_width": ("deformation", "kernel_width"),
        "initial_control_point_spacing": (
            "deformation",
            "initial_control_point_spacing",
        ),
    }
    for name, value in values.items():
        normalized = float(value)
        if name == "noise_std":
            config["model"]["noise_std"] = normalized
        elif name == "timepoints":
            config["model"]["deformation"]["timepoints"] = int(normalized)
        elif name in parameter_targets:
            group, key = parameter_targets[name]
            config["model"][group][key] = normalized
        else:
            raise ReferenceCalibrationStudyError(f"Unsupported calibration parameter: {name}")
        if name != "timepoints":
            config["project"]["parameter_provenance"]["ratios"][name] = (
                normalized / template_diagonal
            )
            config["project"]["parameter_provenance"]["sources"][name] = "absolute_override"
    validate_schema(config)
    return config


def _publish_preparation(root: Path, staging: Path) -> None:
    """Verify every existing file before publishing missing files exclusively.

    Only the specific stage subtrees in staging belong to this transition.
    Empty directories and matching files can be left by older versions.
    Never adopt an unknown subtree (in particular, a candidate's runs).
    """
    missing: list[tuple[Path, Path]] = []
    expected: dict[Path, str] = {}
    for source in staging.rglob("*"):
        relative = source.relative_to(staging)
        target = root / relative
        if target.is_symlink() or target.resolve() != target:
            raise ReferenceCalibrationStudyError(f"Redirected preparation path: {target}")
        if source.is_dir():
            if target.exists() and (
                not target.is_dir()
                or (len(relative.parts) > 1 and
                    any(not (source / child.name).exists() for child in target.iterdir()))
            ):
                raise ReferenceCalibrationStudyError(f"Conflicting preparation directory: {target}")
            continue
        digest = sha256_file(source)
        expected[target] = digest
        if target.exists():
            if not target.is_file() or sha256_file(target) != digest:
                raise ReferenceCalibrationStudyError(f"Conflicting preparation file: {target}")
        else:
            missing.append((source, target))
    for source, target in missing:
        target.parent.mkdir(parents=True, exist_ok=True)
        # rename on Windows and link on POSIX both fail if another file won.
        if os.name == "nt":
            source.rename(target)
        else:
            os.link(source, target)
    if any(sha256_file(path) != digest for path, digest in expected.items()):
        raise ReferenceCalibrationStudyError("Stage files changed during preparation")


def _prepare_stage(
    root: Path,
    manifest: Mapping[str, Any],
    plan: ReferenceCalibrationPlan,
    stage: CalibrationStage,
    selected_values: Mapping[str, float],
    continuation_source: ReferenceCalibrationStudySnapshot | None = None,
    continuation_candidate_id: str | None = None,
    decision_hash: str | None = None,
) -> dict[str, object]:
    if continuation_source is None:
        payload = _render_stage(root, root, manifest, stage, selected_values, None, None)
        return _append_event(root, "stage_prepared", payload)
    # Construct against the eventual paths but write into a fresh private
    # directory. Even a failed copy cannot leave a partial canonical seed.
    with tempfile.TemporaryDirectory(dir=root, prefix=".preparing-") as work:
        staging = Path(work)
        payload = _render_stage(
            root, staging, manifest, stage, selected_values,
            continuation_source, continuation_candidate_id,
        )
        # A long copy can outlive a change to the review journal or receipts.
        # Recheck the selected evidence before adopting any files from a retry.
        current = load_reference_calibration_study(root)
        if (
            current.status != "preparation_pending"
            or current.plan != plan
            or current.current_stage != continuation_source.current_stage
            or current.candidates != continuation_source.candidates
            or current.visual_reviews != continuation_source.visual_reviews
            or current.selected_values != selected_values
            or current.selected_candidate_ids.get(current.current_stage.stage_id)
            != continuation_candidate_id
        ):
            raise ReferenceCalibrationStudyError("Stage evidence changed during preparation")
        with _stage_publication(root, decision_hash):
            _publish_preparation(root, staging)
            prepared_event = _append_event(root, "stage_prepared", payload)
            ready = load_reference_calibration_study(root)
            if stage.order in (2, 3):
                from diffeoforge.reference_stage_retention import register_previous_fit

                register_previous_fit(ready)
    return prepared_event


def _render_stage(
    root: Path,
    destination: Path,
    manifest: Mapping[str, Any],
    stage: CalibrationStage,
    selected_values: Mapping[str, float],
    continuation_source: ReferenceCalibrationStudySnapshot | None,
    continuation_candidate_id: str | None,
) -> dict[str, object]:
    source_config = load_config(_safe_study_path(root, manifest["source_config"]["copy"]))
    stage_directory = Path("stages") / f"{stage.order:02d}-{stage.stage_id}"
    if any(Path(name).name != name or name in {"", ".", ".."}
           for name in (stage.stage_id, *(c.candidate_id for c in stage.candidates))):
        raise ReferenceCalibrationStudyError("Invalid stage or candidate directory")
    seed = None
    if continuation_source is not None:
        from diffeoforge.reference_adaptive_calibration import bind_learned_seed

        seed_root = destination / "stage-seeds" / stage.stage_id
        seed = bind_learned_seed(continuation_source, continuation_candidate_id, seed_root)
        for record in seed["files"].values():
            record["copy"] = _relative_path(destination, seed_root / record["copy"])
    records: list[dict[str, object]] = []
    for candidate in stage.candidates:
        candidate_directory = root / stage_directory / candidate.candidate_id
        output = destination / stage_directory / candidate.candidate_id
        output.mkdir(parents=True, exist_ok=False)
        config = _candidate_configuration(
            source_config,
            root=root,
            candidate_directory=candidate_directory,
            template_relative=str(manifest["inputs"]["template"]["copy"]),
            subject_directory_relative=str(manifest["inputs"]["subject_directory"]),
            selected_values=selected_values,
            candidate=candidate,
            template_diagonal=float(manifest["template_diagonal"]),
            pilot_max_iterations=int(manifest["pilot_max_iterations"]),
        )
        from diffeoforge.reference_adaptive_calibration import configure_adaptive_trial

        if seed is not None:
            from diffeoforge.reference_adaptive_calibration import apply_seed

            deformation = config["model"]["deformation"]
            old = seed["deformation"]
            changed_grid = (
                deformation["initial_control_point_spacing"] != old["initial_control_point_spacing"]
            )
            compatible = not changed_grid and deformation["kernel_width"] == old["kernel_width"]
            apply_seed(
                config,
                root=root,
                candidate_directory=candidate_directory,
                seed=seed,
                initialization="warm" if compatible else "zero",
                regenerate_controls=changed_grid,
            )
            config["optimization"] = copy.deepcopy(seed["optimization"])
            config["optimization"]["max_iterations"] = max(
                int(manifest["pilot_max_iterations"]), seed["optimization"]["max_iterations"]
            )
        configure_adaptive_trial(
            config,
            root=root,
            candidate_directory=candidate_directory,
            manifest=manifest,
            candidate_id=candidate.candidate_id,
        )
        if manifest.get("fit_search"):
            from diffeoforge.reference_fit_search import configure_trial

            configure_trial(config, root, candidate_directory, manifest, candidate.candidate_id)
        if manifest.get("control_density"):
            from diffeoforge.reference_control_density import configure_trial as configure_density

            configure_density(config, root, manifest, candidate.candidate_id)
        from diffeoforge.reference_attachment_comparison import configure as configure_method

        configure_method(config, root, manifest, candidate.candidate_id)
        from diffeoforge.reference_surface_gather import prepare_candidate
        from diffeoforge.regional_continuation import marker as numerical_successor
        from diffeoforge.regional_coordinates import prepare_new as prepare_coordinates

        prepare_candidate(config, manifest.get("attachment_comparison") or {})
        prepare_coordinates(config, output,
            same_objective=bool(numerical_successor(manifest.get('attachment_comparison') or {})))
        if output != candidate_directory and (output / "optimizer-coordinates.npy").exists():
            config["project"]["parameter_provenance"]["regional_conditioning"]["matrix"] = str(
                candidate_directory / "optimizer-coordinates.npy"
            )
        from diffeoforge.pilot_preview_configuration import mark as mark_live_preview
        from diffeoforge.pilot_transport import mark as mark_transport

        mark_live_preview(config, manifest)
        mark_transport(config, manifest)
        config_path = output / "atlas.yaml"
        _write_yaml(config_path, config, overwrite=False)
        records.append(
            {
                "candidate_id": candidate.candidate_id,
                "config": _relative_path(destination, config_path),
                "config_sha256": sha256_file(config_path),
                "parameter_values": candidate.values,
                "locked_values": dict(selected_values),
            }
        )
    return {
        "stage_id": stage.stage_id,
        "stage_order": stage.order,
        "candidates": records,
        **({"continuation_seed": seed} if seed is not None else {}),
    }


def create_reference_calibration_study(
    config_path: Path | str,
    study_directory: Path | str,
    *,
    pilot_max_iterations: int = 150,
    fit_search: Mapping[str, Any] | None = None,
    plan_override: ReferenceCalibrationPlan | None = None,
    attachment_comparison: Mapping[str, Any] | None = None,
    portable_inputs: Mapping[str, str] | None = None,
    width_refinement_history: Mapping[str, Any] | None = None,
) -> ReferenceCalibrationStudySnapshot:
    """Create an immutable-input staged study without launching Deformetrica."""

    if (
        isinstance(pilot_max_iterations, bool)
        or not isinstance(pilot_max_iterations, int)
        or pilot_max_iterations < 1
    ):
        raise ValueError("pilot_max_iterations must be a positive integer")
    source = Path(config_path).expanduser().resolve()
    config = load_config(source)
    plan = plan_override or _find_plan(config)
    inputs = validate_input_paths(config, source)
    by_name = {path.name: path for path in inputs.subjects}
    selected_paths: list[Path] = []
    for selected in plan.selected_pilot_subjects:
        path = by_name.get(selected.filename)
        if path is None:
            raise ReferenceCalibrationStudyError(
                f"Selected pilot subject is absent: {selected.filename}"
            )
        if sha256_file(path) != selected.sha256:
            raise ReferenceCalibrationStudyError(
                f"Selected pilot subject changed after planning: {selected.filename}"
            )
        selected_paths.append(path)
    if sha256_file(inputs.template) != plan.template_sha256:
        raise ReferenceCalibrationStudyError("Template bytes changed after calibration planning")
    root = Path(study_directory).expanduser().resolve()
    if root.exists():
        raise ReferenceCalibrationStudyError(
            f"Calibration study destination already exists: {root}"
        )
    root.mkdir(parents=True)
    try:
        source_copy = root / "source" / "atlas.yaml"
        _copy_bound(source, source_copy, sha256_file(source))
        if plan.qc_recalibration_source:
            request_path = source.parent / "qc-request.json"
            request = _read_json(request_path, "QC recalibration request")
            if _canonical_hash(request) != dict(plan.qc_recalibration_source)["request_sha256"]:
                raise ReferenceCalibrationStudyError("QC recalibration request binding differs")
            _copy_bound(
                request_path, root / "source" / "qc-request.json", sha256_file(request_path)
            )
        template_copy = root / "inputs" / "template" / inputs.template.name
        _copy_bound(inputs.template, template_copy, plan.template_sha256)
        subject_records: list[dict[str, object]] = []
        for selected, path in zip(plan.selected_pilot_subjects, selected_paths, strict=True):
            destination = root / "inputs" / "subjects" / path.name
            _copy_bound(path, destination, selected.sha256)
            subject_records.append(
                {
                    "filename": path.name,
                    "copy": _relative_path(root, destination),
                    "sha256": selected.sha256,
                }
            )
        template_diagonal = float(config["model"]["attachment"]["kernel_width"]) / float(
            config["project"]["parameter_provenance"]["ratios"]["attachment_kernel_width"]
        )
        if not math.isfinite(template_diagonal) or template_diagonal <= 0:
            raise ReferenceCalibrationStudyError(
                "Could not reconstruct the template diagonal from project provenance"
            )
        launcher = launcher_identity(config["runtime"]["launcher"])
        manifest: dict[str, object] = {
            "study_version": STUDY_VERSION,
            "study_id": f"reference-calibration-{uuid4().hex[:12]}",
            "plan_fingerprint": plan.fingerprint,
            "plan": plan.provenance,
            "pilot_max_iterations": pilot_max_iterations,
            "template_diagonal": template_diagonal,
            "launcher": launcher,
            "source_config": {
                "original_path": str(source),
                "copy": _relative_path(root, source_copy),
                "sha256": sha256_file(source_copy),
            },
            "inputs": {
                "template": {
                    "copy": _relative_path(root, template_copy),
                    "sha256": plan.template_sha256,
                },
                "subject_directory": "inputs/subjects",
                "subjects": subject_records,
                "full_cohort": {
                    "directory": str(inputs.input_directory),
                    "template": str(inputs.template),
                    "subject_pattern": str(config["input"]["subject_pattern"]),
                },
            },
            "scientific_boundary": (
                "DiffeoForge may use its published balanced score for an automatic "
                "provisional recommendation, but never represents that score as "
                "automatic anatomical approval or final scientific validation."
            ),
        }
        if width_refinement_history is not None:
            manifest["width_refinement_history"] = dict(width_refinement_history)
        if portable_inputs is not None:
            # Width refinements publish the seed and pilot together. Do not
            # seal temporary absolute paths in the immutable study manifest.
            manifest["portable_inputs"] = dict(portable_inputs)
            manifest["source_config"]["original_path"] = _relative_path(root.parent, source)
            cohort = manifest["inputs"]["full_cohort"]
            cohort["directory"] = _relative_path(root.parent, inputs.input_directory)
            cohort["template"] = _relative_path(root.parent, inputs.template)
        if fit_search is not None:
            from diffeoforge.reference_fit_search import prepare_working_targets

            manifest["fit_search"] = prepare_working_targets(root, manifest, dict(fit_search))
        if attachment_comparison is not None:
            from diffeoforge.reference_attachment_comparison import prepare_controls

            # This fresh child has no manifest/journal yet. Stage only new
            # assets while sharing checks of its immutable parent graph;
            # exit before sealing the child and writing any journal event.
            with calibration_verification_scope():
                manifest["attachment_comparison"] = prepare_controls(
                    root, manifest, dict(attachment_comparison)
                )
        _write_json(root / STUDY_MANIFEST, manifest, overwrite=False)
        write_text_safely(
            root / STUDY_DIGEST,
            sha256_file(root / STUDY_MANIFEST) + "\n",
            overwrite=False,
        )
        _append_event(
            root,
            "study_created",
            {
                "study_id": manifest["study_id"],
                "plan_fingerprint": plan.fingerprint,
                "manifest_sha256": sha256_file(root / STUDY_MANIFEST),
            },
        )
        _prepare_stage(root, manifest, plan, plan.stages[0], {})
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return load_reference_calibration_study(root)


def create_reference_calibration_search_extension_study(
    source_study_directory: Path | str,
    study_directory: Path | str,
    *,
    safety_limits: Mapping[str, tuple[float, float]],
    outward_steps: int = 2,
    fit_center_candidate_id: str | None = None,
    adaptive_context: Mapping[str, Any] | None = None,
    continuation_context: Mapping[str, Any] | None = None,
    confirm_full_targets: bool = False,
    reopen_completed: bool = False,
) -> ReferenceCalibrationStudySnapshot:
    """Create an immutable successor that runs only new outward candidates.

    Completed source-stage metrics are imported with their event hashes. The
    successor prepares configs for the combined candidate set, marks preserved
    source candidates complete, and leaves only the outward additions pending.
    """

    source_root = Path(source_study_directory).expanduser().resolve()
    source_snapshot = (
        completed_pilot_refinement_view(source_root) if reopen_completed
        else load_reference_calibration_study(source_root)
    )
    if reopen_completed and continuation_context is None:
        raise ReferenceCalibrationStudyError("Completed refinement needs one selected continuation")
    if source_snapshot.plan.qc_recalibration_source:
        raise ReferenceCalibrationStudyError(
            "QC recalibration uses a bounded grid; review the failed fit or template "
            "before proposing another study"
        )
    if source_snapshot.status != "awaiting_review" or source_snapshot.current_stage is None:
        raise ReferenceCalibrationStudyError(
            "Search extension requires a completed stage awaiting review"
        )
    if not reopen_completed and any(
        candidate.status != "completed" for candidate in source_snapshot.candidates
    ):
        raise ReferenceCalibrationStudyError(
            "Search extension requires every source candidate to be completed"
        )
    assessment = assess_reference_calibration_snapshot(source_snapshot)
    if (
        adaptive_context is None
        and continuation_context is None
        and fit_center_candidate_id is None
        and assessment.search_range_status != "not_bounded"
    ):
        raise ReferenceCalibrationStudyError(
            "Search extension requires a source assessment marked not_bounded"
        )
    if fit_center_candidate_id is not None:
        center = next(
            (c for c in source_snapshot.candidates if c.candidate_id == fit_center_candidate_id),
            None,
        )
        if (
            center is None
            or center.metrics is None
            or not center.metrics.get("converged")
            or center.metrics.get("invalid_face_count") != 0
        ):
            raise ReferenceCalibrationStudyError(
                "Fit refinement requires a completed, converged, geometrically valid center"
            )
    if continuation_context is not None:
        from diffeoforge.adaptive_calibration import FIT_PARAMETERS
        from diffeoforge.reference_adaptive_calibration import propose_selected_continuation

        if (continuation_context.get("confirm_full_targets") is True) != confirm_full_targets:
            raise ReferenceCalibrationStudyError("Confirmation context differs from target scope")

        center_id = continuation_context.get("candidate_id")
        center = next((c for c in source_snapshot.candidates if c.candidate_id == center_id), None)
        planned = next(
            (c for c in source_snapshot.current_stage.candidates if c.candidate_id == center_id),
            None,
        )
        if (
            center is None
            or planned is None
            or not center.metrics
            or center.metrics.get("invalid_face_count") != 0
            or (
                center.metrics.get("optimizer_stop_signal")
                not in {"maximum_iterations", "tolerance_threshold"}
                and not (
                    reopen_completed
                    and center.metrics.get("metric_version") == "fixed-state-resolution-adoption-v1"
                    and center.metrics.get("optimizer_stop_signal")
                    == "not_run_fixed_state_evaluation"
                )
            )
        ):
            raise ReferenceCalibrationStudyError(
                "Continuation needs a valid completed optimizer state"
            )
        values = {
            **source_snapshot.plan.effective_values,
            **source_snapshot.selected_values,
            **planned.values,
        }
        expected_values = {k: values[k] for k in FIT_PARAMETERS}
        if continuation_context.get("finer_surface") is True:
            if not _verify_manifest(source_root).get("fit_search"):
                raise ReferenceCalibrationStudyError(
                    "Surface refinement needs a bounded fit search"
                )
            for key in ("attachment_kernel_width", "noise_std"):
                expected_values[key] /= 2
        if continuation_context.get("values") != expected_values:
            raise ReferenceCalibrationStudyError(
                "Continuation settings differ from the selected fit"
            )
        if "timepoints" in continuation_context:
            expected_timepoints = int(planned.values.get(
                "timepoints", load_config(center.config_path)["model"]["deformation"]["timepoints"]
            ))
            if continuation_context["timepoints"] != expected_timepoints:
                raise ReferenceCalibrationStudyError("Continuation changed the selected time grid")
        proposal = propose_selected_continuation(
            source_snapshot.plan, assessment, continuation_context
        )
    elif adaptive_context is not None:
        from diffeoforge.adaptive_calibration import AdaptiveSearchPolicy
        from diffeoforge.reference_adaptive_calibration import propose_adaptive_fit, study_context

        verified_context = study_context(
            source_snapshot, policy=AdaptiveSearchPolicy(**adaptive_context["policy"])
        )
        if dict(adaptive_context) != verified_context:
            raise ReferenceCalibrationStudyError("Adaptive context differs from bound evidence")
        proposal = propose_adaptive_fit(source_snapshot.plan, assessment, verified_context)
    else:
        proposal = (
            propose_calibration_fit_refinement(
                source_snapshot.plan,
                assessment,
                source_candidate_id=fit_center_candidate_id,
                selected_values=source_snapshot.selected_values,
            )
            if fit_center_candidate_id is not None
            else propose_calibration_search_extension(
                source_snapshot.plan,
                assessment,
                outward_steps=outward_steps,
            )
        )
    boundary_parameters = {
        boundary.split(":", maxsplit=1)[0] for boundary in proposal.boundary_parameters
    }
    if set(safety_limits) != boundary_parameters:
        raise ReferenceCalibrationStudyError(
            "Safety limits must match the boundary parameters exactly; expected="
            f"{sorted(boundary_parameters)}, observed={sorted(safety_limits)}"
        )
    normalized_limits = _normalized_search_extension_safety_limits({"safety_limits": safety_limits})
    inherited_series_limits = source_snapshot.search_extension_safety_limits
    if inherited_series_limits is None:
        series_limits = dict(normalized_limits)
    else:
        series_limits = dict(inherited_series_limits)
        missing_limits = boundary_parameters - set(series_limits)
        changed_limits = {
            parameter
            for parameter, bounds in normalized_limits.items()
            if parameter in series_limits and bounds != series_limits[parameter]
        }
        if missing_limits or changed_limits:
            raise ReferenceCalibrationStudyError(
                "Search-extension safety limits differ from the declared series limits: "
                f"missing={sorted(missing_limits)}, changed={sorted(changed_limits)}"
            )
    for candidate in proposal.candidates:
        for parameter, (lower, upper) in normalized_limits.items():
            if parameter not in candidate.values:
                continue
            value = candidate.values[parameter]
            if value < lower or value > upper:
                raise ReferenceCalibrationStudyError(
                    f"Safety limit reached before proposed {candidate.candidate_id}: "
                    f"{parameter}={value:.12g} is outside [{lower:.12g}, {upper:.12g}]"
                )
    successor_plan = bind_calibration_search_extension_plan(
        source_snapshot.plan,
        assessment,
        proposal,
    )
    source_manifest = _verify_manifest(source_root)
    series_root, source_extension_depth = _search_extension_series(source_root)
    extension_round = source_extension_depth + 1
    source_events = _load_events(source_root)
    source_by_id = {candidate.candidate_id: candidate for candidate in source_snapshot.candidates}
    source_completed_events = {
        str(event["candidate_id"]): event
        for event in source_events
        if event.get("event") == "candidate_completed"
        and event.get("stage_id") == source_snapshot.current_stage.stage_id
    }
    root = Path(study_directory).expanduser().resolve()
    if root.exists():
        raise ReferenceCalibrationStudyError(
            f"Calibration study destination already exists: {root}"
        )
    root.mkdir(parents=True)
    try:
        source_config = load_config(
            _safe_study_path(source_root, source_manifest["source_config"]["copy"])
        )
        source_config = copy.deepcopy(dict(source_config))
        source_config["project"]["parameter_provenance"]["recommendation"]["calibration_plan"] = (
            successor_plan.provenance
        )
        validate_schema(source_config)
        source_copy = root / "source" / "atlas.yaml"
        source_copy.parent.mkdir(parents=True)
        _write_yaml(source_copy, source_config, overwrite=False)

        source_template = _safe_study_path(
            source_root, source_manifest["inputs"]["template"]["copy"]
        )
        template_copy = root / "inputs" / "template" / source_template.name
        _copy_bound(
            source_template,
            template_copy,
            str(source_manifest["inputs"]["template"]["sha256"]),
        )
        subject_records: list[dict[str, object]] = []
        for source_record in source_manifest["inputs"]["subjects"]:
            source_subject = _safe_study_path(source_root, source_record["copy"])
            destination = root / "inputs" / "subjects" / source_subject.name
            _copy_bound(source_subject, destination, str(source_record["sha256"]))
            subject_records.append(
                {
                    "filename": source_subject.name,
                    "copy": _relative_path(root, destination),
                    "sha256": str(source_record["sha256"]),
                }
            )
        manifest: dict[str, object] = {
            "study_version": STUDY_VERSION,
            "study_id": f"reference-calibration-extension-{uuid4().hex[:12]}",
            "plan_fingerprint": successor_plan.fingerprint,
            "plan": successor_plan.provenance,
            "pilot_max_iterations": int(source_manifest["pilot_max_iterations"]),
            "template_diagonal": float(source_manifest["template_diagonal"]),
            "launcher": dict(source_manifest["launcher"]),
            "source_config": {
                "original_path": str(source_copy),
                "copy": _relative_path(root, source_copy),
                "sha256": sha256_file(source_copy),
            },
            "inputs": {
                "template": {
                    "copy": _relative_path(root, template_copy),
                    "sha256": sha256_file(template_copy),
                },
                "subject_directory": "inputs/subjects",
                "subjects": subject_records,
                "full_cohort": dict(source_manifest["inputs"]["full_cohort"]),
            },
            "search_extension_source": {
                "completed_pilot_refinement": reopen_completed,
                "study_directory": str(source_root),
                "study_id": source_snapshot.study_id,
                "manifest_sha256": sha256_file(source_root / STUDY_MANIFEST),
                "terminal_event_hash": source_events[-1]["event_hash"],
                "parent_plan_fingerprint": source_snapshot.plan.fingerprint,
                "source_assessment_fingerprint": assessment.fingerprint,
                "proposal": proposal.as_manifest(),
                "series_root_directory": str(series_root),
                "extension_round": extension_round,
                "safety_limits": {
                    parameter: list(bounds) for parameter, bounds in normalized_limits.items()
                },
                "series_safety_limits": {
                    parameter: list(bounds) for parameter, bounds in series_limits.items()
                },
            },
            "scientific_boundary": (
                "This successor preserves source pilot evidence and runs only "
                "hash-bound outward neighbors within explicit feasibility limits. "
                "It remains a provisional pilot, not biological validation."
            ),
        }
        if source_manifest.get("fit_search"):
            from diffeoforge.reference_fit_search import inherit_search

            manifest["fit_search"] = inherit_search(
                source_root, root, source_manifest, proposal, confirm_full_targets
            )
        elif confirm_full_targets:
            raise ReferenceCalibrationStudyError("Full-target confirmation needs a fit search")
        if adaptive_context is not None or continuation_context is not None:
            from diffeoforge.reference_adaptive_calibration import bind_learned_seed

            manifest["adaptive_seed"] = bind_learned_seed(
                source_snapshot, proposal.source_candidate_id, root
            )
        if (
            adaptive_context is not None
            or continuation_context is not None
            or source_manifest.get("adaptive_protocol")
        ):
            manifest["adaptive_protocol"] = "learned_pilot_seed_v1"
        _write_json(root / STUDY_MANIFEST, manifest, overwrite=False)
        write_text_safely(
            root / STUDY_DIGEST,
            sha256_file(root / STUDY_MANIFEST) + "\n",
            overwrite=False,
        )
        _append_event(
            root,
            "study_created",
            {
                "study_id": manifest["study_id"],
                "plan_fingerprint": successor_plan.fingerprint,
                "manifest_sha256": sha256_file(root / STUDY_MANIFEST),
                "source_study_id": source_snapshot.study_id,
                "source_terminal_event_hash": source_events[-1]["event_hash"],
            },
        )
        control_keys = {
            "event_version",
            "sequence",
            "previous_hash",
            "event",
            "event_hash",
        }
        for event in source_events:
            if event.get("event") != "stage_selected":
                continue
            if reopen_completed and event.get("stage_id") == source_snapshot.current_stage.stage_id:
                continue
            payload = {key: value for key, value in event.items() if key not in control_keys}
            payload["imported_source_event_hash"] = event["event_hash"]
            _append_event(root, "stage_selected", payload)
        current_stage = successor_plan.stages[len(source_snapshot.selected_candidate_ids)]
        _prepare_stage(
            root,
            manifest,
            successor_plan,
            current_stage,
            source_snapshot.selected_values,
        )
        prepared = _prepared_candidates(root, _load_events(root), current_stage.stage_id)
        for candidate in source_snapshot.current_stage.candidates:
            state = source_by_id[candidate.candidate_id]
            source_event = source_completed_events.get(candidate.candidate_id)
            if state.metrics is None or source_event is None:
                if reopen_completed:
                    history = next(
                        (e for e in reversed(source_events)
                         if e.get("candidate_id") == candidate.candidate_id), source_events[0]
                    )
                    _append_event(root, "candidate_history_retained", {
                        "stage_id": current_stage.stage_id,
                        "candidate_id": candidate.candidate_id,
                        "imported_source_event_hash": history["event_hash"],
                        "source_status": state.status, "source_error": state.error,
                    })
                    continue
                raise ReferenceCalibrationStudyError(
                    f"Completed source evidence is absent for {candidate.candidate_id}"
                )
            config_path = _safe_study_path(root, prepared[candidate.candidate_id]["config"])
            evidence_directory = config_path.parent / "source-evidence"
            evidence_directory.mkdir()
            evidence_record = {
                "completed_pilot_refinement": reopen_completed,
                "source_study_directory": str(source_root),
                "source_event_hash": source_event["event_hash"],
                "source_run_directory": (
                    None if state.run_directory is None else str(state.run_directory)
                ),
                "metrics": dict(state.metrics),
            }
            _write_json(
                evidence_directory / "evidence.json",
                evidence_record,
                overwrite=False,
            )
            run_relative = _relative_path(root, evidence_directory)
            _append_event(
                root,
                "candidate_started",
                {
                    "stage_id": current_stage.stage_id,
                    "candidate_id": candidate.candidate_id,
                    "attempt": 1,
                    "request_id": "imported-source-evidence",
                    "run_directory": run_relative,
                    "imported_source_event_hash": source_event["event_hash"],
                },
            )
            _append_event(
                root,
                "candidate_completed",
                {
                    "stage_id": current_stage.stage_id,
                    "candidate_id": candidate.candidate_id,
                    "attempt": 1,
                    "run_directory": run_relative,
                    "metrics": dict(state.metrics),
                    "imported_source_event_hash": source_event["event_hash"],
                },
            )
        # Carry explicit rejections/approvals with their original evidence binding;
        # a successor must never silently forget a known anatomical failure.
        for event in source_events:
            if (
                event.get("event") == "candidate_visual_review"
                and event.get("stage_id") == current_stage.stage_id
            ):
                payload = {key: value for key, value in event.items() if key not in control_keys}
                payload["imported_source_event_hash"] = event["event_hash"]
                state = source_by_id[str(event["candidate_id"])]
                config = _safe_study_path(root, prepared[state.candidate_id]["config"])
                payload["imported_source_review_binding"] = payload["source"]
                payload["source"] = _candidate_review_binding(
                    replace(
                        state,
                        config_path=config,
                        run_directory=config.parent / "source-evidence",
                    )
                )
                _append_event(root, "candidate_visual_review", payload)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return load_reference_calibration_study(root)


def _resolve_portable_inputs(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Expose the usual absolute paths without changing the saved bundle."""
    if "portable_inputs" in manifest:
        source = manifest["source_config"]
        source["original_path"] = str(_safe_study_path(root.parent, source["original_path"]))
        cohort = manifest["inputs"]["full_cohort"]
        directory = Path(cohort["directory"])
        expected = {
            path for path in manifest["portable_inputs"]
            if Path(path).is_relative_to(directory)
        }
        for key in ("directory", "template"):
            cohort[key] = str(_safe_study_path(root.parent, cohort[key]))
        observed = {
            path.relative_to(root.parent).as_posix()
            for path in Path(cohort["directory"]).glob(cohort["subject_pattern"])
            if path.is_file() and path.suffix.casefold() == ".vtk"
        }
        if observed != expected:
            raise ReferenceCalibrationStudyError("Portable full-cohort inventory changed")
    return manifest


def _verify_manifest(root: Path) -> dict[str, Any]:
    """Verify each immutable ancestor once per read action, with live bindings.

    Snapshot caching alone does not bound direct recursive manifest verification.
    No cache survives the existing read-only action scope or a subsequent Run.
    """
    root = Path(root).resolve()
    with calibration_verification_scope():
        cache = _LOAD_CONTEXT.manifests
        if root in cache:
            record = cache[root]
            if record is None:
                raise ReferenceCalibrationStudyError("Cyclic calibration manifest lineage")
            # Reuse the bytes already needed for the live digest check. Decoding
            # them gives each caller a private tree without retaining and deep
            # copying millions of immutable face indices from earlier studies.
            raw = (root / STUDY_MANIFEST).read_bytes()
            if (hashlib.sha256(raw).hexdigest() != record
                    or (root / STUDY_DIGEST).read_text(encoding="utf-8").strip() != record
                    or any(_manifest_file_identity(p) != identity
                           for p, identity in _LOAD_CONTEXT.manifest_witnesses.items())):
                raise ReferenceCalibrationStudyError(
                    "Calibration evidence changed during this action")
            return _resolve_portable_inputs(root, json.loads(raw.decode("utf-8")))
        cache[root] = None
        try:
            manifest, digest = _verify_manifest_uncached(root)
            identities = _manifest_bound_identities(root, manifest)
            identities.update({p: _manifest_file_identity(p)
                               for p in (root / STUDY_MANIFEST, root / STUDY_DIGEST)})
            if (sha256_file(root / STUDY_MANIFEST) != digest
                    or (root / STUDY_DIGEST).read_text(encoding="utf-8").strip() != digest):
                raise ReferenceCalibrationStudyError(
                    "Calibration evidence changed during this action")
            witnesses = _LOAD_CONTEXT.manifest_witnesses
            if any(path in witnesses and witnesses[path] != identity
                   for path, identity in identities.items()):
                raise ReferenceCalibrationStudyError(
                    "Calibration evidence changed during this action")
            witnesses.update(identities)
            cache[root] = digest
            return _resolve_portable_inputs(root, manifest)
        except BaseException:
            cache.pop(root, None)
            raise


def _manifest_file_identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _manifest_bound_identities(root, manifest):
    """Track all local dependencies once, rejecting cycles in linked metadata."""
    files = {_safe_study_path(root.parent, path) for path in manifest.get("portable_inputs", {})}

    def links(document, base):
        containers = (dict, list, tuple)
        pending = [document]
        while pending:
            value = pending.pop()
            if isinstance(value, dict):
                if isinstance(value.get("copy"), str) and value.get("sha256"):
                    path = (base / value["copy"]).resolve()
                    if path.is_relative_to(root) and path.is_file():
                        files.add(path)
                if isinstance(value.get("manifest"), str) and value.get("sha256"):
                    path = Path(value["manifest"]).resolve()
                    if path.is_relative_to(root) and path.is_file():
                        files.add(path)
                        yield path
                value = value.values()
            # JSON loads only plain lists, dictionaries and scalar leaves.
            # Mixed arrays may contain a binding after a long run of integers.
            pending.extend(child for child in value if type(child) in containers)

    start = root / STUDY_MANIFEST
    active = {start}
    visited = set()
    stack = [(start, links(manifest, root))]
    while stack:
        current, children = stack[-1]
        path = next(children, None)
        if path is None:
            stack.pop()
            active.remove(current)
            visited.add(current)
        elif path in active:
            raise ReferenceCalibrationStudyError("Cyclic bound calibration manifest")
        elif path not in visited:
            active.add(path)
            stack.append((path, links(_read_json(path, "bound manifest"), path.parent)))
    return {p: _manifest_file_identity(p) for p in files}


def _verify_manifest_uncached(root: Path) -> tuple[dict[str, Any], str]:
    manifest_path = root / STUDY_MANIFEST
    try:
        raw = manifest_path.read_bytes()
        expected = (root / STUDY_DIGEST).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as error:
        raise ReferenceCalibrationStudyError(
            f"Could not read calibration study manifest or digest: {error}"
        ) from error
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ReferenceCalibrationStudyError("Calibration study manifest SHA-256 does not match")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ReferenceCalibrationStudyError(
            f"Could not read calibration study manifest: {manifest_path}: {error}"
        ) from error
    del raw
    if not isinstance(manifest, dict):
        raise ReferenceCalibrationStudyError("calibration study manifest must be a JSON object")
    if manifest.get("study_version") != STUDY_VERSION:
        raise ReferenceCalibrationStudyError(
            f"Unsupported calibration study version: {manifest.get('study_version')}"
        )
    plan_value = manifest.get("plan")
    if not isinstance(plan_value, Mapping):
        raise ReferenceCalibrationStudyError("Calibration study does not contain a plan")
    plan = reference_calibration_plan_from_provenance(plan_value)
    if plan.qc_recalibration_source:
        request = _read_json(root / "source" / "qc-request.json", "QC recalibration request")
        binding = dict(plan.qc_recalibration_source)
        if (
            _canonical_hash(request) != binding["request_sha256"]
            or request.get("run_manifest_sha256") != binding["run_manifest_sha256"]
            or request.get("analysis_manifest_sha256") != binding["analysis_manifest_sha256"]
        ):
            raise ReferenceCalibrationStudyError("QC recalibration request binding differs")
    if manifest.get("plan_fingerprint") != plan.fingerprint:
        raise ReferenceCalibrationStudyError("Calibration study plan binding differs")
    extension_source = manifest.get("search_extension_source")
    if extension_source is not None:
        if not isinstance(extension_source, Mapping):
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension source must be a mapping"
            )
        source_root = Path(str(extension_source.get("study_directory", ""))).expanduser().resolve()
        if source_root == root.resolve():
            raise ReferenceCalibrationStudyError(
                "Calibration search extension cannot cite itself as its source"
            )
        source_manifest_path = source_root / STUDY_MANIFEST
        if not source_manifest_path.is_file() or sha256_file(
            source_manifest_path
        ) != extension_source.get("manifest_sha256"):
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension source manifest changed or is absent"
            )
        source_snapshot = (
            completed_pilot_refinement_view(source_root, restore_reviews=False)
            if extension_source.get("completed_pilot_refinement") is True
            else load_reference_calibration_study(source_root, _restore_reviews=False)
        )
        source_events = _load_events(source_root)
        lineage = dict(plan.search_extension_lineage)
        retained = [e for e in _load_events(root) if e["event"] == "candidate_history_retained"]
        if retained:
            if extension_source.get("completed_pilot_refinement") is not True:
                raise ReferenceCalibrationStudyError("Retained history needs a completed source")
            states = {c.candidate_id: c for c in source_snapshot.candidates}
            for event in retained:
                state = states.get(event.get("candidate_id"))
                expected_event = next((e for e in reversed(source_events)
                                       if e.get("candidate_id") == event.get("candidate_id")),
                                      source_events[0])
                if (
                    state is None or state.status != event.get("source_status")
                    or state.error != event.get("source_error")
                    or event.get("imported_source_event_hash") != expected_event["event_hash"]
                ):
                    raise ReferenceCalibrationStudyError("Retained candidate history changed")
        proposal = extension_source.get("proposal")
        safety_limits = _normalized_search_extension_safety_limits(extension_source)
        series_safety_limits = _normalized_search_extension_safety_limits(
            {
                "safety_limits": extension_source.get(
                    "series_safety_limits",
                    extension_source["safety_limits"],
                )
            }
        )
        proposal_boundaries = (
            {
                str(value).split(":", maxsplit=1)[0]
                for value in proposal.get("boundary_parameters", [])
            }
            if isinstance(proposal, Mapping)
            else set()
        )
        if (
            source_snapshot.study_id != extension_source.get("study_id")
            or source_events[-1]["event_hash"] != extension_source.get("terminal_event_hash")
            or source_snapshot.plan.fingerprint != extension_source.get("parent_plan_fingerprint")
            or lineage.get("parent_plan_fingerprint") != source_snapshot.plan.fingerprint
            or not isinstance(proposal, Mapping)
            or lineage.get("proposal_fingerprint") != proposal.get("fingerprint")
            or lineage.get("source_assessment_fingerprint")
            != extension_source.get("source_assessment_fingerprint")
            or set(safety_limits) != proposal_boundaries
            or not set(safety_limits).issubset(series_safety_limits)
            or any(
                bounds != series_safety_limits[parameter]
                for parameter, bounds in safety_limits.items()
            )
        ):
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension lineage differs from its source evidence"
            )
        series_root, extension_depth = _search_extension_series(root)
        recorded_round = extension_source.get("extension_round")
        recorded_series_root = extension_source.get("series_root_directory")
        if recorded_round is not None and (
            isinstance(recorded_round, bool)
            or not isinstance(recorded_round, int)
            or recorded_round != extension_depth
        ):
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension round differs from its lineage"
            )
        if (
            recorded_series_root is not None
            and Path(str(recorded_series_root)).expanduser().resolve() != series_root
        ):
            raise ReferenceCalibrationStudyError(
                "Calibration search-extension series root differs from its lineage"
            )
    bound_files = [
        manifest["source_config"],
        manifest["inputs"]["template"],
        *manifest["inputs"]["subjects"],
        *manifest.get("adaptive_seed", {}).get("files", {}).values(),
    ]
    from diffeoforge.mesh_check_progress import mesh_check

    phase = "Pilot inputs"
    comparison = manifest.get("attachment_comparison")
    if isinstance(comparison, dict) and isinstance(comparison.get("guided"), dict):
        guided = comparison["guided"]
        last = guided.get("screen_trials_spent")
        methods = comparison.get("methods")
        if (type(last) is int and isinstance(methods, dict) and 0 < len(methods) <= last
                and guided.get("phase") != "joint"):
            first = last - len(methods) + 1
            phase = f"Pilot · Test {last}" if first == last else f"Pilot · Tests {first}–{last}"
    mesh_count = len(manifest["inputs"]["subjects"]) + 1
    for index, record in enumerate(bound_files):
        path = _safe_study_path(root, record["copy"])
        if 1 <= index <= mesh_count:
            mesh_check(phase, index - 1, mesh_count, path, checking=True)
        if not path.is_file() or sha256_file(path) != record["sha256"]:
            raise ReferenceCalibrationStudyError(
                f"Calibration study input changed or is absent: {path}"
            )
        if 1 <= index <= mesh_count:
            mesh_check(phase, index, mesh_count, path, checking=False)
    for relative, digest in manifest.get("portable_inputs", {}).items():
        path = _safe_study_path(root.parent, relative)
        if path != root.parent / relative or not path.is_file() or sha256_file(path) != digest:
            raise ReferenceCalibrationStudyError(
                f"Portable pilot input changed or is absent: {path}"
            )
    if manifest.get("fit_search"):
        from diffeoforge.reference_fit_search import verify_search

        verify_search(root, manifest)
    if manifest.get("control_density"):
        from diffeoforge.reference_control_density import verify_source

        verify_source(root, manifest)
    if manifest.get("attachment_comparison"):
        from diffeoforge.reference_attachment_comparison import verify as verify_comparison

        verify_comparison(root, manifest)
    return manifest, expected


def _prepared_candidates(
    root: Path,
    events: tuple[dict[str, Any], ...],
    stage_id: str,
) -> dict[str, dict[str, Any]]:
    prepared = [
        event
        for event in events
        if event["event"] == "stage_prepared" and event["stage_id"] == stage_id
    ]
    if len(prepared) != 1:
        raise ReferenceCalibrationStudyError(
            f"Calibration stage {stage_id!r} is not prepared exactly once"
        )
    rows = prepared[0].get("candidates")
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and isinstance(row.get("candidate_id"), str)
        and "config" in row and "config_sha256" in row for row in rows
    ):
        raise ReferenceCalibrationStudyError("Malformed stage preparation records")
    records = {record["candidate_id"]: record for record in rows}
    if len(records) != len(rows):
        raise ReferenceCalibrationStudyError("Duplicate stage candidate preparation")
    for event in events:
        if (event["event"] == "candidate_completed" and "fixed_state_resolution" in event
                and event.get("stage_id") == stage_id):
            from diffeoforge.reference_resolution_adoption import verify

            verify(root, event, events)
            records[event["candidate_id"]] = event["fixed_state_resolution"]
        if event["event"] == "pilot_qualification_declared" and event.get("stage_id") == stage_id:
            from diffeoforge.reference_pilot_qualification import verify_declaration

            verify_declaration(root, event, events)
            records[event["candidate"]["candidate_id"]] = event
        if event["event"] == "integration_resolution_added" and event.get("stage_id") == stage_id:
            from diffeoforge.reference_integration_check import verify_extension

            verify_extension(root, event, events)
            records[event["candidate"]["candidate_id"]] = event
        if event["event"] == "stage_retained" and event.get("stage_id") == stage_id:
            from diffeoforge.reference_stage_retention import verify_reference

            verify_reference(root, event)
            if sha256_file(_safe_study_path(root, event["evidence"])) != event["evidence_sha256"]:
                raise ReferenceCalibrationStudyError("Retained fit reference changed")
            records[event["candidate"]["candidate_id"]] = event
    for bound in prepared[0].get("continuation_seed", {}).get("files", {}).values():
        path = _safe_study_path(root, bound["copy"])
        if not path.is_file() or sha256_file(path) != bound["sha256"]:
            raise ReferenceCalibrationStudyError("Learned stage seed changed or is absent")
    for record in records.values():
        config = _safe_study_path(root, record["config"])
        if not config.is_file() or sha256_file(config) != record["config_sha256"]:
            raise ReferenceCalibrationStudyError(
                f"Calibration candidate configuration changed: {config}"
            )
    return records


def _selected_state(
    events: tuple[dict[str, Any], ...],
) -> tuple[dict[str, float], dict[str, str]]:
    values: dict[str, float] = {}
    candidates: dict[str, str] = {}
    for event in events:
        if event["event"] == "stage_selected":
            stage_id = event.get("stage_id")
            candidate_id = event.get("candidate_id")
            parameters = event.get("parameter_values")
            if (
                not isinstance(stage_id, str)
                or stage_id in candidates
                or not isinstance(candidate_id, str)
                or not isinstance(parameters, dict)
                or any(type(v) not in (int, float) or not math.isfinite(v)
                       for v in parameters.values())
            ):
                raise ReferenceCalibrationStudyError("Invalid or duplicate stage selection")
            candidates[stage_id] = candidate_id
            values.update({str(name): float(value) for name, value in parameters.items()})
    return values, candidates


def calibration_candidate_run_directory(candidate: CalibrationStudyCandidateState) -> Path:
    """Resolve preserved run evidence through verified successor links for QC."""
    with calibration_verification_scope():
        return _resolve_candidate_run_directory(candidate)


def _resolve_candidate_run_directory(candidate: CalibrationStudyCandidateState) -> Path:
    current = candidate
    seen: set[Path] = set()
    for _ in range(64):
        path = current.run_directory
        if path is None or path in seen:
            raise ReferenceCalibrationStudyError("Missing or cyclic preserved candidate evidence")
        seen.add(path)
        if path.parent.name == "retained-fits":
            from diffeoforge.reference_stage_retention import verify_reference

            # The live candidate owns retained-fits/<stage>/atlas.yaml and
            # evidence.json. Neither file's creation-time directory is a root.
            root = path.parent.parent
            event = next((
                e for e in _load_events(root)
                if e["event"] == "stage_retained" and e.get("stage_id") == path.name
            ), None)
            if (
                event is None
                or current.candidate_id != event["candidate"]["candidate_id"]
                or current.config_path != path / "atlas.yaml"
                or _safe_study_path(root, event["config"]) != current.config_path
                or _safe_study_path(root, event["evidence"]) != path / "evidence.json"
                or sha256_file(current.config_path) != event["config_sha256"]
                or sha256_file(path / "evidence.json") != event["evidence_sha256"]
            ):
                raise ReferenceCalibrationStudyError("Retained fit reference changed")
            previous = verify_reference(root, event)
            if previous.metrics != current.metrics:
                raise ReferenceCalibrationStudyError("Retained metrics changed")
            current = previous
            continue
        if (path / "manifest.json").is_file():
            return path
        record = _read_json(path / "evidence.json", "preserved candidate evidence")
        if record.get("retained_source"):
            raise ReferenceCalibrationStudyError("Invalid retained fit location")
        source = load_reference_calibration_study(
            record["source_study_directory"], _restore_reviews=False
        )
        if source.status == "completed" and record.get("completed_pilot_refinement") is True:
            source = completed_pilot_refinement_view(
                source.study_directory, restore_reviews=False,
            )
        previous = next(
            (c for c in source.candidates if c.candidate_id == current.candidate_id), None
        )
        event = next(
            (
                e
                for e in _load_events(source.study_directory)
                if e["event_hash"] == record.get("source_event_hash")
            ),
            None,
        )
        if (
            previous is None
            or previous.run_directory is None
            or str(previous.run_directory) != record.get("source_run_directory")
            or previous.metrics != current.metrics
            or record.get("metrics") != current.metrics
            or event is None
            or event.get("event") != "candidate_completed"
            or event.get("candidate_id") != current.candidate_id
            or event.get("metrics") != current.metrics
        ):
            raise ReferenceCalibrationStudyError(
                "Preserved candidate evidence differs from its source"
            )
        current = previous
    raise ReferenceCalibrationStudyError("Preserved candidate lineage exceeds the supported depth")


def _candidate_review_binding(candidate: CalibrationStudyCandidateState) -> dict[str, str]:
    if candidate.status != "completed" or candidate.run_directory is None:
        raise ReferenceCalibrationStudyError("Visual review requires a completed candidate")
    run_directory = calibration_candidate_run_directory(candidate)

    def receipt(name):
        path = run_directory / name
        if path.is_symlink() or not path.is_file():
            raise _CalibrationEvidenceError(f"Missing or redirected review evidence: {path}")
        return sha256_file(path)

    return {
        "config_sha256": sha256_file(candidate.config_path),
        "run_manifest_sha256": receipt("manifest.json"),
        "result_sha256": receipt("result.json"),
        "inventory_sha256": receipt("output-inventory.json"),
        "metrics_sha256": _canonical_hash(candidate.metrics),
    }


def _load_candidate_reviews(
    events: tuple[dict[str, Any], ...],
    stage_id: str,
    candidates: tuple[CalibrationStudyCandidateState, ...],
) -> dict[str, bool]:
    """Restore only decisions bound to the same completed candidate evidence."""
    by_id = {item.candidate_id: item for item in candidates}
    decisions: dict[str, bool] = {}
    for event in events:
        if event["event"] != "candidate_visual_review" or event.get("stage_id") != stage_id:
            continue
        candidate = by_id.get(event.get("candidate_id"))
        if candidate is None or type(event.get("approved")) is not bool:
            raise ReferenceCalibrationStudyError("Invalid candidate visual review")
        binding = _candidate_review_binding(candidate)
        if event.get("policy") == "researcher_preview_bulk_v3":
            binding.pop("config_sha256")  # Run manifest binds the effective configuration.
        if event.get("source") != binding:
            raise _CalibrationEvidenceError("Visual review source evidence changed")
        decisions[candidate.candidate_id] = event["approved"]
    return decisions


def verify_completed_calibration_results(snapshot: ReferenceCalibrationStudySnapshot) -> None:
    """Recheck the recorded fit bindings before a run command reports success again."""
    from diffeoforge.reference_stage_retention import _candidate

    root = snapshot.study_directory
    with calibration_verification_scope():
        try:
            events = _load_events(root)
            if len(events) != snapshot.event_count or events[-1]["event"] != "study_completed":
                raise _CalibrationEvidenceError("Calibration changed during verification")
            series_root, _ = _search_extension_series(root)
            reviews = events + _read_review_journal(series_root)
            for stage, identifier in snapshot.selected_candidate_ids.items():
                recorded = tuple(
                    event for event in reviews
                    if event["event"] == "candidate_visual_review"
                    and event.get("stage_id") == stage
                    and event.get("candidate_id") == identifier
                )
                # Historical automatic selections have no visual review hashes.
                if recorded:
                    candidate, _ = _candidate(root, stage, identifier, events=events)
                    _load_candidate_reviews(recorded, stage, (candidate,))
        except (ValueError, KeyError, TypeError) as error:
            raise _CalibrationEvidenceError(
                f"Cannot verify selected calibration evidence: {error}"
            ) from error


def _review_heads(events, stage_id):
    """Use the completed attempt until a candidate has a review of its own."""
    return {
        event["candidate_id"]: event
        for event in events
        if event.get("stage_id") == stage_id
        and event["event"] in {"candidate_completed", "candidate_visual_review"}
    }


def _review_state(root, events, records, stage_id, candidate_ids):
    """Keep the saved decision separate from the revision a reviewer must see."""
    journal = _review_heads(records, stage_id)
    hashes = {
        key: record["event_hash"] for key, record in journal.items() if key in candidate_ids
    }
    heads = dict(journal)
    revisions = dict(hashes)
    # An intervening input inspection needs a new, explicit fit decision.
    # Journal decisions are ordered against that inspection by its recorded hash.
    for event in events:
        if event["event"] == "guided_input_review":
            binding = event.get("binding") or {}
            key = binding.get("candidate_id")
            if key in revisions and binding.get("review_journal_hash") == hashes.get(key):
                revisions[key] = event["event_hash"]
        elif (event.get("stage_id") == stage_id
              and event["event"] in {"candidate_completed", "candidate_visual_review"}):
            key = event["candidate_id"]
            if key in candidate_ids and key not in journal:
                heads[key] = event
                revisions[key] = event["event_hash"]
    if "fit-specimen" in revisions:
        from diffeoforge.reference_sequential_fit import pending_review_revision

        pending = pending_review_revision(root, "fit-specimen", events + records)
        if pending:
            revisions["fit-specimen"] = pending
    return heads, revisions, hashes


def _current_review(snapshot, series_root, candidate_id):
    events = _load_events(snapshot.study_directory)
    if any(
        e["event"] in {"stage_prepared", "stage_selected", "study_completed"}
        or (e.get("candidate_id") == candidate_id and e["event"] in {
            "candidate_started", "candidate_failed", "candidate_interrupted",
            "candidate_completed", "candidate_history_retained",
        })
        for e in events[getattr(snapshot, "event_count", len(events)):]
    ):
        raise CandidateReviewConflict("The pilot or fit changed. Reload before reviewing.")
    records = _read_review_journal(series_root)
    heads, revisions, _ = _review_state(
        snapshot.study_directory, events, records, snapshot.current_stage.stage_id, {candidate_id}
    )
    return records, heads.get(candidate_id, {}), revisions.get(candidate_id)


def record_reference_calibration_candidate_review(
    study_directory: Path | str,
    *,
    candidate_id: str,
    approved: bool,
    reviewed_subjects: tuple[str, ...],
    anatomical_notes: str = "",
    feature_observations: Mapping[str, Mapping[str, Any]] | None = None,
    subject_decisions: Mapping[str, str] | None = None,
    display_scopes: Mapping[str, str] | None = None,
    problem_regions: dict | None = None,
    cleared_region_subjects: tuple[str, ...] = (),
    expected_revision: str | None | object = _CURRENT_REVIEW,
    before_publish: Callable[[], None] | None = None,
) -> ReferenceCalibrationStudySnapshot:
    """Save against the inspected candidate revision, independent of other reviews.

    Interactive callers supply the revision from the displayed snapshot. Direct
    callers that omit it start from the snapshot verified at function entry.
    """
    root = Path(study_directory).expanduser().resolve()
    snapshot = load_reference_calibration_study(root)
    if expected_revision is _CURRENT_REVIEW:
        expected_revision = getattr(snapshot, "visual_review_revisions", {}).get(
            candidate_id, _CURRENT_REVIEW
        )
    if snapshot.status == "preparation_pending":
        raise ReferenceCalibrationStudyError("Finish the recorded stage preparation before review")
    if snapshot.current_stage is None or (
        display_scopes is None and snapshot.status != "awaiting_review"
    ):
        raise ReferenceCalibrationStudyError("Candidate review requires an idle completed stage")
    expected = {subject.filename for subject in snapshot.plan.selected_pilot_subjects}
    reviewed = set(reviewed_subjects)
    if (
        type(approved) is not bool
        or not reviewed
        or not reviewed <= expected
        or len(reviewed_subjects) != len(reviewed)
        or (approved and reviewed != expected)
    ):
        raise ReferenceCalibrationStudyError(
            "Approval requires review of every pilot subject; "
            "rejection requires an inspected subject"
        )
    decisions = dict(subject_decisions or {})
    if (
        set(decisions) - reviewed
        or any(value not in {"pass", "fail", "uncertain"} for value in decisions.values())
        or (approved and (set(decisions) != expected or set(decisions.values()) != {"pass"}))
        or (
            not approved and not any(value in {"fail", "uncertain"} for value in decisions.values())
        )
    ):
        raise ReferenceCalibrationStudyError(
            "Record each specimen's fit; every specimen must pass before approval"
        )
    if not isinstance(anatomical_notes, str) or len(anatomical_notes) > 4000:
        raise ReferenceCalibrationStudyError(
            "Anatomical notes must contain at most 4000 characters"
        )
    counts = dict(feature_observations or {})
    if set(counts) - expected:
        raise ReferenceCalibrationStudyError("Feature checks name an unknown pilot subject")
    for observation in counts.values():
        if not isinstance(observation, Mapping) or set(observation) != {
            "original",
            "reconstruction",
            "criterion",
            "judgement",
        }:
            raise ReferenceCalibrationStudyError(
                "Feature checks require named criteria and observations"
            )
        criterion = observation["criterion"]
        if not isinstance(criterion, str) or not 1 <= len(criterion.strip()) <= 500:
            raise ReferenceCalibrationStudyError("Feature checks require a named dataset criterion")
        if observation["judgement"] not in {
            "unassessed",
            "preserved",
            "not_preserved",
            "uncertain",
        }:
            raise ReferenceCalibrationStudyError("Feature checks require a valid observation")
        if any(
            value is not None and (type(value) is not int or not 0 <= value <= 999)
            for value in (observation["original"], observation["reconstruction"])
        ):
            raise ReferenceCalibrationStudyError("Feature counts must be integers from 0 to 999")
        if approved and (
            observation["judgement"] != "preserved"
            or observation["original"] != observation["reconstruction"]
        ):
            raise ReferenceCalibrationStudyError(
                "Cannot approve anatomy with unresolved feature checks or differing counts"
            )
    candidate = next((c for c in snapshot.candidates if c.candidate_id == candidate_id), None)
    if candidate is None:
        raise ReferenceCalibrationStudyError("Unknown candidate for visual review")
    source = _candidate_review_binding(candidate)
    from diffeoforge.pilot_regions import validate as validate_regions

    regions = validate_regions(problem_regions or {}, {
        s.filename: s.sha256 for s in snapshot.plan.selected_pilot_subjects
        if s.filename in reviewed
    })
    from diffeoforge.reconstruction_feedback import verify_review_regions

    verify_review_regions(snapshot, candidate, regions)
    if (set(cleared_region_subjects) - reviewed
            or len(set(cleared_region_subjects)) != len(cleared_region_subjects)
            or set(cleared_region_subjects) & set(regions)):
        raise ReferenceCalibrationStudyError(
            "Only explicitly cleared inspected areas may be removed")
    if snapshot.attachment_comparison.get("guided"):
        from diffeoforge.guided_feedback import region_state

        cleared_region_subjects = list(cleared_region_subjects)
        for name in reviewed - set(regions) - set(cleared_region_subjects):
            previous, was_cleared = region_state(snapshot, candidate_id, name)
            if previous:
                regions[name] = previous
            elif was_cleared:
                cleared_region_subjects.append(name)
    payload = {
        "stage_id": snapshot.current_stage.stage_id,
        "candidate_id": candidate_id,
        "approved": approved,
        "reviewed_subjects": sorted(reviewed_subjects),
        "anatomical_notes": anatomical_notes.strip(),
        "source": source,
        "feature_observations": counts,
        "subject_decisions": decisions,
        "policy": "researcher_every_specimen_fit_v2",
        "problem_regions": regions,
        "region_edit": dict(version=2, cleared=sorted(cleared_region_subjects)),
    }
    if display_scopes is not None:
        scopes = dict(display_scopes)
        if set(scopes) != reviewed or any(
            v not in {"preview", "original"} for v in scopes.values()
        ):
            raise ReferenceCalibrationStudyError(
                "Record the display scope of each inspected specimen"
            )
    with _review_writer(root) as series_root:
        path = series_root / "visual-reviews.json"
        records, latest, revision = _current_review(snapshot, series_root, candidate_id)
        # The series journal overlays the original ledger. A later original-scope
        # decision must not be hidden behind a previously saved preview.
        journal = display_scopes is not None or any(latest is r for r in records)
        if journal:
            if display_scopes is None:
                scopes = {name: "original" for name in reviewed}
            payload["source"].pop("config_sha256")
            payload.update(policy="researcher_preview_bulk_v3", display_scopes=scopes)
        repeated = (
            latest.get("event") == "candidate_visual_review"
            and revision == latest["event_hash"]
            and all(latest.get(k) == v for k, v in payload.items() if k != "region_edit")
            and latest.get("region_edit", {}).get("version") == 2
            and sorted(latest["region_edit"]["cleared"]) == payload["region_edit"]["cleared"]
        )
        if (expected_revision is not _CURRENT_REVIEW
                and expected_revision != revision
                and (not repeated or before_publish is not None)):
            raise CandidateReviewConflict(
                f"The review for {candidate_id} changed. Reload the pilot and inspect it again."
            )
        if before_publish is not None:
            # Guided opinions precede the QC decision but must never be written
            # for a stale view. A fresh opinion may accompany unchanged QC.
            before_publish()
            records, after, current_revision = _current_review(snapshot, series_root, candidate_id)
            if after != latest or current_revision != revision:
                raise CandidateReviewConflict("The review changed. Reload before reviewing.")
        payload["region_edit"]["recorded_at"] = time.time_ns()
        if not repeated and not journal:
            _append_event(root, "candidate_visual_review", payload)
        elif not repeated:
            record = dict(
                payload,
                event="candidate_visual_review",
                sequence=len(records),
                previous_hash=records[-1]["event_hash"] if records else None,
            )
            record["event_hash"] = _canonical_hash(record)
            write_text_safely(
                path,
                _canonical_json({"version": 1, "records": [*records, record]}) + "\n",
                overwrite=True,
            )
    return load_reference_calibration_study(root)


def _read_review_journal(series_root: Path) -> tuple[dict[str, Any], ...]:
    path = series_root / "visual-reviews.json"
    if path.is_symlink():
        raise ReferenceCalibrationStudyError("Redirected pilot visual review journal")
    if not path.exists():
        return ()
    records = _read_json(path, "pilot visual review journal").get("records")
    if not isinstance(records, list):
        raise ReferenceCalibrationStudyError("Invalid visual review journal")
    previous = None
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ReferenceCalibrationStudyError("Invalid visual review record")
        payload = {k: v for k, v in record.items() if k != "event_hash"}
        if (
            record.get("sequence") != index
            or record.get("previous_hash") != previous
            or record.get("event_hash") != _canonical_hash(payload)
        ):
            raise ReferenceCalibrationStudyError("Visual review journal chain changed")
        previous = record["event_hash"]
    return tuple(records)


@contextmanager
def calibration_verification_scope():
    """Share lineage verification within one read operation, never between actions.

    Never mutate a verified journal/configuration in this scope. Fresh child
    assets may be staged before that child has a manifest or enters the cache;
    its sealing and journal writes occur after the scope exits. A later user
    action starts a new scope and checks the bound evidence again.
    """
    top = not hasattr(_LOAD_CONTEXT, "snapshots")
    if top:
        _LOAD_CONTEXT.snapshots = {}
        _LOAD_CONTEXT.resolution_checks = {}
        _LOAD_CONTEXT.manifests = {}
        _LOAD_CONTEXT.manifest_witnesses = {}
        _LOAD_CONTEXT.retained_references = {}
        _LOAD_CONTEXT.retained_witnesses = {}
    try:
        yield
    finally:
        if top:
            del _LOAD_CONTEXT.snapshots
            del _LOAD_CONTEXT.resolution_checks
            del _LOAD_CONTEXT.manifests
            del _LOAD_CONTEXT.manifest_witnesses
            del _LOAD_CONTEXT.retained_references
            del _LOAD_CONTEXT.retained_witnesses


def load_reference_calibration_study(
    study_directory: Path | str,
    *,
    _restore_reviews: bool = True,
) -> ReferenceCalibrationStudySnapshot:
    """Verify each immutable ancestor once within this read, never across reads."""
    root = Path(study_directory).expanduser().resolve()
    with calibration_verification_scope():
        cache = _LOAD_CONTEXT.snapshots
        key = root, _restore_reviews
        if key in cache:
            if cache[key] is None:
                raise ReferenceCalibrationStudyError("Cyclic calibration study lineage")
            return cache[key]
        cache[key] = None
        try:
            snapshot = _load_verified_calibration_study(root, _restore_reviews=_restore_reviews)
        except BaseException:
            # A failed load is not an active ancestor on a later fallback path.
            cache.pop(key, None)
            raise
        cache[key] = snapshot
        return snapshot


def completed_pilot_refinement_view(study_directory, *, restore_reviews=True):
    """Reconstruct the final stage read-only after verifying completed evidence."""
    completed = load_reference_calibration_study(study_directory, _restore_reviews=False)
    if completed.status != "completed":
        raise ReferenceCalibrationStudyError("Refinement requires a completed pilot")
    return _load_verified_calibration_study(
        study_directory, _restore_reviews=restore_reviews, _reopen_final=True,
    )


def reviewed_width_stage(
    study_directory: Path | str,
) -> tuple[ReferenceCalibrationStudySnapshot, CalibrationStageAssessment, dict[str, Any]]:
    """Replay the original seven fits and QC, independent of subsequent stages."""
    with calibration_verification_scope():
        current = load_reference_calibration_study(study_directory)
        root = current.study_directory
        events = _load_events(root)
        choices = [
            event for event in events
            if event["event"] == "stage_selected" and event["stage_id"] == "attachment"
        ]
        if len(choices) != 1 or choices[0].get("selection_mode") != "researcher_manual":
            raise ReferenceCalibrationStudyError("Width refinement requires a manual stage choice")
        choice = choices[0]
        identifier = choice["candidate_id"]
        if (
            choice.get("researcher_decision") is not True
            or "imported_source_event_hash" in choice
            or "iteration_limit_provisional" in choice
            or current.selected_candidate_ids.get("attachment") != identifier
            or any(e.get("stage_id") == "attachment" for e in events[events.index(choice) + 1:])
        ):
            raise ReferenceCalibrationStudyError("Conflicting width refinement decision")
        pilot = _load_verified_calibration_study(root, _before_selection_hash=choice["event_hash"])
        if (
            pilot.current_stage != pilot.plan.stages[0]
            or pilot.current_stage.stage_id != "attachment"
            or len(pilot.candidates) != 7
            or any(c.status != "completed" or not _width_candidate(c) for c in pilot.candidates)
        ):
            raise ReferenceCalibrationStudyError("All seven width candidates must be completed")
        subjects = {s.filename for s in pilot.plan.selected_pilot_subjects}
        heads = _review_heads(events + _read_review_journal(root), "attachment")
        review = heads.get(identifier, {})
        scopes = pilot.visual_display_scopes.get(identifier, {})
        approvals = choice["visual_approvals"]
        if (
            choice.get("visual_review_policy")
            != "explicit_every_specimen_fit_with_display_scope_v3"
            or choice.get("visual_review_status", {}).get(identifier) != "passed"
            or choice.get("visual_display_scopes") != pilot.visual_display_scopes
            or choice.get("width_review_revisions", pilot.visual_review_revisions)
            != pilot.visual_review_revisions
            or pilot.visual_reviews.get(identifier) is not True
            or review.get("event_hash") != pilot.visual_review_revisions.get(identifier)
            or review.get("reviewed_subjects") != sorted(subjects)
            or pilot.subject_decisions.get(identifier) != dict.fromkeys(subjects, "pass")
            or set(scopes) != subjects or not set(scopes.values()) <= {"preview", "original"}
            or approvals.get(identifier) is not True
            or any(approvals.get(k) is not v for k, v in pilot.visual_reviews.items())
            or any(v is not False and pilot.visual_reviews.get(k) is not True
                   for k, v in approvals.items())
        ):
            raise ReferenceCalibrationStudyError("Width selection lacks verified per-specimen QC")
        assessment = assess_reference_calibration_snapshot(pilot, visual_approvals=approvals)
        if (
            not any(c.candidate_id == identifier and c.eligible for c in assessment.candidates)
            or _canonical_hash(assessment.as_manifest()) != _canonical_hash(choice["assessment"])
        ):
            raise ReferenceCalibrationStudyError("Width selection differs from eligible evidence")
        return pilot, assessment, choice


def _verified_calibration_output(
    root: Path, completion: Mapping[str, Any], key: str, label: str,
) -> Path:
    try:
        path = _safe_study_path(root, completion[key])
    except (KeyError, ValueError) as error:
        raise _CalibrationEvidenceError(f"Invalid {label} path: {error}") from error
    if not path.is_file() or sha256_file(path) != completion.get(f"{key}_sha256"):
        raise _CalibrationEvidenceError(f"{label} changed or is absent")
    return path


def _load_verified_calibration_study(
    study_directory: Path | str,
    *,
    _restore_reviews: bool = True,
    _reopen_final: bool = False,
    _before_selection_hash: str | None = None,
) -> ReferenceCalibrationStudySnapshot:
    """Verify and reconstruct one study exclusively from bound bytes and events."""

    root = Path(study_directory).expanduser().resolve()
    if not root.is_dir():
        raise ReferenceCalibrationStudyError(f"Calibration study directory does not exist: {root}")
    manifest = _verify_manifest(root)
    plan = reference_calibration_plan_from_provenance(manifest["plan"])
    events = _load_events(root)
    if _before_selection_hash is not None:
        # Replay the verified prefix before applying any later plan overlays.
        index = next((
            i for i, event in enumerate(events)
            if event["event"] == "stage_selected" and event["event_hash"] == _before_selection_hash
        ), None)
        if not index:
            raise ReferenceCalibrationStudyError("The recorded stage selection changed")
        events = events[:index]
    from diffeoforge.reference_stage_retention import overlay_plan

    plan = overlay_plan(plan, events)
    from diffeoforge.reference_integration_check import overlay_plan as overlay_integration

    plan = overlay_integration(plan, events)
    from diffeoforge.reference_pilot_qualification import overlay_plan as overlay_qualification

    plan = overlay_qualification(plan, events)
    from diffeoforge.reference_resolution_adoption import overlay_plan as overlay_resolution

    plan = overlay_resolution(plan, events)
    from diffeoforge.reference_pilot_completion import verify_final_decision

    verify_final_decision(root, plan, events)
    from diffeoforge.reference_pilot_completion import verify_checks

    verify_checks(root, plan, events)
    if events[0]["study_id"] != manifest["study_id"] or events[0]["manifest_sha256"] != sha256_file(
        root / STUDY_MANIFEST
    ):
        raise ReferenceCalibrationStudyError(
            "Calibration event ledger is bound to a different manifest"
        )
    extension_source = manifest.get("search_extension_source")
    extension_limits: dict[str, tuple[float, float]] | None = None
    extension_round = 0
    source_events = ()
    if isinstance(extension_source, Mapping):
        extension_limits = _normalized_search_extension_safety_limits(
            {
                "safety_limits": extension_source.get(
                    "series_safety_limits",
                    extension_source["safety_limits"],
                )
            }
        )
        _, extension_round = _search_extension_series(root)
        source_events = _load_events(
            Path(str(extension_source["study_directory"])).expanduser().resolve()
        )
        source_hashes = {event["event_hash"] for event in source_events}
        imported_hashes = {
            event["imported_source_event_hash"]
            for event in events
            if "imported_source_event_hash" in event
        }
        if not imported_hashes or not imported_hashes.issubset(source_hashes):
            raise ReferenceCalibrationStudyError(
                "Imported calibration evidence is not bound to source event hashes"
            )
    selected_values, selected_candidates = _selected_state(events)
    final_events = [event for event in events if event["event"] == "study_completed"]
    pending_finish = not final_events and any(
        e["event"] == "stage_selected" and e.get("final_pilot_completion") for e in events
    )
    if _reopen_final or pending_finish:
        if _reopen_final and not final_events:
            raise ReferenceCalibrationStudyError("Refinement requires a completed pilot")
        selected_values, selected_candidates = _selected_state(tuple(
            e for e in events if not (
                e["event"] == "stage_selected" and e.get("stage_id") == plan.stages[-1].stage_id
            )
        ))
        final_events = []
    if final_events:
        from diffeoforge.reference_pilot_qualification import verify_completed

        verify_completed(root, plan, events)
        final_event = final_events[-1]
        final_config = _verified_calibration_output(
            root, final_event, "final_config", "Final calibrated configuration",
        )
        final_value = load_config(final_config)
        initialization = final_value["project"]["parameter_provenance"]["recommendation"][
            "calibration_result"
        ].get("full_cohort_initialization")
        if initialization:
            summary = validate_input_paths(final_value, final_config)
            if (
                sha256_file(summary.template) != initialization["template_sha256"]
                or summary.initial_control_points is None
                or sha256_file(summary.initial_control_points)
                != initialization["control_points_sha256"]
            ):
                raise _CalibrationEvidenceError("Selected full-cohort seed changed")
        # Older archives can omit reports. They remain readable, but the
        # execution CLI requires both reports before returning success.
        report_json = (
            _verified_calibration_output(
                root, final_event, "report_json", "JSON calibration report",
            )
            if "report_json" in final_event else None
        )
        report_html = (
            _verified_calibration_output(
                root, final_event, "report_html", "HTML calibration report",
            )
            if "report_html" in final_event else None
        )
        return ReferenceCalibrationStudySnapshot(
            study_directory=root,
            study_id=str(manifest["study_id"]),
            plan=plan,
            status="completed",
            attachment_comparison=manifest.get("attachment_comparison", {}),
            width_refinement=_width_stage_status(manifest, events),
            current_stage=None,
            candidates=(),
            selected_values=selected_values,
            selected_candidate_ids=selected_candidates,
            event_count=len(events),
            final_config_path=final_config,
            report_json_path=report_json,
            report_html_path=report_html,
            search_extension_safety_limits=extension_limits,
            search_extension_round=extension_round,
        )
    index = len(selected_candidates)
    if index >= len(plan.stages) or list(selected_candidates) != [
        stage.stage_id for stage in plan.stages[:index]
    ]:
        raise ReferenceCalibrationStudyError("Stage selections differ from the calibration plan")
    # A local, terminal selection is durable intent. Imported selections do not
    # authorize constructing a partially imported search successor.
    pending = (
        events[-1]["event"] == "stage_selected"
        and "imported_source_event_hash" not in events[-1]
        and not pending_finish and not _reopen_final
    )
    if pending:
        unprepared = {s.stage_id for s in plan.stages[index:]}
        if not index or any(e.get("stage_id") in unprepared for e in events):
            raise ReferenceCalibrationStudyError("Conflicting next-stage preparation history")
        choices = [e for e in events if e["event"] == "stage_selected"]
        for chosen, choice in zip(plan.stages[:index], choices, strict=True):
            options = {c.candidate_id: c.values for c in chosen.candidates}
            if options.get(choice["candidate_id"]) != choice["parameter_values"]:
                raise ReferenceCalibrationStudyError("Recorded choice differs from the plan")
            if "imported_source_event_hash" in choice:
                original = next(
                    (row for row in source_events
                     if row["event_hash"] == choice["imported_source_event_hash"]), None,
                )
                if original is None or any(
                    original.get(key) != choice.get(key)
                    for key in ("event", "stage_id", "candidate_id", "parameter_values",
                                "selection_mode", "visual_approvals", "assessment")
                ):
                    raise ReferenceCalibrationStudyError("Imported stage decision changed")
            elif choice is not events[-1]:
                _prepared_candidates(root, events, chosen.stage_id)
        # Keep the reviewed candidates available for independent verification.
        # Do not expose a runnable queue until all successor files are bound.
        index -= 1
    stage = plan.stages[index]
    prepared = _prepared_candidates(root, events, stage.stage_id)
    if any(c.candidate_id not in prepared for c in stage.candidates):
        raise ReferenceCalibrationStudyError("Missing candidate preparation for this stage")
    from diffeoforge.reference_resolution_adoption import superseded_checks

    superseded = superseded_checks(events)
    lifecycle_states = {
        "candidate_started": "orphaned", "candidate_completed": "completed",
        "candidate_failed": "failed", "candidate_interrupted": "interrupted",
    }
    candidate_states: list[CalibrationStudyCandidateState] = []
    for candidate in stage.candidates:
        candidate_events = [
            event
            for event in events
            if event.get("stage_id") == stage.stage_id
            and event.get("candidate_id") == candidate.candidate_id
        ]
        # A retry can start after an earlier failure and lose its final event.
        # Its path, checks and shutdown status must all refer to that same attempt.
        latest = next(
            (event for event in reversed(candidate_events) if event["event"] in lifecycle_states),
            {},
        )
        status = lifecycle_states.get(latest.get("event"), "pending")
        error = latest.get("error")
        if status == "orphaned":
            error = "The latest attempt has started. Its final status has not been recorded."
        history = [e for e in candidate_events if e["event"] == "candidate_history_retained"]
        if history or candidate.candidate_id in superseded:
            status = "superseded"
        candidate_states.append(
            CalibrationStudyCandidateState(
                candidate_id=candidate.candidate_id,
                label=candidate.label,
                status=status,
                config_path=_safe_study_path(root, prepared[candidate.candidate_id]["config"]),
                run_directory=(
                    None
                    if latest.get("run_directory") is None
                    else _safe_study_path(root, latest["run_directory"])
                ),
                metrics=latest["metrics"] if latest.get("event") == "candidate_completed" else None,
                error=error,
                attempts=sum(event["event"] == "candidate_started" for event in candidate_events),
                failure=latest.get("failure"),
            )
        )
    from diffeoforge.reference_stage_screening import screening_state

    early_screening = screening_state(root, stage.stage_id, events, candidate_states)
    if early_screening:
        candidate_states = [
            replace(
                c,
                status=(
                    "screen_failed"
                    if c.candidate_id in early_screening["technical_failures"]
                    else "screen_deferred"
                    if c.candidate_id in early_screening.get("deferred", [])
                    else "screened_out"
                ),
                metrics=None,
                error=(
                    "Early screen failed technically; joint fit not run."
                    if c.candidate_id in early_screening["technical_failures"]
                    else "Kept screening approval preserved; not chosen for this joint test."
                    if c.candidate_id in early_screening.get("deferred", [])
                    else "Excluded after your early specimen review; joint fit not run."
                ),
            )
            if c.candidate_id
            in (early_screening["rejected"] + early_screening["technical_failures"]
                + early_screening.get("deferred", []))
            else c
            for c in candidate_states
        ]
    series_root, _ = _search_extension_series(root)
    candidate_ids = {c.candidate_id for c in candidate_states}
    journal = tuple(
        r
        for r in (_read_review_journal(series_root) if _restore_reviews else ())
        if r.get("stage_id") == stage.stage_id and r.get("candidate_id") in candidate_ids
    )
    review_events = events + journal
    _, revisions, journal_hashes = _review_state(
        root, events, journal, stage.stage_id, candidate_ids
    )
    visual_reviews = (
        _load_candidate_reviews(review_events, stage.stage_id, candidate_states)
        if _restore_reviews
        else {}
    )
    from diffeoforge.reference_stage_retention import restore_retained_reviews

    visual_reviews = restore_retained_reviews(root, events, stage.stage_id, visual_reviews)
    awaiting = any(
        event["event"] == "stage_awaiting_review" and event["stage_id"] == stage.stage_id
        for event in events
    )
    status = "awaiting_review" if awaiting else "ready"
    if any(item.status == "orphaned" for item in candidate_states):
        status = "running"
    if pending:
        selection = events[-1]
        identifier = selected_candidates[stage.stage_id]
        if (
            not isinstance(selection.get("visual_approvals"), dict)
            or selection["visual_approvals"].get(identifier) is not True
            or (_restore_reviews and visual_reviews.get(identifier) is not True)
            or not any(c.candidate_id == identifier and c.status == "completed"
                       for c in candidate_states)
            or status == "running"
            or (not awaiting
                and selection.get("selection_mode") != "researcher_retained_approved_fit")
        ):
            raise ReferenceCalibrationStudyError("Recorded stage selection differs from evidence")
        status = "preparation_pending"
    from diffeoforge.reference_integration_check import verified_tolerances

    tolerances = verified_tolerances(manifest, stage, candidate_states, events)
    return ReferenceCalibrationStudySnapshot(
        study_directory=root,
        study_id=str(manifest["study_id"]),
        plan=plan,
        status=status,
        current_stage=stage,
        candidates=tuple(candidate_states),
        early_screening=early_screening,
        integration_tolerances=tolerances,
        visual_reviews=visual_reviews,
        visual_review_revisions=revisions,
        review_journal_hashes=journal_hashes,
        width_refinement=_width_stage_status(manifest, events, candidate_states, visual_reviews),
        adaptive_search_status=next(
            (
                event
                for event in reversed(events)
                if event["event"] == "adaptive_search_decision"
                and event.get("stage_id") == stage.stage_id
            ),
            {},
        ),
        subject_decisions={
            event["candidate_id"]: dict(event.get("subject_decisions", {}))
            for event in review_events
            if event["event"] == "candidate_visual_review"
            and event.get("stage_id") == stage.stage_id
        },
        visual_review_notes={
            event["candidate_id"]: str(event.get("anatomical_notes", ""))
            for event in review_events
            if event["event"] == "candidate_visual_review"
            and event.get("stage_id") == stage.stage_id
        },
        feature_observations={
            event["candidate_id"]: event.get("feature_observations", {})
            for event in review_events
            if event["event"] == "candidate_visual_review"
            and event.get("stage_id") == stage.stage_id
        },
        problem_regions={
            event["candidate_id"]: event.get("problem_regions", {})
            for event in review_events
            if event["event"] == "candidate_visual_review"
            and event.get("stage_id") == stage.stage_id
        },
        region_edits={event["candidate_id"]: event.get("region_edit", {})
                      for event in review_events if event["event"] == "candidate_visual_review"
                      and event.get("stage_id") == stage.stage_id},
        visual_display_scopes={
            event["candidate_id"]: dict(
                event.get(
                    "display_scopes",
                    {name: "original" for name in event.get("reviewed_subjects", [])},
                )
            )
            for event in review_events
            if event["event"] == "candidate_visual_review"
            and event.get("stage_id") == stage.stage_id
        },
        selected_values=selected_values,
        selected_candidate_ids=selected_candidates,
        event_count=len(events),
        final_config_path=None,
        report_json_path=None,
        report_html_path=None,
        search_extension_safety_limits=extension_limits,
        search_extension_round=extension_round,
        attachment_comparison=manifest.get("attachment_comparison", {}),
    )


def _checkpoint_continuation(root, identifier):
    """Read the declared native counter ancestry independently of a launch request."""
    return next((e for e in _load_events(root)
                 if e["event"] == "pilot_qualification_declared"
                 and e["candidate"]["candidate_id"] == identifier
                 and e.get("checkpoint_continuation")), None)


_FILTER_PREFLIGHT_SECONDS = 300
_filter_preflight = None


def _mesh_filters_ready(runner) -> bool:
    """Check before a new fit, outside the attempt journal and adaptive budget."""
    from diffeoforge._mesh_filter_location import native_filter_stamp
    from diffeoforge._qualification_cache import _worker_identity
    from diffeoforge.mesh_filter_probe import verify_mesh_filters

    global _filter_preflight
    try:
        key = (_worker_identity(), native_filter_stamp(), verify_mesh_filters)
    except (ImportError, OSError, RuntimeError, ValueError):
        # A missing worker or package needs the live probe's installation advice.
        key = None
    cached = _filter_preflight
    if key is None or not cached or cached[0] != key or time.monotonic() >= cached[1]:
        _filter_preflight = None
        try:
            # Only the package report needs architecture. Looking it up here
            # can block the pilot on a Windows WMI query.
            verify_mesh_filters(include_architecture=False)
        except InterruptedError:
            if not runner._cancel_requested:
                raise
        except RuntimeError as error:
            raise RuntimeError(f"The fit did not start. {error}") from error
        if key is not None and not runner._cancel_requested:
            _filter_preflight = (key, time.monotonic() + _FILTER_PREFLIGHT_SECONDS)
    return not runner._cancel_requested


def _width_candidate(candidate: CalibrationStudyCandidateState) -> bool:
    # The seven IDs are frozen in the plan, including for studies predating portable_inputs.
    return candidate.candidate_id.startswith("width-")


def _verify_width_budgets(
    snapshot: ReferenceCalibrationStudySnapshot,
    manifest: Mapping[str, Any] | None = None,
) -> None:
    """Keep earlier studies readable but never run or rank an unbounded refinement."""
    candidates = [c for c in snapshot.candidates if _width_candidate(c)]
    if not candidates:
        return
    if manifest is None:
        manifest = _verify_manifest(snapshot.study_directory)
    maximum = manifest.get("pilot_max_iterations")
    try:
        for candidate in candidates:
            verify_study_iteration_budget(load_config(candidate.config_path), maximum)
            if candidate.status == "completed":
                verify_study_iteration_evidence(
                    calibration_candidate_run_directory(candidate),
                    candidate.config_path, maximum, candidate.metrics or {},
                )
    except (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError) as error:
        raise ReferenceCalibrationStudyError(
            f"Cannot verify the width refinement iteration budget: {error}"
        ) from error


def _launch_request(
    root: Path,
    manifest: Mapping[str, Any],
    candidate: CalibrationStudyCandidateState,
) -> DesktopReferenceLaunchRequest:
    from diffeoforge.pilot_adaptive_run import authorize_launch, marker

    if marker(manifest.get("attachment_comparison", {})):
        authorize_launch(root, manifest, candidate.candidate_id)
    from diffeoforge.reference_guard_failure import for_candidate

    failure = for_candidate(candidate)
    if failure:
        raise ReferenceCalibrationStudyError(failure["message"])
    if _width_candidate(candidate):
        events = _load_events(root)
        prepared = _prepared_candidates(root, events, "attachment")
        # A later prelaunch cancellation can have no directory of its own. Never
        # mistake a missing earlier execution for another unused preparation.
        for event in events:
            if (event["event"] not in {"candidate_interrupted", "candidate_failed"}
                    or event.get("stage_id") != "attachment"
                    or event.get("candidate_id") != candidate.candidate_id
                    or event.get("run_directory") is None
                    or event.get("phase") == "qualification"):
                continue
            attempt = event.get("attempt")
            run = _safe_study_path(root, event["run_directory"])
            if (type(attempt) is not int or not 1 <= attempt <= candidate.attempts
                    or run != candidate.config_path.parent / "runs" / f"pilot-attempt-{attempt:02d}"
                    or not (run / "events.jsonl").is_file()):
                raise ReferenceCalibrationStudyError(
                    "Earlier width pilot execution evidence is missing or misplaced."
                )
        return study_launch_request(
            request_id=f"calibration-{uuid4().hex}",
            config_path=candidate.config_path,
            expected_config_sha256=prepared[candidate.candidate_id]["config_sha256"],
            manifest=manifest,
            attempts=candidate.attempts,
            previous_run=candidate.run_directory,
            orphaned=candidate.status == "orphaned",
            error_type=ReferenceCalibrationStudyError,
            pilot=True,
        )
    attempt = candidate.attempts + 1
    continuation = _checkpoint_continuation(root, candidate.candidate_id)
    if continuation:
        from diffeoforge.reference_pilot_continuation import launch

        return launch(root, continuation, attempt)
    run_id = f"pilot-attempt-{attempt:02d}"
    destination = (candidate.config_path.parent / "runs" / run_id).resolve()
    launcher = manifest["launcher"]
    return DesktopReferenceLaunchRequest(
        request_id=f"calibration-{uuid4().hex}",
        config_path=candidate.config_path,
        destination=destination,
        run_id=run_id,
        expected_config_sha256=sha256_file(candidate.config_path),
        launcher_engine=launcher.get("engine"),
        launcher_image=launcher.get("image"),
        launcher_type=str(launcher["type"]),
        launcher_distribution=launcher.get("distribution"),
        launcher_executable=launcher.get("executable"),
    )


class ReferenceCalibrationStudyRunner:
    """Run every pending candidate in the current stage using one controller each."""

    def __init__(
        self,
        study_directory: Path | str,
        *,
        controller_factory: ControllerFactory = ReferenceExecutionController,
    ) -> None:
        self.study_directory = Path(study_directory).expanduser().resolve()
        self._controller_factory = controller_factory
        self._active_controller: _Controller | None = None
        self._cancel_requested = False
        # Interactive pilots stop before preparing the first successor. Batch
        # runners retain the sealed serial policy unless they explicitly opt in.
        self.pause_after_first_adaptive_stage = False
        self.adaptive_continuation: dict | None = None

    def request_cancel(self) -> bool:
        if self._cancel_requested:
            return False
        self._cancel_requested = True
        if self._active_controller is not None:
            self._active_controller.request_cancel()
        return True

    def run_current_stage(
        self,
        *,
        event_callback: StudyEventCallback | None = None,
        integration_tolerances: Mapping[str, float] | None = None,
        candidate_ids: set[str] | None = None,
    ) -> ReferenceCalibrationStudySnapshot:
        from diffeoforge.mesh_filter_worker import mesh_filter_cancellation

        with mesh_filter_cancellation(lambda: self._cancel_requested):
            return self._run_current_stage(event_callback=event_callback,
                integration_tolerances=integration_tolerances, candidate_ids=candidate_ids)

    def _run_current_stage(
        self,
        *,
        event_callback: StudyEventCallback | None = None,
        integration_tolerances: Mapping[str, float] | None = None,
        candidate_ids: set[str] | None = None,
    ) -> ReferenceCalibrationStudySnapshot:
        from diffeoforge.reference_attachment_comparison import pending
        from diffeoforge.reference_attachment_comparison import run as run_comparison

        snapshot = load_reference_calibration_study(self.study_directory)
        if snapshot.status == "preparation_pending":
            raise ReferenceCalibrationStudyError(
                "Finish the recorded stage preparation before running the next stage"
            )
        initial = _read_json(self.study_directory / STUDY_MANIFEST, "study")
        initial_config = load_config(self.study_directory / initial["source_config"]["copy"])
        from diffeoforge.pilot_adaptive_run import marker as adaptive_marker

        marked = adaptive_marker(initial.get("attachment_comparison", {}))
        if self.adaptive_continuation is not None and not marked:
            raise ValueError("The saved adaptive correction no longer matches the review")
        if not getattr(self, "_bounded_adaptive_dispatch", False) and marked:
            from diffeoforge.pilot_adaptive_run import run as run_adaptive

            return run_adaptive(self, event_callback, candidate_ids=candidate_ids)
        if not getattr(self, "_method_comparison_dispatch", False) and (
            pending(initial_config) or (
                initial.get("attachment_comparison")
                and not _selected_state(_load_events(self.study_directory))[1]
            )
        ):
            return run_comparison(self, event_callback, candidate_ids=candidate_ids)
        from diffeoforge.pilot_execution_recovery import candidate_writer

        # Resolve adaptive and method dispatch first. They can change the study
        # directory, and method comparisons already own the destination lease.
        with candidate_writer(
            self.study_directory, comparison=getattr(self, "_method_comparison_dispatch", False)
        ):
            return self._run_candidate_batch(
                event_callback=event_callback, integration_tolerances=integration_tolerances,
                candidate_ids=candidate_ids,
            )

    def _run_candidate_batch(
        self, *, event_callback: StudyEventCallback | None,
        integration_tolerances: Mapping[str, float] | None, candidate_ids: set[str] | None,
    ) -> ReferenceCalibrationStudySnapshot:
        from diffeoforge.pilot_adaptive_run import marker as adaptive_marker
        from diffeoforge.reference_qualification_resume import require_stopped_backend

        snapshot = load_reference_calibration_study(self.study_directory)
        if snapshot.status == "preparation_pending":
            raise ReferenceCalibrationStudyError(
                "Finish the recorded stage preparation before running the next stage"
            )
        if any(c.status == "orphaned" for c in snapshot.candidates):
            raise ReferenceCalibrationStudyError(
                "This pilot has an unfinished candidate. Verify the original worker and "
                "recover the saved attempt before starting another fit."
            )
        for candidate in snapshot.candidates:
            if candidate.status in {"interrupted", "failed"} and candidate.run_directory:
                require_stopped_backend(candidate.run_directory)
        marked = adaptive_marker(snapshot.attachment_comparison or {})
        checks_resume = getattr(self, "_adaptive_checks_resume", None)
        if checks_resume is not None:
            from diffeoforge.pilot_adaptive_run import _can_resume_checks, _context

            # Recheck under the method-comparison writer. Never let a stale
            # recovery request fall through to a fresh native launch.
            mark = adaptive_marker(snapshot.attachment_comparison or {})
            finish = _load_events(self.study_directory)[-1]
            if (not mark or not getattr(self, "_bounded_adaptive_dispatch", False)
                    or not getattr(self, "_method_comparison_dispatch", False)
                    or not getattr(self, "_recovered_checks_only", False)
                    or checks_resume != finish["event_hash"]
                    or len(snapshot.candidates) != 1
                    or candidate_ids != {snapshot.candidates[0].candidate_id}
                    or not _can_resume_checks(snapshot, mark, _context(mark)[1], finish)):
                raise ReferenceCalibrationStudyError("The saved adaptive check request is stale")
        if snapshot.status == "completed":
            raise ReferenceCalibrationStudyError("Calibration study is already complete")
        manifest = _verify_manifest(self.study_directory)
        _verify_width_budgets(snapshot, manifest)
        if snapshot.status == "awaiting_review" and all(
            candidate.status == "completed" for candidate in snapshot.candidates
        ):
            return snapshot
        assert snapshot.current_stage is not None
        if manifest.get("control_density"):
            from diffeoforge.reference_control_density import validate_dispatch

            validate_dispatch(snapshot, candidate_ids)
        if snapshot.current_stage.order == 4 and candidate_ids is None:
            from diffeoforge.reference_integration_check import declare_tolerances

            snapshot = declare_tolerances(snapshot, integration_tolerances)
        from diffeoforge.pilot_multiscale_study import marker as multiscale_marker
        from diffeoforge.pilot_template_preflight import TemplateTopologyBlocked, check_template
        from diffeoforge.reference_stage_screening import joint_candidate_ids

        multiscale = multiscale_marker(manifest.get("attachment_comparison", {}))
        measures_surfaces = (
            manifest.get("control_density")
            or manifest.get("fit_search")
            or (manifest.get("attachment_comparison") and snapshot.current_stage.order == 1)
        )
        allowed = joint_candidate_ids(snapshot)
        for candidate in snapshot.candidates:
            if (
                candidate.status in {"completed", "superseded"}
                or (allowed is not None and candidate.candidate_id not in allowed)
                or (candidate_ids is not None and candidate.candidate_id not in candidate_ids)
            ):
                continue
            if self._cancel_requested:
                break
            from diffeoforge.reference_qualification_resume import verified_run

            checks_run = verified_run(snapshot, candidate)
            if checks_run is None and (
                checks_resume is not None or getattr(self, "_recovered_checks_only", False)
            ):
                raise ReferenceCalibrationStudyError(
                    "The selected native fit is no longer verified")
            if multiscale:
                from diffeoforge.pilot_multiscale_failure import diagnose as stage_failure

                failure = stage_failure(
                    snapshot, candidate, checks_available=checks_run is not None,
                    include_reference=False,
                )
                if failure and failure["action"] not in {"retry", "checks"}:
                    raise ReferenceCalibrationStudyError(failure["message"])
            if checks_run is None:
                # Adaptive runs already checked before reserving this child's iterations.
                if measures_surfaces and not marked and not _mesh_filters_ready(self):
                    break
                request = _launch_request(self.study_directory, manifest, candidate)
            else:
                # verified_run has proved a normally completed immutable native
                # result. This is a check-only context, never a backend retry of
                # a candidate whose later qualification happened to fail.
                launcher = manifest["launcher"]
                request = DesktopReferenceLaunchRequest(
                    request_id=f"calibration-checks-{uuid4().hex}",
                    config_path=candidate.config_path,
                    destination=checks_run,
                    run_id=checks_run.name,
                    expected_config_sha256=sha256_file(candidate.config_path),
                    launcher_engine=launcher.get("engine"),
                    launcher_image=launcher.get("image"),
                    launcher_type=str(launcher["type"]),
                    launcher_distribution=launcher.get("distribution"),
                    launcher_executable=launcher.get("executable"),
                )
            from diffeoforge.pilot_iteration_accounting import annotate, offset

            continuation_record = (
                _checkpoint_continuation(self.study_directory, candidate.candidate_id)
                if checks_run is not None else None
            )
            native_continuation = bool(request.resume_source) or continuation_record is not None
            iteration_offset = (
                0 if native_continuation else offset(manifest, candidate.candidate_id)
            )
            from diffeoforge.pilot_adaptive_run import marker as adaptive_stage

            if adaptive_stage(manifest.get("attachment_comparison", {})):
                # This separately declared action starts its own cumulative
                # budget. Effort in its incoming saved field is provenance.
                iteration_offset = 0
            pipeline_started = time.monotonic()
            qualification_context = {}
            if checks_run is not None:
                from diffeoforge.reference_qualification_resume import binding

                qualification_context = dict(
                    phase="qualification",
                    completed_native_fit=binding(checks_run, candidate.config_path),
                )
                if checks_resume is not None:
                    qualification_context["adaptive_checks_resume"] = checks_resume
            started = _append_event(
                self.study_directory,
                "candidate_started",
                {
                    "stage_id": snapshot.current_stage.stage_id,
                    "candidate_id": candidate.candidate_id,
                    "attempt": candidate.attempts + 1,
                    "request_id": request.request_id,
                    "run_directory": _relative_path(self.study_directory, request.destination),
                    "iteration_offset": iteration_offset,
                    "qualification_only": checks_run is not None,
                    **qualification_context,
                },
            )
            if event_callback is not None:
                event_callback(started)
            def forward(
                event: DesktopReferenceWorkerEvent,
                candidate_id: str = candidate.candidate_id,
            ) -> None:
                if event_callback is not None:
                    event_callback(
                        {
                            "event": "candidate_worker_event",
                            "stage_id": snapshot.current_stage.stage_id,
                            "candidate_id": candidate_id,
                            "worker_event": event.as_dict(),
                        }
                    )

            native_completed = False
            preflight = checks_run is None and bool(multiscale)
            try:
                if checks_run is None:
                    if preflight:
                        if event_callback is not None:
                            event_callback(dict(
                                event="qualification_phase",
                                candidate_id=candidate.candidate_id,
                                message="Checking the template surface before the fit.",
                            ))
                        if self._cancel_requested:
                            raise InterruptedError("Template check cancelled before fitting.")
                        check_template(
                            request, self.study_directory, manifest["inputs"]["template"]
                        )
                        if self._cancel_requested:
                            raise InterruptedError("Template check cancelled before fitting.")
                        preflight = False
                    controller = self._controller_factory(request)
                    self._active_controller = controller
                    result = controller.run(event_callback=forward)
                    native_completed = result.completed
                else:
                    native_completed = True
                    if event_callback:
                        event_callback(dict(event='qualification_phase',
                            candidate_id=candidate.candidate_id,
                            message='Resuming checks of the saved fit; no optimizer is running.'))
                if native_completed:
                    metrics = collect_reference_calibration_run_metrics(request.destination)
                    measured = metrics.as_manifest()
                    annotate(measured, iteration_offset)
                    from diffeoforge.pilot_multiscale_study import annotate_effort

                    annotate_effort(measured, manifest)
                    if _width_candidate(candidate):
                        verify_study_iteration_evidence(
                            request.destination, candidate.config_path,
                            manifest.get("pilot_max_iterations"), measured,
                        )
                    elif native_continuation:
                        record = continuation_record or _checkpoint_continuation(
                            self.study_directory, candidate.candidate_id)
                        measured["pilot_continuation"] = {
                            **record["checkpoint_continuation"],
                            "source_candidate_id": record["source"]["candidate_id"],
                        }
                    if manifest.get("control_density"):
                        from diffeoforge.reference_control_density import measure_fit

                        measured.update(measure_fit(
                            self.study_directory, manifest, candidate, request.destination,
                        ))
                    if manifest.get("fit_search"):
                        from diffeoforge.reference_fit_search import measure_original_fit

                        measured.update(
                            measure_original_fit(
                                self.study_directory, manifest, candidate, request.destination
                            )
                        )
                    if manifest.get("attachment_comparison") and snapshot.current_stage.order == 1:
                        from diffeoforge.reference_attachment_comparison import measure

                        options = {}
                        from diffeoforge.reference_ordinary_guard import DECLARATION as ORDINARY

                        marker = load_config(candidate.config_path)["project"].get(
                            "parameter_provenance", {}).get("finite_accepted_guard")
                        if (manifest["attachment_comparison"].get("regional_objective")
                                or marker == ORDINARY
                                or manifest["attachment_comparison"].get(
                                    "joint_initialization", {}).get("field_quality")):
                            options = dict(cancelled=lambda: self._cancel_requested,
                                           event_callback=event_callback)
                        measured.update(measure(
                            self.study_directory, manifest, candidate,
                            request.destination, **options
                        ))
                    if self._cancel_requested:
                        raise InterruptedError(
                            'Post-fit checks cancelled; saved native fit retained')
                    if checks_run is not None:
                        if (checks_resume is not None and binding(checks_run, candidate.config_path)
                                != qualification_context["completed_native_fit"]):
                            raise ValueError("The saved adaptive fit changed during qualification")
                        measured['qualification_resumed_without_fitting'] = True
                        measured['qualification_resume_wall_seconds'] = (
                            time.monotonic() - pipeline_started)
                    else:
                        measured["pipeline_wall_seconds"] = time.monotonic() - pipeline_started
                    terminal = _append_event(
                        self.study_directory,
                        "candidate_completed",
                        {
                            "stage_id": snapshot.current_stage.stage_id,
                            "candidate_id": candidate.candidate_id,
                            "attempt": candidate.attempts + 1,
                            "run_directory": _relative_path(
                                self.study_directory, request.destination
                            ),
                            "metrics": measured,
                        },
                    )
                else:
                    terminal = _append_event(
                        self.study_directory,
                        "candidate_interrupted",
                        {
                            "stage_id": snapshot.current_stage.stage_id,
                            "candidate_id": candidate.candidate_id,
                            "attempt": candidate.attempts + 1,
                            "run_directory": (
                                None if _width_candidate(candidate)
                                and getattr(result, "outcome", None) == "stopped_before_prepare"
                                else _relative_path(self.study_directory, request.destination)
                            ),
                            "error": (
                                "Candidate execution was cancelled. Starting the stage "
                                "again retains completed candidates and creates a new "
                                "immutable attempt for this candidate."
                            ),
                        },
                    )
                    self._cancel_requested = True
            except Exception as error:
                cancelled_checks = (native_completed and self._cancel_requested
                                    and isinstance(error, InterruptedError))
                cancelled_preflight = (preflight and self._cancel_requested
                                       and isinstance(error, InterruptedError))
                failure_context = {}
                if isinstance(error, TemplateTopologyBlocked):
                    failure_context = dict(phase="template_preflight", failure=error.failure)
                elif cancelled_preflight:
                    failure_context = dict(
                        phase="template_preflight",
                        failure=dict(code="template_preflight_cancelled"),
                    )
                interrupted = {}
                if checks_resume is not None:
                    # Preserve the original seal even if the files have changed
                    # while the failed checks were running.
                    interrupted = dict(
                        phase="qualification",
                        completed_native_fit=qualification_context["completed_native_fit"],
                    )
                elif native_completed:
                    from diffeoforge.reference_qualification_resume import binding

                    try:
                        interrupted = dict(phase='qualification', completed_native_fit=binding(
                            request.destination, candidate.config_path))
                    except Exception as binding_error:
                        if cancelled_checks:
                            cancelled_checks = False
                            error = ValueError(
                                'Unable to bind the completed fit after cancellation: '
                                + str(binding_error))
                terminal = _append_event(
                    self.study_directory,
                    "candidate_interrupted"
                    if cancelled_checks or cancelled_preflight else "candidate_failed",
                    {
                        "stage_id": snapshot.current_stage.stage_id,
                        "candidate_id": candidate.candidate_id,
                        "attempt": candidate.attempts + 1,
                        "run_directory": (
                            _relative_path(self.study_directory, request.destination)
                            if request.destination.exists()
                            else None
                        ),
                        "error": str(error),
                        **failure_context,
                        **interrupted,
                    },
                )
            finally:
                self._active_controller = None
            if event_callback is not None:
                event_callback(terminal)
            if not native_completed:
                require_stopped_backend(request.destination)
        updated = load_reference_calibration_study(self.study_directory)
        if not self._cancel_requested and all(
            candidate.status in {
                "completed", "failed", "screened_out", "screen_failed", "screen_deferred"
            }
            for candidate in updated.candidates
        ):
            events = _load_events(self.study_directory)
            assert updated.current_stage is not None
            if not any(
                event["event"] == "stage_awaiting_review"
                and event["stage_id"] == updated.current_stage.stage_id
                for event in events
            ):
                review = _append_event(
                    self.study_directory,
                    "stage_awaiting_review",
                    {
                        "stage_id": updated.current_stage.stage_id,
                        "completed_candidates": [
                            candidate.candidate_id
                            for candidate in updated.candidates
                            if candidate.status == "completed"
                        ],
                        "failed_candidates": [
                            candidate.candidate_id
                            for candidate in updated.candidates
                            if candidate.status == "failed"
                        ],
                    },
                )
                if event_callback is not None:
                    event_callback(review)
        return load_reference_calibration_study(self.study_directory)

    def run_complete_automatic_pilot(
        self,
        *,
        event_callback: StudyEventCallback | None = None,
        afk: bool = False,
        visual_approvals: Mapping[str, bool] | None = None,
        afk_outward_safety_limits: Mapping[str, tuple[float, float]] | None = None,
    ) -> ReferenceCalibrationStudySnapshot:
        """Batch the current stage, then pause for every-specimen visual QC.

        Retain the API for existing launchers. Historical AFK consent cannot
        authorize an anatomical pass or silently advance a stage under v94.
        """
        if type(afk) is not bool:
            raise TypeError("AFK authorization must be an explicit boolean")
        if afk_outward_safety_limits is not None:
            _validated_outward_safety_limits(afk_outward_safety_limits)
            raise ReferenceCalibrationStudyError(
                "Automatic outward search is disabled; prepare an explicit fit refinement instead"
            )
        snapshot = load_reference_calibration_study(self.study_directory)
        if snapshot.plan.qc_recalibration_source and snapshot.status != "completed":
            raise ReferenceCalibrationStudyError(
                "QC recalibration requires visual stage review; run one stage at a time"
            )
        if snapshot.status == "completed" or self._cancel_requested:
            return snapshot
        if snapshot.status != "awaiting_review":
            snapshot = self.run_current_stage(event_callback=event_callback)
        else:
            _verify_width_budgets(snapshot)
        if snapshot.status == "awaiting_review" and event_callback is not None:
            event_callback(
                {
                    "event": "visual_fit_review_required",
                    "message": "Review every specimen before advancing the stage.",
                }
            )
        return snapshot


def _relative_difference(first: float, second: float) -> float:
    return abs(first - second) / max(abs(first), abs(second), 1e-15)


@lru_cache(maxsize=512)
def _bound_subject_diagonal(path: Path, digest: str) -> float:
    if sha256_file(path) != digest:
        raise ReferenceCalibrationStudyError("Pilot original changed before fit normalization")
    # Normalization needs only point bounds. Vectorize the desktop's common
    # ASCII input, preserving the dependency-free reader for other encodings.
    raw = path.read_bytes()
    points = re.search(rb"(?m)^POINTS\s+(\d+)\s+(?:float|double)\s*\r?\n", raw)
    polygons = re.search(rb"(?m)^POLYGONS\s+", raw)
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None and points and polygons and b"\nASCII\n" in raw[:1024].replace(b"\r", b""):
        values = np.fromstring(raw[points.end() : polygons.start()].decode("ascii"), sep=" ")
        if len(values) != int(points[1]) * 3 or not len(values) or not np.isfinite(values).all():
            raise ReferenceCalibrationStudyError("Invalid pilot original point coordinates")
        vertices = values.reshape(-1, 3)
        diagonal = float(np.linalg.norm(vertices.max(axis=0) - vertices.min(axis=0)))
    else:
        columns = tuple(zip(*read_vtk_points(path), strict=True))
        diagonal = math.sqrt(math.fsum((max(axis) - min(axis)) ** 2 for axis in columns))
    if not math.isfinite(diagonal) or diagonal <= 0:
        raise ReferenceCalibrationStudyError("Pilot original has no finite positive spatial extent")
    return diagonal


def normalized_candidate_subject_fit(
    snapshot: ReferenceCalibrationStudySnapshot,
    candidate: CalibrationStudyCandidateState,
) -> dict[str, float]:
    """Read-only size normalization, also for legacy immutable run metrics.

    Geometry is read once per bound input digest, never rewritten or re-fitted.
    The verified study loader checks source hashes before supplying a snapshot.
    """
    raw = (candidate.metrics or {}).get("subject_residual_p95", {})
    if not isinstance(raw, Mapping):
        return {}
    manifest = _read_json(snapshot.study_directory / STUDY_MANIFEST, "study manifest")
    scales = {
        record["filename"]: _bound_subject_diagonal(
            _safe_study_path(snapshot.study_directory, record["copy"]),
            record["sha256"],
        )
        for record in manifest["inputs"]["subjects"]
    }
    if set(raw) != set(scales):
        return {}
    try:
        return {name: float(value) / scales[name] for name, value in raw.items()}
    except (TypeError, ValueError, OverflowError):
        return {}


def _stage_evidence(
    snapshot: ReferenceCalibrationStudySnapshot,
    visual_approvals: Mapping[str, bool],
    *,
    integration_comparisons: bool = True,
) -> tuple[CalibrationCandidateEvidence, ...]:
    _verify_width_budgets(snapshot)
    # A preview can veto a fit, but cannot undo a saved rejection. Selection
    # below requires the user to reconcile disagreements before advancing.
    reviews = dict(snapshot.visual_reviews)
    for identifier, approved in visual_approvals.items():
        if approved is False or identifier not in reviews:
            reviews[identifier] = approved
    completed = {
        candidate.candidate_id: candidate
        for candidate in snapshot.candidates
        if candidate.status == "completed" and candidate.metrics is not None
    }
    assert snapshot.current_stage is not None
    numerical: dict[str, tuple[float, float, float]] = {}
    incomplete: set[str] = set()
    from diffeoforge.reference_pilot_qualification import declarations

    if (
        integration_comparisons
        and snapshot.current_stage.kind == "integration_accuracy"
        and not declarations(_load_events(snapshot.study_directory))
    ):
        if snapshot.integration_tolerances:
            from diffeoforge.reference_integration_check import (
                full_cohort,
                valid_measurements,
                valid_reference,
            )

            names = [s.filename for s in snapshot.plan.selected_pilot_subjects]
            incomplete = {
                fit.candidate_id for fit in snapshot.candidates
                if fit.metrics is not None
                and (fit.status != "completed" or not valid_measurements(fit.metrics))
            }
        ordered = [
            candidate
            for candidate in snapshot.candidates
            if snapshot.integration_tolerances or candidate.candidate_id in completed
        ]
        for index, candidate in enumerate(ordered):
            neighbor = (
                ordered[index + 1]
                if index + 1 < len(ordered)
                else (ordered[index - 1] if index and not snapshot.integration_tolerances else None)
            )
            if (
                neighbor is None
                or candidate.candidate_id not in completed
                or neighbor.candidate_id not in completed
            ):
                continue
            first = candidate.metrics
            second = neighbor.metrics
            assert first is not None and second is not None
            if snapshot.integration_tolerances:
                # Preserve diagnostics for a capped coarse fit. The assessment
                # checks its convergence and validity before ranking it.
                if (
                    candidate.candidate_id in incomplete
                    or not full_cohort(first, names)
                    or not valid_reference(second, names)
                ):
                    continue
                left = first["subject_residual_p95"]
                right = second["subject_residual_p95"]
                residual_difference = max(
                    _relative_difference(float(left[name]), float(right[name])) for name in names
                )
            else:
                residual_difference = _relative_difference(
                    float(first["residual_p95"]), float(second["residual_p95"])
                )
            try:
                rms = atlas_rms_distance(
                    CalibrationAtlas(calibration_candidate_run_directory(candidate), first),
                    CalibrationAtlas(calibration_candidate_run_directory(neighbor), second),
                )
            except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
                raise ReferenceCalibrationStudyError(
                    f"Cannot compare atlas evidence for {candidate.candidate_id} and "
                    f"{neighbor.candidate_id}: {error}"
                ) from error
            numerical[candidate.candidate_id] = (
                rms,
                _relative_difference(
                    float(first["attachment_objective_magnitude"])
                    + float(first["deformation_energy"]),
                    float(second["attachment_objective_magnitude"])
                    + float(second["deformation_energy"]),
                ),
                residual_difference,
            )
    evidence: list[CalibrationCandidateEvidence] = []
    for candidate in snapshot.candidates:
        metrics = candidate.metrics
        notes = (candidate.error,) if candidate.error else ()
        if candidate.candidate_id in incomplete:
            metrics = None
            notes += ("Incomplete or inconsistent full-cohort integration measurements.",)
        comparison = numerical.get(candidate.candidate_id)
        raw_subject_residuals = metrics.get("subject_residual_p95", {}) if metrics else {}
        subject_residuals = (
            tuple(
                sorted((str(name), float(value)) for name, value in raw_subject_residuals.items())
            )
            if isinstance(raw_subject_residuals, Mapping)
            else ()
        )
        evidence.append(
            CalibrationCandidateEvidence(
                candidate_id=candidate.candidate_id,
                completed=metrics is not None,
                converged=bool(
                    metrics and metrics["converged"] and metrics.get("fit_scope") != "screening"
                ),
                invalid_face_count=(int(metrics["invalid_face_count"]) if metrics else 0),
                residual_p95=(float(metrics["residual_p95"])
                              if metrics and metrics.get("residual_p95") is not None else None),
                deformation_energy=(
                    float(metrics["deformation_energy"])
                    if metrics and metrics.get("deformation_energy") is not None else None
                ),
                distortion_p95=(float(metrics["distortion_p95"])
                                if metrics and metrics.get("distortion_p95") is not None else None),
                runtime_seconds=(float(metrics["runtime_seconds"]) if metrics else None),
                resampling_sensitivity=(
                    float(metrics["resampling_sensitivity"])
                    if metrics and metrics.get("resampling_sensitivity") is not None else None
                ),
                numerical_atlas_rms=(comparison[0] if comparison is not None else None),
                objective_relative_difference=(comparison[1] if comparison is not None else None),
                residual_relative_difference=(comparison[2] if comparison is not None else None),
                review_approved=reviews.get(candidate.candidate_id),
                notes=notes,
                subject_residual_p95=subject_residuals,
                subject_normalized_residual_p95=tuple(
                    sorted(normalized_candidate_subject_fit(snapshot, candidate).items())
                )
                if metrics
                else (),
            )
        )
    return tuple(evidence)


def assess_reference_calibration_snapshot(
    snapshot: ReferenceCalibrationStudySnapshot,
    *,
    visual_approvals: Mapping[str, bool] | None = None,
    qualification_preview: bool = False,
    completion_preview: bool = False,
    resolution_receipts: dict[str, dict] | None = None,
) -> CalibrationStageAssessment:
    """Return a non-mutating assessment of one already verified study snapshot."""

    if snapshot.status != "awaiting_review" or snapshot.current_stage is None:
        raise ReferenceCalibrationStudyError(
            "The current calibration stage has not completed all candidates"
        )
    assessment = assess_calibration_stage(
        snapshot.plan,
        stage_id=snapshot.current_stage.stage_id,
        evidence=_stage_evidence(
            snapshot,
            visual_approvals or {},
            integration_comparisons=not (qualification_preview or completion_preview),
        ),
        integration_tolerances=snapshot.integration_tolerances or None,
    )
    from diffeoforge.reference_pilot_qualification import assess, declarations

    if snapshot.current_stage.order == 4 and completion_preview:
        from diffeoforge.reference_pilot_completion import assess as completion_assess

        return completion_assess(snapshot, assessment, resolution_receipts=resolution_receipts)
    if snapshot.current_stage.order == 4 and (
        qualification_preview or declarations(_load_events(snapshot.study_directory))
    ):
        return assess(snapshot, assessment)
    from diffeoforge.reference_attachment_comparison import assess as assess_methods

    return assess_methods(snapshot, assessment)


def assess_reference_calibration_current_stage(
    study_directory: Path | str,
    *,
    visual_approvals: Mapping[str, bool] | None = None,
) -> CalibrationStageAssessment:
    """Load and assess the completed current stage without mutating the study."""

    return assess_reference_calibration_snapshot(
        load_reference_calibration_study(study_directory),
        visual_approvals=visual_approvals,
    )


def _final_configuration(
    root: Path,
    manifest: Mapping[str, Any],
    selected_values: Mapping[str, float],
    selected_candidate_ids: Mapping[str, str],
    selection_modes: Mapping[str, str],
    decision_event_hash: str,
    continuation_source: ReferenceCalibrationStudySnapshot | None = None,
) -> Path:
    source = load_config(_safe_study_path(root, manifest["source_config"]["copy"]))
    config = copy.deepcopy(dict(source))
    from diffeoforge.reference_attachment_comparison import configure as configure_method

    configure_method(config, root, manifest, None)
    from diffeoforge.reference_finite_accepted_guard import clear_runtime_markers

    clear_runtime_markers(config)
    for key in ("directory", "template"):
        path = str(manifest["inputs"]["full_cohort"][key])
        if "portable_inputs" in manifest:
            path = os.path.relpath(path, root / "selected").replace("\\", "/")
        config["input"][key] = path
    config["input"]["subject_pattern"] = str(manifest["inputs"]["full_cohort"]["subject_pattern"])
    targets = {
        "attachment_kernel_width": ("attachment", "kernel_width"),
        "deformation_kernel_width": ("deformation", "kernel_width"),
        "initial_control_point_spacing": (
            "deformation",
            "initial_control_point_spacing",
        ),
    }
    for name, value in selected_values.items():
        if name == "noise_std":
            config["model"]["noise_std"] = value
        elif name == "timepoints":
            config["model"]["deformation"]["timepoints"] = int(value)
        else:
            group, key = targets[name]
            config["model"][group][key] = value
        if name != "timepoints":
            config["project"]["parameter_provenance"]["ratios"][name] = value / float(
                manifest["template_diagonal"]
            )
            config["project"]["parameter_provenance"]["sources"][name] = "absolute_override"
    runtime_observations: list[dict[str, object]] = []
    for event in _load_events(root):
        if event.get("event") != "candidate_completed" or event.get("retained"):
            continue
        metrics = event.get("metrics")
        if not isinstance(metrics, Mapping):
            continue
        final_iteration = metrics.get("final_iteration")
        runtime_seconds = metrics.get("runtime_seconds")
        if final_iteration is None or runtime_seconds is None:
            continue
        runtime_observations.append(
            {
                "stage_id": str(event["stage_id"]),
                "candidate_id": str(event["candidate_id"]),
                "runtime_seconds": float(runtime_seconds),
                "final_iteration": int(final_iteration),
                "maximum_iterations": int(metrics["maximum_iterations"]),
            }
        )
    config["project"]["parameter_provenance"]["recommendation"]["calibration_result"] = {
        "version": "0.1",
        "status": "completed",
        "study_id": str(manifest["study_id"]),
        # A width result belongs to the seven-fit plan embedded in this YAML.
        # Later stage overlays have their own fingerprints in the event ledger.
        "plan_fingerprint": (
            continuation_source.plan.fingerprint
            if continuation_source is not None and "width_refinement_history" not in manifest
            else str(manifest["plan_fingerprint"])
        ),
        "study_manifest_sha256": sha256_file(root / STUDY_MANIFEST),
        "decision_event_hash": decision_event_hash,
        "selected_candidate_ids": dict(selected_candidate_ids),
        "selection_modes": dict(selection_modes),
        "selected_values": {
            name: int(value) if name == "timepoints" else float(value)
            for name, value in selected_values.items()
        },
        "full_cohort_confirmation_required": True,
        "runtime_calibration": {
            "version": "0.1",
            "pilot_subject_count": len(manifest["inputs"]["subjects"]),
            "observations": runtime_observations,
        },
        "iteration_limit_provisional_selections": [
            {
                "stage_id": e["stage_id"],
                "candidate_id": e["candidate_id"],
                "decision_event_hash": e["event_hash"],
                "converged": False,
                "limitation": e["iteration_limit_provisional"]["limitation"],
            }
            for e in _load_events(root)
            if e["event"] == "stage_selected" and e.get("iteration_limit_provisional")
        ],
    }
    if continuation_source is not None:
        from diffeoforge.reference_adaptive_calibration import apply_seed, bind_learned_seed

        seed_root = root / "selected-seed"
        final_candidate = selected_candidate_ids[continuation_source.current_stage.stage_id]
        seed = bind_learned_seed(continuation_source, final_candidate, seed_root)
        apply_seed(
            config,
            root=seed_root,
            candidate_directory=root / "selected",
            seed=seed,
            initialization="zero",
        )
        original_cap = config["optimization"]["max_iterations"]
        config["optimization"] = copy.deepcopy(seed["optimization"])
        config["optimization"]["max_iterations"] = max(
            original_cap, seed["optimization"]["max_iterations"]
        )
        final_decision = next(
            (
                e["final_pilot_completion"]
                for e in reversed(_load_events(root))
                if e["event"] == "stage_selected" and e.get("final_pilot_completion")
            ),
            None,
        )
        if final_decision:
            # A diagnostic's tighter tolerance must not silently become the
            # full-cohort stopping rule. Restore the project's declared rule.
            config["optimization"]["convergence_tolerance"] = source["optimization"][
                "convergence_tolerance"
            ]
        result = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
        if final_decision:
            result["final_pilot_completion"] = final_decision
            result["full_cohort_optimizer_tolerance"] = {
                "value": config["optimization"]["convergence_tolerance"],
                "source": "original_project_configuration",
                "pilot_check_value": seed["optimization"]["convergence_tolerance"],
            }
        from diffeoforge.reference_atlas_handoff import configure_preserved_pilot

        configure_preserved_pilot(
            config, root=seed_root, seed=seed, config_directory=root / "selected"
        )
    from diffeoforge.iteration_budget import (
        recommend_iteration_budget,
        recommend_pilot_iteration_budget,
    )

    calibration = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    legacy_budget = recommend_iteration_budget(
        config["optimization"]["max_iterations"], runtime_observations,
        selected_candidate_ids.values(),
    )
    rejected = set()
    if continuation_source is not None and continuation_source.current_stage is not None:
        rejected = {
            (continuation_source.current_stage.stage_id, identifier)
            for identifier, approved in continuation_source.visual_reviews.items()
            if approved is False
        }
    budget = recommend_pilot_iteration_budget(
        config["optimization"]["max_iterations"], runtime_observations,
        selected_candidate_ids, _load_events(root), rejected_candidates=rejected,
    )
    calibration["iteration_budget_recommendation"] = budget
    config["optimization"]["max_iterations"] = budget["suggested_max_iterations"]
    if "full_cohort_initialization" in calibration:
        calibration["full_cohort_initialization"]["individual_max_iterations"] = budget[
            "suggested_max_iterations"
        ]
    from diffeoforge.reference_production import default_stop

    final_path = root / "selected" / "atlas-calibrated.yaml"
    final_path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve the byte contract of a finish retry from before joint policies
    # were recorded in the handoff itself. Never rewrite a saved handoff.
    retry = final_path.exists()
    existing = yaml.safe_load(final_path.read_text(encoding="utf-8")) if retry else None
    recorded = isinstance(existing, dict) and isinstance(existing.get("project"), dict)
    if "full_cohort_initialization" in calibration and (
        not retry or recorded and "atlas_stop" in existing["project"]
    ):
        default_stop(config, len(calibration["full_cohort_initialization"]["subject_labels"]))
    if "full_cohort_initialization" in calibration:
        from diffeoforge.reference_atlas_handoff import learned_seed, mark_initializer_transport

        # A retry reconstructs the original handoff, including a historical
        # choice of the ordinary transport even on an eligible CUDA machine.
        if not retry or recorded and "initializer_transport" in (learned_seed(existing) or {}):
            mark_initializer_transport(config)
    validate_schema(config)
    if retry:
        from diffeoforge.reference_atlas_handoff import INITIAL_SCREEN_VERSION, initialization

        def matches_saved_contract(candidate):
            if existing == candidate:
                return True
            # v194 saved the starting-fit screen on by default. An exact
            # retry must preserve that file and its original execution choice.
            screened = copy.deepcopy(candidate)
            plan = initialization(screened)
            if plan is None:
                return False
            plan["initial_fit_screen"] = INITIAL_SCREEN_VERSION
            return existing == screened

        if not matches_saved_contract(config):
            # A finish retry may have an immutable v1 configuration written by
            # an earlier runtime. Preserve that exact contract, never upgrade it
            # in place or turn the saved researcher decision into a dead end.
            legacy = copy.deepcopy(config)
            legacy_calibration = legacy["project"]["parameter_provenance"]["recommendation"][
                "calibration_result"]
            legacy_calibration["iteration_budget_recommendation"] = legacy_budget
            legacy["optimization"]["max_iterations"] = legacy_budget["suggested_max_iterations"]
            if "full_cohort_initialization" in legacy_calibration:
                legacy_calibration["full_cohort_initialization"]["individual_max_iterations"] = (
                    legacy_budget["suggested_max_iterations"])
            if existing != legacy:
                raise ReferenceCalibrationStudyError("Existing final configuration differs")
    else:
        _write_yaml(final_path, config, overwrite=False)
    return final_path


_PARAMETER_REPORT_GUIDANCE: dict[str, tuple[str, str]] = {
    "attachment_kernel_width": (
        "Surface-matching detail width",
        "Smaller values follow finer surface detail but can follow mesh texture or "
        "noise. Larger values emphasize broader, smoother shape agreement.",
    ),
    "deformation_kernel_width": (
        "Deformation spread",
        "Smaller values allow changes to remain more local and flexible. Larger "
        "values spread motion more smoothly and globally.",
    ),
    "initial_control_point_spacing": (
        "Initial control-point spacing",
        "Smaller spacing creates a denser, more flexible and more expensive control "
        "grid. Larger spacing creates a sparser, smoother grid.",
    ),
    "noise_std": (
        "Fit-versus-regularity weight",
        "Smaller values push harder toward the observed surfaces. Larger values "
        "permit more mismatch in exchange for smoother deformation.",
    ),
    "timepoints": (
        "Numerical time points",
        "More points calculate the deformation path more finely but usually increase "
        "runtime. This controls numerical accuracy, not anatomical flexibility.",
    ),
}


def _selection_reason(
    assessment: CalibrationStageAssessment,
    selected_candidate_id: str,
) -> str:
    if assessment.version == "attachment-comparison-v1":
        return (
            "Researcher selected one matching method/settings candidate after recorded "
            "every-specimen visual review. The method comparison uses independent original-"
            "surface and regional distances, not native objective values. The categorical "
            "choice is retained for the whole cohort; this is not automatic anatomical approval."
        )
    if assessment.metric_weights == (("timepoints", 1.0),):
        return (
            "Selected a timepoint option meeting the prospectively recorded numerical "
            "tolerances against its next finer complete-cohort comparison. The recommended "
            "option is the smallest qualifying timepoint count; anatomical approval remains "
            "a separate recorded all-specimen decision."
        )
    selected = next(
        candidate
        for candidate in assessment.candidates
        if candidate.candidate_id == selected_candidate_id
    )
    score = selected.balanced_score
    score_text = "not available" if score is None else f"{score:.6g}"
    weight_stability = assessment.weight_stability
    subject_stability = assessment.subject_bootstrap_stability
    stability_text = (
        "not assessed"
        if weight_stability is None
        else f"{weight_stability:.1%} across metric-weight scenarios"
    )
    subject_text = (
        "subject resampling not available"
        if subject_stability is None
        else f"{subject_stability:.1%} across deterministic subject bootstraps"
    )
    return (
        "Retained the eligible Pareto candidate with the lowest "
        f"published weighted comparison score ({score_text}); support was "
        f"{stability_text} and {subject_text}. Confidence: "
        f"{assessment.recommendation_confidence}; independent rank candidate: "
        f"{assessment.independent_rank_candidate_id}; search: {assessment.search_range_status}. "
        "The tested search was centered on the researcher's declared biological priorities."
    )


def _calibration_report_payload(
    root: Path,
    manifest: Mapping[str, Any],
    plan: ReferenceCalibrationPlan,
    events: tuple[dict[str, Any], ...],
    selected_values: Mapping[str, float],
    selected_candidate_ids: Mapping[str, str],
    final_config: Path,
) -> dict[str, object]:
    source = load_config(_safe_study_path(root, manifest["source_config"]["copy"]))
    recommendation = (
        source.get("project", {}).get("parameter_provenance", {}).get("recommendation", {})
    )
    declared_priorities = {
        "surface_detail_intent": recommendation.get("surface_detail_intent", "not recorded"),
        "deformation_scale_intent": recommendation.get("deformation_scale_intent", "not recorded"),
        "expected_shape_disparity": recommendation.get("expected_shape_disparity", "moderate"),
        "smallest_relevant_feature": plan.smallest_relevant_feature,
    }
    selection_events = {
        str(event["stage_id"]): event for event in events if event["event"] == "stage_selected"
    }
    stages: list[dict[str, object]] = []
    for stage in plan.stages:
        selected_id = selected_candidate_ids[stage.stage_id]
        selected = next(
            candidate for candidate in stage.candidates if candidate.candidate_id == selected_id
        )
        event = selection_events[stage.stage_id]
        assessment = event.get("assessment", {})
        assessment_candidates = {
            str(candidate["candidate_id"]): candidate
            for candidate in assessment.get("candidates", [])
        }
        alternatives = []
        for candidate in stage.candidates:
            candidate_assessment = assessment_candidates.get(candidate.candidate_id, {})
            alternatives.append(
                {
                    "candidate_id": candidate.candidate_id,
                    "label": candidate.label,
                    "parameter_values": candidate.values,
                    "eligible": candidate_assessment.get("eligible"),
                    "pareto_optimal": candidate_assessment.get("pareto_optimal"),
                    "balanced_score": candidate_assessment.get("balanced_score"),
                    "weight_win_fraction": candidate_assessment.get("weight_win_fraction"),
                    "subject_bootstrap_win_fraction": candidate_assessment.get(
                        "subject_bootstrap_win_fraction"
                    ),
                    "score_range": candidate_assessment.get("score_range"),
                    "rejection_reasons": candidate_assessment.get("rejection_reasons", []),
                    "selected": candidate.candidate_id == selected_id,
                }
            )
        stages.append(
            {
                "stage_id": stage.stage_id,
                "title": stage.title,
                "selected_candidate_id": selected_id,
                "selected_label": selected.label,
                "selected_parameter_values": selected.values,
                "visual_review_policy": event.get("visual_review_policy", "historical"),
                "visual_display_scopes": event.get("visual_display_scopes", {}),
                "selection_mode": event.get("selection_mode", "researcher_manual"),
                "iteration_limit_provisional": event.get("iteration_limit_provisional"),
                "final_pilot_completion": event.get("final_pilot_completion"),
                "selection_reason": event.get(
                    "selection_reason",
                    "The researcher explicitly selected this candidate.",
                ),
                "balanced_candidate_id": assessment.get("balanced_candidate_id"),
                "recommendation_confidence": assessment.get(
                    "recommendation_confidence", "not_assessed"
                ),
                "automatic_selection_allowed": assessment.get("automatic_selection_allowed", False),
                "weight_stability": assessment.get("weight_stability"),
                "subject_bootstrap_stability": assessment.get("subject_bootstrap_stability"),
                "score_margin": assessment.get("score_margin"),
                "independent_rank_candidate_id": assessment.get("independent_rank_candidate_id"),
                "search_range_status": assessment.get("search_range_status", "not_evaluated"),
                "search_boundary_parameters": assessment.get("search_boundary_parameters", []),
                "sensitivity_flags": assessment.get("sensitivity_flags", []),
                "metric_weights": assessment.get("metric_weights", {}),
                "alternatives": alternatives,
            }
        )
    parameters = []
    for name in (
        "attachment_kernel_width",
        "deformation_kernel_width",
        "initial_control_point_spacing",
        "noise_std",
        "timepoints",
    ):
        title, meaning = _PARAMETER_REPORT_GUIDANCE[name]
        value = selected_values[name]
        parameters.append(
            {
                "name": name,
                "title": title,
                "value": int(value) if name == "timepoints" else float(value),
                "unit": None if name == "timepoints" else plan.coordinate_unit,
                "meaning": meaning,
            }
        )
    density_report = {}
    if manifest.get("control_density"):
        from diffeoforge.reference_control_density import report as density_comparison_report

        density_report["control_point_density"] = density_comparison_report(root)
    width = _width_stage_status(manifest, events)
    return {
        **density_report,
        **({"width_refinement": width} if width else {}),
        "report_version": "0.2",
        "study_id": manifest["study_id"],
        "plan_fingerprint": plan.fingerprint,
        "status": "provisional_pilot_recommendation",
        "summary": (
            "Bounded QC follow-up completed with explicit visual selection at each stage. "
            "This is adaptive recalibration, not independent validation or approval of a "
            "final atlas. A new full-cohort atlas and QC remain required."
            if plan.qc_recalibration_source
            else "Staged pilot selection completed. Consult each recorded "
            "selection mode and visual decision, including any historical automatic "
            "selections. Current selection requires every-specimen visual approval. "
            "Full-cohort confirmation and anatomical QC remain required."
        ),
        "coordinate_unit": plan.coordinate_unit,
        "pilot_subjects": [subject.filename for subject in plan.selected_pilot_subjects],
        "declared_priorities": declared_priorities,
        "recommended_parameters": parameters,
        "stage_decisions": stages,
        "search_history": list(events),
        "numerical_qualification": [
            _read_json(_safe_study_path(root, event["receipt"]), "qualification receipt")
            for event in events
            if event["event"] == "pilot_qualification_finished"
        ],
        "saved_model_integration_checks": [
            _read_json(_safe_study_path(root, event["receipt"]), "integration receipt")
            for event in events
            if event["event"] == "pilot_integration_check_finished"
        ],
        "final_pilot_completion": next(
            (
                e["final_pilot_completion"]
                for e in reversed(events)
                if e["event"] == "stage_selected" and e.get("final_pilot_completion")
            ),
            None,
        ),
        **(
            {
                "numerical_integration_criteria": next(
                    e for e in reversed(events) if e["event"] == "integration_tolerances_declared"
                )
            }
            if any(e["event"] == "integration_tolerances_declared" for e in events)
            else {}
        ),
        "final_configuration": _relative_path(root, final_config),
        "full_cohort_confirmation_required": True,
        "next_steps": list(plan.final_confirmation_required),
        "limitations": list(plan.limitations)
        + (
            [
                "One or more stages used a visually approved fit at the iteration limit "
                "provisionally. Those runs remain non-converged; visual fit does not establish "
                "stable momenta or morphospace. Consult the separate final-stage evidence."
            ]
            if any(e.get("iteration_limit_provisional") for e in selection_events.values())
            else []
        ),
        **(
            {"qc_recalibration_source": dict(plan.qc_recalibration_source)}
            if plan.qc_recalibration_source
            else {}
        ),
    }


def _format_report_value(value: object, unit: object) -> str:
    if isinstance(value, int):
        rendered = str(value)
    else:
        rendered = f"{float(value):.8g}"
    return rendered if not unit else f"{rendered} {unit}"


def _calibration_report_html(report: Mapping[str, object]) -> str:
    width = report.get("width_refinement")
    width_notice = (
        f'<p class="notice">{html.escape(width["summary"])}</p>' if width else ""
    )
    parameters = report["recommended_parameters"]
    stages = report["stage_decisions"]
    priorities = report["declared_priorities"]
    parameter_rows = "".join(
        "<tr>"
        f"<td><strong>{html.escape(str(item['title']))}</strong></td>"
        f"<td>{html.escape(_format_report_value(item['value'], item['unit']))}</td>"
        f"<td>{html.escape(str(item['meaning']))}</td>"
        "</tr>"
        for item in parameters
    )
    rendered_stages: list[str] = []
    for item in stages:
        alternative_rows: list[str] = []
        for candidate in item["alternatives"]:
            values = ", ".join(
                f"{name}={float(value):.8g}"
                for name, value in candidate["parameter_values"].items()
            )
            score = candidate["balanced_score"]
            score_text = "not available" if score is None else f"{float(score):.6g}"
            weight_support = candidate["weight_win_fraction"]
            weight_text = (
                "not available" if weight_support is None else f"{float(weight_support):.1%}"
            )
            subject_support = candidate["subject_bootstrap_win_fraction"]
            subject_text = (
                "not available" if subject_support is None else f"{float(subject_support):.1%}"
            )
            alternative_rows.append(
                "<tr>"
                f"<td>{html.escape(str(candidate['label']))}</td>"
                f"<td>{html.escape(values)}</td>"
                f"<td>{'yes' if candidate['eligible'] else 'no'}</td>"
                f"<td>{score_text}</td>"
                f"<td>{weight_text}</td>"
                f"<td>{subject_text}</td>"
                "</tr>"
            )
        alternatives = "".join(alternative_rows)
        weight_stability = item["weight_stability"]
        subject_stability = item["subject_bootstrap_stability"]
        score_margin = item["score_margin"]
        stability_summary = (
            "Metric-weight support: "
            + ("not available" if weight_stability is None else f"{float(weight_stability):.1%}")
            + " Â· Subject-resampling support: "
            + ("not available" if subject_stability is None else f"{float(subject_stability):.1%}")
            + " Â· Score separation: "
            + ("not available" if score_margin is None else f"{float(score_margin):.4f}")
        )
        flags = "".join(f"<li>{html.escape(str(flag))}</li>" for flag in item["sensitivity_flags"])
        flag_html = (
            "<p><strong>No material sensitivity warning was triggered.</strong></p>"
            if not flags
            else f"<p><strong>Sensitivity warnings:</strong></p><ul>{flags}</ul>"
        )
        rendered_stages.append(
            "<section class='card'>"
            f"<h3>{html.escape(str(item['title']))}</h3>"
            f"<p class='confidence'><strong>Evidence grade: "
            f"{html.escape(str(item['recommendation_confidence']).upper())}</strong><br>"
            f"{html.escape(stability_summary)}</p>"
            f"<p><strong>Recommended option:</strong> "
            f"{html.escape(str(item['selected_label']))} "
            f"(<code>{html.escape(str(item['selected_candidate_id']))}</code>)</p>"
            f"<p>{html.escape(str(item['selection_reason']))}</p>"
            f"{flag_html}"
            "<details><summary>See all tested alternatives and scores</summary>"
            "<p>The balanced score is only comparable within this stage; lower is "
            "favored by the published weighting.</p>"
            "<table><thead><tr><th>Option</th><th>Values</th><th>Passed automatic "
            "checks</th><th>Balanced score</th><th>Weight-scenario wins</th>"
            "<th>Subject-bootstrap wins</th></tr></thead>"
            f"<tbody>{alternatives}</tbody></table></details>"
            "</section>"
        )
    stage_rows = "".join(rendered_stages)
    next_steps = "".join(f"<li>{html.escape(str(item))}</li>" for item in report["next_steps"])
    limitations = "".join(f"<li>{html.escape(str(item))}</li>" for item in report["limitations"])
    qualifications = report.get("numerical_qualification", [])
    qualification_html = ""
    if qualifications:
        selected_final = report["stage_decisions"][-1]["selected_candidate_id"]
        receipt = next(
            (r for r in qualifications if r["candidate_id"] == selected_final),
            qualifications[-1],
        )
        criteria = "".join(
            f"<li>{html.escape(key)}: {html.escape(str(value))}</li>"
            for key, value in receipt["criteria"].items()
        )
        qualification_html = (
            "<h2>Independent numerical qualification</h2>"
            + (
                "<p>The declared optimizer and fixed-state integration gates passed. "
                "This is local engineering evidence, not proof of a global optimum.</p>"
                if receipt["numerical_pass"]
                else "<p>The legacy numerical qualification did NOT pass. Its criteria, "
                "measurements and failed gates remain unchanged in the JSON report.</p>"
            )
            + f"<details><summary>Prospectively declared criteria</summary><ul>{criteria}"
            "</ul></details>"
        )
    completion = report.get("final_pilot_completion")
    if completion:
        qualification_html = (
            "<h2>Saved-model completion</h2><p>Fixed-state integration checked; the exact "
            "joint fit has recorded anatomical approval. "
            + (
                "PROVISIONAL: the optimizer reached its iteration limit. Optimizer stability "
                "and stable momenta are not established. "
                if completion["provisional"]
                else "The optimizer reported its configured native convergence criterion. "
            )
            + html.escape(completion["limitation"])
            + "</p>"
            + qualification_html
        )
    density_html = ""
    if report.get("control_point_density"):
        from diffeoforge.reference_control_density import report_html as density_comparison_html

        density_html = density_comparison_html(report["control_point_density"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>DiffeoForge pilot calibration report</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:1100px;margin:36px auto;
padding:0 24px;color:#103b3b;line-height:1.45}}
h1,h2,h3{{color:#073c3b}}
.notice{{background:#e3f6ef;border-left:5px solid #13856f;padding:14px 18px}}
.confidence{{background:#eef5f4;border-radius:6px;padding:10px 12px}}
table{{border-collapse:collapse;width:100%}}
th,td{{border:1px solid #c8d9d7;padding:10px;text-align:left;vertical-align:top}}
th{{background:#eef5f4}}
.card{{border:1px solid #c8d9d7;border-radius:8px;padding:10px 16px;margin:12px 0}}
code{{background:#eef5f4;padding:2px 5px}}
.footer{{color:#526c6a;font-size:.9em;margin-top:30px}}
</style></head><body>
<h1>DiffeoForge pilot calibration report</h1>
<p class="notice"><strong>Provisional recommendation.</strong>
{html.escape(str(report["summary"]))}</p>{width_notice}
<h2>Your declared priorities</h2>
<p>Surface detail: <strong>{html.escape(str(priorities["surface_detail_intent"]))}</strong><br>
Expected difference amplitude:
<strong>{html.escape(str(priorities["expected_shape_disparity"]))}</strong><br>
Deformation reach: <strong>{html.escape(str(priorities["deformation_scale_intent"]))}</strong></p>
<h2>Recommended parameters</h2>
<table><thead><tr><th>Parameter</th><th>Recommended value</th><th>What it changes</th></tr></thead>
<tbody>{parameter_rows}</tbody></table>
<h2>How DiffeoForge reached this recommendation</h2>
<p>The first stage jointly screened matching resolution and deformation reach;
later stages refined deformation, fit regularization, and numerical integration.
DiffeoForge allowed an automatic choice only when the same candidate remained
preferred under reasonable metric-weight changes, an independent rank analysis,
and subject resampling whenever subject-level evidence was available. Ambiguous
evidence required a recorded researcher decision.</p>
{density_html}
{stage_rows}
{qualification_html}
<h2>Required next steps</h2><ol>{next_steps}</ol>
<h2>Limitations</h2><ul>{limitations}</ul>
<p class="footer">Study ID: {html.escape(str(report["study_id"]))}<br>
Plan fingerprint: <code>{html.escape(str(report["plan_fingerprint"]))}</code></p>
</body></html>"""


def _write_calibration_report(
    root: Path,
    manifest: Mapping[str, Any],
    plan: ReferenceCalibrationPlan,
    events: tuple[dict[str, Any], ...],
    selected_values: Mapping[str, float],
    selected_candidate_ids: Mapping[str, str],
    final_config: Path,
) -> tuple[Path, Path]:
    report = _calibration_report_payload(
        root,
        manifest,
        plan,
        events,
        selected_values,
        selected_candidate_ids,
        final_config,
    )
    json_path = root / CALIBRATION_REPORT_JSON
    html_path = root / CALIBRATION_REPORT_HTML
    for path, rendered in (
        (json_path, _canonical_json(report, indent=2)),
        (html_path, _calibration_report_html(report)),
    ):
        if path.exists():
            if path.read_text(encoding="utf-8") != rendered:
                raise ReferenceCalibrationStudyError("Existing final calibration report differs")
        else:
            write_text_safely(path, rendered, overwrite=False)
    return json_path, html_path


def load_reference_calibration_report(
    study_directory: Path | str,
) -> dict[str, Any]:
    """Load the verified machine-readable final pilot report."""

    snapshot = load_reference_calibration_study(study_directory)
    if snapshot.status != "completed" or snapshot.report_json_path is None:
        raise ReferenceCalibrationStudyError(
            "The calibration study has no completed recommendation report"
        )
    return _read_json(snapshot.report_json_path, "pilot calibration report")


def iteration_limit_selection_available(
    snapshot: ReferenceCalibrationStudySnapshot,
    candidate_id: str,
) -> bool:
    """Cheap UI predicate; the writer also verifies assessment and bound QC.

    Historical joint runs have no fit_scope field. Singleton probes and screening
    results cannot become provisional joint selections.
    """
    stage = snapshot.current_stage
    candidate = next((c for c in snapshot.candidates if c.candidate_id == candidate_id), None)
    metrics = candidate.metrics if candidate else None
    return bool(
        stage
        and stage.order in (1, 2, 3)
        and snapshot.plan.execution_scope != "single_specimen_probe"
        and candidate
        and candidate.status == "completed"
        and metrics
        and metrics.get("completed") is True
        and metrics.get("converged") is False
        and metrics.get("fit_scope") in (None, "full_targets")
        and metrics.get("optimizer_stop_signal") == "maximum_iterations"
        and type(metrics.get("maximum_iterations")) is int
        and metrics["maximum_iterations"] > 0
        and type(metrics.get("final_iteration")) is int
        and metrics["final_iteration"] >= metrics["maximum_iterations"]
        and type(metrics.get("invalid_face_count")) is int
        and metrics["invalid_face_count"] == 0
        and type(metrics.get("subject_reconstruction_count")) is int
        and metrics["subject_reconstruction_count"] == len(snapshot.plan.selected_pilot_subjects)
    )


def record_reference_calibration_iteration_limit_selection(
    study_directory: Path | str,
    *,
    selected_candidate_id: str,
) -> tuple[ReferenceCalibrationStudySnapshot, CalibrationStageAssessment]:
    """Explicitly explore a reviewed capped joint fit without claiming convergence."""
    return _record_reference_calibration_stage_selection(
        study_directory,
        visual_approvals={},
        selected_candidate_id=selected_candidate_id,
        selection_mode="researcher_iteration_limit_provisional",
        selection_reason=(
            "Researcher explicitly kept the visually approved joint fit provisionally "
            "after the iteration limit. Optimizer convergence is not established. "
            "This permits parameter exploration only; stage 4 still requires convergence "
            "and numerical qualification, and the full cohort requires a new atlas and QC."
        ),
    )


def _record_reference_calibration_stage_selection(
    study_directory: Path | str,
    *,
    visual_approvals: Mapping[str, bool],
    selected_candidate_id: str,
    selection_mode: str,
    selection_reason: str,
) -> tuple[ReferenceCalibrationStudySnapshot, CalibrationStageAssessment]:
    """Record one verified stage selection and advance the immutable study."""

    from diffeoforge.pilot_projection_worker import stage_lock

    root = Path(study_directory).expanduser().resolve()
    if not root.is_dir():
        raise ReferenceCalibrationStudyError(f"Calibration study directory does not exist: {root}")
    if not all((root / p).is_file() for p in (STUDY_MANIFEST, STUDY_DIGEST, STUDY_EVENTS)):
        raise ReferenceCalibrationStudyError("Study manifest, digest or ledger is absent")
    lease = root / "stage-preparation.lease"
    if lease.is_symlink() or lease.resolve() != lease or (lease.exists() and not lease.is_file()):
        raise ReferenceCalibrationStudyError("Redirected stage preparation lease")
    with stage_lock(root, "stage-preparation", busy_message="Stage preparation is already active"):
        return _select_and_prepare(
            root, visual_approvals=visual_approvals, selected_candidate_id=selected_candidate_id,
            selection_mode=selection_mode, selection_reason=selection_reason,
        )


def _select_and_prepare(
    root: Path,
    *,
    visual_approvals: Mapping[str, bool],
    selected_candidate_id: str,
    selection_mode: str,
    selection_reason: str,
) -> tuple[ReferenceCalibrationStudySnapshot, CalibrationStageAssessment]:
    snapshot = load_reference_calibration_study(root)
    resuming = snapshot.status == "preparation_pending"
    if resuming:
        recorded = _load_events(root)[-1]
        approvals = recorded.get("visual_approvals")
        # The regular review action can finish any saved choice, including
        # provisional and retained fits. Its original mode and reason stay bound.
        if (
            recorded.get("event") != "stage_selected"
            or recorded.get("event_version") != EVENT_VERSION
            or selected_candidate_id != recorded.get("candidate_id")
            or not isinstance(approvals, dict)
            or any(approvals.get(k) is not v for k, v in visual_approvals.items())
            or recorded.get("selection_mode") not in (
                "researcher_manual", "researcher_retained_approved_fit",
                "researcher_iteration_limit_provisional",
                "researcher_provisional_balanced_override",
                "automatic_provisional_afk_v1", "automatic_provisional_balanced_score",
            )
            or not isinstance(recorded.get("selection_reason"), str)
            or selection_mode not in ("researcher_manual", recorded["selection_mode"])
        ):
            raise ReferenceCalibrationStudyError("Only the recorded stage choice can be resumed")
        selection_mode = recorded["selection_mode"]
        selection_reason = recorded["selection_reason"]
        visual_approvals = approvals
    retaining = selection_mode == "researcher_retained_approved_fit"
    guided = (snapshot.attachment_comparison or {}).get("guided")
    if (guided and snapshot.current_stage and snapshot.current_stage.order == 1
            and guided["phase"] != "joint"):
        raise ReferenceCalibrationStudyError(
            "Use the guided method/coverage transition; an individual screen cannot "
            "replace the joint pilot and its numerical qualification"
        )
    if snapshot.current_stage is None or (
        not resuming and snapshot.status != "awaiting_review"
        and not (retaining and snapshot.status == "ready")
    ):
        raise ReferenceCalibrationStudyError("The current calibration stage is not awaiting review")
    if snapshot.visual_reviews.get(selected_candidate_id) is not True:
        raise ReferenceCalibrationStudyError(
            "Every pilot specimen must pass recorded visual QC before selecting this option. "
            "A numerical leader or a provisional override is not anatomical approval."
        )
    if snapshot.plan.qc_recalibration_source and not selection_mode.startswith("researcher_"):
        raise ReferenceCalibrationStudyError(
            "QC recalibration requires explicit visual approval of the selected candidate, "
            "including concerns and controls"
        )
    candidate_ids = {candidate.candidate_id for candidate in snapshot.candidates}
    visual_approvals = dict(visual_approvals)
    unexpected_review_ids = (set(visual_approvals) | set(snapshot.visual_reviews)) - candidate_ids
    if unexpected_review_ids:
        raise ReferenceCalibrationStudyError(
            "Visual-QC decisions contain unknown candidates: "
            + ", ".join(sorted(unexpected_review_ids))
        )
    # Check the caller's decisions before merging them with bound reviews.
    # Only a new specimen review can revise a saved decision. A pending
    # selection replays its exact historical record, verified again below.
    for identifier, approved in visual_approvals.items():
        if type(approved) is not bool:
            raise ReferenceCalibrationStudyError("Visual-QC decisions must be true or false")
        saved = snapshot.visual_reviews.get(identifier)
        if saved is not None and approved is not saved:
            raise CandidateReviewConflict(
                f"Conflicting visual QC for {identifier}. Reload the pilot and update "
                "the specimen review before selecting a candidate."
            )
        if approved and saved is None and not resuming:
            raise ReferenceCalibrationStudyError(
                f"Approval of {identifier} requires recorded visual QC for every pilot specimen."
            )
    visual_approvals.update(snapshot.visual_reviews)
    assessment = assess_reference_calibration_snapshot(
        replace(snapshot, status="awaiting_review"),
        visual_approvals=visual_approvals,
        completion_preview=selection_mode
        in {"researcher_saved_model_completion", "researcher_final_provisional"},
    )
    selected_assessment = next(
        (
            candidate
            for candidate in assessment.candidates
            if candidate.candidate_id == selected_candidate_id
        ),
        None,
    )
    if selected_assessment is None:
        raise ReferenceCalibrationStudyError(
            f"Unknown candidate selection: {selected_candidate_id}"
        )
    retained_event = next(
        (
            event
            for event in _load_events(root)
            if event["event"] == "stage_retained"
            and event["stage_id"] == snapshot.current_stage.stage_id
            and event["candidate"]["candidate_id"] == selected_candidate_id
        ),
        None,
    )
    provisional = selection_mode == "researcher_iteration_limit_provisional" or bool(
        retaining and retained_event and retained_event.get("iteration_limit_provisional")
    )
    final_completion = None
    if selection_mode in {"researcher_saved_model_completion", "researcher_final_provisional"}:
        from diffeoforge.reference_pilot_completion import decision

        if snapshot.current_stage.order != 4:
            raise ReferenceCalibrationStudyError("Saved-model completion belongs to Stage 4")
        final_completion = decision(snapshot, selected_candidate_id)
        expected_mode = (
            "researcher_final_provisional"
            if final_completion["provisional"]
            else "researcher_saved_model_completion"
        )
        if selection_mode != expected_mode:
            raise ReferenceCalibrationStudyError("Saved-model completion mode is inconsistent")
    if provisional and (
        not iteration_limit_selection_available(snapshot, selected_candidate_id)
        or selected_assessment.rejection_reasons != ("optimizer convergence was not established",)
    ):
        raise ReferenceCalibrationStudyError(
            "Provisional selection requires a complete, valid, visually approved joint fit "
            "stopped only at the iteration limit in stages 1â€“3. Other evidence failures "
            "and stage 4 cannot be bypassed."
        )
    if not selected_assessment.eligible and not provisional and not final_completion:
        raise ReferenceCalibrationStudyError(
            "Selected candidate is not eligible: "
            + "; ".join(selected_assessment.rejection_reasons)
        )
    selected = next(
        candidate
        for candidate in snapshot.current_stage.candidates
        if candidate.candidate_id == selected_candidate_id
    )
    selection_record = {
        "stage_id": snapshot.current_stage.stage_id,
        "candidate_id": selected_candidate_id,
        "parameter_values": selected.values,
        "visual_approvals": dict(visual_approvals),
        "visual_review_policy": (
            "retained_preceding_review_v1"
            if retained_event
            else "explicit_every_specimen_fit_with_display_scope_v3"
        ),
        **({"retained_source": retained_event["retained_source"]} if retained_event else {}),
        "visual_display_scopes": dict(snapshot.visual_display_scopes),
        "problem_regions": dict(snapshot.problem_regions),
        "visual_review_status": {
            candidate.candidate_id: (
                "passed"
                if visual_approvals.get(candidate.candidate_id) is True
                else (
                    "failed"
                    if visual_approvals.get(candidate.candidate_id) is False
                    else "not_performed"
                )
            )
            for candidate in snapshot.candidates
        },
        "assessment": assessment.as_manifest(),
        "selection_mode": selection_mode,
        **(
            {"width_review_revisions": dict(snapshot.visual_review_revisions)}
            if any(_width_candidate(c) for c in snapshot.candidates)
            and (not resuming or "width_review_revisions" in recorded)
            else {}
        ),
        "selection_reason": selection_reason,
        "researcher_decision": selection_mode.startswith("researcher_"),
        **({"final_pilot_completion": final_completion} if final_completion else {}),
        **(
            {
                "iteration_limit_provisional": {
                    "version": "iteration-limit-exploration-v1",
                    "converged": False,
                    "binding": _candidate_review_binding(
                        next(
                            c
                            for c in snapshot.candidates
                            if c.candidate_id == selected_candidate_id
                        )
                    ),
                    "retained_source": retained_event.get("iteration_limit_provisional")
                    if retained_event
                    else None,
                    "limitation": "Parameter exploration only; numerical qualification "
                    "and full-cohort confirmation remain required.",
                }
            }
            if provisional
            else {}
        ),
    }
    pending = next((e for e in reversed(_load_events(root))
                    if e["event"] == "stage_selected"
                    and e.get("stage_id") == snapshot.current_stage.stage_id), None)
    if resuming:
        envelope = {"event_version", "event", "sequence", "previous_hash", "event_hash"}
        saved = {k: v for k, v in recorded.items() if k not in envelope}
        if pending != recorded or _canonical_hash(saved) != _canonical_hash(selection_record):
            raise ReferenceCalibrationStudyError("The recorded stage choice no longer verifies")
    elif pending is not None:
        if not final_completion or any(
            pending.get(key) != selection_record.get(key)
            for key in ("candidate_id", "parameter_values", "selection_mode",
                        "final_pilot_completion")
        ):
            raise ReferenceCalibrationStudyError("Pending final pilot decision differs")
        # Retry serialization using the same verified owner decision, never a new fit.
    else:
        with _review_writer(root) as series_root:
            current = _load_events(root)
            _, revisions, _ = _review_state(
                root, current, _read_review_journal(series_root),
                snapshot.current_stage.stage_id, candidate_ids,
            )
            if (len(current) != snapshot.event_count
                    or revisions != snapshot.visual_review_revisions):
                raise CandidateReviewConflict("The stage evidence changed. Reload the pilot.")
            pending = _append_event(root, "stage_selected", selection_record)
    manifest = _verify_manifest(root)
    selected_values, selected_candidates = _selected_state(_load_events(root))
    if snapshot.current_stage.order < len(snapshot.plan.stages):
        next_stage = snapshot.plan.stages[snapshot.current_stage.order]
        _prepare_stage(
            root,
            manifest,
            snapshot.plan,
            next_stage,
            selected_values,
            continuation_source=snapshot,
            continuation_candidate_id=selected_candidate_id,
            decision_hash=pending["event_hash"],
        )
    else:
        events = _load_events(root)
        decision_event_hash = str(next(
            e["event_hash"] for e in reversed(events)
            if e["event"] == "stage_selected"
            and e["stage_id"] == snapshot.current_stage.stage_id
        ))
        selection_modes = {
            str(event["stage_id"]): str(event.get("selection_mode", "researcher_manual"))
            for event in events
            if event["event"] == "stage_selected"
        }
        final_path = _final_configuration(
            root,
            manifest,
            selected_values,
            selected_candidates,
            selection_modes,
            decision_event_hash,
            continuation_source=snapshot,
        )
        report_json, report_html = _write_calibration_report(
            root,
            manifest,
            snapshot.plan,
            events,
            selected_values,
            selected_candidates,
            final_path,
        )
        _append_event(
            root,
            "study_completed",
            {
                "selected_candidate_ids": selected_candidates,
                "selected_values": selected_values,
                "final_config": _relative_path(root, final_path),
                "final_config_sha256": sha256_file(final_path),
                "report_json": _relative_path(root, report_json),
                "report_json_sha256": sha256_file(report_json),
                "report_html": _relative_path(root, report_html),
                "report_html_sha256": sha256_file(report_html),
                "full_cohort_confirmation_required": True,
            },
        )
    return load_reference_calibration_study(root), assessment


def record_reference_calibration_stage_review(
    study_directory: Path | str,
    *,
    visual_approvals: Mapping[str, bool],
    selected_candidate_id: str,
) -> tuple[ReferenceCalibrationStudySnapshot, CalibrationStageAssessment]:
    """Advance a researcher-selected stage after recorded every-specimen visual QC."""

    return _record_reference_calibration_stage_selection(
        study_directory,
        visual_approvals=visual_approvals,
        selected_candidate_id=selected_candidate_id,
        selection_mode="researcher_manual",
        selection_reason=(
            "The researcher explicitly selected this candidate after reviewing the "
            "available fit evidence and recorded every-specimen visual QC."
        ),
    )


def record_reference_calibration_provisional_override(
    study_directory: Path | str,
    *,
    visual_approvals: Mapping[str, bool],
    selected_candidate_id: str,
) -> tuple[ReferenceCalibrationStudySnapshot, CalibrationStageAssessment]:
    """Advance an ambiguous stage with an explicit researcher-authorized default.

    This is deliberately distinct from automatic selection: the evidence did not
    meet the predeclared robustness threshold, so provenance must retain that the
    researcher accepted the balanced-score candidate provisionally.
    """

    return _record_reference_calibration_stage_selection(
        study_directory,
        visual_approvals=visual_approvals,
        selected_candidate_id=selected_candidate_id,
        selection_mode="researcher_provisional_balanced_override",
        selection_reason=(
            "The automatic evidence did not identify a robust unique winner. The "
            "researcher explicitly authorized the displayed balanced-score candidate "
            "as a provisional choice so that pilot calibration could continue."
        ),
    )


def select_reference_calibration_stage_automatically(
    study_directory: Path | str,
    *,
    afk: bool = False,
    visual_approvals: Mapping[str, bool] | None = None,
    selection_reason_prefix: str = "",
) -> tuple[ReferenceCalibrationStudySnapshot, CalibrationStageAssessment]:
    """Advance one stage using the transparent provisional balanced recommendation."""

    root = Path(study_directory).expanduser().resolve()
    snapshot = load_reference_calibration_study(root)
    if snapshot.status != "awaiting_review" or snapshot.current_stage is None:
        raise ReferenceCalibrationStudyError(
            "The current calibration stage is not ready for automatic selection"
        )
    if any(candidate.status != "completed" for candidate in snapshot.candidates):
        raise ReferenceCalibrationStudyError(
            "Automatic selection requires every declared candidate to complete"
        )
    approvals = dict(visual_approvals or {})
    if afk:
        consent = next(
            (
                event
                for event in reversed(_load_events(root))
                if event["event"] == "afk_policy_authorized"
            ),
            None,
        )
        if (
            consent is None
            or consent.get("policy")
            not in {"bounded-pilot-provisional-v1", "bounded-pilot-outward-v1"}
            or consent.get("plan_fingerprint") != snapshot.plan.fingerprint
            or snapshot.current_stage.stage_id not in consent.get("remaining_stage_ids", [])
        ):
            raise ReferenceCalibrationStudyError(
                "AFK selection requires recorded policy authorization"
            )
    assessment = assess_reference_calibration_snapshot(snapshot, visual_approvals=approvals)
    selected_candidate_id = assessment.balanced_candidate_id
    if selected_candidate_id is None:
        reasons = []
        for candidate in assessment.candidates:
            reasons.extend(candidate.rejection_reasons)
        raise ReferenceCalibrationStudyError(
            "Automatic pilot calibration found no eligible candidate in stage "
            f"{snapshot.current_stage.stage_id!r}: " + "; ".join(dict.fromkeys(reasons))
        )
    if not assessment.automatic_selection_allowed and not afk:
        details = "; ".join(assessment.sensitivity_flags) or (
            "the evidence did not meet the predeclared robustness thresholds"
        )
        raise ReferenceCalibrationStudyError(
            "Automatic pilot calibration refused to invent a unique winner for stage "
            f"{snapshot.current_stage.stage_id!r}. Confidence is "
            f"{assessment.recommendation_confidence!r}: {details}. Review the Pareto "
            "candidates or expand the pilot evidence."
        )
    return _record_reference_calibration_stage_selection(
        root,
        visual_approvals=approvals,
        selected_candidate_id=selected_candidate_id,
        selection_mode=(
            "automatic_provisional_afk_v1" if afk else "automatic_provisional_balanced_score"
        ),
        selection_reason=(
            str(selection_reason_prefix)
            + (
                "Pre-authorized AFK policy: accept the eligible balanced recommendation "
                "within the existing pilot grid, including ambiguous or boundary-limited "
                "evidence; no visual approval or atlas launch. "
                if afk
                else ""
            )
            + _selection_reason(assessment, selected_candidate_id)
        ),
    )
