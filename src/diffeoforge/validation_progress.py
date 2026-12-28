"""Validation Lab backend receipts and progress never confer scientific acceptance."""

from __future__ import annotations

import re
import stat
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from diffeoforge.runs import _read_events, _validate_resume_schema, terminal_convergence_hashes
from diffeoforge.strict_json import load_strict_json_object

_TERMINAL_STATES = ("completed", "failed", "interrupted")


def _validate_native_receipt(run: Path, result: Mapping[str, Any]) -> None:
    """Check the structure shared by original and resumed native results."""
    outputs = result.get("outputs")
    duration = result.get("duration_seconds")
    if (
        result.get("run_id") != run.name
        or result.get("result_version") not in ("0.1", "0.2")
        or "execution_error" not in result
        or not isinstance(result.get("started_at"), str)
        or not isinstance(result.get("ended_at"), str)
        or "duration_seconds" not in result
        or (duration is not None and (type(duration) not in (int, float) or duration < 0))
        or type(result.get("convergence_rows")) is not int or result["convergence_rows"] < 0
        or not isinstance(outputs, dict)
        or outputs.get("inventory_path") != "output-inventory.json"
        or not isinstance(outputs.get("inventory_sha256"), str)
        or not re.fullmatch("[0-9a-f]{64}", outputs["inventory_sha256"])
        or any(type(outputs.get(k)) is not int or outputs[k] < 0
               for k in ("file_count", "total_bytes"))
    ):
        raise ValueError("Incomplete backend result or wrong attempt.")
    terminal_convergence_hashes(result)
    if "resume" in result:
        _validate_resume_schema(result["resume"])


def _receipt_status(run: Path, *, verified: bool) -> str:
    """Only an unstarted or unfinished backend may have no receipt."""
    journal = run / "events.jsonl"
    try:
        journal.stat()
    except FileNotFoundError:
        lifecycle = None
    else:
        lifecycle = _read_events(journal)[-1]["event"]

    path = run / "result.json"
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        if verified or lifecycle in _TERMINAL_STATES:
            raise ValueError("The terminal backend receipt is missing.") from None
        return "unknown"
    if not stat.S_ISREG(mode):
        raise ValueError("Expected a regular file.")
    result = load_strict_json_object(path.read_bytes(), path, label="Backend result")
    status = result.get("status")
    code = result.get("return_code")
    error = result.get("execution_error")
    if (
        status not in _TERMINAL_STATES
        or "return_code" not in result
        or (code is not None and type(code) is not int)
        or (error is not None and not isinstance(error, str))
        or (status == "completed" and (code != 0 or error is not None))
        or (status == "failed" and code in (None, 0) and not error)
        or (verified and (status != "completed" or lifecycle not in (None, "completed")))
        or (lifecycle in _TERMINAL_STATES and lifecycle != status)
    ):
        raise ValueError("Missing or inconsistent backend status, return code or error.")
    # A standalone status receipt can prevent a duplicate launch. Native
    # attempts also identify their run and carry versioned result evidence.
    if lifecycle is not None or "result_version" in result:
        _validate_native_receipt(run, result)
    return status


def backend_status(
    run_directory: Path | None, *, verified: bool, error_type: type[ValueError] | None = None,
) -> str:
    """Allow an unknown display state, but fail closed when opening a study."""
    if run_directory is None:
        return "unknown"
    try:
        return _receipt_status(run_directory, verified=verified)
    except (OSError, ValueError, RecursionError) as error:
        if error_type is None:
            return "unknown"
        raise error_type(
            f"Cannot verify {run_directory / 'result.json'}. {error}"
        ) from error


def ledger_start(events: Sequence[Mapping[str, Any]]) -> str | None:
    """Do not substitute a resume timestamp for an unknown legacy original start."""
    for event in events:
        if event.get("event") == "run_inherited":
            return None  # Inheritance time is not the source study's original start.
        if event.get("event") == "run_started":
            stamp = event.get("recorded_at")
            return stamp if isinstance(stamp, str) else None
    return None


def wall_seconds(start: str | None, *, end: str | None = None, now: datetime) -> float | None:
    try:
        first = datetime.fromisoformat(start) if start else None
        last = datetime.fromisoformat(end) if end else now
        if first is None or first.tzinfo is None or last.tzinfo is None:
            return None
        return max(0.0, (last - first).total_seconds())
    except (ValueError, TypeError):
        return None


@dataclass(frozen=True)
class ValidationProgress:
    training_verified: int
    training_total: int
    holdout_verified: int
    holdout_total: int
    backend_finished: int
    evidence_pending: int
    evidence_failed: int
    execution_failed: int
    interrupted: int
    active: int
    pending: int
    reports_complete: bool

    @property
    def verified(self) -> int:
        return self.training_verified + self.holdout_verified

    @property
    def total(self) -> int:
        return self.training_total + self.holdout_total


def validation_progress(
    training: Any,
    holdout: Any = None,
    *,
    active_mode: str | None = None,
    active_run_id: str | None = None,
    evidence_run_id: str | None = None,
) -> ValidationProgress:
    """Count frozen run slots, not attempts, iterations, or estimated compute work."""
    counts: Counter[str] = Counter()
    modes = (("training", training.runs), ("holdout", holdout.runs if holdout else ()))
    for mode, runs in modes:
        for run in runs:
            verified = run.status == "completed" and run.evidence is not None
            backend = verified or run.backend_status == "completed"
            if backend:
                counts["backend"] += 1
            if verified:
                counts[mode] += 1
            elif mode == active_mode and run.run_id == evidence_run_id:
                counts["evidence_pending"] += 1
                if not backend:
                    counts["backend"] += 1
            elif mode == active_mode and run.run_id == active_run_id:
                counts["active"] += 1
            elif backend:
                counts["evidence_failed" if run.status == "failed" else "evidence_pending"] += 1
            elif run.status == "orphaned" or run.terminal_event == "run_interrupted":
                counts["interrupted"] += 1
            elif run.status == "failed":
                counts["execution_failed"] += 1
            else:
                counts["pending"] += 1
    holdout_total = len(training.plan.finalists)
    if holdout is None:
        counts["pending"] += holdout_total
    return ValidationProgress(
        counts["training"],
        len(training.runs),
        counts["holdout"],
        holdout_total,
        counts["backend"],
        counts["evidence_pending"],
        counts["evidence_failed"],
        counts["execution_failed"],
        counts["interrupted"],
        counts["active"],
        counts["pending"],
        training.status == "completed" and holdout is not None and holdout.status == "completed",
    )
