"""Independent, run-bound stopping choices for the reference atlas."""

from pathlib import Path

from diffeoforge.config import ConfigurationError, load_config, validate_schema

OPTIMIZER_CONVERGENCE = "optimizer_convergence"
DIFFEOFORGE_TOLERANCE = "diffeoforge_tolerance"
DEFORMETRICA_TOLERANCE = "deformetrica_tolerance"
NATIVE_PRESETS = {DIFFEOFORGE_TOLERANCE: 1e-6, DEFORMETRICA_TOLERANCE: 1e-4}
MORPHOSPACE_STABILITY = "morphospace_stability"
DEFAULT_JOINT_MODE = MORPHOSPACE_STABILITY
_UNSPECIFIED = object()
MORPHOSPACE_STABILITY_UNLIMITED = "morphospace_stability_unlimited"
ITERATION_TARGET = "iteration_target"
_MODES = (OPTIMIZER_CONVERGENCE, MORPHOSPACE_STABILITY, ITERATION_TARGET)
DEFORMETRICA_CONVERGENCE = "deformetrica_convergence"
GRADIENT_CONVERGENCE = "gradient_convergence"
DEFORMETRICA_CONVERGENCE_UNLIMITED = "deformetrica_convergence_unlimited"
GRADIENT_CONVERGENCE_UNLIMITED = "gradient_convergence_unlimited"
UNLIMITED_CHOICES = {
    DEFORMETRICA_CONVERGENCE: DEFORMETRICA_CONVERGENCE_UNLIMITED,
    GRADIENT_CONVERGENCE: GRADIENT_CONVERGENCE_UNLIMITED,
    MORPHOSPACE_STABILITY: MORPHOSPACE_STABILITY_UNLIMITED,
}
_BASE_MODES = {choice: mode for mode, choice in UNLIMITED_CHOICES.items()}
DEFAULT_GRADIENT_TOLERANCE = 1e-6
DEFORMETRICA_TOLERANCES = (1e-4, 1e-6)
INDEPENDENT_VERSION = 3
INDEPENDENT_MODES = (
    DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE, MORPHOSPACE_STABILITY, ITERATION_TARGET,
)
LONG_WINDOW_ITERATIONS = 400
_STABILITY_WINDOWS = {
    "window_iterations": 200,
    "long_window_iterations": LONG_WINDOW_ITERATIONS,
    "check_interval": 25,
    "cohort_threshold_percent": 1.0,
    "specimen_threshold_percent": 2.0,
}


def validate_stability_windows(policy, *, historical=False):
    """Validate fixed settings even when reading an old manifest without a policy schema."""
    for key, expected in _STABILITY_WINDOWS.items():
        if historical and key == "long_window_iterations" and key not in policy:
            continue
        value = policy.get(key)
        if (value != expected or type(value) is bool
                or (type(expected) is int and type(value) is not int)):
            raise ConfigurationError("Atlas stopping requires the fixed 200/400-iteration policy.")


def stop_policy(mode, *, unlimited_iterations=False):
    """Return the unversioned policy used for historical runs."""
    if mode not in _MODES:
        raise ConfigurationError("Unknown atlas stopping mode.")
    if type(unlimited_iterations) is not bool or (
        unlimited_iterations and mode != MORPHOSPACE_STABILITY
    ):
        raise ConfigurationError("Uncapped legacy atlases require morphospace stability.")
    policy = {"mode": mode, **_STABILITY_WINDOWS}
    if unlimited_iterations:
        policy["unlimited_iterations"] = True
    return policy


def independent(policy):
    """The version belongs to a joint policy, never to an optimizer tolerance."""
    return isinstance(policy, dict) and policy.get("version") == INDEPENDENT_VERSION


def independent_policy(mode, *, tolerance=None, unlimited_iterations=_UNSPECIFIED, monitor=True):
    """Only stability defaults to no cap. Joint convergence rules require explicit opt-in."""
    if mode not in INDEPENDENT_MODES or type(monitor) is not bool:
        raise ConfigurationError("Invalid joint stopping mode or monitoring setting.")
    if unlimited_iterations is _UNSPECIFIED:
        unlimited_iterations = mode == MORPHOSPACE_STABILITY
    if type(unlimited_iterations) is not bool or (
        unlimited_iterations and mode not in UNLIMITED_CHOICES
    ):
        raise ConfigurationError("Only a joint convergence or stability rule can omit the limit.")
    policy = {
        "version": INDEPENDENT_VERSION, "mode": mode, "monitor": monitor, **_STABILITY_WINDOWS,
    }
    if mode in (DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE):
        deformetrica = mode == DEFORMETRICA_CONVERGENCE
        if tolerance is None:
            tolerance = DEFORMETRICA_TOLERANCES[0] if deformetrica else DEFAULT_GRADIENT_TOLERANCE
        if type(tolerance) not in (int, float) or not 0 < tolerance < float("inf"):
            raise ConfigurationError("A positive finite joint convergence tolerance is required.")
        if deformetrica and tolerance not in DEFORMETRICA_TOLERANCES:
            raise ConfigurationError("Choose 1e-4 or 1e-6 for Deformetrica convergence.")
        try:
            policy["tolerance"] = float(tolerance)
        except OverflowError as error:
            raise ConfigurationError("The joint convergence tolerance is too large.") from error
    elif tolerance is not None:
        raise ConfigurationError("This stopping rule does not use a convergence tolerance.")
    if unlimited_iterations:
        policy["unlimited_iterations"] = True
    return policy


def validate_independent_policy(policy):
    """Validate all policy fields on untrusted manifests or continuation requests."""
    if not independent(policy) or type(policy["version"]) is not int:
        raise ConfigurationError("Unsupported joint stopping policy version.")
    validate_stability_windows(policy)
    if policy != independent_policy(
        policy.get("mode"), tolerance=policy.get("tolerance"),
        unlimited_iterations=policy.get("unlimited_iterations", False),
        monitor=policy.get("monitor"),
    ):
        raise ConfigurationError("Invalid joint stopping policy settings.")


def project_tolerance(config):
    """Return the tolerance used before choosing a joint optimizer preset."""
    policy = config["project"].get("atlas_stop", {})
    return policy.get("project_convergence_tolerance",
                      config["optimization"]["convergence_tolerance"])


def base_mode(choice):
    """Keep the iteration cap independent of the mathematical stopping rule."""
    return _BASE_MODES.get(choice, choice)


def _unlimited(policy):
    if policy.get("unlimited_iterations") is not True:
        return False
    mode = policy.get("mode")
    if not isinstance(mode, str) or mode not in UNLIMITED_CHOICES or (
        mode != MORPHOSPACE_STABILITY and not independent(policy)
    ):
        raise ConfigurationError("This atlas stopping rule requires an iteration limit.")
    return True


def policy_choice(policy):
    """Include the effective cap in the setup and continuation choice."""
    return UNLIMITED_CHOICES[policy["mode"]] if _unlimited(policy) else policy.get("mode")


def atlas_stop_choice(config):
    """Return the setup choice represented by a saved policy."""
    policy = config.get("project", {}).get("atlas_stop", {})
    choice = policy_choice(policy)
    if choice == OPTIMIZER_CONVERGENCE:
        for preset, value in NATIVE_PRESETS.items():
            if config["optimization"]["convergence_tolerance"] == value:
                return preset
    return choice


def atlas_iteration_limit(config):
    """Return the effective joint limit. Individual initialization keeps its budget."""
    if _unlimited(config["project"].get("atlas_stop", {})):
        return None
    return int(config["optimization"]["max_iterations"])


def atlas_stop_available(config):
    project = config.get("project", {})
    provenance = project.get("parameter_provenance", {})
    calibration = provenance.get("recommendation", {}).get("calibration_plan", {})
    return (
        config["runtime"]["backend"] == "deformetrica_reference"
        and config["optimization"]["method"] == "gradient_ascent"
        and config["output"].get("checkpoint_mode", "compact_final_export")
        == "compact_final_export"
        and not any(key in provenance for key in (
            "regional_fit", "finite_accepted_guard", "final_export_recovery"
        ))
        and calibration.get("execution_scope") != "single_specimen_probe"
    )


def independent_available(config):
    """Limit the new contract to joint production atlases, excluding study arms."""
    from diffeoforge.reference_atlas_handoff import initialization
    from diffeoforge.reference_production import active

    provenance = config.get("project", {}).get("parameter_provenance", {})
    return active(config) and atlas_stop_available(config) and (
        "recommendation" not in provenance or initialization(config) is not None
        or "atlas_stop" in config["project"]
    )


def validate_atlas_stop(config, *, subject_count=None):
    if "atlas_stop" not in config["project"]:
        return
    if not atlas_stop_available(config) or (subject_count is not None and subject_count < 2):
        raise ConfigurationError(
            "Atlas stopping choices require a full-cohort GradientAscent atlas with final export."
        )
    policy = config["project"]["atlas_stop"]
    if "version" in policy:
        validate_independent_policy(policy)
        if not independent_available(config):
            raise ConfigurationError("Independent stopping requires a joint production atlas.")
    elif "unlimited_iterations" in policy and (
        policy["unlimited_iterations"] is not True or policy["mode"] != MORPHOSPACE_STABILITY
    ):
        raise ConfigurationError("Uncapped legacy atlases require morphospace stability.")


def _linked_choice(config):
    choice = atlas_stop_choice(config)
    policy = config["project"].get("atlas_stop")
    if independent(policy):
        suffix = f"-{policy['tolerance']!r}" if "tolerance" in policy else ""
        return f"v{INDEPENDENT_VERSION}-{choice}{suffix}"
    return choice


def choose_atlas_stop(config_path, mode, *, tolerance=None, unlimited_iterations=_UNSPECIFIED):
    """Save a sibling choice and preserve the original project and pilot evidence."""
    from diffeoforge.reference_atlas_handoff import _write_linked_atlas_config

    path = Path(config_path).resolve()
    config = load_config(path)
    original = project_tolerance(config)
    previous = _linked_choice(config)
    recorded = config["project"].get("atlas_stop", {})
    if unlimited_iterations is _UNSPECIFIED:
        # A saved bounded policy omits the flag. Preserve it when reselecting
        # the same rule, including on an unversioned configuration.
        unlimited_iterations = (
            recorded.get("unlimited_iterations", False) if recorded.get("mode") == mode
            else mode == MORPHOSPACE_STABILITY
        )
    if independent_available(config):
        if recorded.get("mode") == mode and tolerance is None:
            tolerance = recorded.get("tolerance")
        policy = independent_policy(
            mode, tolerance=tolerance, unlimited_iterations=unlimited_iterations,
            monitor=recorded.get("monitor", True),
        )
        optimizer_tolerance = original
    else:
        if tolerance is not None:
            raise ConfigurationError("Joint tolerances require a production atlas.")
        optimizer_tolerance = NATIVE_PRESETS.get(mode, original)
        rule = OPTIMIZER_CONVERGENCE if mode in NATIVE_PRESETS else mode
        policy = stop_policy(rule, unlimited_iterations=unlimited_iterations)
        if optimizer_tolerance != original:
            policy["project_convergence_tolerance"] = original
    if (config["project"].get("atlas_stop") == policy
            and config["optimization"]["convergence_tolerance"] == optimizer_tolerance):
        return path
    config["optimization"]["convergence_tolerance"] = optimizer_tolerance
    config["project"]["atlas_stop"] = policy
    validate_schema(config)
    validate_atlas_stop(config)
    stem = path.stem.removesuffix(f"-stop-{previous}") if previous else path.stem
    for other in (*_MODES, *NATIVE_PRESETS, *UNLIMITED_CHOICES.values()):
        stem = stem.removesuffix(f"-stop-{other}")
    choice = _linked_choice(config)
    return _write_linked_atlas_config(config, path.with_name(f"{stem}-stop-{choice}.yaml"))
