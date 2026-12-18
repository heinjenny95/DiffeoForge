"""Verify archived workflow data without loading the retired compute engine."""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Mapping
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import Any

import jsonschema
import numpy as np

from diffeoforge.config import ConfigurationError
from diffeoforge.legacy_results.bundle import (
    MANIFEST_NAME as BUNDLE_MANIFEST_NAME,
)
from diffeoforge.legacy_results.bundle import verify_modern_atlas_bundle
from diffeoforge.legacy_results.checkpoint import (
    CHECKPOINT_VERSION,
    verify_modern_cycle_checkpoint,
)
from diffeoforge.legacy_results.checkpoint import (
    MANIFEST_NAME as CHECKPOINT_MANIFEST_NAME,
)
from diffeoforge.legacy_results.provenance import PairwiseEvaluationPlan
from diffeoforge.mesh import (
    inspect_vtk,
    sha256_file,
)
from diffeoforge.mesh_quality import MeshQualitySettings
from diffeoforge.mesh_quality_report import (
    build_mesh_quality_report,
    mesh_quality_csv_rows,
    mesh_quality_reports_match,
)

CYCLE_BOUNDARY_REUSE_BLOCK_ORDERS = (
    ("momenta", "template"),
    ("momenta", "template", "control_points"),
)
MANIFEST_NAME = "workflow-manifest.json"
MANIFEST_SIDECAR_NAME = "workflow-manifest.sha256"


class ModernWorkflowError(RuntimeError):
    """Raised when a modern workflow run cannot be created or verified safely."""


def _schema(name: str) -> dict[str, Any]:
    resource = files("diffeoforge.schema").joinpath(name)
    return json.loads(resource.read_text(encoding="utf-8"))


def _format_schema_error(error: jsonschema.ValidationError) -> str:
    location = ".".join(str(part) for part in error.absolute_path) or "<root>"
    return f"{location}: {error.message}"


def validate_modern_workflow_config(config: Mapping[str, Any]) -> None:
    """Validate a modern-workflow mapping against the bundled public schema."""

    validator = jsonschema.Draft202012Validator(_schema("modern-workflow-config-v0.1.json"))
    errors = sorted(validator.iter_errors(config), key=lambda error: list(error.absolute_path))
    if errors:
        details = "\n  - ".join(_format_schema_error(error) for error in errors)
        raise ConfigurationError(f"Modern workflow configuration validation failed:\n  - {details}")
    try:
        MeshQualitySettings.from_mapping(config["quality_control"])
    except (TypeError, ValueError) as error:
        raise ConfigurationError(f"Invalid quality_control settings: {error}") from error
    pairwise = pairwise_evaluation_from_config(config)
    if pairwise.varifold_backward == "analytical" and (
        config["runtime"]["device"] != "cpu" or config["model"]["attachment"]["type"] != "varifold"
    ):
        raise ConfigurationError(
            "Analytical Varifold backward requires runtime.device=cpu "
            "and model.attachment.type=varifold"
        )
    optimizer = config["optimization"]
    direction_update = optimizer.get("direction_update", "steepest")
    momenta_updates = optimizer.get("momenta_updates_per_cycle", 1)
    if "momenta" not in optimizer["block_order"] and momenta_updates != 1:
        raise ConfigurationError(
            "optimization.momenta_updates_per_cycle must be 1 when momenta is not "
            "in optimization.block_order"
        )
    subject_batch_workers = optimizer.get("subject_batch_workers", 1)
    if subject_batch_workers > 1 and optimizer.get("subject_batch_size") is None:
        raise ConfigurationError(
            "optimization.subject_batch_workers greater than 1 requires "
            "optimization.subject_batch_size"
        )
    if config["runtime"]["device"] == "cuda" and subject_batch_workers != 1:
        raise ConfigurationError(
            "runtime.device=cuda currently requires optimization.subject_batch_workers=1"
        )
    line_search_condition = optimizer.get("line_search_condition", "armijo")
    if optimizer.get("reuse_next_block_gradient", False) and (
        pairwise.varifold_backward != "analytical"
        or line_search_condition != "armijo"
        or optimizer.get("subject_batch_size") is not None
        or len(optimizer["block_order"]) < 2
        or momenta_updates != 1
    ):
        raise ConfigurationError(
            "optimization.reuse_next_block_gradient requires CPU analytical Varifold, "
            "unbatched Armijo, multiple blocks and one visit per block"
        )
    if optimizer.get("reuse_cycle_boundary_gradient", False) and (
        not optimizer.get("reuse_next_block_gradient", False)
        or tuple(optimizer["block_order"]) not in CYCLE_BOUNDARY_REUSE_BLOCK_ORDERS
    ):
        raise ConfigurationError(
            "optimization.reuse_cycle_boundary_gradient requires "
            "reuse_next_block_gradient and block_order=[momenta, template] or "
            "block_order=[momenta, template, control_points]"
        )
    if line_search_condition == "strong_wolfe" and direction_update != "lbfgs":
        raise ConfigurationError(
            "optimization.line_search_condition=strong_wolfe currently requires "
            "optimization.direction_update=lbfgs"
        )
    if optimizer.get("strong_wolfe_maximum_step_size", 10.0) < optimizer.get(
        "lbfgs_initial_step_size", 1.0
    ):
        raise ConfigurationError(
            "optimization.strong_wolfe_maximum_step_size must not be smaller than "
            "optimization.lbfgs_initial_step_size"
        )
    resume = optimizer.get("resume_state")
    if resume is not None:
        if config["schema_version"] not in {"0.5", "0.6", "0.7"}:
            raise ConfigurationError(
                "optimization.resume_state requires schema_version=0.5, 0.6, or 0.7"
            )
        if config["preprocessing"]["procrustes"]["enabled"] is not False:
            raise ConfigurationError(
                "optimization.resume_state requires preprocessing.procrustes.enabled=false"
            )
        if config["initialization"]["control_points"]["method"] != "file" or not isinstance(
            config["initialization"]["momenta"], Mapping
        ):
            raise ConfigurationError(
                "optimization.resume_state requires file control-point and momenta initialization"
            )


def _validate_resume_semantics(
    config: Mapping[str, Any],
    source_effective: Mapping[str, Any],
) -> None:
    """Require an exact objective and optimizer contract across a resumed boundary."""

    if config["model"] != source_effective["model"]:
        raise ConfigurationError("Resume model differs from the checkpoint source model")
    if config["runtime"] != source_effective["runtime"]:
        raise ConfigurationError("Resume runtime differs from the checkpoint source runtime")
    if config["input"]["units"] != source_effective["input"]["units"]:
        raise ConfigurationError("Resume coordinate units differ from the checkpoint source")
    current_optimization = dict(config["optimization"])
    source_optimization = dict(source_effective["optimization"])
    current_optimization.pop("max_cycles", None)
    current_optimization.pop("resume_state", None)
    source_optimization.pop("max_cycles", None)
    source_optimization.pop("resume_state", None)
    if current_optimization != source_optimization:
        raise ConfigurationError(
            "Resume optimizer settings differ from the checkpoint source settings"
        )


def _checkpoint_policy(optimization: Mapping[str, Any]) -> tuple[int, str]:
    """Normalize the backward-compatible checkpoint persistence policy."""

    return (
        int(optimization.get("checkpoint_interval_cycles", 1)),
        str(optimization.get("checkpoint_retention", "all")),
    )


def pairwise_evaluation_from_config(
    config: Mapping[str, Any],
) -> PairwiseEvaluationPlan:
    """Resolve explicit execution provenance, preserving legacy dense configs."""

    configured = config["runtime"].get("pairwise_evaluation")
    if configured is None:
        return PairwiseEvaluationPlan()
    try:
        return PairwiseEvaluationPlan.from_mapping(configured)
    except (TypeError, ValueError) as error:
        raise ConfigurationError(f"Invalid runtime.pairwise_evaluation: {error}") from error


def _verify_pairwise_provenance(
    manifest: Mapping[str, Any],
    effective: Mapping[str, Any],
) -> None:
    expected = pairwise_evaluation_from_config(effective)
    engine = manifest["engine"]
    if engine["id"] != expected.engine_id:
        raise ModernWorkflowError(
            "Workflow engine id differs from the effective pairwise evaluation mode"
        )
    observed = engine.get("pairwise_evaluation")
    legacy_dense = (
        effective.get("schema_version") == "0.1"
        and "pairwise_evaluation" not in effective["runtime"]
        and engine["id"] == "diffeoforge_modern_dense"
        and observed is None
    )
    if not legacy_dense and observed != expected.as_manifest():
        raise ModernWorkflowError(
            "Workflow pairwise execution provenance differs from the effective configuration"
        )


def _read_control_point_rows(path: Path, expected_count: int) -> np.ndarray:
    """Read a strict finite three-column control-point file."""

    if not path.is_file() or path.is_symlink():
        raise ConfigurationError(f"Control-point file does not exist or is symbolic: {path}")
    rows: list[tuple[float, float, float]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="strict").splitlines()
    except (OSError, UnicodeError) as error:
        raise ConfigurationError(f"Could not read control-point file {path}: {error}") from error
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 3:
            raise ConfigurationError(
                f"Control-point line {line_number} must contain exactly three values"
            )
        try:
            row = tuple(float(field) for field in fields)
        except ValueError as error:
            raise ConfigurationError(
                f"Control-point line {line_number} contains a non-number"
            ) from error
        if not all(math.isfinite(value) for value in row):
            raise ConfigurationError(f"Control-point line {line_number} is non-finite")
        rows.append((row[0], row[1], row[2]))
    if len(rows) != expected_count:
        raise ConfigurationError(
            f"Control-point file declares {expected_count} rows in the configuration "
            f"but contains {len(rows)}"
        )
    return np.asarray(rows, dtype=np.float64)


def _read_momenta_rows(
    path: Path,
    subject_labels: tuple[str, ...],
    control_point_count: int,
) -> np.ndarray:
    """Read canonical bundle-compatible momenta with exact identity binding."""

    if not path.is_file() or path.is_symlink():
        raise ConfigurationError(f"Momenta file does not exist or is symbolic: {path}")
    try:
        with path.open(encoding="utf-8", errors="strict", newline="") as handle:
            rows = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise ConfigurationError(f"Could not read momenta file {path}: {error}") from error
    expected_header = ["subject_label", "control_point", "x", "y", "z"]
    if not rows or rows[0] != expected_header:
        raise ConfigurationError("Momenta file header must be subject_label,control_point,x,y,z")
    expected_rows = len(subject_labels) * control_point_count
    if len(rows) - 1 != expected_rows:
        raise ConfigurationError(f"Momenta file must contain exactly {expected_rows} data rows")
    values = np.empty((len(subject_labels), control_point_count, 3), dtype=np.float64)
    for row_index, row in enumerate(rows[1:]):
        subject_index, control_index = divmod(row_index, control_point_count)
        expected_label = subject_labels[subject_index]
        if len(row) != 5:
            raise ConfigurationError(f"Momenta row {row_index + 2} must contain five values")
        if row[0] != expected_label or row[1] != str(control_index):
            raise ConfigurationError(
                "Momenta rows must follow configured subject order and contiguous "
                f"control-point indices; mismatch at row {row_index + 2}"
            )
        try:
            point = tuple(float(value) for value in row[2:])
        except ValueError as error:
            raise ConfigurationError(
                f"Momenta row {row_index + 2} contains a non-number"
            ) from error
        if not all(math.isfinite(value) for value in point):
            raise ConfigurationError(f"Momenta row {row_index + 2} is non-finite")
        values[subject_index, control_index] = point
    return values


def _artifact(root: Path, path: Path) -> dict[str, Any]:
    return {
        "path": path.relative_to(root).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _validate_run_manifest(manifest: dict[str, Any]) -> None:
    try:
        jsonschema.Draft202012Validator(_schema("modern-workflow-run-v0.1.json")).validate(manifest)
    except jsonschema.ValidationError as error:
        raise ModernWorkflowError(
            f"Modern workflow manifest schema validation failed at {_format_schema_error(error)}"
        ) from error


def _read_json_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ModernWorkflowError(f"{label} is not readable JSON: {path}") from error
    if not isinstance(value, dict):
        raise ModernWorkflowError(f"{label} must be a JSON object: {path}")
    return value


def _resolve_artifact(root: Path, value: object, *, directory: bool = False) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ModernWorkflowError("Workflow artifact paths must be POSIX-style strings")
    relative = PurePosixPath(value)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or "." in relative.parts
        or (relative.parts and ":" in relative.parts[0])
    ):
        raise ModernWorkflowError(f"Unsafe workflow artifact path: {value!r}")
    path = root.joinpath(*relative.parts)
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as error:
        raise ModernWorkflowError(f"Workflow artifact escapes the run: {value!r}") from error
    valid = path.is_dir() if directory else path.is_file()
    if not valid:
        kind = "directory" if directory else "file"
        raise ModernWorkflowError(f"Workflow artifact {kind} is missing: {value}")
    return path


def verify_modern_workflow(directory: Path | str) -> dict[str, Any]:
    """Verify schema, exact inventory, copied geometry, and the nested atlas bundle."""

    manifest, _ = _verify_modern_workflow_and_bundle(directory)
    return manifest


def _verify_modern_workflow_and_bundle(
    directory: Path | str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return both manifests from a single full workflow verification."""

    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ModernWorkflowError(f"Modern workflow directory does not exist: {root}")
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ModernWorkflowError(f"Workflow runs must not contain symbolic links: {path}")
    manifest_path = root / MANIFEST_NAME
    manifest = _read_json_object(manifest_path, "Modern workflow manifest")
    _validate_run_manifest(manifest)
    sidecar_path = root / MANIFEST_SIDECAR_NAME
    try:
        sidecar = sidecar_path.read_text(encoding="ascii")
    except (OSError, UnicodeError) as error:
        raise ModernWorkflowError("Modern workflow manifest sidecar is unreadable") from error
    expected_sidecar = f"{sha256_file(manifest_path)}  {MANIFEST_NAME}\n"
    if sidecar != expected_sidecar:
        raise ModernWorkflowError("Modern workflow manifest SHA-256 sidecar does not match")

    records = manifest["artifacts"]
    listed = [record["path"] for record in records]
    if len(listed) != len(set(listed)):
        raise ModernWorkflowError("Modern workflow artifact inventory contains duplicate paths")
    actual = set()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative not in {MANIFEST_NAME, MANIFEST_SIDECAR_NAME}:
            actual.add(relative)
    if actual != set(listed):
        missing = sorted(set(listed) - actual)
        extra = sorted(actual - set(listed))
        raise ModernWorkflowError(
            f"Modern workflow exact file inventory differs; missing={missing}, extra={extra}"
        )
    for record in records:
        path = _resolve_artifact(root, record["path"])
        if path.stat().st_size != record["bytes"]:
            raise ModernWorkflowError(f"Workflow artifact size differs: {record['path']}")
        if sha256_file(path) != record["sha256"]:
            raise ModernWorkflowError(f"Workflow artifact SHA-256 differs: {record['path']}")

    effective_path = _resolve_artifact(root, manifest["config"]["effective_path"])
    effective = _read_json_object(effective_path, "Effective workflow configuration")
    try:
        validate_modern_workflow_config(effective)
    except ConfigurationError as error:
        raise ModernWorkflowError(str(error)) from error
    _verify_pairwise_provenance(manifest, effective)
    _resolve_artifact(root, manifest["config"]["source_path"])

    mesh_records = [manifest["input"]["template"], *manifest["input"]["subjects"]]
    for record in mesh_records:
        raw = _resolve_artifact(root, record["raw_path"])
        metadata = inspect_vtk(raw)
        if (
            metadata.bytes != record["bytes"]
            or metadata.sha256 != record["sha256"]
            or metadata.points != record["points"]
            or metadata.cells != record["triangles"]
        ):
            raise ModernWorkflowError(
                f"Copied raw mesh metadata differs for {record['source_filename']!r}"
            )
        aligned_value = record["aligned_path"]
        if aligned_value is not None:
            aligned = inspect_vtk(_resolve_artifact(root, aligned_value))
            if aligned.points != record["points"] or aligned.cells != record["triangles"]:
                raise ModernWorkflowError(
                    f"Aligned mesh geometry count differs for {record['source_filename']!r}"
                )

    preprocessing = manifest["preprocessing"]
    if preprocessing["id"] == "none":
        if any(record["aligned_path"] is not None for record in mesh_records):
            raise ModernWorkflowError("Unaligned workflow unexpectedly lists aligned mesh paths")
    else:
        _resolve_artifact(root, preprocessing["landmarks_path"])
        alignment_path = _resolve_artifact(root, preprocessing["alignment_path"])
        alignment = _read_json_object(alignment_path, "Procrustes evidence")
        if alignment.get("converged") is not True:
            raise ModernWorkflowError("Published Procrustes evidence is not converged")
        if len(alignment.get("specimens", [])) != len(mesh_records):
            raise ModernWorkflowError("Procrustes evidence specimen count differs")

    quality_record = manifest["quality"]
    quality_path = _resolve_artifact(root, quality_record["report_path"])
    try:
        quality_report = _read_json_object(quality_path, "Input mesh-quality report")
        quality_settings = MeshQualitySettings.from_mapping(quality_record["settings"])
        quality_descriptors = []
        for index, record in enumerate(mesh_records):
            role = "template" if index == 0 else "subject"
            raw_path = _resolve_artifact(root, record["raw_path"])
            aligned_path = (
                None
                if record["aligned_path"] is None
                else _resolve_artifact(root, record["aligned_path"])
            )
            quality_descriptors.extend(
                [
                    {
                        "label": record["label"],
                        "role": role,
                        "stage": "raw",
                        "path": str(raw_path),
                    },
                    {
                        "label": record["label"],
                        "role": role,
                        "stage": "effective",
                        "path": str(raw_path if aligned_path is None else aligned_path),
                    },
                ]
            )
        expected_quality = build_mesh_quality_report(
            root,
            quality_descriptors,
            quality_settings,
        )
    except (ConfigurationError, KeyError, TypeError, ValueError) as error:
        raise ModernWorkflowError(f"Invalid input mesh-quality evidence: {error}") from error
    if not mesh_quality_reports_match(quality_report, expected_quality):
        raise ModernWorkflowError(
            "Input mesh-quality JSON differs from recomputed geometry evidence"
        )
    if quality_record["assessed_meshes"] != len(quality_report["meshes"]):
        raise ModernWorkflowError("Input mesh-quality assessed mesh count differs")
    if quality_record["scientific_boundary"] != quality_report["scientific_boundary"]:
        raise ModernWorkflowError("Input mesh-quality scientific boundary differs")
    quality_csv_path = _resolve_artifact(root, quality_record["csv_path"])
    try:
        with quality_csv_path.open(encoding="utf-8", newline="") as handle:
            quality_rows = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise ModernWorkflowError(f"Invalid input mesh-quality CSV: {error}") from error
    if quality_rows != mesh_quality_csv_rows(quality_report):
        raise ModernWorkflowError("Input mesh-quality CSV differs from validated JSON evidence")

    control = manifest["initialization"]["control_points"]
    if control["method"] == "farthest_template_vertices":
        if control["count"] != len(control["template_vertex_indices"]):
            raise ModernWorkflowError("Control-point count differs from stored vertex indices")
        if max(control["template_vertex_indices"]) >= manifest["input"]["template"]["points"]:
            raise ModernWorkflowError("Control-point initialization index is out of range")
    else:
        copied_controls = _resolve_artifact(root, control["copied_path"])
        if sha256_file(copied_controls) != control["source_sha256"]:
            raise ModernWorkflowError("Copied control-point initialization SHA-256 differs")
        try:
            _read_control_point_rows(copied_controls, int(control["count"]))
        except ConfigurationError as error:
            raise ModernWorkflowError(
                f"Invalid copied control-point initialization: {error}"
            ) from error

    momenta = manifest["initialization"]["momenta"]
    if isinstance(momenta, dict):
        copied_momenta = _resolve_artifact(root, momenta["copied_path"])
        if sha256_file(copied_momenta) != momenta["source_sha256"]:
            raise ModernWorkflowError("Copied momenta initialization SHA-256 differs")
        subject_labels = tuple(record["label"] for record in manifest["input"]["subjects"])
        if momenta["subjects"] != len(subject_labels):
            raise ModernWorkflowError("Momenta initialization subject count differs")
        if momenta["control_points"] != int(control["count"]):
            raise ModernWorkflowError("Momenta initialization control-point count differs")
        try:
            _read_momenta_rows(copied_momenta, subject_labels, int(control["count"]))
        except ConfigurationError as error:
            raise ModernWorkflowError(f"Invalid copied momenta initialization: {error}") from error

    optimizer_resume = manifest["initialization"].get("optimizer_resume")
    effective_resume = effective["optimization"].get("resume_state")
    if (optimizer_resume is None) != (effective_resume is None):
        raise ModernWorkflowError("Optimizer resume provenance differs from effective config")
    if optimizer_resume is not None:
        copied_checkpoint = _resolve_artifact(
            root,
            optimizer_resume["checkpoint_path"],
            directory=True,
        )
        checkpoint = verify_modern_cycle_checkpoint(copied_checkpoint)
        if (
            checkpoint["checkpoint_version"] != CHECKPOINT_VERSION
            or sha256_file(copied_checkpoint / CHECKPOINT_MANIFEST_NAME)
            != optimizer_resume["checkpoint_manifest_sha256"]
            or optimizer_resume["checkpoint_manifest_sha256"]
            != effective_resume["checkpoint_manifest_sha256"]
        ):
            raise ModernWorkflowError("Optimizer resume checkpoint provenance differs")
        copied_source_effective = _resolve_artifact(
            root,
            optimizer_resume["source_effective_config"]["path"],
        )
        if (
            _artifact(root, copied_source_effective) != optimizer_resume["source_effective_config"]
            or sha256_file(copied_source_effective)
            != effective_resume["source_effective_config_sha256"]
        ):
            raise ModernWorkflowError("Optimizer resume source config provenance differs")
        source_effective = _read_json_object(
            copied_source_effective,
            "Optimizer resume source effective config",
        )
        try:
            validate_modern_workflow_config(source_effective)
            _validate_resume_semantics(effective, source_effective)
        except ConfigurationError as error:
            raise ModernWorkflowError(str(error)) from error
        if (
            sha256_file(copied_source_effective)
            != checkpoint["binding"]["effective_config"]["sha256"]
        ):
            raise ModernWorkflowError("Optimizer resume checkpoint/source binding differs")

    bundle = _resolve_artifact(root, manifest["result_bundle"]["path"], directory=True)
    bundle_manifest = verify_modern_atlas_bundle(bundle)
    if bundle_manifest["bundle_version"] != manifest["result_bundle"]["bundle_version"]:
        raise ModernWorkflowError("Nested atlas bundle version differs")
    if bundle_manifest["engine"].get("implementation_version") != manifest["engine"].get(
        "implementation_version"
    ):
        raise ModernWorkflowError("Nested atlas bundle engine implementation differs")
    bundle_engine = bundle_manifest["engine"]
    expected_pairwise = pairwise_evaluation_from_config(effective)
    bundle_pairwise = bundle_engine.get("pairwise_evaluation")
    try:
        nested_pairwise = (
            PairwiseEvaluationPlan()
            if bundle_pairwise is None
            else PairwiseEvaluationPlan.from_mapping(bundle_pairwise)
        )
    except (TypeError, ValueError) as error:
        raise ModernWorkflowError(f"Invalid nested atlas bundle pairwise plan: {error}") from error
    if bundle_engine["id"] != expected_pairwise.engine_id or nested_pairwise != expected_pairwise:
        raise ModernWorkflowError("Nested atlas bundle pairwise execution provenance differs")
    effective_optimizer = effective["optimization"]
    bundle_optimizer = bundle_manifest["optimizer"]["settings"]
    if any(
        bundle_optimizer.get(flag, False) != effective_optimizer.get(flag, False)
        for flag in ("reuse_next_block_gradient", "reuse_cycle_boundary_gradient")
    ):
        raise ModernWorkflowError("Nested atlas bundle gradient-reuse setting differs")
    reuse_cycle_boundary_gradient = effective_optimizer.get("reuse_cycle_boundary_gradient", False)
    if (
        reuse_cycle_boundary_gradient
        and bundle_optimizer["block_order"] != effective_optimizer["block_order"]
    ):
        raise ModernWorkflowError("Nested atlas bundle gradient-reuse block order differs")
    if sha256_file(bundle / BUNDLE_MANIFEST_NAME) != manifest["result_bundle"]["manifest_sha256"]:
        raise ModernWorkflowError("Nested atlas bundle manifest SHA-256 differs")
    if len(bundle_manifest["subjects"]) != len(manifest["input"]["subjects"]):
        raise ModernWorkflowError("Nested atlas bundle subject count differs")
    if "optimizer_checkpoints" in manifest:
        checkpoint_records = manifest["optimizer_checkpoints"]
        completed_cycles = int(bundle_manifest["optimizer"]["cycles_completed"])
        policy = manifest.get("optimizer_checkpoint_policy")
        if policy is None:
            expected_checkpoint_cycles = list(range(1, completed_cycles + 1))
        else:
            interval, retention = _checkpoint_policy(effective["optimization"])
            if policy != {"interval_cycles": interval, "retention": retention}:
                raise ModernWorkflowError(
                    "Optimizer checkpoint policy differs from effective config"
                )
            scheduled = [
                cycle
                for cycle in range(1, completed_cycles + 1)
                if cycle % interval == 0 or cycle == completed_cycles
            ]
            expected_checkpoint_cycles = scheduled[-1:] if retention == "latest" else scheduled
        if [record["cycle"] for record in checkpoint_records] != expected_checkpoint_cycles:
            raise ModernWorkflowError("Optimizer checkpoint cycle sequence differs")
        verified_checkpoints = []
        for record in checkpoint_records:
            checkpoint_path = _resolve_artifact(root, record["path"], directory=True)
            checkpoint = verify_modern_cycle_checkpoint(
                checkpoint_path,
                workflow_root=root,
            )
            if (
                checkpoint["cycle"] != record["cycle"]
                or sha256_file(checkpoint_path / CHECKPOINT_MANIFEST_NAME)
                != record["manifest_sha256"]
                or checkpoint["binding"]["engine_implementation"]
                != manifest["engine"].get("implementation_version")
                or (
                    reuse_cycle_boundary_gradient
                    and checkpoint["binding"]["block_order"] != effective_optimizer["block_order"]
                )
            ):
                raise ModernWorkflowError("Optimizer checkpoint binding differs")
            verified_checkpoints.append(checkpoint)
        if verified_checkpoints:
            final_record = verified_checkpoints[-1]["record"]
            if any(
                final_record[name] != bundle_manifest["optimizer"][f"final_{name}"]
                for name in ("objective", "attachment", "regularity")
            ):
                raise ModernWorkflowError("Final optimizer checkpoint values differ")
    return manifest, bundle_manifest
