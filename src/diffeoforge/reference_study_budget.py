"""Absolute per-run optimizer budgets for frozen pilot and validation studies."""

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
from diffeoforge.reference_runtime import launcher_identity
from diffeoforge.runs import (
    RESUME_CHECKPOINT_PATH,
    _read_manifest,
    run_status,
    verified_terminal_convergence,
    verify_prepared_run,
)


def set_study_iteration_budget(config: dict[str, Any], maximum_iterations: int) -> None:
    """Keep the optimizer's tolerance but remove the parent atlas's joint stop rule."""
    config["project"].pop("atlas_stop", None)
    config["optimization"].pop("line_search_profile", None)
    config["optimization"]["max_iterations"] = maximum_iterations


def verify_study_iteration_budget(config: Mapping[str, Any], maximum: object) -> int:
    """Verify the effective native limit, including any policy overriding the YAML cap."""
    project = config.get("project")
    policy = project.get("atlas_stop", {}) if isinstance(project, Mapping) else None
    optimization = config.get("optimization")
    if (
        type(maximum) is not int or maximum < 1
        or not isinstance(optimization, Mapping)
        or type(optimization.get("max_iterations")) is not int
        or not isinstance(policy, Mapping)
        or ("atlas_stop" in project and policy.get("mode") != OPTIMIZER_CONVERGENCE)
        or atlas_iteration_limit(config) != maximum
    ):
        raise ConfigurationError(
            "The effective iteration budget or stop rule differs from the frozen study. "
            "Create a new study with a positive finite optimizer limit."
        )
    return maximum


def verify_study_iteration_evidence(
    run: Path,
    config_path: Path,
    maximum: object,
    metrics: Mapping[str, object],
) -> None:
    """Bind reported effort to the same candidate and effective stop as the study."""
    manifest = _read_manifest(run)
    limit = verify_study_iteration_budget(manifest["effective_config"], maximum)
    final = metrics.get("final_iteration") if isinstance(metrics, Mapping) else None
    restored = run / RESUME_CHECKPOINT_PATH
    if (
        manifest["source_config"]["sha256"] != sha256_file(config_path)
        or type(final) is not int or not 0 <= final <= limit
        or type(metrics.get("maximum_iterations")) is not int
        or metrics["maximum_iterations"] != limit
        or (restored.is_file() and checkpoint_iteration(restored) > final)
    ):
        raise ConfigurationError("Candidate evidence differs from the frozen iteration budget.")


def _last_execution(
    runs: Path, attempts: int, previous_run: Path | None, prefix: str,
) -> Path | None:
    """Skip prelaunch failures only. A worker always stages its run atomically."""
    if previous_run is not None and (
        previous_run != (runs / f"{prefix}{attempts:02d}").resolve() or not previous_run.is_dir()
    ):
        raise ConfigurationError("The previous study attempt is missing or misplaced.")
    for attempt in range(attempts, 0, -1):
        candidate = runs / f"{prefix}{attempt:02d}"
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
    pilot: bool = False,
) -> DesktopReferenceLaunchRequest:
    """Check the frozen budget before recording a start or dispatching a worker."""
    prefix = "pilot-attempt-" if pilot else "attempt-"
    attempt_id = f"{prefix}{attempts + 1:02d}"
    runs = config_path.parent / "runs"
    destination = (runs / attempt_id).resolve()
    try:
        if sha256_file(config_path) != expected_config_sha256:
            raise ConfigurationError("The frozen study configuration has changed.")
        config = load_config(config_path)
        declared = manifest.get("pilot_max_iterations" if pilot else "maximum_iterations")
        maximum = verify_study_iteration_budget(config, declared)
        launcher = launcher_identity(config["runtime"]["launcher"])
        if launcher != manifest.get("launcher"):
            raise ConfigurationError("The launcher differs from the frozen study.")
        # A crash in run_started can precede atomic preparation of the attempt.
        # Still scan earlier attempts for a real checkpoint and its absolute cap.
        if orphaned and previous_run == runs / f"{prefix}{attempts:02d}":
            try:
                previous_run.lstat()
            except FileNotFoundError:
                previous_run = None
        previous_run = _last_execution(runs, attempts, previous_run, prefix)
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
            verify_study_iteration_budget(evidence.manifest["effective_config"], maximum)
            saved = checkpoint_iteration(evidence.checkpoint_path)
            if saved >= maximum:
                raise ConfigurationError("The checkpoint has exhausted the study iteration budget.")
            if pilot:
                # An older checkpoint would repeat iterations already spent before cancellation.
                rows, _, _ = verified_terminal_convergence(previous_run, evidence.result)
                restored = previous_run / RESUME_CHECKPOINT_PATH
                if ((rows and rows[-1].iteration > saved)
                        or (restored.is_file() and checkpoint_iteration(restored) > saved)):
                    raise ConfigurationError("The checkpoint predates a previous iteration.")
            return request
    except (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError,
            DesktopReferencePrelaunchError) as error:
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
