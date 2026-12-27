"""Absolute per-run optimizer budgets for frozen validation studies."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.desktop.reference_prelaunch import (
    DesktopReferenceLaunchRequest,
    DesktopReferencePrelaunchError,
    bind_reference_resume_launch_request,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_stop import OPTIMIZER_CONVERGENCE, atlas_iteration_limit
from diffeoforge.reference_final_export_recovery import checkpoint_iteration
from diffeoforge.runs import run_status, verify_prepared_run


def set_study_iteration_budget(config: dict[str, Any], maximum_iterations: int) -> None:
    """Keep the optimizer's tolerance but remove the parent atlas's joint stop rule."""
    config["project"].pop("atlas_stop", None)
    config["optimization"]["max_iterations"] = maximum_iterations


def _check_budget(config: Mapping[str, Any], maximum: object) -> int:
    mode = config["project"].get("atlas_stop", {}).get("mode")
    if (
        type(maximum) is not int or maximum < 1
        or atlas_iteration_limit(config) != maximum
        or mode not in (None, OPTIMIZER_CONVERGENCE)
    ):
        raise ConfigurationError(
            "The effective iteration budget or stop rule differs from the frozen study. "
            "Create a new study with a positive finite optimizer limit."
        )
    return maximum


def _last_execution(runs: Path, attempts: int, previous_run: Path | None) -> Path | None:
    """Skip prelaunch failures only. A worker always stages its run atomically."""
    if previous_run is not None and (
        previous_run != (runs / f"attempt-{attempts:02d}").resolve() or not previous_run.is_dir()
    ):
        raise ConfigurationError("The previous study attempt is missing or misplaced.")
    for attempt in range(attempts, 0, -1):
        candidate = runs / f"attempt-{attempt:02d}"
        if not candidate.exists():
            continue
        if (candidate / "events.jsonl").is_file() and run_status(candidate)["status"] == "prepared":
            # A cancellation after staging can only be skipped with pristine
            # protected artifacts, a prepared lifecycle and no execution output.
            verify_prepared_run(candidate)
            continue
        # Fail closed even for incomplete execution evidence. A failed prelaunch
        # can leave an empty destination or unrelated application diagnostics.
        markers = ("manifest.json", "events.jsonl", "result.json", "logs", "output", "resume")
        if any((candidate / marker).exists() for marker in markers):
            return candidate
    return None


def study_launch_request(
    *,
    request_id: str,
    config_path: Path,
    expected_config_sha256: str,
    manifest: Mapping[str, Any],
    attempts: int,
    previous_run: Path | None,
    orphaned: bool,
    error_type: type[ConfigurationError],
) -> DesktopReferenceLaunchRequest:
    """Check the frozen budget before recording a start or dispatching a worker."""
    attempt_id = f"attempt-{attempts + 1:02d}"
    runs = config_path.parent / "runs"
    destination = (runs / attempt_id).resolve()
    launcher = manifest["launcher"]
    try:
        if sha256_file(config_path) != expected_config_sha256:
            raise ConfigurationError("The frozen study configuration has changed.")
        maximum = _check_budget(load_config(config_path), manifest.get("maximum_iterations"))
        # A crash in run_started can precede atomic preparation of the attempt.
        # Still scan earlier attempts for a real checkpoint and its absolute cap.
        if orphaned and previous_run == runs / f"attempt-{attempts:02d}":
            try:
                previous_run.lstat()
            except FileNotFoundError:
                previous_run = None
        previous_run = _last_execution(runs, attempts, previous_run)
        if previous_run is not None:
            # Deformetrica compares its restored iteration with the absolute cap.
            # Do not subtract the checkpoint iteration or request an extension.
            request, evidence = bind_reference_resume_launch_request(
                previous_run, request_id=request_id, run_id=attempt_id,
            )
            if (
                request.expected_config_sha256 != expected_config_sha256
                or request.destination != destination
                or request.launcher != launcher
            ):
                raise ConfigurationError("The checkpoint does not belong to this study run.")
            _check_budget(evidence.manifest["effective_config"], maximum)
            if checkpoint_iteration(evidence.checkpoint_path) >= maximum:
                raise ConfigurationError("The checkpoint has exhausted the study iteration budget.")
            return request
    except (OSError, ValueError, DesktopReferencePrelaunchError) as error:
        raise error_type(f"Cannot verify study iteration budget or checkpoint: {error}") from error
    return DesktopReferenceLaunchRequest(
        request_id=request_id,
        config_path=config_path,
        destination=destination,
        run_id=attempt_id,
        expected_config_sha256=expected_config_sha256,
        launcher_engine=launcher.get("engine"),
        launcher_image=launcher.get("image"),
        launcher_type=str(launcher["type"]),
        launcher_distribution=launcher.get("distribution"),
        launcher_executable=launcher.get("executable"),
    )
