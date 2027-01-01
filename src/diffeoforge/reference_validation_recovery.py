"""Hash-bound post-processing recovery, without re-running or editing atlases.

An unclosed study start can be recovered only from the same attempt's
verified terminal backend. Adoption excludes study writers and run owners.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_metrics
from diffeoforge.atomic_io import write_text_safely
from diffeoforge.config import load_config, validate_input_paths
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_study_report import _publish_exclusive
from diffeoforge.reference_validation_metrics import (
    LEGACY_METRIC_VERSION,
    collect_legacy_validation_run_evidence,
    collect_reference_validation_run_evidence,
    metric_description,
)
from diffeoforge.reference_validation_study import (
    _INHERITED_RUN_CORE_ARTIFACTS,
    VALIDATION_MANIFEST,
    ReferenceValidationStudyError,
    ReferenceValidationStudySnapshot,
    ValidationStudyRunState,
    _append_event,
    _canonical_json,
    _check_measurements,
    _cohort_hashes,
    _evidence_from_manifest,
    _finalize_study,
    _load_events,
    _relative,
    _safe_path,
    load_reference_validation_study,
    validation_study_writer_lock,
)
from diffeoforge.result_report import RunReport, collect_run_report
from diffeoforge.run_ownership import claim_run
from diffeoforge.runs import (
    BackendShutdownUnverified,
    _control_receipt,
    _load_resume_provenance,
    effective_reference_config,
)

Study = ReferenceValidationStudySnapshot | holdout.ReferenceHoldoutStudySnapshot
RECOVERY_VERSION = "0.1"
_CORE_FILES = (
    "manifest.json",
    "manifest.sha256",
    "result.json",
    "output-inventory.json",
    "events.jsonl",
    "logs/convergence.csv",
    "logs/deformetrica.log",
)


def _load_study(directory: Path | str) -> Study:
    root = Path(directory).expanduser().resolve()
    if (root / holdout.HOLDOUT_MANIFEST).is_file():
        return holdout.load_reference_holdout_study(root)
    return load_reference_validation_study(root)


def _finish_if_ready(snapshot: Study) -> Study:
    if snapshot.status == "completed" or any(run.status != "completed" for run in snapshot.runs):
        return snapshot
    if isinstance(snapshot, holdout.ReferenceHoldoutStudySnapshot):
        return holdout._finalize_study(snapshot.study_directory)
    return _finalize_study(snapshot.study_directory)


def _state(snapshot: Study, run_id: str) -> ValidationStudyRunState:
    for state in snapshot.runs:
        if state.run_id == run_id:
            return state
    raise ReferenceValidationStudyError(f"Unknown frozen validation run: {run_id}")


def _implementation_sha256() -> str:
    from diffeoforge import (
        _surface_distance,
        atlas_surface_qc,
        mesh_filter_worker,
        reference_fit_search,
    )

    modules = (
        reference_validation_metrics, atlas_surface_qc, reference_fit_search,
        mesh_filter_worker, _surface_distance,
    )
    hashes = [sha256_file(Path(module.__file__)) for module in modules]
    return hashlib.sha256("".join(hashes).encode("ascii")).hexdigest()


def _collector(snapshot: Study):
    if snapshot.metric_version == LEGACY_METRIC_VERSION:
        return collect_legacy_validation_run_evidence
    return collect_reference_validation_run_evidence


def _attempt(state: ValidationStudyRunState) -> Path:
    expected = state.config_path.parent / "runs" / f"attempt-{state.attempts:02d}"
    if (
        state.status not in {"failed", "orphaned"} or state.attempts < 1
        or state.run_directory != expected
    ):
        raise ReferenceValidationStudyError(
            "Recovery requires the exact failed or orphaned attempt"
        )
    return expected


def _attempt_origin(snapshot: Study, state: ValidationStudyRunState) -> dict[str, str]:
    root, run = snapshot.study_directory, _attempt(state)
    name = (
        holdout.HOLDOUT_MANIFEST if isinstance(snapshot, holdout.ReferenceHoldoutStudySnapshot)
        else VALIDATION_MANIFEST
    )
    digest = sha256_file(root / name)
    events = _load_events(root)
    if events[0].get("manifest_sha256") != digest or events[0].get("study_id") != snapshot.study_id:
        raise ReferenceValidationStudyError("Study ledger is bound to another manifest")
    history = [event for event in events if event.get("run_id") == state.run_id]
    starts = [event for event in history if event["event"] == "run_started"]
    orphaned = state.status == "orphaned"
    if (
        len(starts) != state.attempts
        or history[-1]["event"] != ("run_started" if orphaned else "run_failed")
        or any(
            event.get("attempt") != state.attempts
            or _safe_path(root, event.get("run_directory")) != run
            or event.get("finalist_id", state.finalist_id) != state.finalist_id
            or event.get("cohort_id", state.cohort_id) != state.cohort_id
            for event in (starts[-1], history[-1])
        )
    ):
        raise ReferenceValidationStudyError("Study ledger differs from the frozen attempt")
    event_key = "started_event_hash" if orphaned else "failed_event_hash"
    return {"manifest_sha256": digest, event_key: history[-1]["event_hash"]}


def _completed_backend(run: Path) -> RunReport:
    if any((run / name).resolve() != run / name for name in _CORE_FILES):
        raise ReferenceValidationStudyError("Recovery artifacts must not be redirected")
    report = collect_run_report(run)
    result = report.result
    if (
        result.get("status") != "completed"
        or type(result.get("return_code")) is not int or result["return_code"] != 0
        or result.get("execution_error") is not None
    ):
        raise ReferenceValidationStudyError("Recovery requires a successfully completed backend")
    if [e["event"] for e in report.events] != ["prepared", "started", "completed"]:
        raise ReferenceValidationStudyError("Recovery requires a complete backend lifecycle")
    prepared, started, completed = report.events
    if (
        report.manifest["run_id"] != run.name
        or prepared.get("run_id") != run.name
        or result.get("run_id") != run.name
        or result.get("result_version") not in {"0.1", "0.2"}
        or result.get("started_at") != started["timestamp"]
        or any(result.get(k) != started.get(k) for k in ("command", "backend_environment"))
        or any(result.get(k) != completed.get(k) for k in ("duration_seconds", "checkpoint"))
        or result["outputs"].get("inventory_path") != "output-inventory.json"
        or result.get("resume") != _load_resume_provenance(run)
    ):
        raise ReferenceValidationStudyError("Backend result differs from the attempt lifecycle")
    token = run / "logs/backend-control-token"
    command = started.get("command", {})
    if not isinstance(command, dict) or not isinstance(command.get("argv", []), list):
        raise ReferenceValidationStudyError("Invalid backend command in started event")
    supervised = (
        "backend_token_sha256" in started or token.exists() or token.is_symlink()
        or "engine/backend_control.py" in command.get("argv", [])
    )
    reconciled = (
        completed.get("process_stopped_confirmed") is True
        and completed.get("reconciliation_reason")
    )
    if supervised and not reconciled:
        # A detached Linux session may outlive its host launcher.
        # Explicit recovery separately verifies shutdown, including offline WSL.
        try:
            if token.is_symlink() or not token.is_file():
                raise BackendShutdownUnverified("Missing launch token")
            value = token.read_text(encoding="ascii")
            digest = hashlib.sha256(value.encode("ascii")).hexdigest()
            if (
                not re.fullmatch("[0-9a-f]{64}", value)
                or started.get("backend_token_sha256", digest) != digest
            ):
                raise BackendShutdownUnverified("Launch token changed")
            receipt = _control_receipt(run, value)
            if receipt["state"] != "completed":
                raise BackendShutdownUnverified("Session stopped before successful completion")
        except (OSError, ValueError, BackendShutdownUnverified) as error:
            raise ReferenceValidationStudyError("Backend shutdown is unverified") from error
    failures = [check.label for check in report.checks if check.status != "pass"]
    if failures:
        raise ReferenceValidationStudyError(f"Recovery integrity checks failed: {failures}")
    return report


def _binding(snapshot: Study, state: ValidationStudyRunState) -> dict:
    if isinstance(snapshot, ReferenceValidationStudySnapshot):
        snapshot.require_executable_design()
    root, run = snapshot.study_directory, _attempt(state)
    origin = _attempt_origin(snapshot, state)
    report = _completed_backend(run)
    source = report.manifest["source_config"]
    if (
        source["sha256"] != sha256_file(state.config_path)
        or Path(source["path"]).resolve() != state.config_path
    ):
        raise ReferenceValidationStudyError(
            "Completed run is not bound to its frozen configuration"
        )
    frozen = load_config(state.config_path)
    inputs = validate_input_paths(frozen, state.config_path)
    expected_config = effective_reference_config(
        frozen, inputs.input_directory, inputs.template, run.parent,
        inputs.initial_control_points, inputs.initial_momenta,
    )
    from diffeoforge.reference_surface_blocks import reconcile_prepared_surface

    expected_config = reconcile_prepared_surface(
        run, expected_config, report.manifest["effective_config"],
    )
    if any(
        report.manifest["effective_config"][key] != expected_config[key]
        for key in ("input", "model", "optimization", "runtime")
    ):
        raise ReferenceValidationStudyError(
            "Completed run parameters differ from the frozen design"
        )
    for record in report.manifest["protected_artifacts"]:
        path = _safe_path(run, record["path"])
        if sha256_file(path) != record["sha256"]:
            raise ReferenceValidationStudyError(f"Protected run artifact changed: {path}")
    if isinstance(snapshot, holdout.ReferenceHoldoutStudySnapshot):
        manifest = holdout._verify_manifest(root, for_execution=True)
        fingerprint = manifest["parent"]["plan_fingerprint"]
        subject_hashes = holdout._holdout_hashes(manifest)
        models = [m for m in manifest["trained_models"] if m["finalist_id"] == state.finalist_id]
        if len(models) != 1:
            raise ReferenceValidationStudyError("Holdout run must bind one trained model")
        model = models[0]
        template_sha256 = model["template"]["sha256"]
        points = _safe_path(root, model["control_points"]["copy"])
        if (
            inputs.template != _safe_path(root, model["template"]["copy"])
            or inputs.initial_control_points != points
            or sha256_file(run / "input/control-points" / points.name)
            != model["control_points"]["sha256"]
            or not frozen["optimization"]["freeze_template"]
            or not frozen["optimization"]["freeze_control_points"]
        ):
            raise ReferenceValidationStudyError("Holdout run differs from the frozen trained model")
    else:
        fingerprint = snapshot.plan.fingerprint
        subject_hashes = _cohort_hashes(snapshot.plan)[state.cohort_id]
        template_sha256 = snapshot.plan.template_sha256
    expected_subjects = set(subject_hashes)
    observed_subjects = [
        Path(str(record["source_path"])).name
        for record in report.manifest["inputs"]
        if record["role"] == "subject"
    ]
    if (
        len(observed_subjects) != len(expected_subjects)
        or set(observed_subjects) != expected_subjects
    ):
        raise ReferenceValidationStudyError("Completed run subjects differ from the frozen cohort")
    templates = [record for record in report.manifest["inputs"] if record["role"] == "template"]
    if len(templates) != 1:
        raise ReferenceValidationStudyError("Completed run must bind exactly one frozen template")
    for record in report.manifest["inputs"]:
        if record["role"] not in {"template", "subject"}:
            continue
        expected = (
            template_sha256
            if record["role"] == "template"
            else subject_hashes[Path(str(record["source_path"])).name]
        )
        if (
            record["geometry"]["sha256"] != expected
            or sha256_file(_safe_path(run, record["staged_path"])) != expected
        ):
            raise ReferenceValidationStudyError(
                "Completed run input differs from the frozen design"
            )
    return {
        **origin,
        "study_id": snapshot.study_id,
        "study_directory": str(root),
        "plan_fingerprint": fingerprint,
        "run_id": state.run_id,
        "finalist_id": state.finalist_id,
        "cohort_id": state.cohort_id,
        "attempt": state.attempts,
        "run_directory": _relative(root, run),
        "original_error": state.error,
        "core_artifact_sha256": {name: sha256_file(run / name) for name in _CORE_FILES},
        "subject_filenames": sorted(expected_subjects),
    }


def _validate_evidence(value: dict, binding: dict) -> None:
    evidence = _evidence_from_manifest(value)
    if evidence.as_manifest() != value or any(
        value[key] != binding[key] for key in ("run_id", "finalist_id", "cohort_id")
    ):
        raise ReferenceValidationStudyError("Recovered evidence identity or fields differ")
    if value["completed"] is not True or type(value["converged"]) is not bool:
        raise ReferenceValidationStudyError("Recovered evidence must describe a completed backend")
    if type(value["invalid_face_count"]) is not int or value["invalid_face_count"] < 0:
        raise ReferenceValidationStudyError("Recovered geometry count is invalid")
    if sorted(value["subject_residual_p95"]) != binding["subject_filenames"]:
        raise ReferenceValidationStudyError(
            "Recovered per-subject evidence differs from the cohort"
        )
    metrics = [value[key] for key in ("external_residual_p95", "distortion_p95", "runtime_seconds")]
    metrics.extend(value["subject_residual_p95"].values())
    if any(
        type(item) not in (float, int) or not math.isfinite(item) or item < 0 for item in metrics
    ):
        raise ReferenceValidationStudyError("Recovered metrics must be finite and nonnegative")
    run = _safe_path(Path(binding["study_directory"]), binding["run_directory"])
    atlas = Path(str(value["atlas_path"])).resolve()
    if not atlas.is_relative_to(run / "output") or not atlas.is_file():
        raise ReferenceValidationStudyError("Recovered atlas is outside the verified run output")


def export_reference_validation_evidence_recovery(
    study_directory: Path | str,
    run_id: str,
    output: Path | str,
    *,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> Path:
    """Create one new hash-bound sidecar; never write into the source study."""
    snapshot = _load_study(study_directory)
    destination = Path(output).expanduser().resolve()
    if destination.is_relative_to(snapshot.study_directory):
        raise ReferenceValidationStudyError("Recovery output must be outside the source study")
    if destination.exists() or destination.with_suffix(destination.suffix + ".sha256").exists():
        raise ReferenceValidationStudyError(f"Recovery output already exists: {destination}")
    state = _state(snapshot, run_id)
    with claim_run(_attempt(state)):
        return _export(snapshot, state, destination, progress_callback)


def _export(
    snapshot: Study, state: ValidationStudyRunState, destination: Path,
    progress_callback: Callable[[str, int, int], None] | None,
) -> Path:
    run_id = state.run_id
    binding = _binding(snapshot, state)
    implementation = _implementation_sha256()
    evidence = _collector(snapshot)(
        state.run_directory,
        run_id=run_id,
        finalist_id=state.finalist_id,
        cohort_id=state.cohort_id,
        progress_callback=progress_callback,
    ).as_manifest()
    _validate_evidence(evidence, binding)
    if evidence.get("metric_version", LEGACY_METRIC_VERSION) != snapshot.metric_version:
        raise ReferenceValidationStudyError("Recovered surface metric differs from the study")
    fresh = _load_study(snapshot.study_directory)
    if (
        _binding(fresh, _state(fresh, run_id)) != binding
        or _implementation_sha256() != implementation
    ):
        raise ReferenceValidationStudyError("Recovery source changed while evidence was computed")
    value = {
        "recovery_version": RECOVERY_VERSION,
        "metric_version": snapshot.metric_version,
        "metric_implementation_sha256": implementation,
        "operation": "postprocessing_only_no_atlas_execution",
        "source": binding,
        "evidence": evidence,
        "limitations": [
            metric_description(snapshot.metric_version),
            "Computed evidence is not automatic geometric or biological approval.",
            "Source study is unchanged; adoption requires every planned run to be terminal.",
        ],
    }
    # Keep both files private until they have been fully flushed. A failure
    # preparing the checksum must not poison the destination for a retry.
    destination.parent.mkdir(parents=True, exist_ok=True)
    sidecar = destination.with_suffix(destination.suffix + ".sha256")
    with TemporaryDirectory(dir=destination.parent, prefix=".evidence-") as directory:
        staged = Path(directory) / "evidence.json"
        digest = Path(directory) / "evidence.sha256"
        write_text_safely(staged, _canonical_json(value, indent=2), overwrite=False)
        expected = sha256_file(staged) + "\n"
        write_text_safely(digest, expected, overwrite=False)
        owned = digest.stat()
        _publish_exclusive(digest, sidecar)
        try:
            _publish_exclusive(staged, destination)
        except BaseException:
            # Never remove a checksum another writer substituted.
            if (sidecar.exists() and os.path.samestat(owned, sidecar.lstat())
                    and sidecar.read_bytes() == expected.encode()):
                sidecar.unlink()
            raise
    return destination


def adopt_reference_validation_evidence_recovery(
    study_directory: Path | str,
    recovery: Path | str,
    *,
    expected_sha256: str,
) -> Study:
    """Append audited completion for the same attempt, only after execution ends."""
    root = Path(study_directory).expanduser().resolve()
    with validation_study_writer_lock(root), ExitStack() as leases:
        return _adopt_recovery(root, recovery, leases, expected_sha256=expected_sha256)


def _adopt_recovery(
    root: Path,
    recovery: Path | str,
    leases: ExitStack,
    *,
    expected_sha256: str,
) -> Study:
    recovery_path = Path(recovery).expanduser().resolve()
    bundle = recovery_path.read_bytes()
    if hashlib.sha256(bundle).hexdigest() != expected_sha256:
        raise ReferenceValidationStudyError("Recovery SHA-256 differs from the expected digest")
    value = json.loads(bundle)
    snapshot = _load_study(root)
    if (
        value.get("recovery_version") != RECOVERY_VERSION
        or value.get("metric_version") != snapshot.metric_version
        or not isinstance(value.get("evidence"), dict)
        or value["evidence"].get("metric_version", LEGACY_METRIC_VERSION)
        != snapshot.metric_version
        or value.get("metric_implementation_sha256") != _implementation_sha256()
        or value.get("operation") != "postprocessing_only_no_atlas_execution"
    ):
        raise ReferenceValidationStudyError("Recovery version or implementation binding differs")
    if any(
        item.status == "pending"
        or (item.status == "orphaned" and item.backend_status != "completed")
        for item in snapshot.runs
    ):
        raise ReferenceValidationStudyError(
            "Recovery adoption is blocked while runs are pending or active; let execution finish"
        )
    events = _load_events(root)
    source = value["source"]
    state = _state(snapshot, source["run_id"])
    if state.status == "completed":
        existing = [
            event
            for event in events
            if event.get("run_id") == state.run_id
            and event.get("recovery_sha256") == expected_sha256
        ]
        if existing:
            return _finish_if_ready(snapshot)
        raise ReferenceValidationStudyError("Completed validation evidence will not be overwritten")
    # A display-only backend_status is insufficient proof. Hold each unclosed
    # attempt through publication, including any other completed orphans.
    for item in snapshot.runs:
        if item is state or item.status == "orphaned":
            leases.enter_context(claim_run(_attempt(item)))
            binding = _binding(snapshot, item)
            if item is state and binding != source:
                raise ReferenceValidationStudyError("Recovery no longer matches its frozen source")
    _validate_evidence(value["evidence"], source)
    measured = _collector(snapshot)(
        state.run_directory, run_id=state.run_id, finalist_id=state.finalist_id,
        cohort_id=state.cohort_id,
    )
    _check_measurements(value["evidence"], measured)
    if _binding(snapshot, state) != source:
        raise ReferenceValidationStudyError("Recovery source changed during measurement")
    if _load_events(root) != events:
        raise ReferenceValidationStudyError(
            "Study ledger changed during adoption; nothing was appended"
        )
    event_key = "started_event_hash" if state.status == "orphaned" else "failed_event_hash"
    _append_event(
        root,
        "run_completed",
        {
            "run_id": state.run_id,
            "finalist_id": state.finalist_id,
            "cohort_id": state.cohort_id,
            "attempt": state.attempts,
            "run_directory": source["run_directory"],
            "evidence": value["evidence"],
            "core_artifact_sha256": {
                name: source["core_artifact_sha256"][name] for name in _INHERITED_RUN_CORE_ARTIFACTS
            },
            "metric_version": snapshot.metric_version,
            "recovery_sha256": expected_sha256,
            f"recovered_from_{event_key}": source[event_key],
            "recovery_operation": "postprocessing_only_no_atlas_execution",
        },
    )
    return _finish_if_ready(_load_study(root))
