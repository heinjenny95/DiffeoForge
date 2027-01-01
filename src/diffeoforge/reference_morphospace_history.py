"""Carry verified joint-atlas field observations across a checkpoint boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_stop import LONG_WINDOW_ITERATIONS
from diffeoforge.reference_morphospace_native import REPORT_NAME
from diffeoforge.strict_json import load_strict_json_object

HISTORY_PATH = Path("resume/morphospace-history.json")


def read_history_seed(run, manifest):
    """Read the immutable row prefix used by the prepared successor."""
    import hashlib

    records = {row["path"]: row["sha256"] for row in manifest["protected_artifacts"]}
    expected = records.get(HISTORY_PATH.as_posix())
    if expected is None:
        return None
    path = run / HISTORY_PATH
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ConfigurationError("The retained morphospace history is missing or linked.")
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ConfigurationError("The protected morphospace history changed.")
    seed = load_strict_json_object(payload, path, label="Retained morphospace history")
    if (seed.get("version") != 1
            or seed.get("checkpoint_sha256") != records.get("resume/source-checkpoint.p")):
        raise ConfigurationError("The morphospace history belongs to a different saved checkpoint.")
    return seed


@dataclass(frozen=True)
class MorphospaceHistory:
    origin_iteration: int
    checkpoint_iteration: int
    report: dict = field(repr=False)
    field_directory: str = "output"
    field_bytes: int = 0

    @property
    def next_full_check(self) -> int:
        policy = self.report["policy"]
        interval = policy["check_interval"]
        next_tick = (self.checkpoint_iteration - self.origin_iteration) // interval + 1
        # A successor to a short-only legacy report also requires 400 steps.
        return self.origin_iteration + max(next_tick * interval, LONG_WINDOW_ITERATIONS)


def verified_history(source, inventory, checkpoint, report=None):
    """Use only inventoried, accepted observations at or before the restored state."""
    from diffeoforge.reference_final_export_recovery import checkpoint_iteration
    from diffeoforge.reference_morphospace_stopping import read_morphospace_stability
    from diffeoforge.runs import _read_manifest

    if report is None:
        report = read_morphospace_stability(source)
    directory = "output"
    if report is None:
        if any(row["path"] == REPORT_NAME for row in inventory["files"]):
            raise ConfigurationError("The inventoried atlas field history is missing.")
        if not (source / HISTORY_PATH).is_file():
            return None
        manifest = _read_manifest(source)
        seed = read_history_seed(source, manifest)
        if seed is None or sha256_file(checkpoint) != seed["checkpoint_sha256"]:
            return None
        # A stage interrupted before its first observation can still have the
        # exact original checkpoint and already verified, protected input fields.
        directory = "resume"
        report = dict(seed, policy=manifest["effective_config"]["project"]["atlas_stop"])
    if not report["observations"]:
        return None
    iteration = checkpoint_iteration(checkpoint)
    rows = [row for row in report["observations"] if row["iteration"] <= iteration]
    if not rows:
        return None
    origin = report["joint_origin_iteration"]
    interval = report["policy"]["check_interval"]
    if rows[-1]["iteration"] < iteration - (iteration - origin) % interval:
        raise ConfigurationError("The saved field history is missing a scheduled observation.")
    field_bytes = sum((source / directory / row["checkpoint"]["path"]).stat().st_size
                      for row in rows if row["checkpoint"] is not None)
    return MorphospaceHistory(origin, iteration, dict(report, observations=rows),
                              directory, field_bytes)


def _checked_distances(arrays, width, count, iteration):
    """Bind the saved matrix to the controls and momenta at this observation."""
    import numpy as np

    from diffeoforge._atlas_distance_metric import distance_matrix

    try:
        computed = distance_matrix(arrays["momenta"], arrays["control_points"], width)
    except (TypeError, ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
        if "distances" in arrays:
            raise ConfigurationError(
                f"Cannot reproduce the saved distance matrix at {iteration}."
            ) from exc
        # Native snapshots may retain only the fields when the metric failed.
        return None
    if computed.shape != (count, count):
        raise ConfigurationError("Saved distance field has the wrong number of specimens.")
    if "distances" not in arrays:
        return computed

    # Allow for differences between the host and native BLAS implementations.
    # Scale the absolute allowance with the cohort, including in very small units.
    # The original matrix remains authoritative for strict threshold comparisons.
    saved = arrays["distances"]
    if (saved.shape != computed.shape or saved.dtype.kind != "f"
            or not np.isfinite(saved).all() or np.any(saved < 0)
            or not np.array_equal(saved, saved.T) or np.any(np.diag(saved) != 0)
            or not np.allclose(saved, computed, rtol=1e-10, atol=1e-13 * np.max(computed))):
        raise ConfigurationError(
            f"Saved distance matrix at {iteration} disagrees with the retained fields."
        )
    return saved


def verify_distance_decisions(folder, history, labels, step, state):
    """Replay the recorded percentages from retained matrices without fitting.

    Keep just the two required lag windows. This catches old decisions at a
    rounding boundary without changing or silently replacing their history.
    """
    import math
    import zipfile

    import numpy as np

    from diffeoforge._atlas_distance_metric import (
        WINDOW_ITERATIONS,
        compare_distances,
    )

    recent = {}
    for row in history["observations"]:
        k = row["iteration"]
        checkpoint = row["checkpoint"]
        distances = None
        if checkpoint is not None:
            path = folder / checkpoint["path"]
            try:
                with np.load(path, allow_pickle=False) as arrays:
                    if k == step and any(not np.array_equal(
                            arrays[name], state["parameters"][name]
                    ) for name in ("momenta", "control_points")):
                        raise ConfigurationError("Saved distance field and checkpoint differ.")
                    distances = _checked_distances(
                        arrays, history["deformation_kernel_width"], len(labels), k,
                    )
            except ConfigurationError:
                raise
            except (OSError, EOFError, KeyError, ValueError, zipfile.BadZipFile) as exc:
                raise ConfigurationError("Unreadable joint distance field.") from exc
        if k == step and (row["objective"] != state["attachment"] + state["regularity"]
                          or row["weighted_fit_error"] != -state["attachment"]):
            raise ConfigurationError("Saved objective and joint checkpoint differ.")
        recent = {i: d for i, d in recent.items() if i >= k - LONG_WINDOW_ITERATIONS}
        windows = ((WINDOW_ITERATIONS, row), (LONG_WINDOW_ITERATIONS, row["long_window"]))
        for window, item in windows:
            previous = recent.get(item["previous_iteration"])
            if previous is None or distances is None:
                if item.get("status") == "measured":
                    raise ConfigurationError("Measured change lacks usable distance fields.")
                continue
            check = compare_distances(previous, distances, labels)
            stable = check["stable"] and item["window_iterations"] == window
            if (item["status"] != check["status"] or item["stable"] != stable
                    or (check["status"] == "measured" and any(
                        not math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-12)
                        for a, b in zip(
                            [item["cohort_percent"], *item["subject_percent"]],
                            [check["cohort_percent"], *check["subject_percent"]], strict=True,
                        )
                    ))):
                raise ConfigurationError(
                    f"Saved distance measures or decision at {k} differ from the retained "
                    "matrices. Preserve the source and verify the original stopping rule."
                )
        recent[k] = distances


def _long_windows(rows, stage, width, labels, window):
    """Add longer comparisons when an older policy recorded only the short window."""
    import numpy as np

    from diffeoforge._atlas_distance_metric import compare_distances, distance_matrix_legacy

    recent = {}
    for row in rows:
        iteration = row["iteration"]
        recent = {k: v for k, v in recent.items() if k >= iteration - window}
        checkpoint = row["checkpoint"]
        distances = None
        if checkpoint is not None:
            with np.load(stage / checkpoint["path"], allow_pickle=False) as arrays:
                distances = (arrays["distances"] if "distances" in arrays
                             else distance_matrix_legacy(
                                 arrays["momenta"], arrays["control_points"], width))
        previous = min(recent, default=None)
        previous_checkpoint, old = recent.get(previous, (None, None))
        change = compare_distances(old, distances, labels)
        span = 0 if previous is None else iteration - previous
        change["stable"] = change["stable"] and span == window
        row["long_window"] = dict(previous_iteration=previous, window_iterations=span,
                                  previous_checkpoint=previous_checkpoint, **change)
        recent[iteration] = checkpoint, distances


def stage_history(history, source, destination, policy, checkpoint_hash, artifacts):
    """Seal the history and fields into the successor before the output directory is used."""
    from diffeoforge.runs import _copy_and_verify, _write_json_exclusive

    source_policy = history.report["policy"]
    for key in ("check_interval", "window_iterations", "cohort_threshold_percent",
                "specimen_threshold_percent"):
        if source_policy[key] != policy[key]:
            raise ConfigurationError("The saved distance comparison policy is incompatible.")
    stage = destination / "resume"
    rows = [dict(row) for row in history.report["observations"]]
    for row in rows:
        checkpoint = row["checkpoint"]
        if checkpoint is not None:
            target = stage / checkpoint["path"]
            target.parent.mkdir(exist_ok=True)
            _copy_and_verify(source / history.field_directory / checkpoint["path"], target,
                             checkpoint["sha256"])
            artifacts.append(target)
    width = history.report["deformation_kernel_width"]
    labels = history.report["subject_labels"]
    long = policy.get("long_window_iterations")
    if long is not None and long != source_policy.get("long_window_iterations"):
        _long_windows(rows, stage, width, labels, long)
    elif long is None:
        for row in rows:
            row.pop("long_window", None)
    metadata = destination / HISTORY_PATH
    _write_json_exclusive(metadata, {
        "version": 1, "joint_origin_iteration": history.origin_iteration,
        "checkpoint_iteration": history.checkpoint_iteration,
        "checkpoint_sha256": checkpoint_hash, "subject_labels": labels,
        "deformation_kernel_width": width, "observations": rows,
    })
    artifacts.append(metadata)
    return sha256_file(metadata)
