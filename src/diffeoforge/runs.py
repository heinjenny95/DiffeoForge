"""Prepare, verify, and execute immutable DiffeoForge run directories."""

from __future__ import annotations

import csv
import ctypes
import errno
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import sysconfig
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import wraps
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import yaml
from jsonschema import Draft202012Validator

from diffeoforge import __version__
from diffeoforge.backends import (
    BACKEND_CONTRACT_VERSION,
    BACKEND_ID,
    ENGINE_CONSTANTS,
    CommandSpec,
    build_command,
    ensure_launcher_available,
    generate_engine_files,
    generate_resume_optimization_file,
    validate_reference_config,
)
from diffeoforge.backends.deformetrica_reference import (
    REFERENCE_CPU_MKL_MODE,
    reference_process_environment,
)
from diffeoforge.config import (
    ConfigurationError,
    load_config,
    resolve_output_directory,
    validate_finite_numbers,
    validate_input_paths,
)
from diffeoforge.mesh import MeshMetadata, inspect_inputs, inspect_vtk, sha256_file
from diffeoforge.reference_atlas_stop import (
    ITERATION_TARGET,
    OPTIMIZER_CONVERGENCE,
    atlas_iteration_limit,
    stop_policy,
)
from diffeoforge.reference_initialization_checkpoint import (
    GENERATIONS,
    REVIEW_DUE,
    InitializationGeneration,
    pending_review_meshes,
    select_generation,
    verify_pending_review,
)
from diffeoforge.reference_morphospace_history import (
    MorphospaceHistory,
    stage_history,
    verified_history,
)
from diffeoforge.reference_quality_continuation import (
    COMPLETED_STAGE_REASONS,
    ORIGIN_PATH,
    QualityContinuation,
    completed_atlas_checkpoint,
    continuation_origin_reference,
    quality_continuation_plan,
    read_continuation_origin,
)
from diffeoforge.reference_runtime import probe_reference_gpu
from diffeoforge.resource_monitor import ProcessResourceMonitor
from diffeoforge.run_ownership import (
    claim_run,
    inherit_ownership,
    require_container_stopped,
    wsl_stopped,
)
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

if TYPE_CHECKING:
    from diffeoforge.analysis.reference_convergence_visualization import ReferenceStopEvidence
    from diffeoforge.report import PreflightResult

RUN_MANIFEST_VERSION = "0.1"
RESUME_PROVENANCE_VERSION = "0.1"
RESUME_PROVENANCE_PATH = Path("resume") / "resume.json"
RESUME_CHECKPOINT_PATH = Path("resume") / "source-checkpoint.p"
EXECUTION_CHECKPOINT_PATH = Path("output") / "deformetrica-state.p"
RESUMABLE_STATES = frozenset({"failed", "interrupted"})
REFERENCE_DEFORMETRICA_VERSION = "4.3.0"
_NUMERICAL_ENVIRONMENT_KEYS = (
    "MKL_CBWR",
    "MKL_ENABLE_INSTRUCTIONS",
    "MKL_DEBUG_CPU_TYPE",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
)
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
_LOG_NUMBER = rf"({NUMBER})(?![\w.+-])"
CONVERGENCE_RE = re.compile(
    rf"Log-likelihood\s*=\s*{_LOG_NUMBER}.*?attachment\s*=\s*{_LOG_NUMBER}"
    rf".*?regularity\s*=\s*{_LOG_NUMBER}"
)
ITERATION_RE = re.compile(r"-+\s*Iteration:\s*(\d+)\s*-+")
_NATIVE_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
_PAIRED_LOG_HEADER = "# DiffeoForge paired convergence v1\n"
REFERENCE_ACTIVITY_INTERVAL_SECONDS = 180.0
REFERENCE_RESOURCE_INTERVAL_SECONDS = 30.0


@dataclass(frozen=True)
class ResumeSourceEvidence:
    """Fully verified, read-only evidence required to prepare one resume successor."""

    source_run: Path
    manifest: Mapping[str, Any]
    result: Mapping[str, Any]
    terminal_status: str
    inventory_path: Path
    inventory: Mapping[str, Any]
    checkpoint_path: Path
    checkpoint_bytes: int
    checkpoint_sha256: str
    tolerance_continuation: ToleranceContinuation | None = None
    atlas_convergence_reference: dict | None = None
    quality_continuation: QualityContinuation | None = None
    continuation_origin_reference: dict | None = None
    optimizer_state: bool = False
    morphospace_history: MorphospaceHistory | None = None
    initialization_generation: InitializationGeneration | None = None


@dataclass(frozen=True)
class ToleranceContinuation:
    """Bounded manual successor settings tied to the accepted terminal state."""

    checkpoint_iteration: int
    source_maximum_iterations: int | None
    additional_iterations: int
    maximum_iterations: int
    source_tolerance: float
    tolerance: float
    checkpoint_sha256: str
    source_log_sha256: str
    source_reason: str | None = None
    stage_mode: str | None = None

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int for value in (
                self.checkpoint_iteration, self.additional_iterations, self.maximum_iterations,
            ))
            or self.checkpoint_iteration < 1
            or (self.source_maximum_iterations is not None and (
                type(self.source_maximum_iterations) is not int
                or self.checkpoint_iteration > self.source_maximum_iterations))
            or self.additional_iterations < 1
            or self.maximum_iterations != self.checkpoint_iteration + self.additional_iterations
            or type(self.source_tolerance) not in {int, float}
            or type(self.tolerance) not in {int, float}
            or not math.isfinite(self.source_tolerance)
            or self.source_tolerance <= 0 or not math.isfinite(self.tolerance)
            or self.tolerance <= 0
            or (self.source_reason is not None
                and self.source_reason not in COMPLETED_STAGE_REASONS)
            or self.stage_mode not in (None, ITERATION_TARGET, OPTIMIZER_CONVERGENCE)
            or (self.source_reason is None) != (self.stage_mode is None)
            or (self.stage_mode == ITERATION_TARGET and self.tolerance != self.source_tolerance)
            or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                   for value in (self.checkpoint_sha256, self.source_log_sha256))
        ):
            raise ConfigurationError("Invalid bounded tolerance continuation settings.")
        if self.source_reason is None and (
            self.additional_iterations != 300 or self.source_maximum_iterations is None
            or self.tolerance != self.source_tolerance * 0.1
        ):
            raise ConfigurationError("Invalid bounded tolerance continuation settings.")

    def record(self):
        data = asdict(self)
        if self.source_reason is None:
            del data["source_reason"]
            del data["stage_mode"]
        return data

    def resume_options(self):
        if self.source_reason is None:
            return {"after_tolerance": True, "additional_iterations": self.additional_iterations}
        if self.stage_mode == ITERATION_TARGET:
            return {"iteration_limit": self.maximum_iterations}
        return {"optimizer_tolerance": self.tolerance, "iteration_limit": self.maximum_iterations}


@dataclass(frozen=True)
class AbandonedRunEvidence:
    """Fully verified read-only evidence for one nonterminal started run."""

    run_directory: Path
    manifest: Mapping[str, Any]
    started_event: Mapping[str, Any]
    checkpoint_path: Path | None
    checkpoint_bytes: int | None
    checkpoint_sha256: str | None
    output_inventory_present: bool
    terminal_result: Mapping[str, Any] | None


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def normalize_run_id(value: object) -> str:
    """Normalize one user-visible reference run identifier."""

    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value)).strip("-._")
    if not cleaned:
        raise ConfigurationError("Project or run name is empty after normalization.")
    return cleaned


def default_run_id(config: Mapping[str, Any]) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{normalize_run_id(config['project']['name'])}"


def _write_json_exclusive(path: Path, value: object) -> None:
    validate_finite_numbers(value)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def _write_json_atomic_exclusive(path: Path, value: object) -> None:
    """Publish complete JSON bytes in one same-directory rename without reuse."""

    if path.exists() or path.is_symlink():
        raise FileExistsError(f"Terminal artifact already exists: {path}")
    temporary = run_io_path(path.with_name(f".{path.name}.tmp-{uuid4().hex}"))
    try:
        _write_json_exclusive(temporary, value)
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"Terminal artifact already exists: {path}")
        temporary.rename(path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _write_text_exclusive(path: Path, value: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(value)
        handle.flush()
        os.fsync(handle.fileno())


def _append_event(path: Path, event: Mapping[str, Any]) -> None:
    record = dict(event)
    if "timestamp" not in record:
        record["timestamp"] = utc_now()
    line = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def _read_events(path: Path) -> list[Mapping[str, Any]]:
    if not path.is_file():
        raise ConfigurationError(f"Run event log is missing: {path}")
    events: list[Mapping[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            try:
                value = json.loads(line)
            except json.JSONDecodeError as error:
                raise ConfigurationError(
                    f"Invalid JSON in event log line {line_number}: {path}"
                ) from error
            if not isinstance(value, dict) or "event" not in value:
                raise ConfigurationError(f"Invalid run event at line {line_number}: {path}")
            validate_finite_numbers(value, f"events[{line_number - 1}]")
            events.append(value)
    if not events:
        raise ConfigurationError(f"Run event log is empty: {path}")
    return events


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def preparation_environment() -> dict[str, object]:
    if os.name == "nt":
        # platform.platform() queries WMI on current Windows Python versions.
        # Record local OS and architecture without opening a COM/WMI session
        # in the process that will supervise the numerical backend.
        version = ".".join(map(str, sys.getwindowsversion().platform_version))
        platform_description = f"Windows-{version} ({sysconfig.get_platform()})"
    else:
        platform_description = platform.platform()
    return {
        "python": sys.version.replace("\n", " "),
        "python_executable": sys.executable,
        "platform": platform_description,
        "diffeoforge": __version__,
        "packages": {
            name: _package_version(name)
            for name in ("jsonschema", "PyYAML")
        },
    }


def _manifest_schema() -> Mapping[str, Any]:
    schema_file = files("diffeoforge.schema").joinpath("run-manifest-v0.1.json")
    return json.loads(schema_file.read_text(encoding="utf-8"))


def _resume_schema() -> Mapping[str, Any]:
    schema_file = files("diffeoforge.schema").joinpath("resume-v0.1.json")
    return json.loads(schema_file.read_text(encoding="utf-8"))


def _validate_manifest_schema(manifest: Mapping[str, Any]) -> None:
    validate_finite_numbers(manifest)
    validator = Draft202012Validator(_manifest_schema())
    errors = sorted(validator.iter_errors(manifest), key=lambda error: list(error.absolute_path))
    if errors:
        details = []
        for error in errors:
            location = ".".join(str(part) for part in error.absolute_path) or "<root>"
            details.append(f"{location}: {error.message}")
        raise ConfigurationError(
            "Run manifest schema validation failed:\n  - " + "\n  - ".join(details)
        )


def _validate_resume_schema(provenance: Mapping[str, Any]) -> None:
    validator = Draft202012Validator(_resume_schema())
    errors = sorted(
        validator.iter_errors(provenance),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        details = []
        for error in errors:
            location = ".".join(str(part) for part in error.absolute_path) or "<root>"
            details.append(f"{location}: {error.message}")
        raise ConfigurationError(
            "Resume provenance schema validation failed:\n  - " + "\n  - ".join(details)
        )


def effective_reference_config(
    config: Mapping[str, Any],
    input_directory: Path,
    template: Path,
    output_directory: Path,
    initial_control_points: Path | None = None,
    initial_momenta: Path | None = None,
) -> dict[str, Any]:
    effective = deepcopy(dict(config))
    effective["input"]["directory"] = str(input_directory)
    effective["input"]["template"] = str(template)
    effective["output"]["directory"] = str(output_directory)
    if initial_control_points is not None:
        effective["model"]["deformation"]["initial_control_points"] = str(initial_control_points)
    if initial_momenta is not None:
        effective["model"]["deformation"]["initial_momenta"] = str(initial_momenta)
    return effective


def _copy_and_verify(source: Path, destination: Path, expected_hash: str) -> None:
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    except OSError as error:
        if getattr(error, "winerror", None) not in {3, 206}:
            raise
        # Windows CopyFile2 can omit both filenames from the exception.
        raise ConfigurationError(
            f"Windows could not stage {source.name}. Check that the source file is "
            f"available at {source}. If the project is deeply nested, choose a shorter "
            f"project folder. {error}"
        ) from error
    actual_hash = sha256_file(destination)
    if actual_hash != expected_hash:
        raise ConfigurationError(
            f"Staged input hash mismatch for {source}; expected {expected_hash}, got {actual_hash}."
        )


def reference_input_record(
    role: str,
    source: Path,
    staged: Path,
    metadata: MeshMetadata,
) -> dict[str, object]:
    geometry = metadata.as_manifest()
    geometry.pop("path", None)
    return {
        "role": role,
        "source_path": str(source),
        "staged_path": staged.as_posix(),
        "geometry": geometry,
    }


def _artifact_record(run_directory: Path, path: Path) -> dict[str, object]:
    return {
        "path": path.relative_to(run_directory).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def run_io_path(path: Path) -> Path:
    """Address a resolved run tree without the legacy Windows path limit.

    Preparation adds a run ID and random token to an already nested pilot path.
    Backend reconstruction filenames can be just as long. Keep directory names
    for recovery and ordinary path strings for manifests, WSL and callers.
    Only internal I/O uses this form, with no unresolved parent components.
    """
    if os.name != "nt":
        return path
    if not path.is_absolute():
        path = path.absolute()
    if ".." in path.parts:
        raise ConfigurationError("Run I/O needs a resolved absolute path.")
    name = str(path)
    if name.startswith(("\\\\?\\", "\\\\.\\")):
        return path
    if name.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + name[2:])
    return Path("\\\\?\\" + name)


def run_file_io_path(path: Path) -> Path:
    """Keep normal file identities in previews when no long address is needed."""
    if os.name == "nt" and len(str(path).encode("utf-16-le", "surrogatepass")) >= 260 * 2:
        return run_io_path(path)
    return path


def _new_private_stage(output_root: Path, run_id: str) -> Path:
    stage = run_io_path(output_root / f".diffeoforge-preparing-{run_id}-{uuid4().hex}")
    stage.mkdir(exist_ok=False)
    return stage


def _safe_cleanup_temporary_run(temp_directory: Path, output_root: Path) -> None:
    stage = run_io_path(temp_directory)
    resolved_temp = stage.resolve()
    resolved_root = run_io_path(output_root.resolve())
    is_child = resolved_temp.parent == resolved_root
    has_prefix = resolved_temp.name.startswith(".diffeoforge-preparing-")
    if stage == resolved_temp and is_child and has_prefix and resolved_temp.exists():
        shutil.rmtree(resolved_temp)


def publish_directory_exclusive(source: Path, destination: Path) -> None:
    """Atomically publish one directory without replacing an appearing destination."""

    if os.name == "nt":
        # A recently closed handle may briefly prevent a directory rename.
        # Keep Windows' no-replace semantics on every attempt, including races.
        delays = iter((0.01, 0.02, 0.04))
        while True:
            try:
                os.rename(source, destination)
                return
            except (FileExistsError, PermissionError) as error:
                if isinstance(error, PermissionError) and not destination.exists():
                    delay = next(delays, None)
                    if delay is None or getattr(error, "winerror", None) not in {5, 32, 33}:
                        raise
                    time.sleep(delay)
                    continue
                raise ConfigurationError(
                    f"Run directory appeared before atomic publication: {destination}"
                ) from error

    if sys.platform.startswith("linux"):
        renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
        if renameat2 is None:
            raise ConfigurationError(
                "Atomic no-replace directory publication is unavailable on this Linux host"
            )
        renameat2.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        renameat2.restype = ctypes.c_int
        if renameat2(-100, os.fsencode(source), -100, os.fsencode(destination), 1) == 0:
            return
        error_number = ctypes.get_errno()
        if error_number in {errno.EEXIST, errno.ENOTEMPTY}:
            raise ConfigurationError(
                f"Run directory appeared before atomic publication: {destination}"
            )
        raise OSError(error_number, os.strerror(error_number), str(destination))

    if destination.exists():
        raise ConfigurationError(
            f"Run directory appeared before atomic publication: {destination}"
        )
    os.rename(source, destination)


def _assert_staged_run_matches_plan(
    plan: Mapping[str, Any],
    *,
    source_config: Path,
    output_root: Path,
    final_directory: Path,
    manifest: Mapping[str, Any],
    temp_directory: Path,
) -> None:
    """Require every plan-bound preparation value to match private staging."""

    actual_protected = list(manifest["protected_artifacts"])
    expected_protected = [
        {
            "path": str(item["path"]),
            "bytes": int(item["bytes"]),
            "sha256": str(item["sha256"]),
        }
        for item in plan["protected_files"]
    ]
    comparisons = {
        "run_id": manifest["run_id"] == plan["run"]["run_id"],
        "output_root": str(output_root) == plan["run"]["output_root"],
        "destination": str(final_directory) == plan["run"]["destination"],
        "source_config_path": str(source_config) == plan["source_config"]["path"],
        "source_config_sha256": (
            manifest["source_config"]["sha256"] == plan["source_config"]["sha256"]
        ),
        "backend": manifest["backend"] == plan["backend"],
        "effective_config": manifest["effective_config"] == plan["effective_config"],
        "input_count": manifest["input_count"] == plan["input_count"],
        "inputs": manifest["inputs"] == plan["inputs"],
        "protected_files": actual_protected == expected_protected,
        "protected_file_count": len(actual_protected) == plan["protected_file_count"],
        "total_protected_bytes": (
            sum(int(item["bytes"]) for item in actual_protected)
            == plan["total_protected_bytes"]
        ),
        "command_preview": manifest["command_preview"] == plan["command_preview"],
        "directories": all(
            (temp_directory / Path(str(relative))).is_dir()
            for relative in plan["directories"]
        ),
    }
    for label, matches in comparisons.items():
        if not matches:
            raise ConfigurationError(
                "Privately staged run does not exactly match the approved reference "
                f"preparation plan at {label}"
            )

    for item in plan["protected_files"]:
        if item["kind"] != "generated":
            continue
        actual = temp_directory / Path(str(item["path"]))
        if actual.read_bytes() != str(item["content_utf8"]).encode("utf-8"):
            raise ConfigurationError(
                "Privately staged generated bytes do not match the approved reference "
                f"preparation plan: {item['path']}"
            )


def _prepare_run(
    config_path: Path | str,
    *,
    run_id: str | None = None,
    output_directory: Path | str | None = None,
    expected_plan: Mapping[str, Any] | None = None,
    before_publish: Callable[[Path, Mapping[str, Any]], None] | None = None,
    preflight: PreflightResult | None = None,
    desktop_preview: bool = False,
) -> Path:
    """Create a complete run directory atomically and never overwrite a run."""

    source_config = Path(config_path).expanduser().resolve()
    from diffeoforge.reference_checkpoint_schedule import new_run_config

    reviewed_config = load_config(source_config)
    config = new_run_config(reviewed_config)
    validate_reference_config(config)
    summary = validate_input_paths(config, source_config)
    from diffeoforge.reference_gradient_search import bind_joint_search
    from diffeoforge.reference_production import default_stop
    from diffeoforge.reference_surface_blocks import bind_surface_blocks
    from diffeoforge.report import validate_preprocessing_inputs, validate_structural_inputs

    default_stop(config, len(summary.subjects))
    bind_joint_search(config)
    if preflight is None:
        template_metadata, subject_metadata = inspect_inputs(summary)
    else:
        if (preflight.config_path != source_config or preflight.config != reviewed_config
                or preflight.inputs != summary
                or len(preflight.subjects) != len(summary.subjects)):
            raise ConfigurationError(
                "Preparation preflight differs from the current inputs/config."
            )
        # Use the actual geometry inventory for the manifest, even when the
        # supplied preflight correctly identifies the same files by digest.
        refreshed = []
        for path, metadata in zip(
            (summary.template, *summary.subjects),
            (preflight.template, *preflight.subjects), strict=True,
        ):
            current = inspect_vtk(path)
            if (Path(metadata.path).resolve() != path.resolve()
                    or metadata.bytes != path.stat().st_size
                    or metadata.sha256 != current.sha256):
                raise ConfigurationError(f"Mesh changed since preparation preflight: {path}")
            refreshed.append(current)
        template_metadata, subject_metadata = refreshed[0], tuple(refreshed[1:])
    validate_structural_inputs(template_metadata, subject_metadata)
    bind_surface_blocks(config, template_metadata, subject_metadata)

    from diffeoforge.reference_atlas_handoff import (
        direct_joint_source_path,
        direct_joint_start_enabled,
        initialization,
        learned_seed,
        staged_direct_joint_source,
        verify_learned_seed,
        verify_prepared_learned_seed,
    )

    handoff = initialization(config)
    seed = learned_seed(config)
    basis = seed or handoff
    direct_joint = direct_joint_start_enabled(handoff)
    if handoff and (
        handoff.get("early_review_approved", False)
        or handoff["completed_initialization_indices"]
        or "initial_fit_screen_binding" in handoff
        or "early_review_binding" in handoff
        or "early_review_choice_binding" in handoff
    ):
        raise ConfigurationError("A new atlas cannot reuse resume-only phase or review state.")
    if handoff and {
        path.name: metadata.sha256
        for path, metadata in zip(summary.subjects, subject_metadata, strict=True)
    } != handoff["subject_sha256"]:
        raise ConfigurationError("Fixed-basis full-cohort geometry changed.")
    validate_preprocessing_inputs(source_config, reviewed_config, summary)

    output_root = (
        Path(output_directory).expanduser().resolve()
        if output_directory is not None
        else resolve_output_directory(config, source_config)
    )
    resolved_run_id = normalize_run_id(run_id or default_run_id(config))
    final_directory = output_root / resolved_run_id
    if expected_plan is not None:
        if str(expected_plan["run"]["run_id"]) != resolved_run_id:
            raise ConfigurationError("Approved plan run_id differs from preparation run_id")
        if Path(str(expected_plan["run"]["output_root"])).resolve() != output_root:
            raise ConfigurationError("Approved plan output root differs from preparation output")
        if Path(str(expected_plan["run"]["destination"])).resolve() != final_directory:
            raise ConfigurationError(
                "Approved plan destination differs from preparation destination"
            )
    if final_directory.exists():
        raise ConfigurationError(f"Run directory already exists: {final_directory}")
    output_root.mkdir(parents=True, exist_ok=True)

    temp_directory = _new_private_stage(output_root, resolved_run_id)
    try:
        input_template_directory = temp_directory / "input" / "template"
        input_subject_directory = temp_directory / "input" / "subjects"
        input_control_points_directory = temp_directory / "input" / "control-points"
        config_directory = temp_directory / "config"
        engine_directory = temp_directory / "engine"
        output_path = temp_directory / "output"
        logs_directory = temp_directory / "logs"
        for directory in (
            input_template_directory,
            input_subject_directory,
            config_directory,
            engine_directory,
            output_path,
            logs_directory,
        ):
            directory.mkdir(parents=True, exist_ok=False)
        if summary.initial_control_points is not None:
            input_control_points_directory.mkdir(parents=True, exist_ok=False)
        if summary.initial_momenta is not None:
            (temp_directory / "input" / "momenta").mkdir(parents=True, exist_ok=False)

        staged_template_relative = Path("input") / "template" / summary.template.name
        staged_template = temp_directory / staged_template_relative
        _copy_and_verify(
            summary.template, staged_template,
            basis["template_sha256"] if basis else template_metadata.sha256,
        )

        staged_subject_relatives: list[Path] = []
        input_records = [
            reference_input_record(
                "template",
                summary.template,
                staged_template_relative,
                template_metadata,
            )
        ]
        for source, metadata in zip(summary.subjects, subject_metadata, strict=True):
            staged_relative = Path("input") / "subjects" / source.name
            _copy_and_verify(source, temp_directory / staged_relative, metadata.sha256)
            staged_subject_relatives.append(staged_relative)
            input_records.append(
                reference_input_record("subject", source, staged_relative, metadata)
            )

        staged_control_points_relative: Path | None = None
        staged_control_points: Path | None = None
        if summary.initial_control_points is not None:
            staged_control_points_relative = (
                Path("input") / "control-points" / summary.initial_control_points.name
            )
            staged_control_points = temp_directory / staged_control_points_relative
            _copy_and_verify(
                summary.initial_control_points,
                staged_control_points,
                (basis["control_points_sha256"] if basis
                 else sha256_file(summary.initial_control_points)),
            )

        staged_momenta_relative: Path | None = None
        staged_momenta: Path | None = None
        if summary.initial_momenta is not None:
            staged_momenta_relative = Path("input") / "momenta" / summary.initial_momenta.name
            staged_momenta = temp_directory / staged_momenta_relative
            _copy_and_verify(
                summary.initial_momenta,
                staged_momenta,
                (seed["initial_momenta_sha256"] if seed
                 else sha256_file(summary.initial_momenta)),
            )

        from diffeoforge.regional_fit import assets as regional_assets

        regional_paths = []
        for source, staged, digest in regional_assets(config, require_fit_quality=True):
            target = temp_directory / staged
            target.parent.mkdir(parents=True, exist_ok=True)
            _copy_and_verify(source, target, digest)
            regional_paths.append(target)
        source_config_copy = config_directory / "source-config.yaml"
        direct_source_copy = None
        if direct_joint:
            receipt = handoff["direct_joint_start"]
            direct_source_copy = temp_directory / staged_direct_joint_source(receipt)
            _copy_and_verify(
                direct_joint_source_path(source_config, receipt),
                direct_source_copy,
                receipt["source_config_sha256"],
            )
        shutil.copy2(source_config, source_config_copy)
        if basis and load_config(source_config_copy) != reviewed_config:
            raise ConfigurationError("Atlas start configuration changed during preparation.")
        # Install only at preparation time, after verifying the reviewed source.
        # CLI, pre-approved plans and previously sealed runs keep their assets.
        if desktop_preview:
            from diffeoforge.pilot_preview_configuration import mark_atlas

            mark_atlas(config)
            validate_reference_config(config)
        effective = effective_reference_config(
            config,
            summary.input_directory,
            summary.template,
            output_root,
            summary.initial_control_points,
            summary.initial_momenta,
        )
        effective_config_path = config_directory / "effective-config.yaml"
        with effective_config_path.open("x", encoding="utf-8", newline="\n") as handle:
            yaml.safe_dump(effective, handle, sort_keys=False, allow_unicode=True)

        # A successor reads the absolute control/momenta paths in the effective
        # manifest. The optimizer must hash the same model on the first launch.
        engine_files = generate_engine_files(
            effective if "production_profile" in config["runtime"] else config,
            engine_directory,
            Path("..") / staged_template_relative,
            [Path("..") / path for path in staged_subject_relatives],
            (
                None
                if staged_control_points_relative is None
                else Path("..") / staged_control_points_relative
            ),
            None if staged_momenta_relative is None else Path("..") / staged_momenta_relative,
            run_id=resolved_run_id,
        )

        protected_paths = [
            source_config_copy,
            effective_config_path,
            staged_template,
            *(temp_directory / path for path in staged_subject_relatives),
            *(() if staged_control_points is None else (staged_control_points,)),
            *(() if staged_momenta is None else (staged_momenta,)),
            *engine_files,
            *regional_paths,
            *(() if direct_source_copy is None else (direct_source_copy,)),
        ]
        command_preview = build_command(config, final_directory)
        manifest = {
            "manifest_version": RUN_MANIFEST_VERSION,
            "run_id": resolved_run_id,
            "created_at": utc_now(),
            "project": {"name": str(config["project"]["name"])},
            "source_config": {
                "path": str(source_config),
                "sha256": sha256_file(source_config_copy),
            },
            "backend": {
                "id": BACKEND_ID,
                "contract_version": BACKEND_CONTRACT_VERSION,
                "engine_constants": ENGINE_CONSTANTS,
            },
            "effective_config": effective,
            "input_count": {
                "templates": 1,
                "subjects": len(summary.subjects),
            },
            "inputs": input_records,
            "protected_artifacts": [
                _artifact_record(temp_directory, path) for path in protected_paths
            ],
            "command_preview": command_preview.as_manifest(),
            "preparation_environment": preparation_environment(),
            "immutability_contract": {
                "manifest": "write-once with SHA-256 sidecar",
                "protected_artifacts": "verified before execution",
                "events": "append-only JSON Lines",
                "output": "must be empty before first execution",
                "run_directory": "never overwritten or reused",
            },
        }
        if "numerical_profile" in config["runtime"]:
            from diffeoforge.reference_numerical_profile import CONTRACT, contract, verify_contract

            asset = temp_directory / CONTRACT
            artifacts = manifest["protected_artifacts"]
            asset.write_bytes(contract(config, artifacts))
            artifacts.append(_artifact_record(temp_directory, asset))
            verify_contract(temp_directory, manifest)
        _validate_manifest_schema(manifest)
        if expected_plan is not None:
            _assert_staged_run_matches_plan(
                expected_plan,
                source_config=source_config,
                output_root=output_root,
                final_directory=final_directory,
                manifest=manifest,
                temp_directory=temp_directory,
            )
        manifest_path = temp_directory / "manifest.json"
        _write_json_exclusive(manifest_path, manifest)
        _write_text_exclusive(
            temp_directory / "manifest.sha256",
            f"{sha256_file(manifest_path)}  manifest.json\n",
        )
        _append_event(
            temp_directory / "events.jsonl",
            {"event": "prepared", "run_id": resolved_run_id},
        )

        if before_publish is not None:
            before_publish(temp_directory, manifest)
        if seed:
            if sha256_file(source_config) != manifest["source_config"]["sha256"]:
                raise ConfigurationError("Atlas start configuration changed during preparation.")
            verify_learned_seed(
                seed, summary.template, summary.initial_control_points, summary.initial_momenta
            )
            verify_learned_seed(seed, staged_template, staged_control_points, staged_momenta)
            verify_prepared_learned_seed(temp_directory, manifest)
        publish_directory_exclusive(temp_directory, final_directory)
    except Exception:
        _safe_cleanup_temporary_run(temp_directory, output_root)
        raise
    return final_directory


def prepare_run(
    config_path: Path | str,
    *,
    run_id: str | None = None,
    output_directory: Path | str | None = None,
    preflight: PreflightResult | None = None,
    desktop_preview: bool = False,
) -> Path:
    """Create a complete run directory atomically and never overwrite a run."""

    return _prepare_run(
        config_path,
        run_id=run_id,
        output_directory=output_directory,
        preflight=preflight,
        desktop_preview=desktop_preview,
    )


def prepare_run_against_plan(
    config_path: Path | str,
    plan: Mapping[str, Any],
    *,
    before_publish: Callable[[Path, Mapping[str, Any]], None] | None = None,
) -> Path:
    """Atomically prepare only bytes matching one already validated exact plan."""

    if not isinstance(plan, Mapping):
        raise TypeError("plan must be a mapping")
    return _prepare_run(
        config_path,
        run_id=str(plan["run"]["run_id"]),
        output_directory=str(plan["run"]["output_root"]),
        expected_plan=plan,
        before_publish=before_publish,
    )


def _read_manifest(run_directory: Path) -> Mapping[str, Any]:
    manifest_path = run_directory / "manifest.json"
    checksum_path = run_directory / "manifest.sha256"
    if not manifest_path.is_file() or not checksum_path.is_file():
        raise ConfigurationError(f"Run manifest or checksum is missing: {run_directory}")
    expected = checksum_path.read_text(encoding="utf-8").split()[0]
    actual = sha256_file(manifest_path)
    if expected != actual:
        raise ConfigurationError(
            f"Run manifest checksum mismatch; the prepared manifest changed: {manifest_path}"
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ConfigurationError(f"Run manifest is not valid JSON: {manifest_path}") from error
    if manifest.get("manifest_version") != RUN_MANIFEST_VERSION:
        raise ConfigurationError(
            f"Unsupported run manifest version: {manifest.get('manifest_version')}"
        )
    _validate_manifest_schema(manifest)
    return manifest


def _read_json_object(path: Path, label: str) -> Mapping[str, Any]:
    if not path.is_file():
        raise ConfigurationError(f"{label} is missing: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ConfigurationError(f"{label} is not valid JSON: {path}") from error
    if not isinstance(value, dict):
        raise ConfigurationError(f"{label} must contain a JSON object: {path}")
    validate_finite_numbers(value, label)
    return value


def _resolve_run_artifact(run_directory: Path, value: object, label: str) -> Path:
    relative = PurePosixPath(str(value))
    if relative.is_absolute() or ".." in relative.parts:
        raise ConfigurationError(f"{label} escapes the run directory: {relative}")
    candidate = run_directory.joinpath(*relative.parts).resolve()
    if not candidate.is_relative_to(run_directory):
        raise ConfigurationError(f"{label} escapes the run directory: {relative}")
    return candidate


def _prepared_surfaces(
    run_directory: Path,
    manifest: Mapping[str, Any],
) -> set[str]:
    """Resolve the surfaces used by a prepared backend, including regional patches."""
    from diffeoforge.regional_fit import declaration, surface_names

    surfaces = {row["staged_path"] for row in manifest["inputs"]}
    regional = declaration(manifest["effective_config"])
    if regional:
        # Verify the staged plan even when the working project has moved.
        plan = _resolve_run_artifact(run_directory, "input/regional/plan.json", "Regional plan")
        if not plan.is_file() or sha256_file(plan) != regional.get("sha256"):
            raise ConfigurationError("Protected artifact checksum mismatch: regional plan")
        try:
            names = surface_names(_read_json_object(plan, "Regional plan"))
        except (KeyError, TypeError) as error:
            raise ConfigurationError("Invalid staged regional surface declaration") from error
        surfaces.update(f"input/regional/{name}" for name in names)
    return surfaces


def _verify_protected_artifacts(
    run_directory: Path,
    manifest: Mapping[str, Any],
    *,
    verify_surfaces: bool = False,
    require_fit_quality: bool = False,
) -> None:
    # Metadata-only recovery reads the declared evidence without preparing a fit.
    surfaces = _prepared_surfaces(run_directory, manifest) if verify_surfaces else set()
    for artifact in manifest["protected_artifacts"]:
        candidate = _resolve_run_artifact(
            run_directory,
            artifact["path"],
            "Protected artifact",
        )
        if not candidate.is_file():
            raise ConfigurationError(f"Protected artifact is missing: {candidate}")
        if artifact["path"] in surfaces:
            # A matching hash can also describe an older preparation whose
            # validator checked only the declared polygon sizes.
            metadata = inspect_vtk(candidate, expected_sha256=artifact["sha256"])
            if require_fit_quality:
                from diffeoforge.report import validate_fit_surface

                role = "subject" if candidate.parent.name == "subjects" else candidate.parent.name
                validate_fit_surface(metadata, role)
            surfaces.remove(artifact["path"])
            continue
        actual = sha256_file(candidate)
        if actual != artifact["sha256"]:
            raise ConfigurationError(f"Protected artifact checksum mismatch: {candidate}")
    if surfaces:
        raise ConfigurationError(f"Staged input missing from protected artifacts: {min(surfaces)}")
    from diffeoforge.reference_numerical_profile import verify_contract

    verify_contract(run_directory, manifest, before_launch=verify_surfaces)
    if verify_surfaces:
        from diffeoforge.reference_production import verify_source

        verify_source(run_directory, manifest["effective_config"], exact=True)


def _verify_prepared_run_contents(
    run_path: Path,
    *,
    expected_run_id: str,
    require_fit_quality: bool = True,
) -> Mapping[str, Any]:
    manifest = _read_manifest(run_path)
    if manifest.get("run_id") != expected_run_id:
        raise ConfigurationError(
            "Run manifest does not match the expected run_id: "
            f"expected {expected_run_id!r}, observed {manifest.get('run_id')!r}"
        )
    _verify_protected_artifacts(
        run_path, manifest, verify_surfaces=True, require_fit_quality=require_fit_quality,
    )
    from diffeoforge.reference_atlas_handoff import (
        verify_prepared_cold_individual_start,
        verify_prepared_direct_joint_start,
        verify_prepared_learned_seed,
    )

    verify_prepared_learned_seed(run_path, manifest)
    verify_prepared_direct_joint_start(run_path, manifest)
    verify_prepared_cold_individual_start(run_path, manifest)
    origin = read_continuation_origin(run_path, manifest)
    if origin is not None:
        provenance = _load_resume_provenance(run_path)
        if not provenance:
            raise ConfigurationError("The changed atlas stopping rule has no resume provenance.")
        if "quality_continuation" in provenance or "tolerance_continuation" in provenance:
            if (provenance["source_manifest"]["sha256"] != origin["source_manifest_sha256"]
                    or provenance["checkpoint"]["sha256"] != origin["source_checkpoint_sha256"]):
                raise ConfigurationError("The stopping rule is bound to a different source atlas.")
        if "quality_continuation" in provenance:
            quality = QualityContinuation(**provenance["quality_continuation"])
            limit = atlas_iteration_limit(manifest["effective_config"])
            if origin["policy"] != quality.policy or limit != quality.maximum_iterations:
                raise ConfigurationError("The atlas differs from the requested quality stop.")
        elif "tolerance_continuation" in provenance:
            stage = ToleranceContinuation(**provenance["tolerance_continuation"])
            if (stage.stage_mode is not None and (
                origin["policy"] != stop_policy(stage.stage_mode)
                or origin["convergence_tolerance"] != stage.tolerance
                or atlas_iteration_limit(manifest["effective_config"]) != stage.maximum_iterations
            )):
                raise ConfigurationError("The atlas differs from the requested optimizer stage.")
    events = _read_events(run_path / "events.jsonl")
    if events[-1]["event"] != "prepared":
        raise ConfigurationError(
            f"Run is not awaiting its first execution; last event is {events[-1]['event']!r}."
        )
    output_directory = run_path / "output"
    if not output_directory.is_dir():
        raise ConfigurationError(f"Run output directory is missing: {output_directory}")
    if any(output_directory.iterdir()):
        raise ConfigurationError(
            f"Run output directory is not empty and will not be overwritten: {output_directory}"
        )
    for forbidden in (
        run_path / "result.json",
        run_path / "output-inventory.json",
        run_path / "logs" / "deformetrica.log",
        run_path / "logs" / "process-output.log",
    ):
        if forbidden.exists():
            raise ConfigurationError(f"Execution artifact already exists: {forbidden}")
    return manifest


def verify_prepared_run(run_directory: Path | str) -> Mapping[str, Any]:
    """Verify manifest, protected artifacts, lifecycle, and pristine output."""

    run_path = Path(run_directory).expanduser().resolve()
    return _verify_prepared_run_contents(run_path, expected_run_id=run_path.name)


def verify_prepared_run_against_plan(
    run_directory: Path | str,
    plan: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Read-only verify prepared bytes at any path against one exact plan."""

    if not isinstance(plan, Mapping):
        raise TypeError("plan must be a mapping")
    run_path = Path(run_directory).expanduser().resolve()
    run_id = str(plan["run"]["run_id"])
    manifest = _verify_prepared_run_contents(
        run_path, expected_run_id=run_id, require_fit_quality=False,
    )
    _assert_staged_run_matches_plan(
        plan,
        source_config=Path(str(plan["source_config"]["path"])).resolve(),
        output_root=Path(str(plan["run"]["output_root"])).resolve(),
        final_directory=Path(str(plan["run"]["destination"])).resolve(),
        manifest=manifest,
        temp_directory=run_path,
    )
    return manifest


def _probe_backend_environment(config: Mapping[str, Any]) -> Mapping[str, Any]:
    launcher = config["runtime"]["launcher"]
    runtime_device = str(config["runtime"]["device"])
    cpu_environment = (
        reference_process_environment(config) if runtime_device == "cpu" else {}
    )
    gpu_probe = None
    if runtime_device == "cuda" and launcher["type"] == "wsl":
        gpu_probe = probe_reference_gpu(launcher)
        if not gpu_probe.available:
            raise ConfigurationError(
                "The reviewed run requires Deformetrica KeOps GPU kernels, but "
                f"the executable kernel check failed: {gpu_probe.summary}"
            )
    packages = ("deformetrica", "torch", "pykeops", "numpy", "scipy")
    numerical_probe = ""
    if "numerical_profile" in config["runtime"]:
        from diffeoforge.reference_numerical_profile import PROBE

        numerical_probe = PROBE
    script = (
        "import importlib.metadata as m, json, os, platform, shutil, sys\n"
        "from pathlib import Path\n"
        f"names={packages!r}\n"
        f"runtime_device={runtime_device!r}\n"
        "versions={}\n"
        "for name in names:\n"
        "    try: versions[name]=m.version(name)\n"
        "    except m.PackageNotFoundError: versions[name]=None\n"
        "value={'python':sys.version.replace('\\n',' '),"
        "'python_executable':sys.executable,'platform':platform.platform(),"
        "'packages':versions,'acceleration':{'mode':runtime_device,"
        "'gpu_mode':'kernel' if runtime_device=='cuda' else 'none'}}\n"
        "value['cpu_model']=platform.processor() or 'unavailable'\n"
        "try:\n"
        "    cpu_lines=Path('/proc/cpuinfo').read_text().splitlines()\n"
        "    value['cpu_model']=next((line.split(':',1)[1].strip() for line in cpu_lines "
        "if line.startswith('model name')),value['cpu_model'])\n"
        "except (OSError,UnicodeError): pass\n"
        "value['probe_numerical_environment']={key:os.environ.get(key) for key in "
        f"{_NUMERICAL_ENVIRONMENT_KEYS!r}}}\n"
        "if runtime_device=='cuda':\n"
        "    import torch, pykeops\n"
        "    import pykeops.torch\n"
        "    available=bool(torch.cuda.is_available() and pykeops.gpu_available)\n"
        "    count=int(torch.cuda.device_count()) if available else 0\n"
        "    value['acceleration'].update({'available':available,'device_count':count,"
        "'device_name':torch.cuda.get_device_name(0) if count else None,"
        "'compute_capability':'.'.join(str(v) for v in "
        "torch.cuda.get_device_capability(0)) if count else None,"
        "'cuda_compiler':shutil.which('nvcc')})\n"
        f"{numerical_probe}"
        "print(json.dumps(value, sort_keys=True))\n"
    )

    container_identity: Mapping[str, Any] | None = None
    if launcher["type"] == "wsl":
        python_executable = str(PurePosixPath(launcher["executable"]).parent / "python")
        argv = [
            "wsl.exe",
            "-d",
            launcher["distribution"],
            "--",
            *(
                (
                    "env",
                    "-u",
                    "USE_CUDA",
                    "CUDA_VISIBLE_DEVICES=0",
                    "CC=/usr/bin/gcc-12",
                    "CXX=/usr/bin/g++-12",
                    "CUDAHOSTCXX=/usr/bin/g++-12",
                )
                if runtime_device == "cuda"
                else ("env", *(f"{key}={value}" for key, value in cpu_environment.items()))
            ),
            python_executable,
            "-c",
            script,
        ]
    elif launcher["type"] == "container":
        engine = launcher["engine"]
        image = launcher["image"]
        inspected = subprocess.run(
            [engine, "image", "inspect", image],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            **hidden_windows_process_kwargs(),
        )
        if inspected.returncode != 0:
            raise ConfigurationError(
                "Could not inspect the Deformetrica container image before execution: "
                f"{inspected.stderr.strip() or inspected.stdout.strip()}"
            )
        try:
            images = json.loads(inspected.stdout)
            image_data = images[0]
            container_identity = {
                "engine": engine,
                "configured_image": image,
                "image_id": image_data["Id"],
                "repo_digests": image_data.get("RepoDigests") or [],
            }
        except (IndexError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise ConfigurationError(
                "Container image inspection did not return the expected JSON."
            ) from error
        argv = [
            engine,
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--tmpfs=/tmp:rw,exec,nosuid,size=256m",
            "--entrypoint",
            "python",
            *(arg for key, value in cpu_environment.items() for arg in ("--env", f"{key}={value}")),
            image,
            "-c",
            script,
        ]
    else:
        executable = Path(launcher["executable"])
        candidate = executable.parent / ("python.exe" if os.name == "nt" else "python")
        if not executable.is_absolute() or not candidate.is_file():
            return {
                "probe_status": "not_available",
                "reason": "Native executable is PATH-resolved or has no adjacent Python.",
            }
        argv = [str(candidate), "-c", script]

    completed = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
        **({"env": {**os.environ, **cpu_environment}} if cpu_environment else {}),
        **hidden_windows_process_kwargs(),
    )
    if completed.returncode != 0:
        raise ConfigurationError(
            "Could not probe the Deformetrica environment before execution: "
            f"{completed.stderr.strip() or completed.stdout.strip()}"
        )
    try:
        value = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ConfigurationError(
            "Deformetrica environment probe did not return valid JSON."
        ) from error
    if value.get("packages", {}).get("deformetrica") != REFERENCE_DEFORMETRICA_VERSION:
        raise ConfigurationError(
            f"Reference execution requires Deformetrica {REFERENCE_DEFORMETRICA_VERSION}, got "
            f"{value.get('packages', {}).get('deformetrica')!r}."
        )
    if runtime_device == "cuda":
        acceleration = value.get("acceleration", {})
        if not acceleration.get("available") or not acceleration.get("cuda_compiler"):
            raise ConfigurationError(
                "The reviewed run requires Deformetrica KeOps GPU kernels, but the "
                "execution environment did not verify GPU discovery and a CUDA compiler."
            )
        if gpu_probe is not None:
            acceleration.update(
                {
                    "kernel_smoke_verified": True,
                    "kernel_smoke_summary": gpu_probe.summary,
                    "host_c_compiler": gpu_probe.host_c_compiler,
                    "host_cpp_compiler": gpu_probe.host_cpp_compiler,
                }
            )
    if container_identity is not None:
        value["container"] = container_identity
    return {"probe_status": "verified", **value}


def _reject_mkl_debug_override(environment: Mapping[str, Any], *, context: str) -> None:
    if not isinstance(environment, Mapping):
        raise ConfigurationError(f"{context}: invalid CPU environment record.")
    if environment.get("MKL_DEBUG_CPU_TYPE") not in (None, ""):
        raise ConfigurationError(
            f"{context}: MKL_DEBUG_CPU_TYPE can change CPU results even with "
            "MKL_CBWR=COMPATIBLE. Unset it in the runtime and start a clean run. "
            "A checkpoint computed with this override cannot be reused."
        )


def _checked_launch_environment(
    config: Mapping[str, Any],
    command: CommandSpec,
    *,
    probe: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Check the native child or guest before atlas estimation or Shooting."""
    runtime = config["runtime"]
    environment = {**os.environ, **command.environment}
    if runtime["device"] != "cpu":
        return environment

    native = runtime["launcher"]["type"] == "native"
    if native:
        # Also covers a PATH launcher with no probe. Pass this exact snapshot to Popen.
        _reject_mkl_debug_override(environment, context="Native CPU launch")
    elif probe is None:
        # WSL and Docker need their own evidence. The host can have unrelated overrides.
        probe = _probe_backend_environment(config)
    if probe is not None:
        numerical = probe.get("probe_numerical_environment", {})
        _reject_mkl_debug_override(numerical, context="CPU runtime probe")
        if not native and "MKL_DEBUG_CPU_TYPE" not in numerical:
            raise ConfigurationError("CPU guest probe could not verify MKL_DEBUG_CPU_TYPE.")
    return environment


def _check_cpu_checkpoint_environment(record: Mapping[str, Any]) -> None:
    """A COMPATIBLE command does not exclude inherited overrides in the receipt."""
    command = record.get("command", {})
    backend = record.get("backend_environment", {})
    if not isinstance(command, Mapping) or not isinstance(backend, Mapping):
        raise ConfigurationError("Invalid checkpoint source execution record.")
    _reject_mkl_debug_override(command.get("environment", {}), context="Checkpoint command")
    # Historical records may predate the allowlisted environment fields.
    for key in ("probe_numerical_environment", "launch_numerical_environment"):
        _reject_mkl_debug_override(backend.get(key, {}), context="Checkpoint source")


def _require_current_cpu_command(
    config: Mapping[str, Any], command: Mapping[str, Any], *, context: str
) -> None:
    """Do not silently change the arithmetic of reviewed runs or checkpoints."""
    if config["runtime"]["device"] != "cpu":
        return
    _reject_mkl_debug_override(command.get("environment", {}), context=context)
    if command.get("environment", {}).get("MKL_CBWR") != REFERENCE_CPU_MKL_MODE:
        raise ConfigurationError(
            f"{context} does not record MKL_CBWR={REFERENCE_CPU_MKL_MODE}. "
            "The legacy CPU launch policy changed; prepare and review a fresh run "
            "with this version, or use the original software/environment for the "
            "old run. Existing results and checkpoints have not been changed."
        )


class _ConvergenceStream:
    """Pair lines within one source, then merge complete optimizer observations."""

    def __init__(self) -> None:
        self.pending: dict[str, tuple[int, str]] = {}
        self.seen: dict[int, tuple[str, tuple[float, float, float]]] = {}
        self.last_by_source: dict[str, int] = {}
        self.latest = -1
        self.late: dict[int, str] = {}

    def observe(self, source: str, line: str) -> tuple[str, ...] | None:
        """Return a new live pair, an empty tuple to suppress, or None for other text."""
        header = ITERATION_RE.search(line)
        metric = CONVERGENCE_RE.search(line)
        if metric is None and re.search(r"Log-likelihood\s*=", line):
            # A malformed measurement consumes its header, never a later orphan.
            self.pending.pop(source, None)
            return ()
        if header:
            text = line if metric is None else line[:metric.start()].rstrip() + "\n"
            self.pending[source] = (int(header[1]), text)
            if metric is None:
                return ()
            line = line[metric.start():]
        if metric is None:
            return None
        pending = self.pending.pop(source, None)
        if pending is None:
            return ()
        iteration, text = pending
        values = (float(metric[1]), float(metric[2]), float(metric[3]))
        previous_iteration = self.last_by_source.get(source, -1)
        self.last_by_source[source] = max(iteration, previous_iteration)
        if iteration in self.seen:
            previous, prior = self.seen[iteration]
            if prior != values:
                raise ConfigurationError(
                    f"Conflicting convergence measurements at iteration {iteration} "
                    f"(log-likelihood, attachment, regularity) from {previous} {prior} "
                    f"and {source} {values}."
                )
            return ()
        if iteration < previous_iteration:
            raise ConfigurationError(
                f"Convergence restarted at iteration {iteration} in {source}. "
                "Separate optimizer histories cannot be combined."
            )
        self.seen[iteration] = source, values
        if iteration < self.latest:
            # A delayed second source filled a gap. Do not rewind the live display.
            self.late[iteration] = text + line
            return ()
        self.latest = iteration
        return text, line

    def backfill(self, log_path: Path) -> None:
        """Insert late pairs into the derived history before terminal verification."""
        if not self.late:
            return
        pending = sorted(self.late, reverse=True)
        temporary = run_io_path(log_path.with_name(f".{log_path.name}.tmp-{uuid4().hex}"))
        try:
            with (
                log_path.open(encoding="utf-8") as original,
                temporary.open("x", encoding="utf-8", newline="\n") as merged,
            ):
                for line in original:
                    header = ITERATION_RE.search(line)
                    if header:
                        while pending and pending[-1] < int(header[1]):
                            merged.write(self.late[pending.pop()])
                    merged.write(line)
                merged.flush()
                os.fsync(merged.fileno())
            temporary.replace(log_path)
        finally:
            temporary.unlink(missing_ok=True)


def _convergence_rows(log_path: Path) -> list[list[float | int]]:
    stream = _ConvergenceStream()
    unnumbered = []
    with log_path.open("r", encoding="utf-8", errors="replace") as handle:
        if handle.readline() == _PAIRED_LOG_HEADER:
            # The adapter already paired these lines using actual source paths.
            for line in handle:
                stream.observe("paired log", line)
            return [[i, *values] for i, (_, values) in stream.seen.items()]
        handle.seek(0)
        for line in handle:
            # Older merged logs distinguish native file lines only by timestamp.
            source = "native log" if _NATIVE_TIMESTAMP.match(line) else "process output"
            stream.observe(source, line)
            if not stream.seen and not stream.pending and (match := CONVERGENCE_RE.search(line)):
                unnumbered.append([len(unnumbered), *map(float, match.groups())])
    if not stream.seen and not stream.pending:
        # Preserve recovery of legacy logs containing no iteration markers at all.
        return unnumbered
    return [[i, *stream.seen[i][1]] for i in sorted(stream.seen)]


def parse_convergence(log_path: Path, csv_path: Path) -> int:
    rows = _convergence_rows(log_path)
    if csv_path.exists() or csv_path.is_symlink():
        raise FileExistsError(f"Convergence artifact already exists: {csv_path}")
    temporary = run_io_path(csv_path.with_name(f".{csv_path.name}.tmp-{uuid4().hex}"))
    try:
        with temporary.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["iteration", "log_likelihood", "attachment", "regularity"])
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        if csv_path.exists() or csv_path.is_symlink():
            raise FileExistsError(f"Convergence artifact already exists: {csv_path}")
        temporary.rename(csv_path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    return len(rows)


@dataclass(frozen=True)
class ConvergenceRow:
    """One complete objective observation, in recorded iteration order."""

    iteration: int
    log_likelihood: float
    attachment: float
    regularity: float


def _load_convergence(csv_path: Path) -> tuple[ConvergenceRow, ...]:
    if not csv_path.is_file():
        return ()
    rows = []
    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            if next(reader) != ["iteration", "log_likelihood", "attachment", "regularity"]:
                raise ValueError("unexpected header")
            for index, likelihood, attachment, regularity in reader:
                iteration = int(index)
                terms = (float(likelihood), float(attachment), float(regularity))
                if iteration < 0 or not all(map(math.isfinite, terms)):
                    raise ValueError("negative iteration or non-finite objective")
                if rows and iteration <= rows[-1].iteration:
                    raise ValueError("iterations are not strictly increasing")
                rows.append(ConvergenceRow(iteration, *terms))
    except (OSError, csv.Error, ValueError, StopIteration) as error:
        raise ConfigurationError(
            f"Invalid convergence CSV at {csv_path}: {error}"
        ) from error
    return tuple(rows)


def _compare_convergence(
    log_path: Path, rows: tuple[ConvergenceRow, ...], *, legacy: bool = False
) -> bool:
    """Replay the same source-aware parser used to write the terminal CSV."""
    expected = _convergence_rows(log_path)
    if legacy and rows and not expected:
        # Some old logs retain only stop messages. A paired or truncated objective
        # log must never enter this compatibility path.
        with log_path.open(encoding="utf-8", errors="replace") as handle:
            if not any(
                line == _PAIRED_LOG_HEADER or ITERATION_RE.search(line) or "Log-likelihood" in line
                for line in handle
            ):
                return False
    if len(rows) != len(expected) or any(
        row != ConvergenceRow(*values) for row, values in zip(rows, expected, strict=True)
    ):
        raise ConfigurationError(
            "The convergence CSV differs from the retained Deformetrica log. "
            "Preserve the logged objective history and check the original files."
        )
    return True


def _verify_existing_convergence(log_path: Path, csv_path: Path) -> int:
    if any(path.is_symlink() or not path.is_file() for path in (csv_path, log_path)):
        raise ConfigurationError("Convergence evidence must consist of regular files.")
    rows = _load_convergence(csv_path)
    _compare_convergence(log_path, rows)
    return len(rows)


def _convergence_hashes(run: Path) -> dict[str, str]:
    hashes = {}
    if (run / "logs").is_symlink():
        raise ConfigurationError("The convergence log directory must not be symbolic.")
    for name in ("logs/convergence.csv", "logs/deformetrica.log", "logs/process-output.log"):
        path = run / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ConfigurationError(f"Convergence evidence is not a regular file: {name}")
        if path.is_file():
            hashes[name] = sha256_file(path)
    return hashes


def terminal_convergence_hashes(result: Mapping[str, Any]) -> Mapping[str, str] | None:
    """Return the versioned bindings or None for a result predating them."""
    if result.get("result_version", "0.1") == "0.1" and "convergence_sha256" not in result:
        return None
    schema = files("diffeoforge.schema").joinpath("run-result-v0.2.json")
    validator = Draft202012Validator(json.loads(schema.read_text(encoding="utf-8")))
    error = next(validator.iter_errors(result), None)
    if error is not None:
        raise ConfigurationError(
            f"Invalid terminal convergence evidence in result.json: {error.message}"
        )
    return result["convergence_sha256"]


def verified_terminal_convergence(
    run: Path, result: Mapping[str, Any], *, strict_legacy: bool = False
) -> tuple[tuple[ConvergenceRow, ...], dict[str, str], tuple[str, ...]]:
    """Check terminal bytes and replay the log without upgrading legacy evidence."""
    recorded = terminal_convergence_hashes(result)
    hashes = _convergence_hashes(run)
    if recorded is not None and hashes != recorded:
        changed = sorted(name for name in hashes.keys() | recorded.keys()
                         if hashes.get(name) != recorded.get(name))
        raise ConfigurationError(
            "Convergence evidence differs from the retained SHA-256 hashes in result.json: "
            + ", ".join(changed)
        )
    rows = _load_convergence(run / "logs/convergence.csv")
    if result.get("convergence_rows") != len(rows):
        raise ConfigurationError("Convergence row count differs from result.json.")
    log = run / "logs/deformetrica.log"
    matched = False
    if log.is_file():
        if "logs/convergence.csv" not in hashes:
            raise ConfigurationError("The convergence CSV is missing for the retained log.")
        matched = _compare_convergence(log, rows, legacy=recorded is None and not strict_legacy)
    elif strict_legacy and "logs/convergence.csv" in hashes:
        raise ConfigurationError("The convergence CSV has no retained Deformetrica log.")
    if _convergence_hashes(run) != hashes:
        raise ConfigurationError("Convergence evidence changed during verification.")
    limitations = ()
    if recorded is None:
        detail = (
            "The CSV agrees with the retained log."
            if matched else "The retained log cannot independently confirm the CSV values."
        )
        limitations = (f"Legacy result without terminal convergence hashes. {detail}",)
    return rows, hashes, limitations


def _recover_convergence(log_path: Path, csv_path: Path) -> int:
    if log_path.is_symlink() or log_path.parent.is_symlink():
        raise ConfigurationError("Recovery requires a regular convergence log.")
    if not log_path.is_file():
        if csv_path.exists() or csv_path.is_symlink():
            raise ConfigurationError(
                "A partial convergence CSV exists without its Deformetrica log; "
                f"recovery will not reuse it: {csv_path}"
            )
        return 0
    if not csv_path.exists() and not csv_path.is_symlink():
        return parse_convergence(log_path, csv_path)
    if csv_path.is_symlink() or not csv_path.is_file():
        raise ConfigurationError(
            f"Partial convergence artifact is not a regular file: {csv_path}"
        )
    return _verify_existing_convergence(log_path, csv_path)


def _collect_stable_output_records(run_directory: Path) -> list[dict[str, object]]:
    output_directory = run_io_path(run_directory / "output")
    observed = sorted(output_directory.rglob("*"))
    symbolic = next((path for path in observed if path.is_symlink()), None)
    if symbolic is not None:
        raise ConfigurationError(
            f"Run output contains a symbolic link and cannot be inventoried: {symbolic}"
        )
    files = [path for path in observed if path.is_file()]
    records: list[dict[str, object]] = []
    for path in files:
        before = path.stat()
        digest = sha256_file(path)
        after = path.stat()
        if (
            before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            raise ConfigurationError(
                "Run output changed while its terminal inventory was being created. "
                f"Confirm the backend process is stopped before recovery: {path}"
            )
        records.append(
            {
                "path": path.relative_to(output_directory).as_posix(),
                "bytes": after.st_size,
                "sha256": digest,
            }
        )
    final_observed = sorted(output_directory.rglob("*"))
    if observed != final_observed:
        raise ConfigurationError(
            "Run output file membership changed while its terminal inventory was being "
            "created. Confirm the backend process is stopped before recovery."
        )
    return records


def _output_summary(
    inventory_path: Path,
    records: list[dict[str, object]],
) -> Mapping[str, Any]:
    return {
        "file_count": len(records),
        "total_bytes": sum(int(record["bytes"]) for record in records),
        "inventory_path": "output-inventory.json",
        "inventory_sha256": sha256_file(inventory_path),
    }


def _inventory_outputs(run_directory: Path) -> Mapping[str, Any]:
    records = _collect_stable_output_records(run_directory)
    inventory_path = run_directory / "output-inventory.json"
    _write_json_atomic_exclusive(
        inventory_path,
        {
            "inventory_version": "0.1",
            "created_at": utc_now(),
            "files": records,
        },
    )
    return _output_summary(inventory_path, records)


def _verify_existing_output_inventory(run_directory: Path) -> Mapping[str, Any]:
    inventory_path = run_directory / "output-inventory.json"
    inventory = _read_json_object(inventory_path, "Partial terminal output inventory")
    if inventory.get("inventory_version") != "0.1" or not isinstance(
        inventory.get("files"), list
    ):
        raise ConfigurationError(
            f"Partial terminal output inventory has an unsupported structure: {inventory_path}"
        )
    current_records = _collect_stable_output_records(run_directory)
    if inventory["files"] != current_records:
        raise ConfigurationError(
            "Retained outputs differ from the existing partial terminal inventory; "
            "recovery stopped without replacing either artifact."
        )
    return _output_summary(inventory_path, current_records)


def _verify_orphan_terminal_result(
    run_directory: Path,
    manifest: Mapping[str, Any],
    started_event: Mapping[str, Any],
    output_summary: Mapping[str, Any],
) -> Mapping[str, Any]:
    result_path = run_directory / "result.json"
    result = _read_json_object(result_path, "Partial terminal result")
    status = result.get("status")
    if (
        result.get("result_version") not in {"0.1", "0.2"}
        or result.get("run_id") != manifest["run_id"]
        or status not in {"completed", "failed", "interrupted"}
        or result.get("started_at") != started_event.get("timestamp")
        or result.get("command") != started_event.get("command")
        or result.get("backend_environment") != started_event.get("backend_environment")
        or result.get("outputs") != output_summary
        or result.get("checkpoint") != _checkpoint_summary(run_directory)
    ):
        raise ConfigurationError(
            "Partial terminal result does not match the protected run, started event, "
            "current output inventory, or checkpoint."
        )
    verified_terminal_convergence(run_directory, result, strict_legacy=True)
    return_code = result.get("return_code")
    execution_error = result.get("execution_error")
    if status == "completed" and (return_code != 0 or execution_error is not None):
        raise ConfigurationError(
            "Partial completed result has inconsistent return-code or error evidence."
        )
    if status == "failed" and return_code == 0 and execution_error is None:
        raise ConfigurationError(
            "Partial failed result has no failure return-code or error evidence."
        )
    return result


def _active_checkpoint(run_directory: Path) -> Path:
    if (run_directory / "output" / GENERATIONS).is_dir():
        from diffeoforge.reference_atlas_handoff import initialization

        plan = initialization(_read_manifest(run_directory)["effective_config"])
        if plan:
            generation = select_generation(run_directory, plan)
            if generation is not None:
                return generation.checkpoint
    return run_directory / EXECUTION_CHECKPOINT_PATH


def _checkpoint_summary(run_directory: Path) -> Mapping[str, Any]:
    try:
        checkpoint_path = _active_checkpoint(run_directory)
    except ConfigurationError:
        # A failed run still needs a terminal record even if neither pair survived.
        return {"available": False, "path": EXECUTION_CHECKPOINT_PATH.as_posix()}
    summary: dict[str, Any] = {
        "available": checkpoint_path.is_file(),
        "path": checkpoint_path.relative_to(run_directory).as_posix(),
    }
    if checkpoint_path.is_file():
        summary.update(
            {
                "bytes": checkpoint_path.stat().st_size,
                "sha256": sha256_file(checkpoint_path),
            }
        )
    return summary


def _read_output_inventory(
    run_directory: Path,
    result: Mapping[str, Any],
) -> tuple[Path, Mapping[str, Any]]:
    outputs = result.get("outputs")
    if not isinstance(outputs, dict):
        raise ConfigurationError("Source result does not contain an outputs object.")
    inventory_path = _resolve_run_artifact(
        run_directory,
        outputs.get("inventory_path", "output-inventory.json"),
        "Output inventory",
    )
    if not inventory_path.is_file():
        raise ConfigurationError(f"Source output inventory is missing: {inventory_path}")
    expected_digest = outputs.get("inventory_sha256")
    if not isinstance(expected_digest, str) or sha256_file(inventory_path) != expected_digest:
        raise ConfigurationError(
            f"Source output inventory checksum does not match result.json: {inventory_path}"
        )
    inventory = _read_json_object(inventory_path, "Output inventory")
    if not isinstance(inventory.get("files"), list):
        raise ConfigurationError("Source output inventory does not contain a files array.")
    return inventory_path, inventory


def _load_resume_provenance(run_directory: Path) -> Mapping[str, Any] | None:
    provenance_path = run_directory / RESUME_PROVENANCE_PATH
    if not provenance_path.exists():
        return None
    provenance = _read_json_object(provenance_path, "Resume provenance")
    _validate_resume_schema(provenance)
    extension = provenance.get("iteration_extension")
    if extension is not None and extension["maximum_iterations"] != (
        extension["source_maximum_iterations"] + extension["additional_iterations"]
    ):
        raise ConfigurationError("Resume iteration extension has an inconsistent total limit.")
    checkpoint = provenance["checkpoint"]
    staged_path = _resolve_run_artifact(
        run_directory,
        checkpoint["staged_path"],
        "Protected resume checkpoint",
    )
    if not staged_path.is_file():
        raise ConfigurationError(f"Protected resume checkpoint is missing: {staged_path}")
    if staged_path.stat().st_size != checkpoint["bytes"]:
        raise ConfigurationError(f"Protected resume checkpoint size mismatch: {staged_path}")
    if sha256_file(staged_path) != checkpoint["sha256"]:
        raise ConfigurationError(f"Protected resume checkpoint checksum mismatch: {staged_path}")
    if provenance["semantics"]["trajectory_continuity"] == "optimizer_state_restored":
        from diffeoforge.reference_optimizer_state import has_optimizer_state

        if not has_optimizer_state(staged_path):
            raise ConfigurationError("The protected checkpoint lacks a gradient or step sizes.")
    if "tolerance_continuation" in provenance:
        from diffeoforge.reference_final_export_recovery import checkpoint_iteration

        continuation = ToleranceContinuation(**provenance["tolerance_continuation"])
        if (continuation.checkpoint_sha256 != checkpoint["sha256"]
                or continuation.checkpoint_iteration != checkpoint_iteration(staged_path)):
            raise ConfigurationError("Tolerance continuation is bound to a different checkpoint.")
    if "quality_continuation" in provenance:
        from diffeoforge.reference_final_export_recovery import checkpoint_iteration

        quality = QualityContinuation(**provenance["quality_continuation"])
        if (quality.checkpoint_sha256 != checkpoint["sha256"]
                or quality.checkpoint_iteration != checkpoint_iteration(staged_path)):
            raise ConfigurationError("Morphospace continuation is bound to a different checkpoint.")
    return provenance


class BackendShutdownUnverified(RuntimeError):
    """Leave the lifecycle open when Linux shutdown has not been confirmed."""


def _control_receipt(run: Path, token: str) -> Mapping[str, Any]:
    try:
        path = run / "logs/backend-control.json"
        if path.is_symlink() or path.parent.is_symlink():
            raise ConfigurationError("Backend shutdown receipt must not be symbolic")
        receipt = _read_json_object(path, "Backend shutdown")
        valid = (
            receipt.get("state") in {"stopped", "completed"}
            and receipt.get("session_empty") is True
            and receipt.get("token_sha256") == hashlib.sha256(token.encode("ascii")).hexdigest()
            and isinstance(receipt.get("boot_id"), str)
            and bool(receipt["boot_id"].strip())
            and isinstance(receipt.get("identity"), dict)
            and type(receipt["identity"].get("start_ticks")) is int
            and receipt["identity"]["start_ticks"] > 0
            and (receipt["state"] != "stopped" or receipt.get("command_received") is True)
        )
    except (OSError, ValueError, RuntimeError, TypeError) as error:
        raise BackendShutdownUnverified("Backend shutdown receipt could not be verified") from error
    if not valid:
        raise BackendShutdownUnverified("Backend did not confirm shutdown for this launch")
    return receipt


def _request_backend_stop(run: Path, token: str) -> None:
    control = run / "logs/backend-cancel.json"
    temporary = control.with_suffix(".tmp")
    temporary.write_text(json.dumps({"token": token, "operation": "cancel"}), encoding="utf-8")
    os.replace(temporary, control)


def _stop_supervised_backend(process, run: Path, token: str) -> None:
    try:
        _request_backend_stop(run, token)
        process.wait(timeout=30)
        _control_receipt(run, token)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BackendShutdownUnverified(
            "Backend shutdown was not confirmed within 30 seconds"
        ) from error


def _terminate_process(process: subprocess.Popen[str] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _log_reports_keyboard_interrupt(log_path: Path) -> bool:
    if not log_path.is_file():
        return False
    with log_path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - 65536))
        tail = handle.read().decode("utf-8", errors="replace")
    return any(line.strip() == "KeyboardInterrupt" for line in tail.splitlines())


def _backend_process_working_directory(
    config: Mapping[str, Any],
    command_working_directory: str,
) -> str | None:
    """Return the host cwd only when the backend process depends on it.

    WSL and container commands already select their working directory through
    ``wsl.exe --cd`` and the container ``--workdir`` option.  Supplying the same
    directory as the Windows child-process cwd is redundant and makes
    ``CreateProcess`` reject otherwise usable project paths once the immutable
    run hierarchy grows beyond the legacy Windows path limit.
    """

    launcher_type = config["runtime"]["launcher"]["type"]
    return command_working_directory if launcher_type == "native" else None


def execute_run(
    run_directory: Path | str,
    *,
    line_callback: Callable[[str], None] | None = None,
    activity_callback: Callable[[float, str | None, str | None], None] | None = None,
    resource_callback: Callable[[Mapping[str, object]], None] | None = None,
    cancel_requested: Callable[[], bool] | None = None,
) -> int:
    """Execute a prepared run exactly once and record append-only lifecycle evidence."""

    if line_callback is not None and not callable(line_callback):
        raise TypeError("line_callback must be callable or None")
    if activity_callback is not None and not callable(activity_callback):
        raise TypeError("activity_callback must be callable or None")
    if resource_callback is not None and not callable(resource_callback):
        raise TypeError("resource_callback must be callable or None")
    if cancel_requested is not None and not callable(cancel_requested):
        raise TypeError("cancel_requested must be callable or None")

    run_path = Path(run_directory).expanduser().resolve()
    with ExitStack() as stack:
        leases = [stack.enter_context(claim_run(run_path))]
        manifest = verify_prepared_run(run_path)
        resume = _load_resume_provenance(run_path)
        if resume is not None:
            # Sibling successors can share a checkpoint. Only one may run
            # against that source at a time. A detached copy stays portable.
            source = run_path.parent / normalize_run_id(resume["source_run"]["run_id"])
            manifest_path = source / "manifest.json"
            if (source.is_dir() and not source.is_symlink() and manifest_path.is_file()
                    and sha256_file(manifest_path) == resume["source_manifest"]["sha256"]):
                leases.append(stack.enter_context(claim_run(source)))
                # Previously prepared successors can still have an attached source receipt.
                result = source / "result.json"
                if (manifest["effective_config"]["runtime"]["device"] == "cpu"
                        and result.is_file() and not result.is_symlink()
                        and sha256_file(result) == resume["source_result"]["sha256"]):
                    _check_cpu_checkpoint_environment(_read_json_object(result, "Source result"))
        return _execute_owned(
            run_path, manifest, resume, leases,
            line_callback=line_callback,
            activity_callback=activity_callback,
            resource_callback=resource_callback,
            cancel_requested=cancel_requested,
        )


def _execute_owned(
    run_path: Path,
    manifest: Mapping[str, Any],
    resume_provenance: Mapping[str, Any] | None,
    leases: list[int],
    *,
    line_callback: Callable[[str], None] | None,
    activity_callback: Callable[[float, str | None, str | None], None] | None,
    resource_callback: Callable[[Mapping[str, object]], None] | None,
    cancel_requested: Callable[[], bool] | None,
) -> int:
    config = manifest["effective_config"]
    _require_current_cpu_command(config, manifest["command_preview"], context="Prepared run")
    ensure_launcher_available(config)
    environment_probe = _probe_backend_environment(config)
    if "numerical_profile" in config["runtime"]:
        from diffeoforge.reference_numerical_profile import verify_backend

        verify_backend(environment_probe)
    if resume_provenance is not None and "iteration_extension" in resume_provenance:
        if config["optimization"]["max_iterations"] != (
            resume_provenance["iteration_extension"]["maximum_iterations"]
        ):
            raise ConfigurationError("Prepared budget differs from protected extension provenance.")
    if resume_provenance is not None and "tolerance_continuation" in resume_provenance:
        continuation = resume_provenance["tolerance_continuation"]
        optimization = config["optimization"]
        if (optimization["max_iterations"] != continuation["maximum_iterations"]
                or optimization["convergence_tolerance"] != continuation["tolerance"]
                or optimization["method"] != "gradient_ascent"
                or config["project"].get("atlas_stop", {}).get("mode") == "morphospace_stability"):
            raise ConfigurationError("Prepared optimizer differs from the tolerance continuation.")
    command = build_command(config, run_path)
    environment = _checked_launch_environment(config, command, probe=environment_probe)
    if (config["runtime"]["device"] == "cpu"
            and environment_probe.get("probe_status") == "not_available"):
        environment_probe = {
            **environment_probe,
            "launch_numerical_environment": {
                key: environment.get(key) for key in _NUMERICAL_ENVIRONMENT_KEYS
            },
        }
    logs = run_path / "logs"
    if not logs.is_dir() or logs.is_symlink() or logs.resolve() != logs:
        raise ConfigurationError(f"Run log directory is missing or redirected: {logs}")
    supervised = "engine/backend_control.py" in command.argv
    cancellation_started = None
    cancellation_token = uuid4().hex + uuid4().hex
    if supervised:
        for name in ("backend-control-token", "backend-control.json", "backend-cancel.json"):
            path = run_path / "logs" / name
            if path.exists() or path.is_symlink():
                raise ConfigurationError(f"Existing backend control evidence: {path}")
    event_path = run_path / "events.jsonl"
    log_path = run_path / "logs" / "deformetrica.log"
    started_at = utc_now()
    start_time = time.monotonic()
    _append_event(
        event_path,
        {
            "event": "started",
            "timestamp": started_at,
            "command": command.as_manifest(),
            "backend_environment": environment_probe,
            **({"backend_token_sha256": hashlib.sha256(
                cancellation_token.encode("ascii")
            ).hexdigest()} if supervised else {}),
        },
    )

    return_code = 1
    execution_error: str | None = None
    convergence = _ConvergenceStream()
    convergence_error: str | None = None
    interrupted = False
    process: subprocess.Popen[str] | None = None
    try:
        if supervised:
            _write_text_exclusive(run_path / "logs/backend-control-token", cancellation_token)
        if resume_provenance is not None:
            checkpoint = resume_provenance["checkpoint"]
            _copy_and_verify(
                run_path / RESUME_CHECKPOINT_PATH,
                run_path / EXECUTION_CHECKPOINT_PATH,
                checkpoint["sha256"],
            )
        process_group_options: dict[str, Any]
        process_group_creationflags = 0
        if os.name == "nt":
            process_group_options = {}
            process_group_creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            process_group_options = {"start_new_session": True, "pass_fds": tuple(leases)}
        with (
            log_path.open("x", encoding="utf-8", newline="\n") as log_handle,
            (log_path.parent / "process-output.log").open(
                "x", encoding="utf-8", newline="\n"
            ) as process_log,
        ):
            log_handle.write(_PAIRED_LOG_HEADER)
            log_handle.flush()
            with inherit_ownership(leases):
                process = subprocess.Popen(
                    list(command.argv),
                    cwd=_backend_process_working_directory(config, command.working_directory),
                    env=environment,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    **process_group_options,
                    **hidden_windows_process_kwargs(
                        creationflags=process_group_creationflags, handle_list=leases
                    ),
                )
            resource_monitor = (
                None
                if resource_callback is None
                else ProcessResourceMonitor(
                    process.pid,
                    requested_device=str(config["runtime"]["device"]),
                )
            )
            assert process.stdout is not None
            output_queue: queue.Queue[tuple[str, object]] = queue.Queue()

            def read_process_output() -> None:
                try:
                    for observed_line in process.stdout:
                        output_queue.put(("line", observed_line))
                except BaseException as error:
                    output_queue.put(("error", error))
                finally:
                    output_queue.put(("eof", None))

            output_reader = threading.Thread(
                target=read_process_output,
                name="diffeoforge-reference-output-reader",
                daemon=True,
            )
            output_reader.start()
            native_offsets: dict[Path, int] = {}
            recent_lines: deque[tuple[float, str, str]] = deque(maxlen=200)
            latest_message: str | None = None
            latest_source: str | None = None
            stdout_eof = False
            last_activity_emit = start_time
            last_resource_emit = start_time

            def dispatch_line(line: str, source: str) -> None:
                nonlocal latest_message, latest_source, convergence_error, last_activity_emit
                if source == "process output":
                    process_log.write(line)
                    process_log.flush()
                    print(line, end="", flush=True)
                if not line.endswith("\n"):
                    line += "\n"
                try:
                    publish = convergence.observe(source, line)
                except ConfigurationError as error:
                    # Preserve both raw sources and let the backend finish. Report the
                    # contradiction as a terminal failure before any downstream import.
                    convergence_error = convergence_error or str(error)
                    line = f"DiffeoForge: {error}\n"
                    publish = (line,)
                if publish is None:
                    # Ordinary messages retain the short cross-source echo filter.
                    # An identical objective can legitimately recur at another step.
                    observed_at = time.monotonic()
                    while recent_lines and observed_at - recent_lines[0][0] > 3.0:
                        recent_lines.popleft()
                    duplicate = any(
                        previous_line == line and previous_source != source
                        for _seen_at, previous_line, previous_source in recent_lines
                    )
                    recent_lines.append((observed_at, line, source))
                    publish = () if duplicate else (line,)
                if not publish:
                    return
                stripped = line.strip()
                if stripped:
                    latest_message = stripped[-400:]
                    latest_source = source
                log_handle.writelines(publish)
                log_handle.flush()
                if line_callback is not None:
                    for message in publish:
                        line_callback(message)
                # Announce an individual fit before solver output replaces the
                # subject name. Keep the heartbeat's own strictly increasing clock.
                marker = "DiffeoForge initialization: specimen "
                if (activity_callback is not None and marker in stripped and " (" in stripped
                        and config["project"].get("parameter_provenance", {}).get(
                            "pilot_live_preview"
                        )):
                    instant = time.monotonic()
                    if instant > last_activity_emit:
                        detail = stripped.split(marker, 1)[1].split(" (", 1)[0]
                        activity_callback(instant - start_time, marker + detail[:60], source)
                        last_activity_emit = instant

            def observe_native_logs(*, final: bool = False) -> None:
                output_directory = run_path / "output"
                for native_log in sorted(output_directory.glob("*_info.log")):
                    if not native_log.is_file() or native_log.is_symlink():
                        continue
                    offset = native_offsets.get(native_log, 0)
                    with native_log.open("rb") as native_handle:
                        native_handle.seek(offset)
                        for raw in native_handle:
                            if not final and not raw.endswith(b"\n"):
                                # The writer may have stopped mid-number or mid-UTF-8 character.
                                break
                            line = raw.decode("utf-8", errors="replace").removesuffix("\r\n")
                            dispatch_line(line, f"output/{native_log.name}")
                            offset += len(raw)
                        native_offsets[native_log] = offset

            while True:
                while True:
                    try:
                        output_kind, observed = output_queue.get_nowait()
                    except queue.Empty:
                        break
                    if output_kind == "eof":
                        stdout_eof = True
                    elif output_kind == "error":
                        raise observed
                    else:
                        dispatch_line(str(observed), "process output")
                observe_native_logs()
                if cancel_requested is not None and cancel_requested():
                    if not supervised:
                        raise KeyboardInterrupt
                    if cancellation_started is None:
                        _request_backend_stop(run_path, cancellation_token)
                        cancellation_started = time.monotonic()
                    elif time.monotonic() - cancellation_started > 30:
                        raise BackendShutdownUnverified(
                            "Backend cancellation was not confirmed within 30 seconds; "
                            "shutdown is unverified. Inspect backend-control.json."
                        )
                now = time.monotonic()
                if (
                    resource_callback is not None and resource_monitor is not None
                    and now - last_resource_emit >= REFERENCE_RESOURCE_INTERVAL_SECONDS
                ):
                    resource_callback(resource_monitor.sample())
                    last_resource_emit = now
                if (
                    activity_callback is not None
                    and now - last_activity_emit
                    >= REFERENCE_ACTIVITY_INTERVAL_SECONDS
                ):
                    activity_callback(
                        now - start_time,
                        latest_message,
                        latest_source,
                    )
                    last_activity_emit = now
                if process.poll() is not None and stdout_eof and output_queue.empty():
                    observe_native_logs(final=True)
                    break
                time.sleep(0.25)
            output_reader.join(timeout=2)
            return_code = process.wait()
            if supervised:
                receipt = _control_receipt(run_path, cancellation_token)
                if receipt["state"] == "stopped":
                    interrupted = True
                    return_code = 130
                    execution_error = "Cancelled by user; backend shutdown confirmed"
    except KeyboardInterrupt:
        interrupted = True
        return_code = 130
        execution_error = "KeyboardInterrupt: interrupted by user"
        if supervised and process is not None:
            _stop_supervised_backend(process, run_path, cancellation_token)
        else:
            _terminate_process(process)
    except Exception as error:
        execution_error = f"{type(error).__name__}: {error}"
        if isinstance(error, BackendShutdownUnverified):
            # No terminal inventory/result may race a possibly active backend.
            # Explicit stopped-process recovery remains necessary afterwards.
            _terminate_process(process)
            raise
        if supervised and process is not None:
            _stop_supervised_backend(process, run_path, cancellation_token)
        else:
            _terminate_process(process)

    if not supervised and process is not None and execution_error:
        launcher = config["runtime"]["launcher"]
        if launcher["type"] == "container":
            require_container_stopped(run_path)
        if launcher["type"] == "wsl" and not wsl_stopped(launcher["distribution"]):
            raise BackendShutdownUnverified("Legacy WSL backend shutdown is unverified")
    ended_at = utc_now()
    duration_seconds = round(time.monotonic() - start_time, 6)
    from diffeoforge.reference_atlas_handoff import (
        EARLY_CHECK,
        initialization,
        verify_early_check_files,
    )

    if (
        return_code == 2 and execution_error is None and initialization(config)
        and (run_path / "output" / EARLY_CHECK).is_file()
    ):
        check = verify_early_check_files(run_path, config)
        interrupted = True
        execution_error = (
            "Flagged initial fits require review before joint optimization"
            if check.get("phase") == "initialization"
            else "Planned early atlas review; exact checkpoint and pilot shapes preserved"
        )
    if (
        return_code != 0
        and execution_error is None
        and _log_reports_keyboard_interrupt(log_path)
    ):
        interrupted = True
        execution_error = "Backend process reported KeyboardInterrupt"
    convergence_rows = 0
    if convergence_error:
        execution_error = (
            f"{execution_error} {convergence_error}" if execution_error else convergence_error
        )
    if log_path.is_file():
        convergence.backfill(log_path)
        convergence_rows = parse_convergence(
            log_path,
            run_path / "logs" / "convergence.csv",
        )
    convergence_hashes = _convergence_hashes(run_path)
    if "numerical_profile" in config["runtime"] and return_code == 0 and not interrupted:
        from diffeoforge.reference_numerical_profile import verify_start

        if not verify_start(run_path, config):
            execution_error = execution_error or "Missing or inconsistent numerical start record"
    if return_code == 0 and not interrupted and execution_error is None:
        from diffeoforge.reference_stopping import verify_terminal

        try:
            verify_terminal(run_path, manifest)
        except (ConfigurationError, OSError, KeyError, TypeError, ValueError) as error:
            execution_error = f"Joint stopping verification failed. {error}"
    if return_code != 0 or interrupted:
        from diffeoforge.reference_stopping_recovery import close_unfinished_summary

        try:
            close_unfinished_summary(run_path, manifest, interrupted=interrupted)
        except (ConfigurationError, OSError, KeyError, TypeError, ValueError) as error:
            execution_error = f"{execution_error or ''} Stopping summary recovery failed. {error}"
    output_summary = _inventory_outputs(run_path)
    checkpoint_summary = _checkpoint_summary(run_path)
    if interrupted:
        status = "interrupted"
    else:
        status = "completed" if return_code == 0 and execution_error is None else "failed"
    result = {
        "result_version": "0.2",
        "run_id": manifest["run_id"],
        "status": status,
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds": duration_seconds,
        "return_code": return_code,
        "execution_error": execution_error,
        "convergence_rows": convergence_rows,
        "convergence_sha256": convergence_hashes,
        "outputs": output_summary,
        "checkpoint": checkpoint_summary,
        "backend_environment": environment_probe,
        "command": command.as_manifest(),
    }
    if resume_provenance is not None:
        result["resume"] = resume_provenance
    verified_terminal_convergence(run_path, result)
    _write_json_atomic_exclusive(run_path / "result.json", result)
    _append_event(
        event_path,
        {
            "event": status,
            "return_code": return_code,
            "duration_seconds": duration_seconds,
            "checkpoint": checkpoint_summary,
        },
    )
    if execution_error is not None and not interrupted:
        raise ConfigurationError(f"Reference backend execution failed: {execution_error}")
    return return_code


def recover_run(
    run_directory: Path | str,
    *,
    reason: str,
    confirm_process_stopped: bool = False,
) -> Mapping[str, Any]:
    """Finalize an abandoned started run as interrupted without executing anything."""

    if not confirm_process_stopped:
        raise ConfigurationError(
            "Recovery requires --confirm-process-stopped. Confirm this only after checking "
            "that no Deformetrica process is still writing to the run."
        )
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise ConfigurationError("Recovery requires a non-empty reason.")

    with claim_run(run_directory):
        evidence = _inspect_abandoned_run(run_directory)
        if evidence.manifest["effective_config"]["runtime"]["launcher"]["type"] == "container":
            require_container_stopped(evidence.run_directory)
        return _recover_owned(evidence, normalized_reason)


def _recover_owned(evidence: AbandonedRunEvidence, normalized_reason: str) -> Mapping[str, Any]:
    run_path = evidence.run_directory
    manifest = evidence.manifest
    if evidence.terminal_result is not None:
        result = evidence.terminal_result
        _append_event(
            run_path / "events.jsonl",
            {
                "event": result["status"],
                "return_code": result["return_code"],
                "duration_seconds": result["duration_seconds"],
                "checkpoint": result["checkpoint"],
                "reconciliation_reason": normalized_reason,
                "process_stopped_confirmed": True,
            },
        )
        return result

    log_path = run_path / "logs" / "deformetrica.log"
    convergence_rows = _recover_convergence(
        log_path,
        run_path / "logs" / "convergence.csv",
    )
    convergence_hashes = _convergence_hashes(run_path)
    if not evidence.output_inventory_present:
        from diffeoforge.reference_stopping_recovery import close_unfinished_summary

        close_unfinished_summary(run_path, evidence.manifest, interrupted=True)
    output_summary = (
        _verify_existing_output_inventory(run_path)
        if evidence.output_inventory_present
        else _inventory_outputs(run_path)
    )
    checkpoint_summary = _checkpoint_summary(run_path)
    ended_at = utc_now()
    started_event = evidence.started_event
    execution_error = f"Manual recovery after an unclean stop: {normalized_reason}"
    result = {
        "result_version": "0.2",
        "run_id": manifest["run_id"],
        "status": "interrupted",
        "started_at": started_event["timestamp"],
        "ended_at": ended_at,
        "duration_seconds": None,
        "return_code": None,
        "execution_error": execution_error,
        "convergence_rows": convergence_rows,
        "convergence_sha256": convergence_hashes,
        "outputs": output_summary,
        "checkpoint": checkpoint_summary,
        "backend_environment": started_event.get("backend_environment"),
        "command": started_event.get("command"),
        "recovery": {
            "recorded_at": ended_at,
            "reason": normalized_reason,
            "process_stopped_confirmed": True,
        },
    }
    verified_terminal_convergence(run_path, result)
    _write_json_atomic_exclusive(run_path / "result.json", result)
    _append_event(
        run_path / "events.jsonl",
        {
            "event": "interrupted",
            "return_code": None,
            "duration_seconds": None,
            "checkpoint": checkpoint_summary,
            "recovery_reason": normalized_reason,
        },
    )
    return result


def inspect_abandoned_run(run_directory: Path | str) -> AbandonedRunEvidence:
    """Verify an unfinalized started run without changing any run artifact."""

    with claim_run(run_directory):
        return _inspect_abandoned_run(run_directory)


def _inspect_abandoned_run(run_directory: Path | str) -> AbandonedRunEvidence:
    candidate = Path(run_directory).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise ConfigurationError(
            f"Abandoned run must be an existing real directory: {candidate}"
        )
    try:
        run_path = candidate.resolve(strict=True)
    except OSError as error:
        raise ConfigurationError(
            f"Abandoned run directory could not be resolved: {candidate}"
        ) from error
    manifest = _read_manifest(run_path)
    if manifest.get("run_id") != run_path.name:
        raise ConfigurationError(
            "Abandoned run directory name does not match its manifest run_id: "
            f"{run_path}"
        )
    _verify_protected_artifacts(run_path, manifest)
    events = _read_events(run_path / "events.jsonl")
    started_event = events[-1]
    if started_event["event"] != "started":
        raise ConfigurationError(
            "Only an abandoned run whose latest event is 'started' can be recovered; "
            f"latest event is {started_event['event']!r}."
        )
    command = started_event.get("command", {})
    if not isinstance(command, dict) or not isinstance(command.get("argv", []), list):
        raise ConfigurationError("Invalid backend command in started event")
    launcher = manifest["effective_config"]["runtime"]["launcher"]
    if ("backend_token_sha256" in started_event
            or "engine/backend_control.py" in command.get("argv", [])
            or launcher["type"] == "wsl"
            or (run_path / "logs/backend-control-token").exists()):
        # A dead host launcher does not imply that the Linux session is empty.
        token_path = run_path / "logs/backend-control-token"
        try:
            if token_path.is_symlink() or not token_path.is_file():
                raise ValueError("Missing or symbolic control token")
            token = token_path.read_text(encoding="ascii")
            if not re.fullmatch("[0-9a-f]{64}", token):
                raise ValueError("Invalid control token")
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            if started_event.get("backend_token_sha256", digest) != digest:
                raise ValueError("Control token changed")
            _control_receipt(run_path, token)
        except (OSError, ValueError, BackendShutdownUnverified) as error:
            if launcher["type"] != "wsl" or not wsl_stopped(launcher["distribution"]):
                raise ConfigurationError(
                    "Backend shutdown is unverified for this launch. Check backend-control.json."
                ) from error
    output_directory = run_path / "output"
    if output_directory.is_symlink() or not output_directory.is_dir():
        raise ConfigurationError(
            f"Abandoned run output must be an existing real directory: {output_directory}"
        )
    output_inventory_path = run_path / "output-inventory.json"
    output_inventory_present = bool(
        output_inventory_path.exists() or output_inventory_path.is_symlink()
    )
    output_summary: Mapping[str, Any] | None = None
    if output_inventory_present:
        if output_inventory_path.is_symlink() or not output_inventory_path.is_file():
            raise ConfigurationError(
                "Partial terminal output inventory is not a regular file: "
                f"{output_inventory_path}"
            )
        output_summary = _verify_existing_output_inventory(run_path)
    result_path = run_path / "result.json"
    terminal_result: Mapping[str, Any] | None = None
    if result_path.exists() or result_path.is_symlink():
        if result_path.is_symlink() or not result_path.is_file():
            raise ConfigurationError(
                f"Partial terminal result is not a regular file: {result_path}"
            )
        if output_summary is None:
            raise ConfigurationError(
                "A partial terminal result exists without a verified output inventory."
            )
        terminal_result = _verify_orphan_terminal_result(
            run_path,
            manifest,
            started_event,
            output_summary,
        )

    checkpoint_path = _active_checkpoint(run_path)
    if checkpoint_path.is_symlink():
        raise ConfigurationError(
            f"Abandoned run checkpoint must not be symbolic: {checkpoint_path}"
        )
    checkpoint_bytes: int | None = None
    checkpoint_sha256: str | None = None
    retained_checkpoint: Path | None = None
    if checkpoint_path.exists():
        if not checkpoint_path.is_file():
            raise ConfigurationError(
                f"Abandoned run checkpoint is not a regular file: {checkpoint_path}"
            )
        before = checkpoint_path.stat()
        if before.st_size < 1:
            raise ConfigurationError(
                f"Abandoned run checkpoint is empty: {checkpoint_path}"
            )
        checkpoint_sha256 = sha256_file(checkpoint_path)
        after = checkpoint_path.stat()
        if (
            before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            raise ConfigurationError(
                "Abandoned run checkpoint changed during inspection. Confirm that the "
                f"Deformetrica process is stopped before trying again: {checkpoint_path}"
            )
        retained_checkpoint = checkpoint_path
        checkpoint_bytes = after.st_size

    return AbandonedRunEvidence(
        run_directory=run_path,
        manifest=manifest,
        started_event=started_event,
        checkpoint_path=retained_checkpoint,
        checkpoint_bytes=checkpoint_bytes,
        checkpoint_sha256=checkpoint_sha256,
        output_inventory_present=output_inventory_present,
        terminal_result=terminal_result,
    )


def completed_gradient_ascent_history(
    source_run_directory: Path | str,
) -> tuple[int | None, str, ReferenceStopEvidence]:
    """Read the terminal log and verify that it matches the recorded history."""
    source = Path(source_run_directory).expanduser().resolve()
    manifest = _read_manifest(source)
    if manifest["effective_config"]["optimization"]["method"] != "gradient_ascent":
        raise ConfigurationError("This diagnosis requires native GradientAscent history.")
    result = _read_json_object(source / "result.json", "Source result")
    terminal = _read_events(source / "events.jsonl")[-1]
    if (
        result.get("status") != "completed"
        or result.get("return_code") != 0
        or result.get("execution_error") is not None
        or result.get("run_id") != manifest["run_id"]
        or terminal.get("event") != "completed"
        or terminal.get("return_code") != 0
    ):
        raise ConfigurationError("The optimizer history requires a normally completed run.")
    log = source / "logs" / "deformetrica.log"
    csv_path = source / "logs" / "convergence.csv"
    if not log.is_file() or log.is_symlink() or not csv_path.is_file() or csv_path.is_symlink():
        raise ConfigurationError("Terminal convergence log and CSV must be retained regular files.")
    rows, _hashes, _limitations = verified_terminal_convergence(source, result, strict_legacy=True)
    maximum = atlas_iteration_limit(manifest["effective_config"])
    from diffeoforge.analysis.reference_convergence_visualization import (
        detect_reference_stop_evidence,
    )
    log_text = log.read_text(encoding="utf-8")
    evidence = detect_reference_stop_evidence(
        log_text,
        final_iteration=None if not rows else rows[-1].iteration,
        maximum_iterations=maximum,
    )
    return maximum, log_text, evidence


def iteration_extension_limit(source_run_directory: Path | str) -> int:
    """Read the capped terminal stop; this hint alone never authorizes execution."""
    maximum, _, evidence = completed_gradient_ascent_history(source_run_directory)
    if maximum is None or evidence.signal != "maximum_iterations":
        raise ConfigurationError(
            "Additional iterations are available only after the iteration limit, "
            "not after tolerance convergence or line-search failure."
        )
    return maximum


def _tolerance_continuation_plan(
    source: Path, config: Mapping[str, Any], checkpoint: Path, checkpoint_sha256: str,
) -> ToleranceContinuation:
    """Use the last accepted state, which can be absent from the printed trace."""
    from diffeoforge.reference_final_export_recovery import checkpoint_iteration

    if config["project"].get("atlas_stop", {}).get("mode") == "morphospace_stability":
        raise ConfigurationError("Tolerance continuation requires the native optimizer stop mode.")
    provenance = _load_resume_provenance(source)
    if (provenance is not None and "convergence_reference" in provenance
            and config["project"].get("atlas_stop", {}).get("mode") != "optimizer_convergence"):
        raise ConfigurationError(
            "This saved run has a protected convergence reference that cannot be reset."
        )
    log = source / "logs/deformetrica.log"
    log_sha256 = sha256_file(log) if log.is_file() and not log.is_symlink() else None
    maximum, text, stop = completed_gradient_ascent_history(source)
    markers = list(ITERATION_RE.finditer(text))
    terminal = text[markers[-1].end():].casefold() if markers else ""
    if (
        maximum is None
        or stop.signal != "tolerance_threshold"
        or "tolerance threshold met. stopping the optimization process." not in terminal
        or "number of line search loops exceeded" in terminal
        or ">> stop: pilot review request" in terminal
        or not log_sha256
        or sha256_file(log) != log_sha256
    ):
        raise ConfigurationError("Continuation requires an explicit native tolerance stop.")
    iteration = checkpoint_iteration(checkpoint)
    if sha256_file(checkpoint) != checkpoint_sha256:
        raise ConfigurationError("Source checkpoint changed while checking its accepted iteration.")
    previous = int(markers[-1].group(1))
    print_interval = config["optimization"]["print_every_n_iterations"]
    if not previous <= iteration <= min(maximum, previous + print_interval):
        raise ConfigurationError("Checkpoint iteration does not match the terminal native log.")
    tolerance = float(config["optimization"]["convergence_tolerance"])
    return ToleranceContinuation(
        checkpoint_iteration=iteration,
        source_maximum_iterations=maximum,
        additional_iterations=300,
        maximum_iterations=iteration + 300,
        source_tolerance=tolerance,
        tolerance=tolerance * 0.1,
        checkpoint_sha256=checkpoint_sha256,
        source_log_sha256=log_sha256,
    )


def tolerance_extension_preview(source_run_directory: Path | str) -> ToleranceContinuation:
    """Inspect the saved tolerance stop and accepted checkpoint without preparing a run."""
    source = Path(source_run_directory).expanduser().resolve()
    manifest = _read_manifest(source)
    result = _read_json_object(source / "result.json", "Source result")
    _, inventory = _read_output_inventory(source, result)
    checkpoint, digest = _verified_resume_checkpoint(source, inventory)
    return _tolerance_continuation_plan(source, manifest["effective_config"], checkpoint, digest)


def quality_continuation_preview(
    source_run_directory, *, quality_stop="morphospace_stability",
    quality_iterations=300, verified_stability=None,
) -> QualityContinuation:
    """Read the accepted joint stop for review without preparing its successor."""
    source = Path(source_run_directory).expanduser().resolve()
    manifest = _read_manifest(source)
    result = _read_json_object(source / "result.json", "Source result")
    _, inventory = _read_output_inventory(source, result)
    checkpoint, digest = _verified_resume_checkpoint(source, inventory)
    return quality_continuation_plan(
        source, manifest, checkpoint, digest, quality_stop, quality_iterations=quality_iterations,
        verified_stability=verified_stability,
    )


def _verified_resume_checkpoint(
    source_run: Path, inventory: Mapping[str, Any],
) -> tuple[Path, str]:
    checkpoint_records = [
        record
        for record in inventory["files"]
        if isinstance(record, dict)
        and record.get("path") == EXECUTION_CHECKPOINT_PATH.name
    ]
    if len(checkpoint_records) != 1:
        raise ConfigurationError(
            "The source run has no unique inventoried Deformetrica checkpoint; it cannot "
            "be resumed. A run stopped before its first save may legitimately have none."
        )
    checkpoint_record = checkpoint_records[0]
    checkpoint_path = _resolve_run_artifact(
        source_run, EXECUTION_CHECKPOINT_PATH.as_posix(), "Source checkpoint",
    )
    if not checkpoint_path.is_file() or checkpoint_path.stat().st_size < 1:
        raise ConfigurationError(f"Source checkpoint is missing or empty: {checkpoint_path}")
    if checkpoint_path.stat().st_size != checkpoint_record.get("bytes"):
        raise ConfigurationError(
            f"Source checkpoint size differs from its inventory: {checkpoint_path}"
        )
    checkpoint_hash = sha256_file(checkpoint_path)
    if checkpoint_hash != checkpoint_record.get("sha256"):
        raise ConfigurationError(
            f"Source checkpoint checksum differs from its inventory: {checkpoint_path}"
        )
    return checkpoint_path, checkpoint_hash


def inspect_resume_source(
    source_run_directory: Path | str, *, additional_iterations: int = 0,
    after_tolerance: bool = False, quality_stop: str | None = None, quality_iterations: int = 300,
    optimizer_tolerance: float | None = None, iteration_limit: int | None = None,
    joint_policy: dict | None = None,
    _require_fit_quality: bool = False,
) -> ResumeSourceEvidence:
    """Verify resume eligibility and checkpoint integrity without changing any files."""

    from diffeoforge.reference_atlas_stop import (
        MORPHOSPACE_STABILITY_UNLIMITED,
        independent,
        validate_independent_policy,
    )

    if joint_policy is not None:
        validate_independent_policy(joint_policy)
        if (quality_stop is not None or optimizer_tolerance is not None
                or (iteration_limit is not None and type(iteration_limit) is not int)):
            raise ConfigurationError("Choose only one joint stopping rule and an integer limit.")
        quality_stop = (MORPHOSPACE_STABILITY_UNLIMITED
                        if joint_policy.get("unlimited_iterations") else joint_policy["mode"])
    staged = joint_policy is None and (
        optimizer_tolerance is not None or iteration_limit is not None
    )
    if staged and (
        type(iteration_limit) is not int or (optimizer_tolerance is not None and (
            type(optimizer_tolerance) not in (int, float)
            or not math.isfinite(optimizer_tolerance) or optimizer_tolerance <= 0))
        or quality_stop is not None or after_tolerance or additional_iterations
    ):
        raise ConfigurationError("Choose a positive optimizer tolerance and a new iteration limit.")
    if type(additional_iterations) is not int or additional_iterations not in {0, 300}:
        raise ConfigurationError("Additional iteration budget must be 0 or 300.")
    if type(after_tolerance) is not bool or (after_tolerance and additional_iterations != 300):
        raise ConfigurationError("Continuation after tolerance requires an explicit +300 budget.")
    if quality_stop is not None and (additional_iterations or after_tolerance):
        raise ConfigurationError("A morphospace continuation has its own stopping rule and budget.")
    source_run = Path(source_run_directory).expanduser().resolve()
    source_manifest = _read_manifest(source_run)
    if source_manifest.get("run_id") != source_run.name:
        raise ConfigurationError(
            "Source run directory name does not match its manifest run_id: "
            f"{source_run}"
        )
    _verify_protected_artifacts(
        source_run, source_manifest, verify_surfaces=True, require_fit_quality=_require_fit_quality,
    )
    if independent(source_manifest["effective_config"]["project"].get("atlas_stop")) and (
        staged or after_tolerance
    ):
        raise ConfigurationError("Select an explicit joint stopping policy for this atlas.")
    if "numerical_profile" in source_manifest["effective_config"]["runtime"]:
        raise ConfigurationError("Numerical experiments require a fresh run")
    from diffeoforge.reference_finite_accepted_guard import reject_guarded_resume

    reject_guarded_resume(source_manifest["effective_config"])
    events = _read_events(source_run / "events.jsonl")
    terminal_status = events[-1]["event"]
    if staged or quality_stop is not None:
        if terminal_status != "completed":
            raise ConfigurationError("This continuation requires a completed atlas.")
    elif additional_iterations:
        if terminal_status != "completed":
            if after_tolerance:
                raise ConfigurationError("Tolerance continuation requires a completed run.")
            raise ConfigurationError("Additional iterations require a completed capped run.")
        if not after_tolerance:
            iteration_extension_limit(source_run)
    elif terminal_status not in RESUMABLE_STATES:
        raise ConfigurationError(
            "Resume requires a failed or interrupted source run; "
            f"latest event is {terminal_status!r}."
        )
    source_result_path = source_run / "result.json"
    source_result = _read_json_object(source_result_path, "Source result")
    _require_current_cpu_command(
        source_manifest["effective_config"],
        source_result.get("command", {}),
        context="Checkpoint source execution",
    )
    if source_manifest["effective_config"]["runtime"]["device"] == "cpu":
        _check_cpu_checkpoint_environment(source_result)
        for event in events:
            if event["event"] == "started":
                _check_cpu_checkpoint_environment(event)
    if source_result.get("status") != terminal_status:
        raise ConfigurationError(
            "Source result status does not match the terminal lifecycle event."
        )
    if source_result.get("run_id") != source_manifest["run_id"]:
        raise ConfigurationError("Source result run_id does not match the source manifest.")
    if source_result.get("return_code") != events[-1].get("return_code"):
        raise ConfigurationError(
            "Source result return code does not match the terminal lifecycle event."
        )
    if terminal_status in RESUMABLE_STATES:
        verified_terminal_convergence(source_run, source_result)
    backend_environment = source_result.get("backend_environment")
    source_packages = (
        backend_environment.get("packages")
        if isinstance(backend_environment, dict)
        else None
    )
    source_backend_version = (
        source_packages.get("deformetrica") if isinstance(source_packages, dict) else None
    )
    if source_backend_version != REFERENCE_DEFORMETRICA_VERSION:
        raise ConfigurationError(
            "Resume requires source evidence from Deformetrica "
            f"{REFERENCE_DEFORMETRICA_VERSION}; got {source_backend_version!r}."
        )
    inventory_path, inventory = _read_output_inventory(source_run, source_result)
    config = source_manifest["effective_config"]
    from diffeoforge.reference_atlas_handoff import initialization
    from diffeoforge.reference_optimizer_state import has_optimizer_state

    plan = initialization(config)
    generation = select_generation(source_run, plan, inventory) if plan else None
    if generation is None:
        checkpoint_path, checkpoint_hash = _verified_resume_checkpoint(source_run, inventory)
    else:
        if terminal_status not in RESUMABLE_STATES:
            raise ConfigurationError("A completed joint atlas cannot reuse an initializer.")
        checkpoint_path, checkpoint_hash = generation.checkpoint, generation.digest
    from diffeoforge.reference_production import active

    production_ga = active(config) and config["optimization"]["method"] == "gradient_ascent"
    optimizer_state = (
        bool(config["project"].get("atlas_stop")) or production_ga
    ) and has_optimizer_state(checkpoint_path)
    if production_ga and generation is None and not optimizer_state:
        from diffeoforge.reference_initialization_checkpoint import verified_joint_seed

        if (not plan or terminal_status not in RESUMABLE_STATES
                or not verified_joint_seed(source_run, plan, inventory, checkpoint_hash)):
            raise ConfigurationError("Missing production gradient and step-size checkpoint")
    origin_reference = None
    atlas_reference = None
    if (not staged and quality_stop is None and not after_tolerance
            and config["project"].get("atlas_stop", {}).get("mode") == "optimizer_convergence"):
        provenance = _load_resume_provenance(source_run) or {}
        atlas_reference = provenance.get("convergence_reference")
        if additional_iterations:
            from diffeoforge.reference_morphospace_stopping import capped_optimizer_reference

            atlas_reference = capped_optimizer_reference(
                source_run, config, checkpoint_hash, inherited=atlas_reference
            )
    continuation = (
        _tolerance_continuation_plan(
            source_run, source_manifest["effective_config"], checkpoint_path, checkpoint_hash,
        )
        if after_tolerance else None
    )
    report = None
    if staged:
        from diffeoforge.reference_morphospace_stopping import read_morphospace_stability

        mode = config["project"].get("atlas_stop", {}).get("mode")
        report = read_morphospace_stability(source_run) if mode else None
        iteration, reason, log_digest = completed_atlas_checkpoint(
            source_run, source_manifest, checkpoint_path, checkpoint_hash,
            verified_stability=report,
        )
        if iteration_limit <= iteration:
            raise ConfigurationError("The next iteration limit must exceed the saved iteration.")
        continuation = ToleranceContinuation(
            iteration, atlas_iteration_limit(config), iteration_limit - iteration, iteration_limit,
            config["optimization"]["convergence_tolerance"],
            config["optimization"]["convergence_tolerance"] if optimizer_tolerance is None
            else optimizer_tolerance, checkpoint_hash, log_digest, reason,
            ITERATION_TARGET if optimizer_tolerance is None else OPTIMIZER_CONVERGENCE,
        )
        origin_reference = continuation_origin_reference(
            source_run, source_manifest, provenance=_load_resume_provenance(source_run) or {},
            verified_stability=report,
        )
        if optimizer_tolerance is not None:
            atlas_reference = origin_reference
    quality = None
    if quality_stop is not None:
        from diffeoforge.reference_morphospace_stopping import read_morphospace_stability

        report = read_morphospace_stability(source_run)
        quality = quality_continuation_plan(
            source_run, source_manifest, checkpoint_path, checkpoint_hash, quality_stop,
            quality_iterations=quality_iterations, verified_stability=report,
            joint_policy=joint_policy, iteration_limit=iteration_limit,
        )
        origin_reference = continuation_origin_reference(
            source_run, source_manifest, provenance=_load_resume_provenance(source_run),
            verified_stability=report,
        )
    history = (
        verified_history(source_run, inventory, checkpoint_path, report)
        if config["project"].get("atlas_stop") else None
    )
    # Interruption can land after an accepted step but before its gradient.
    # Preserve the independently verified tolerance origin even when the
    # optimizer must initialize new steps. Never infer it from rounded logs.
    if (terminal_status in RESUMABLE_STATES and generation is None
            and not optimizer_state and history is not None and atlas_reference is None
            and config["project"]["atlas_stop"]["mode"] == OPTIMIZER_CONVERGENCE):
        origin_reference = continuation_origin_reference(
            source_run, source_manifest, provenance=None, verified_stability=history.report,
        )
    return ResumeSourceEvidence(
        source_run=source_run,
        manifest=source_manifest,
        result=source_result,
        terminal_status=terminal_status,
        inventory_path=inventory_path,
        inventory=inventory,
        checkpoint_path=checkpoint_path,
        checkpoint_bytes=checkpoint_path.stat().st_size,
        checkpoint_sha256=checkpoint_hash,
        tolerance_continuation=continuation,
        atlas_convergence_reference=atlas_reference,
        quality_continuation=quality,
        continuation_origin_reference=origin_reference,
        optimizer_state=optimizer_state,
        initialization_generation=generation,
        morphospace_history=history,
    )


def _exclusive_resume_preparation(prepare):
    @wraps(prepare)
    def exclusive(source_run_directory, **options):
        with claim_run(source_run_directory):
            return prepare(source_run_directory, **options)

    return exclusive


@_exclusive_resume_preparation
def prepare_resume_run(
    source_run_directory: Path | str,
    *,
    run_id: str | None = None,
    additional_iterations: int = 0,
    checkpoint_mode: str | None = None,
    convergence_reference: dict | None = None,
    precision: str | None = None,
    after_tolerance: bool = False,
    expected_tolerance_continuation: ToleranceContinuation | None = None,
    optimizer_tolerance: float | None = None, iteration_limit: int | None = None,
    quality_stop: str | None = None,
    joint_policy: dict | None = None,
    quality_iterations: int = 300,
    expected_quality_continuation: QualityContinuation | None = None,
    _stage_export: Callable[[Path, Mapping[str, Any]], Path] | None = None,
) -> Path:
    """Prepare an immutable checkpoint successor, optionally extending a capped budget."""

    if checkpoint_mode not in {None, "compact_final_export", "compact_convergence_export"}:
        raise ConfigurationError("Unsupported resume output checkpoint mode.")
    if precision not in {None, "float64"}:
        raise ConfigurationError("Resume precision can only explicitly promote to float64.")
    if after_tolerance and (convergence_reference is not None or precision is not None):
        raise ConfigurationError(
            "Use the checkpoint precision and objective reference with the tighter tolerance."
        )
    if after_tolerance and checkpoint_mode not in {None, "compact_final_export"}:
        raise ConfigurationError("Tolerance continuation requires a reviewable final export.")
    changing_rule = any(x is not None for x in (joint_policy, quality_stop, iteration_limit))
    if changing_rule and any(
        option is not None for option in (checkpoint_mode, precision, convergence_reference)
    ):
        raise ConfigurationError("Choose the stop rule separately from model or export changes.")
    evidence = inspect_resume_source(
        source_run_directory, additional_iterations=additional_iterations,
        optimizer_tolerance=optimizer_tolerance, iteration_limit=iteration_limit,
        after_tolerance=after_tolerance, quality_stop=quality_stop,
        quality_iterations=quality_iterations, joint_policy=joint_policy,
        _require_fit_quality=True,
    )
    quality = evidence.quality_continuation
    if expected_quality_continuation is not None and expected_quality_continuation != quality:
        raise ConfigurationError("The reviewed morphospace continuation changed.")
    continuation = evidence.tolerance_continuation
    if (expected_tolerance_continuation is not None
            and continuation != expected_tolerance_continuation):
        raise ConfigurationError("The tolerance checkpoint or reviewed continuation plan changed.")
    source_run = evidence.source_run
    source_manifest = evidence.manifest
    refresh_origin = quality is not None or (continuation is not None and (
        continuation.source_reason is not None or (source_run / ORIGIN_PATH).is_file()
    ))
    source_schedule = source_manifest["effective_config"]["output"].get(
        "checkpoint_mode", "native_full_outputs"
    )
    if ((quality is not None or (continuation and continuation.stage_mode))
            and source_schedule != "compact_final_export") or (
        continuation and source_schedule == "compact_convergence_export"
    ):
        checkpoint_mode = "compact_final_export"
    source_result_path = source_run / "result.json"
    terminal_status = evidence.terminal_status
    inventory_path = evidence.inventory_path
    checkpoint_path = evidence.checkpoint_path
    checkpoint_hash = evidence.checkpoint_sha256
    inherited_reference = None
    if (quality is None and not after_tolerance
            and not (continuation and continuation.stage_mode == ITERATION_TARGET)
            and (source_run / RESUME_PROVENANCE_PATH).is_file()):
        source_provenance = json.loads((source_run / RESUME_PROVENANCE_PATH).read_text("utf-8"))
        inherited_reference = source_provenance.get("convergence_reference")
    atlas_reference = evidence.atlas_convergence_reference
    if atlas_reference is not None:
        if precision is not None or checkpoint_mode not in {None, "compact_final_export"}:
            raise ConfigurationError(
                "The atlas reference requires its original precision and final export."
            )
        if convergence_reference is not None and convergence_reference != atlas_reference:
            raise ConfigurationError("Cannot replace the recorded atlas convergence reference.")
        convergence_reference = atlas_reference
    if precision is not None:
        if source_manifest["effective_config"]["runtime"]["precision"] != "float32":
            raise ConfigurationError("Precision promotion requires a float32 source.")
        if inherited_reference is not None or convergence_reference is None:
            raise ConfigurationError(
                "Precision promotion requires a freshly evaluated float64 reference; "
                "an inherited objective reference cannot be reused."
            )
    if inherited_reference is not None:
        if convergence_reference is not None and convergence_reference != inherited_reference:
            raise ConfigurationError("Cannot replace a preserved convergence reference.")
        convergence_reference = inherited_reference
    if convergence_reference is not None:
        from diffeoforge.reference_convergence_context import validate_context

        try:
            convergence_reference = validate_context(
                convergence_reference,
                source_manifest["effective_config"]["optimization"]["convergence_tolerance"],
            )
        except ValueError as exc:
            raise ConfigurationError(str(exc)) from exc
        mode = checkpoint_mode or source_manifest["effective_config"]["output"].get(
            "checkpoint_mode"
        )
        if mode != "compact_convergence_export" and not (
            atlas_reference is not None and mode == "compact_final_export"
        ):
            raise ConfigurationError("Preserved reference requires convergence-only export.")
        last_iteration = (continuation.checkpoint_iteration if continuation else
                          source_manifest["effective_config"]["optimization"]["max_iterations"])
        if (source_manifest["effective_config"]["optimization"]["method"] != "gradient_ascent"
                or convergence_reference["origin_iteration"] > last_iteration):
            raise ConfigurationError("Invalid optimizer or future convergence reference origin.")

    # Rebind only the tolerance. The verified objective, iteration, precision and
    # origin checkpoint remain those of the source.
    if optimizer_tolerance is not None and atlas_reference is not None:
        atlas_reference = dict(atlas_reference, convergence_tolerance=optimizer_tolerance)
        convergence_reference = atlas_reference
    output_root = source_run.parent
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    resolved_run_id = normalize_run_id(
        run_id or f"{source_manifest['run_id']}-resume-{stamp}"
    )
    final_directory = output_root / resolved_run_id
    if final_directory.exists():
        raise ConfigurationError(f"Run directory already exists: {final_directory}")
    temp_directory = _new_private_stage(output_root, resolved_run_id)
    try:
        for relative in ("input", "config", "engine", "output", "logs", "resume"):
            (temp_directory / relative).mkdir(parents=True, exist_ok=False)

        from diffeoforge.reference_checkpoint_schedule import new_run_config

        config = new_run_config(source_manifest["effective_config"])
        if precision is not None:
            config["runtime"]["precision"] = precision
        if checkpoint_mode is not None:
            config["output"]["checkpoint_mode"] = checkpoint_mode
        from diffeoforge.reference_atlas_handoff import (
            adapter_source,
            configure_resume,
            direct_joint_start_enabled,
            initialization,
        )

        generation = evidence.initialization_generation
        configure_resume(config, source_run, generation=generation)
        plan = initialization(config)
        old_maximum = int(config["optimization"]["max_iterations"])
        if quality or (continuation and continuation.stage_mode):
            if plan and not direct_joint_start_enabled(plan):
                expected_indices = set(range(len(plan["subject_labels"])))
                if set(plan["completed_initialization_indices"]) != expected_indices:
                    raise ConfigurationError("Individual initialization has not been verified.")
        if quality:
            config["project"]["atlas_stop"] = quality.policy
            if quality.maximum_iterations is not None:
                config["optimization"]["max_iterations"] = quality.maximum_iterations
        elif continuation:
            config["optimization"]["max_iterations"] = continuation.maximum_iterations
            config["optimization"]["convergence_tolerance"] = continuation.tolerance
            if continuation.stage_mode is not None:
                config["project"]["atlas_stop"] = stop_policy(continuation.stage_mode)
        elif additional_iterations:
            config["optimization"]["max_iterations"] = old_maximum + additional_iterations
        if "atlas_stop" in config["project"]:
            from diffeoforge.reference_atlas_stop import LONG_WINDOW_ITERATIONS

            config["project"]["atlas_stop"].setdefault(
                "long_window_iterations", LONG_WINDOW_ITERATIONS
            )
        validate_reference_config(config)
        copied_artifacts: list[Path] = []
        from diffeoforge.reference_production import active

        restore_optimizer = (
            evidence.optimizer_state and precision is None
            and (active(config)
                 or config["output"].get("checkpoint_mode") == "compact_final_export")
        )
        from diffeoforge.reference_atlas_handoff import (
            EARLY_CHECK,
            INITIAL_SCREEN,
            PROGRESS,
            REVIEW,
            REVIEW_CHOICE,
        )

        resume_hashes = {}
        if generation is not None:
            progress = temp_directory / "resume" / PROGRESS
            _copy_and_verify(generation.progress, progress, generation.progress_digest)
            copied_artifacts.append(progress)
            resume_hashes[PROGRESS] = generation.progress_digest
        protected = {row["path"]: row["sha256"] for row in source_manifest["protected_artifacts"]}
        output_hashes = (
            {row["path"]: row.get("sha256") for row in evidence.inventory["files"]}
            if plan else {}
        )
        for relative in (f"output/{EARLY_CHECK}", f"output/{PROGRESS}", f"output/{INITIAL_SCREEN}",
                         f"output/{REVIEW_DUE}",
                         f"analysis/{REVIEW}", f"analysis/{REVIEW_CHOICE}"):
            if generation is not None and relative == f"output/{PROGRESS}":
                continue
            if relative == f"output/{REVIEW_DUE}" and (
                not plan or EARLY_CHECK in output_hashes or plan.get("early_review_approved")
            ):
                continue
            source = source_run / relative
            if not source.is_file():
                source = source_run / "resume" / Path(relative).name
            if source.is_file():
                destination = temp_directory / "resume" / source.name
                if plan and source.parent == source_run / "resume":
                    expected = protected.get("resume/" + source.name)
                elif plan and source.parent == source_run / "output":
                    expected = output_hashes.get(source.name)
                else:
                    expected = sha256_file(source)
                if not expected:
                    raise ConfigurationError(f"Unverified atlas resume artifact: {source.name}")
                if source.name == REVIEW_DUE:
                    verify_pending_review(source, plan, checkpoint_hash)
                if plan and source.name == PROGRESS:
                    for mesh, name, digest in pending_review_meshes(
                        source_run, source, plan, evidence.inventory, protected,
                    ):
                        target = temp_directory / "resume" / name
                        _copy_and_verify(mesh, target, digest)
                        copied_artifacts.append(target)
                _copy_and_verify(source, destination, expected)
                copied_artifacts.append(destination)
                if plan and source.name in (REVIEW_DUE, PROGRESS):
                    resume_hashes[source.name] = expected
        for artifact in source_manifest["protected_artifacts"]:
            relative = PurePosixPath(artifact["path"])
            if relative.parts[:2] in (
                ("engine", "stopping-states"), ("engine", "stopping-seed.json")
            ):
                continue
            if relative.as_posix() in {
                "engine/backend_control.py",
                "engine/optimization_parameters.xml", "engine/sitecustomize.py",
                "config/effective-config.yaml",
            }:
                continue
            if refresh_origin and relative == PurePosixPath(ORIGIN_PATH.as_posix()):
                continue
            if precision is not None and relative.as_posix() == "engine/model.xml":
                continue
            if relative.parts and relative.parts[0] == "resume":
                continue
            source = _resolve_run_artifact(source_run, artifact["path"], "Source artifact")
            destination = temp_directory.joinpath(*relative.parts)
            _copy_and_verify(source, destination, artifact["sha256"])
            copied_artifacts.append(destination)

        if precision is not None:
            from diffeoforge.reference_resume_precision import promote_model_precision

            model_path = temp_directory / "engine" / "model.xml"
            promote_model_precision(source_run / "engine" / "model.xml", model_path)
            copied_artifacts.append(model_path)

        effective_path = temp_directory / "config" / "effective-config.yaml"
        with effective_path.open("x", encoding="utf-8", newline="\n") as handle:
            yaml.safe_dump(config, handle, sort_keys=False, allow_unicode=True)
        copied_artifacts.append(effective_path)
        from diffeoforge.reference_checkpoint_schedule import needs_adapter as compact
        from diffeoforge.reference_checkpoint_schedule import render_adapter
        from diffeoforge.reference_morphospace_native import (
            adapter_source as morphospace_adapter_source,
        )
        from diffeoforge.reference_morphospace_native import (
            manifest_subject_labels,
        )
        from diffeoforge.reference_scipy_compat import estimator_adapter_source

        estimator_source = estimator_adapter_source(
            config, labels=manifest_subject_labels(source_manifest),
            restore_optimizer=restore_optimizer,
        )
        history_hash = None
        if (evidence.morphospace_history is not None and precision is None
                and config["output"].get("checkpoint_mode") == "compact_final_export"):
            history_hash = stage_history(
                evidence.morphospace_history, source_run, temp_directory,
                config["project"]["atlas_stop"], checkpoint_hash, copied_artifacts,
            )
        from diffeoforge.reference_stopping import stage_stopping

        stopping = stage_stopping(
            source_run, temp_directory, evidence, config, resolved_run_id, copied_artifacts,
        )
        rendered_adapter = (
            render_adapter(
                estimator_source, adapter_source(config, resume_hashes=resume_hashes),
                convergence_only=(
                    config["output"].get("checkpoint_mode") == "compact_convergence_export"
                ),
                convergence_reference=(
                    None if atlas_reference is not None else convergence_reference
                ),
                require_saved_reference=(inherited_reference is not None),
                morphospace_source=morphospace_adapter_source(
                    config, manifest_subject_labels(source_manifest),
                    reference=atlas_reference, require_saved=inherited_reference is not None,
                    previous_reference=(inherited_reference if optimizer_tolerance is not None
                                        else None),
                    optimizer_state=restore_optimizer,
                    objective_origin=evidence.continuation_origin_reference,
                    history_sha256=history_hash,
                    stopping=stopping,
                ),
            )
            if compact(config) else estimator_source
        )
        if _stage_export is None:
            from diffeoforge.pilot_preview_configuration import resume_adapter

            rendered_adapter = resume_adapter(
                config, len(manifest_subject_labels(source_manifest)), rendered_adapter,
                source_manifest["protected_artifacts"],
            )
        if rendered_adapter:
            adapter_path = temp_directory / "engine" / "sitecustomize.py"
            adapter_path.write_text(rendered_adapter, encoding="utf-8", newline="\n")
            copied_artifacts.append(adapter_path)
        if config["output"].get("process_control") == "linux_session_v1":
            from diffeoforge.reference_process_control import CONTROL_SOURCE

            control_path = temp_directory / "engine/backend_control.py"
            control_path.write_text(CONTROL_SOURCE, encoding="utf-8", newline="\n")
            copied_artifacts.append(control_path)
        optimization_path = temp_directory / "engine" / "optimization_parameters.xml"
        generate_resume_optimization_file(
            config,
            optimization_path,
        )
        staged_checkpoint = temp_directory / RESUME_CHECKPOINT_PATH
        _copy_and_verify(checkpoint_path, staged_checkpoint, checkpoint_hash)

        provenance = {
            "resume_version": RESUME_PROVENANCE_VERSION,
            "created_at": utc_now(),
            "source_run": {
                "run_id": source_manifest["run_id"],
                "path": str(source_run),
                "terminal_status": terminal_status,
            },
            "source_manifest": {
                "path": "manifest.json",
                "sha256": sha256_file(source_run / "manifest.json"),
            },
            "source_result": {
                "path": "result.json",
                "sha256": sha256_file(source_result_path),
            },
            "source_output_inventory": {
                "path": inventory_path.relative_to(source_run).as_posix(),
                "sha256": sha256_file(inventory_path),
            },
            "checkpoint": {
                "source_path": str(checkpoint_path),
                "staged_path": RESUME_CHECKPOINT_PATH.as_posix(),
                "execution_path": EXECUTION_CHECKPOINT_PATH.as_posix(),
                "bytes": checkpoint_path.stat().st_size,
                "sha256": checkpoint_hash,
            },
            "semantics": {
                "backend_id": BACKEND_ID,
                "backend_version": REFERENCE_DEFORMETRICA_VERSION,
                "restored": ["current_parameters", "current_iteration"],
                "reinitialized": [
                    "objective_baseline",
                    "gradient",
                    "line_search_step_sizes",
                ],
                "trajectory_continuity": "not_guaranteed",
            },
        }
        if quality:
            if sha256_file(source_run / "logs/deformetrica.log") != quality.source_log_sha256:
                raise ConfigurationError("The optimizer stop log changed during setup.")
            provenance["quality_continuation"] = quality.record()
        elif continuation:
            if sha256_file(source_run / "logs/deformetrica.log") != continuation.source_log_sha256:
                raise ConfigurationError("The native stop log changed during continuation setup.")
            provenance["tolerance_continuation"] = continuation.record()
        elif additional_iterations:
            provenance["iteration_extension"] = {
                "source_maximum_iterations": old_maximum,
                "additional_iterations": additional_iterations,
                "maximum_iterations": old_maximum + additional_iterations,
                "source_log_sha256": sha256_file(source_run / "logs" / "deformetrica.log"),
            }
        if convergence_reference is not None:
            provenance["convergence_reference"] = convergence_reference
        semantics = provenance["semantics"]
        objective_origin = evidence.continuation_origin_reference
        if objective_origin is not None:
            semantics["objective_origin_iteration"] = objective_origin["origin_iteration"]
        if convergence_reference is not None or objective_origin is not None or restore_optimizer:
            semantics["restored"].append("objective_baseline")
            semantics["reinitialized"].remove("objective_baseline")
        if restore_optimizer:
            semantics["restored"].extend(["gradient", "line_search_step_sizes"])
            semantics["reinitialized"] = []
            semantics["trajectory_continuity"] = "optimizer_state_restored"
        if precision is not None:
            provenance["precision_transition"] = {
                "source_precision": "float32",
                "successor_precision": "float64",
                "checkpoint_storage": "byte_identical_source",
                "model_arithmetic": "native_float64",
                "reference_evaluation": "recomputed_in_successor_precision",
            }
        if checkpoint_mode is not None:
            provenance["output_schedule_change"] = {
                "source_mode": source_manifest["effective_config"]["output"].get(
                    "checkpoint_mode", "native_full_outputs"
                ),
                "successor_mode": checkpoint_mode,
            }
        if refresh_origin:
            reference = evidence.continuation_origin_reference or atlas_reference
            if reference is None and (source_run / ORIGIN_PATH).is_file():
                reference = continuation_origin_reference(
                    source_run, source_manifest, provenance=None
                )
            tolerance = config["optimization"]["convergence_tolerance"]
            origin = temp_directory / ORIGIN_PATH
            _write_json_exclusive(origin, {
                "version": 1, "policy": config["project"].get("atlas_stop"),
                "convergence_tolerance": tolerance,
                "source_checkpoint_sha256": checkpoint_hash,
                "source_manifest_sha256": provenance["source_manifest"]["sha256"],
                "objective_reference": (
                    dict(reference, convergence_tolerance=tolerance) if reference else None
                ),
            })
            copied_artifacts.append(origin)
        _validate_resume_schema(provenance)
        provenance_path = temp_directory / RESUME_PROVENANCE_PATH
        _write_json_exclusive(provenance_path, provenance)
        if _stage_export is not None:
            copied_artifacts.append(_stage_export(temp_directory, provenance))

        protected_paths = [
            *copied_artifacts,
            optimization_path,
            staged_checkpoint,
            provenance_path,
        ]
        command_preview = build_command(config, final_directory)
        manifest = {
            "manifest_version": RUN_MANIFEST_VERSION,
            "run_id": resolved_run_id,
            "created_at": utc_now(),
            "project": source_manifest["project"],
            "source_config": source_manifest["source_config"],
            "backend": {**source_manifest["backend"], "contract_version": BACKEND_CONTRACT_VERSION},
            "effective_config": config,
            "input_count": source_manifest["input_count"],
            "inputs": source_manifest["inputs"],
            "protected_artifacts": [
                _artifact_record(temp_directory, path) for path in protected_paths
            ],
            "command_preview": command_preview.as_manifest(),
            "preparation_environment": preparation_environment(),
            "immutability_contract": {
                "manifest": "write-once with SHA-256 sidecar",
                "protected_artifacts": "verified before execution",
                "events": "append-only JSON Lines",
                "output": "must be empty before first execution",
                "run_directory": "never overwritten or reused",
            },
        }
        _validate_manifest_schema(manifest)
        manifest_path = temp_directory / "manifest.json"
        _write_json_exclusive(manifest_path, manifest)
        _write_text_exclusive(
            temp_directory / "manifest.sha256",
            f"{sha256_file(manifest_path)}  manifest.json\n",
        )
        _append_event(
            temp_directory / "events.jsonl",
            {
                "event": "prepared",
                "run_id": resolved_run_id,
                "resume_from": {
                    "run_id": source_manifest["run_id"],
                    "terminal_status": terminal_status,
                    "checkpoint_sha256": checkpoint_hash,
                },
            },
        )
        if _stage_export is not None:
            _verify_prepared_run_contents(temp_directory, expected_run_id=resolved_run_id)
        publish_directory_exclusive(temp_directory, final_directory)
    except Exception:
        _safe_cleanup_temporary_run(temp_directory, output_root)
        raise
    return final_directory


def run_status(run_directory: Path | str) -> Mapping[str, Any]:
    """Return the latest lifecycle state without modifying the run."""

    run_path = Path(run_directory).expanduser().resolve()
    manifest = _read_manifest(run_path)
    events = _read_events(run_path / "events.jsonl")
    result_path = run_path / "result.json"
    result = None
    if result_path.is_file():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ConfigurationError(f"Run result is not valid JSON: {result_path}") from error
    return {
        "run_id": manifest["run_id"],
        "run_directory": str(run_path),
        "status": events[-1]["event"],
        "event_count": len(events),
        "result": result,
    }
