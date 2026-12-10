"""Verify archived checkpoint data without loading the retired compute engine."""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np

from diffeoforge.mesh import read_vtk_polydata, sha256_file

CHECKPOINT_VERSION = "0.3"
SUPPORTED_CHECKPOINT_VERSIONS = {"0.1", "0.2", CHECKPOINT_VERSION}
MANIFEST_NAME = "checkpoint.json"
SIDECAR_NAME = "checkpoint.sha256"
SCIENTIFIC_BOUNDARY = (
    "A complete-cycle checkpoint is private recovery state, not a completed atlas result, "
    "an independent replicate, convergence evidence, biological validation, or permission "
    "to overwrite its source run. Recovery must create a separately bound successor."
)


class ModernCheckpointError(RuntimeError):
    """Raised when a Modern cycle checkpoint is invalid or inconsistent."""


def _artifact(root: Path, path: Path) -> dict[str, object]:
    return {
        "path": path.relative_to(root).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _safe(root: Path, value: object, label: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ModernCheckpointError(f"{label} must be a POSIX-style path")
    relative = PurePosixPath(value)
    if relative.is_absolute() or "." in relative.parts or ".." in relative.parts:
        raise ModernCheckpointError(f"{label} is unsafe")
    path = root.joinpath(*relative.parts)
    try:
        resolved = path.resolve(strict=True)
    except OSError as error:
        raise ModernCheckpointError(f"{label} cannot be resolved") from error
    if not resolved.is_relative_to(root) or not path.is_file() or path.is_symlink():
        raise ModernCheckpointError(f"{label} is missing, symbolic, or escapes its root")
    return path


def _read_optimizer_tensor_store(
    root: Path,
    record: object,
) -> dict[str, np.ndarray]:
    if record is None:
        return {}
    if not isinstance(record, dict) or set(record) != {
        "path",
        "bytes",
        "sha256",
        "dtype",
        "entries",
    }:
        raise ModernCheckpointError("Modern checkpoint optimizer tensor store is invalid")
    path = _safe(root, record["path"], "Checkpoint optimizer tensor store")
    if _artifact(root, path) != {key: record[key] for key in ("path", "bytes", "sha256")}:
        raise ModernCheckpointError("Modern checkpoint optimizer tensor store differs")
    entries = record["entries"]
    if record["dtype"] != "float64-le" or not isinstance(entries, list) or not entries:
        raise ModernCheckpointError("Modern checkpoint optimizer tensor metadata is invalid")
    payload = path.read_bytes()
    observed: dict[str, np.ndarray] = {}
    expected_offset = 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {
            "name",
            "offset_bytes",
            "bytes",
            "shape",
        }:
            raise ModernCheckpointError("Modern checkpoint optimizer tensor entry is invalid")
        name = entry["name"]
        shape = entry["shape"]
        offset = entry["offset_bytes"]
        size = entry["bytes"]
        if (
            not isinstance(name, str)
            or re.fullmatch(r"[a-z0-9_]+", name) is None
            or name in observed
            or isinstance(offset, bool)
            or not isinstance(offset, int)
            or offset != expected_offset
            or isinstance(size, bool)
            or not isinstance(size, int)
            or size <= 0
            or not isinstance(shape, list)
            or not shape
            or any(
                isinstance(value, bool) or not isinstance(value, int) or value <= 0
                for value in shape
            )
            or math.prod(shape) * 8 != size
            or offset + size > len(payload)
        ):
            raise ModernCheckpointError("Modern checkpoint optimizer tensor entry is invalid")
        values = np.frombuffer(
            payload,
            dtype=np.dtype("<f8"),
            count=math.prod(shape),
            offset=offset,
        )
        if values.size != math.prod(shape) or not bool(np.isfinite(values).all()):
            raise ModernCheckpointError("Modern checkpoint optimizer tensor values are invalid")
        observed[name] = values.copy().reshape(tuple(shape))
        expected_offset += size
    if expected_offset != len(payload):
        raise ModernCheckpointError("Modern checkpoint optimizer tensor store has trailing bytes")
    return observed


def _binding(value: dict[str, Any]) -> dict[str, Any]:
    required_fields = {
        "engine_implementation",
        "source_config",
        "effective_config",
        "template_input",
        "subjects",
        "block_order",
        "max_cycles",
    }
    optional_fields = {
        "momenta_updates_per_cycle",
        "subject_batch_size",
        "subject_batch_workers",
    }
    if (
        not isinstance(value, dict)
        or not required_fields <= set(value)
        or not set(value) <= required_fields | optional_fields
    ):
        raise ValueError("binding fields differ from the Modern checkpoint contract")
    implementation = value["engine_implementation"]
    if (
        not isinstance(implementation, str)
        or re.fullmatch(r"[0-9]+\.[0-9]+", implementation) is None
    ):
        raise ValueError("binding engine_implementation is invalid")
    blocks = value["block_order"]
    if (
        not isinstance(blocks, list)
        or not blocks
        or len(blocks) != len(set(blocks))
        or not set(blocks) <= {"momenta", "template", "control_points"}
    ):
        raise ValueError("binding block_order is invalid")
    maximum = value["max_cycles"]
    if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 1:
        raise ValueError("binding max_cycles is invalid")
    momenta_updates = value.get("momenta_updates_per_cycle", 1)
    if (
        isinstance(momenta_updates, bool)
        or not isinstance(momenta_updates, int)
        or momenta_updates < 1
        or momenta_updates > 100
        or ("momenta" not in blocks and momenta_updates != 1)
    ):
        raise ValueError("binding momenta_updates_per_cycle is invalid")
    subject_batch_size = value.get("subject_batch_size")
    if subject_batch_size is not None and (
        isinstance(subject_batch_size, bool)
        or not isinstance(subject_batch_size, int)
        or subject_batch_size < 1
    ):
        raise ValueError("binding subject_batch_size is invalid")
    subject_batch_workers = value.get("subject_batch_workers", 1)
    if (
        isinstance(subject_batch_workers, bool)
        or not isinstance(subject_batch_workers, int)
        or not 1 <= subject_batch_workers <= 64
        or (subject_batch_workers > 1 and subject_batch_size is None)
    ):
        raise ValueError("binding subject_batch_workers is invalid")
    for name in ("source_config", "effective_config", "template_input"):
        record = value[name]
        if (
            not isinstance(record, dict)
            or set(record) != {"path", "sha256"}
            or not isinstance(record["path"], str)
            or re.fullmatch(r"[0-9a-f]{64}", str(record["sha256"])) is None
        ):
            raise ValueError(f"binding {name} is invalid")
    subjects = value["subjects"]
    if not isinstance(subjects, list) or not subjects:
        raise ValueError("binding subjects must be a non-empty list")
    labels: list[str] = []
    for record in subjects:
        if (
            not isinstance(record, dict)
            or set(record) != {"label", "path", "sha256"}
            or not isinstance(record["label"], str)
            or not record["label"]
            or not isinstance(record["path"], str)
            or re.fullmatch(r"[0-9a-f]{64}", str(record["sha256"])) is None
        ):
            raise ValueError("binding subject record is invalid")
        labels.append(record["label"])
    if labels != sorted(labels) or len(labels) != len(set(labels)):
        raise ValueError("binding subject labels must be unique deterministic order")
    return json.loads(json.dumps(value, allow_nan=False))


def verify_modern_cycle_checkpoint(
    directory: Path | str,
    *,
    workflow_root: Path | str | None = None,
) -> dict[str, Any]:
    """Verify one checkpoint internally and optionally against its workflow inputs."""

    root = Path(directory).expanduser().resolve()
    manifest_path = root / MANIFEST_NAME
    sidecar = root / SIDECAR_NAME
    if not root.is_dir() or not manifest_path.is_file() or not sidecar.is_file():
        raise ModernCheckpointError("Modern checkpoint files are missing")
    if (
        sidecar.read_text(encoding="ascii").strip()
        != f"{sha256_file(manifest_path)}  {MANIFEST_NAME}"
    ):
        raise ModernCheckpointError("Modern checkpoint sidecar differs")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8", errors="strict"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ModernCheckpointError(f"Modern checkpoint manifest is unreadable: {error}") from error
    if not isinstance(manifest, dict) or set(manifest) != {
        "checkpoint_version",
        "created_at",
        "status",
        "cycle",
        "record",
        "optimizer_state",
        "state",
        "binding",
        "artifacts",
        "scientific_boundary",
    }:
        raise ModernCheckpointError("Modern checkpoint manifest fields differ")
    checkpoint_version = manifest["checkpoint_version"]
    if (
        checkpoint_version not in SUPPORTED_CHECKPOINT_VERSIONS
        or manifest["status"] != "private_complete_cycle_not_a_result"
        or manifest["scientific_boundary"] != SCIENTIFIC_BOUNDARY
    ):
        raise ModernCheckpointError("Modern checkpoint identity differs")
    try:
        binding = _binding(manifest["binding"])
    except (TypeError, ValueError) as error:
        raise ModernCheckpointError(f"Modern checkpoint binding is invalid: {error}") from error
    record = manifest["record"]
    if not isinstance(record, dict) or set(record) != {
        "cycle",
        "block",
        "status",
        "objective",
        "attachment",
        "regularity",
        "residuals",
        "gradient_norm",
        "accepted_step_size",
        "line_search_evaluations",
    }:
        raise ModernCheckpointError("Modern checkpoint optimizer record fields differ")
    if manifest["cycle"] != record.get("cycle"):
        raise ModernCheckpointError("Modern checkpoint record cycle differs")
    if (
        isinstance(manifest["cycle"], bool)
        or not isinstance(manifest["cycle"], int)
        or not 1 <= manifest["cycle"] <= binding["max_cycles"]
        or record.get("block") != binding["block_order"][-1]
        or record.get("status") not in {"accepted", "stationary"}
    ):
        raise ModernCheckpointError("Modern checkpoint is not a complete-cycle record")
    finite_record_values = [record.get(name) for name in ("objective", "attachment", "regularity")]
    if (
        any(
            not isinstance(value, (int, float)) or not math.isfinite(value)
            for value in finite_record_values
        )
        or not isinstance(record.get("residuals"), list)
        or any(
            not isinstance(value, (int, float)) or not math.isfinite(value)
            for value in record["residuals"]
        )
    ):
        raise ModernCheckpointError("Modern checkpoint optimizer values are invalid")
    for name in ("gradient_norm", "accepted_step_size"):
        value = record.get(name)
        if value is not None and (not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ModernCheckpointError("Modern checkpoint optimizer values are invalid")
    evaluations = record.get("line_search_evaluations")
    if isinstance(evaluations, bool) or not isinstance(evaluations, int) or evaluations < 0:
        raise ModernCheckpointError("Modern checkpoint line-search count is invalid")
    optimizer_state = manifest["optimizer_state"]
    expected_optimizer_fields = {
        "0.1": {"next_step_sizes"},
        "0.2": {
            "next_step_sizes",
            "initial_cycle_objective",
            "prior_cycle_objective",
            "current_cycle_objective",
            "completed_cycle_termination_reason",
            "reusable_gradient",
            "lbfgs_history",
            "tensor_store",
        },
        CHECKPOINT_VERSION: {
            "next_step_sizes",
            "initial_cycle_objective",
            "prior_cycle_objective",
            "current_cycle_objective",
            "completed_cycle_termination_reason",
            "reusable_gradient",
            "lbfgs_histories",
            "tensor_store",
        },
    }[checkpoint_version]
    if not isinstance(optimizer_state, dict) or set(optimizer_state) != expected_optimizer_fields:
        raise ModernCheckpointError("Modern checkpoint optimizer state fields differ")
    steps = optimizer_state["next_step_sizes"]
    if not isinstance(steps, dict) or set(steps) != set(binding["block_order"]):
        raise ModernCheckpointError("Modern checkpoint next-step order differs")
    if any(
        not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0
        for value in steps.values()
    ):
        raise ModernCheckpointError("Modern checkpoint next steps are invalid")
    optimizer_tensors: dict[str, np.ndarray] = {}
    history_entries_by_block: dict[str, list[dict[str, str]]] = {
        block: [] for block in binding["block_order"]
    }
    if checkpoint_version in {"0.2", CHECKPOINT_VERSION}:
        for name in (
            "initial_cycle_objective",
            "prior_cycle_objective",
            "current_cycle_objective",
        ):
            value = optimizer_state[name]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ModernCheckpointError("Modern checkpoint objective baselines are invalid")
        if optimizer_state["current_cycle_objective"] != record["objective"]:
            raise ModernCheckpointError("Modern checkpoint current-cycle objective differs")
        completed_reason = optimizer_state["completed_cycle_termination_reason"]
        if completed_reason not in (
            None,
            "gradient_tolerance",
            "relative_objective_tolerance",
        ) or (completed_reason == "gradient_tolerance" and record["status"] != "stationary"):
            raise ModernCheckpointError("Modern checkpoint completed-cycle reason is invalid")
        reusable_name = optimizer_state["reusable_gradient"]
        if reusable_name not in (None, "reusable_gradient"):
            raise ModernCheckpointError("Modern checkpoint reusable-gradient reference is invalid")
        expected_names = [] if reusable_name is None else [reusable_name]
        if checkpoint_version == "0.2":
            history_entries = optimizer_state["lbfgs_history"]
            if not isinstance(history_entries, list):
                raise ModernCheckpointError("Modern checkpoint L-BFGS history is invalid")
            history_entries_by_block[binding["block_order"][0]] = history_entries
            for index, entry in enumerate(history_entries):
                expected = {
                    "step": f"lbfgs_step_{index:03d}",
                    "gradient_delta": f"lbfgs_gradient_delta_{index:03d}",
                }
                if entry != expected:
                    raise ModernCheckpointError("Modern checkpoint L-BFGS history is invalid")
                expected_names.extend((expected["step"], expected["gradient_delta"]))
        else:
            histories = optimizer_state["lbfgs_histories"]
            if not isinstance(histories, dict) or set(histories) != set(binding["block_order"]):
                raise ModernCheckpointError("Modern checkpoint L-BFGS histories are invalid")
            for block in binding["block_order"]:
                entries = histories[block]
                if not isinstance(entries, list):
                    raise ModernCheckpointError("Modern checkpoint L-BFGS histories are invalid")
                history_entries_by_block[block] = entries
                for index, entry in enumerate(entries):
                    expected = {
                        "step": f"lbfgs_{block}_step_{index:03d}",
                        "gradient_delta": (f"lbfgs_{block}_gradient_delta_{index:03d}"),
                    }
                    if entry != expected:
                        raise ModernCheckpointError(
                            "Modern checkpoint L-BFGS histories are invalid"
                        )
                    expected_names.extend((expected["step"], expected["gradient_delta"]))
        if expected_names and optimizer_state["tensor_store"] is None:
            raise ModernCheckpointError("Modern checkpoint optimizer tensor store is missing")
        if not expected_names and optimizer_state["tensor_store"] is not None:
            raise ModernCheckpointError("Modern checkpoint optimizer tensor store is unexpected")
        optimizer_tensors = _read_optimizer_tensor_store(
            root,
            optimizer_state["tensor_store"],
        )
        if list(optimizer_tensors) != expected_names:
            raise ModernCheckpointError("Modern checkpoint optimizer tensor order differs")
    declared: set[str] = set()
    for record in manifest["artifacts"]:
        if not isinstance(record, dict):
            raise ModernCheckpointError("Modern checkpoint artifact record is invalid")
        path = _safe(root, record.get("path"), "Checkpoint artifact")
        relative = path.relative_to(root).as_posix()
        if relative in declared:
            raise ModernCheckpointError("Modern checkpoint artifact is duplicated")
        declared.add(relative)
        if path.stat().st_size != record.get("bytes") or sha256_file(path) != record.get("sha256"):
            raise ModernCheckpointError(f"Modern checkpoint artifact differs: {relative}")
    actual = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path not in {manifest_path, sidecar}
    }
    if actual != declared:
        raise ModernCheckpointError("Modern checkpoint artifact inventory differs")
    state = manifest["state"]
    if not isinstance(state, dict) or set(state) != {"template", "control_points", "momenta"}:
        raise ModernCheckpointError("Modern checkpoint state fields differ")
    if any(not isinstance(state[name], dict) for name in state):
        raise ModernCheckpointError("Modern checkpoint state records are invalid")
    template = _safe(root, state["template"]["path"], "Checkpoint template")
    if _artifact(root, template) != {
        key: state["template"][key] for key in ("path", "bytes", "sha256")
    }:
        raise ModernCheckpointError("Modern checkpoint template evidence differs")
    geometry = read_vtk_polydata(template)
    if (
        len(geometry.vertices) != state["template"]["points"]
        or len(geometry.triangles) != state["template"]["triangles"]
    ):
        raise ModernCheckpointError("Modern checkpoint template geometry differs")
    controls = _safe(root, state["control_points"]["path"], "Checkpoint controls")
    if _artifact(root, controls) != {
        key: state["control_points"][key] for key in ("path", "bytes", "sha256")
    }:
        raise ModernCheckpointError("Modern checkpoint control-point evidence differs")
    try:
        control_rows = [line.split() for line in controls.read_text(encoding="utf-8").splitlines()]
        if len(control_rows) != state["control_points"]["count"] or any(
            len(row) != 3 or not all(math.isfinite(float(value)) for value in row)
            for row in control_rows
        ):
            raise ValueError
    except (OSError, UnicodeError, ValueError) as error:
        raise ModernCheckpointError("Modern checkpoint control points are invalid") from error
    momenta = _safe(root, state["momenta"]["path"], "Checkpoint momenta")
    if _artifact(root, momenta) != {
        key: state["momenta"][key] for key in ("path", "bytes", "sha256")
    }:
        raise ModernCheckpointError("Modern checkpoint momenta evidence differs")
    if state["momenta"]["control_points"] != state["control_points"]["count"]:
        raise ModernCheckpointError("Modern checkpoint state control-point counts differ")
    try:
        with momenta.open(encoding="utf-8", errors="strict", newline="") as handle:
            rows = list(csv.reader(handle))
        expected_rows = state["momenta"]["subjects"] * state["momenta"]["control_points"]
        if (
            rows[:1] != [["subject_label", "control_point", "x", "y", "z"]]
            or len(rows) - 1 != expected_rows
        ):
            raise ValueError
        expected = [
            (record["label"], str(index))
            for record in binding["subjects"]
            for index in range(state["momenta"]["control_points"])
        ]
        if [(row[0], row[1]) for row in rows[1:]] != expected or any(
            len(row) != 5 or not all(math.isfinite(float(value)) for value in row[2:])
            for row in rows[1:]
        ):
            raise ValueError
    except (OSError, UnicodeError, csv.Error, ValueError, IndexError) as error:
        raise ModernCheckpointError("Modern checkpoint momenta are invalid") from error
    if checkpoint_version in {"0.2", CHECKPOINT_VERSION}:
        optimized_shapes = {
            "momenta": (
                int(state["momenta"]["subjects"]),
                int(state["momenta"]["control_points"]),
                3,
            ),
            "template": (int(state["template"]["points"]), 3),
            "control_points": (int(state["control_points"]["count"]), 3),
        }
        reusable_name = optimizer_state["reusable_gradient"]
        if (
            reusable_name is not None
            and tuple(optimizer_tensors[reusable_name].shape)
            != optimized_shapes[binding["block_order"][0]]
        ):
            raise ModernCheckpointError("Modern checkpoint reusable-gradient shape differs")
        for block, entries in history_entries_by_block.items():
            for entry in entries:
                step = optimizer_tensors[entry["step"]]
                gradient_delta = optimizer_tensors[entry["gradient_delta"]]
                if (
                    tuple(step.shape) != optimized_shapes[block]
                    or tuple(gradient_delta.shape) != optimized_shapes[block]
                ):
                    raise ModernCheckpointError(
                        f"Modern checkpoint L-BFGS tensor shape differs for {block}"
                    )
                curvature = np.sum(step * gradient_delta)
                if not bool(np.isfinite(curvature)) or float(curvature) <= 0.0:
                    raise ModernCheckpointError("Modern checkpoint L-BFGS curvature is invalid")
    if workflow_root is not None:
        workflow = Path(workflow_root).expanduser().resolve()
        for name in ("source_config", "effective_config", "template_input"):
            record = binding[name]
            path = _safe(workflow, record["path"], f"Bound {name}")
            if sha256_file(path) != record["sha256"]:
                raise ModernCheckpointError(f"Bound {name} differs")
        for record in binding["subjects"]:
            path = _safe(workflow, record["path"], f"Bound subject {record['label']}")
            if sha256_file(path) != record["sha256"]:
                raise ModernCheckpointError(f"Bound subject differs: {record['label']}")
    return manifest
