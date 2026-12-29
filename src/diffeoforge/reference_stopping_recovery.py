"""Close an unsealed live table after the native writer has actually stopped."""

import csv
import os
from uuid import uuid4

from diffeoforge.config import ConfigurationError
from diffeoforge.reference_atlas_stop import independent
from diffeoforge.reference_stopping import (
    CHECKPOINT,
    STATES,
    SUMMARY,
    _file,
    _index,
    _recover_publication,
    _snapshot,
)


def _fill_hit(row, state, report):
    # The backend may die after the directory rename, before the next CSV.
    key = row["criterion"]
    k = state["iteration"]
    measurement = state["measurement"]
    row.update(status="reached", first_observed_iteration=k, measurement_iteration=k,
               first_iteration=k if report["tracking"][key] == report["joint_origin_iteration"]
               else "NA", storage_status="saved", state_run_id=state["run_id"],
               state_path=f"{STATES}/iteration-{k}/state.json")
    for field in ("optimization_seconds", "elapsed_seconds", "objective", "attachment",
                  "regularity", "weighted_fit_error", "relative_change", "gradient_measure"):
        value = measurement[field]
        row[field] = "NA" if value is None else value
    short = measurement["morphospace"] or {}
    for span, window in ((200, short), (400, short.get("long_window", {}))):
        for name in ("cohort_percent", "max_subject_percent"):
            value = window.get(name) if window.get("window_iterations") == span else None
            row[f"{name}_{span}"] = "NA" if value is None else value


def close_unfinished_summary(run, manifest, *, interrupted):
    """Retain the last measured rows, distinguishing an unknown tail from a miss.

    Called by the owner before the first output inventory is sealed. No existing
    snapshot, checkpoint, terminal table or inventoried file can be replaced.
    """
    if not independent(manifest["effective_config"]["project"].get("atlas_stop")):
        return
    out = run / "output"
    path = out / SUMMARY
    if not path.exists() or (run / "output-inventory.json").exists():
        return
    _, original = _file(out, SUMMARY, None)
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        fields = reader.fieldnames
    if not rows or any(row["stop_reason"] != "running" for row in rows):
        return
    report = _index(run, manifest, None, complete=False)
    if (out / CHECKPOINT).exists():
        from diffeoforge.reference_final_export_recovery import checkpoint_iteration

        checkpoint, digest = _file(out, CHECKPOINT, None)
        report = _recover_publication(
            run, manifest, None, report, checkpoint_iteration(checkpoint), digest,
        )
    for row in rows:
        key = row["criterion"]
        row["stop_reason"] = "interrupted" if interrupted else "backend_failure"
        k = report and report["hits"].get(key)
        if k is not None and str(k) in report["states"]:
            state, _ = _snapshot(out, report["states"][str(k)], None, k, manifest)
            _fill_hit(row, state, report)
        elif row["status"] != "reached":
            row.update(status="evaluation_failed", storage_status="unconfirmed")
    temporary = path.with_name(f".stopping-{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        if _file(out, SUMMARY, None)[1] != original or (run / "output-inventory.json").exists():
            raise ConfigurationError("Stopping summary changed during recovery.")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
