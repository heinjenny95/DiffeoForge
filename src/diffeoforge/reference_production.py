"""Versioned numerical contract for newly initialized surface projects."""

from __future__ import annotations

import hashlib
import json

PROFILE = "surface-f64-v1"


def active(config):
    return config.get("runtime", {}).get("production_profile") == PROFILE


def field_profile(config):
    """Portable mathematical contract across pilot, cohort and shared-field stages."""
    return {"production_profile": PROFILE} if active(config) else {}


def check_transfer(config, protocol):
    if config["runtime"].get("production_profile") != protocol.get("production_profile"):
        raise ValueError("Field and destination use different numerical profiles")


def matching_controls(field, expected):
    import numpy as np

    if active(field.run_report.manifest["effective_config"]):
        return np.array_equal(field.control_points, expected)
    return np.allclose(field.control_points, expected, rtol=0, atol=5.000001e-7)


def validate(config):
    from diffeoforge.config import ConfigurationError
    from diffeoforge.pilot_transport import eligible, selected
    from diffeoforge.reference_surface_blocks import PROFILES as blocks

    runtime = config.get("runtime", {})
    if "pilot_transport" in config.get("project", {}).get("parameter_provenance", {}):
        if not selected(config) or not eligible(config):
            raise ConfigurationError("Invalid pilot transport for this numerical configuration")
    if "surface_reduction" in runtime and (
        not active(config) or runtime["surface_reduction"] not in blocks
    ):
        raise ConfigurationError("Invalid surface reduction for historical or incompatible runs")
    if "production_profile" in runtime and (
        not active(config) or runtime.get("precision") != "float64"
        or "numerical_profile" in runtime
        or runtime.get("device") == "cuda" and runtime.get("kernel_backend") != "keops"
    ):
        raise ConfigurationError("Invalid production numerical profile or precision")


def default_stop(config, count, *, historical=False):
    """Bind the rule only at a new joint boundary, preserving any saved policy."""
    from diffeoforge.reference_atlas_handoff import initialization
    from diffeoforge.reference_atlas_stop import (
        DEFAULT_JOINT_MODE,
        OPTIMIZER_CONVERGENCE,
        atlas_stop_available,
        independent_policy,
        stop_policy,
    )

    if not active(config) or count < 2 or not atlas_stop_available(config):
        return
    # Independent calibration and resampling arms deliberately clear the parent
    # quality policy. They use the same optimizer checkpoint codec without a
    # joint observer. A learned full-cohort handoff starts a new joint history.
    provenance = config["project"].get("parameter_provenance", {})
    if "recommendation" in provenance and not initialization(config):
        return
    if "atlas_stop" not in config["project"]:
        config["project"]["atlas_stop"] = (
            stop_policy(OPTIMIZER_CONVERGENCE) if historical
            else independent_policy(DEFAULT_JOINT_MODE)
        )


def shooting_source(config):
    from diffeoforge.pilot_transport import profile, selected

    settings = {"runtime": config.get("runtime", {})}
    if selected(config):
        settings["project"] = {"parameter_provenance": {"pilot_transport": profile(config)}}
    return adapter_source(settings)


def verify_source(run, config, *, exact=False):
    """Prevent reusing a field with a different algorithm, even at the same dtype."""
    from diffeoforge.config import ConfigurationError

    validate(config)
    path = run / "engine/sitecustomize.py"
    body = path.read_text(encoding="utf-8") if path.is_file() else ""
    if active(config):
        # The checkpoint wrapper can indent the complete site adapter.
        if (f"# {PROFILE} {implementation(config)}" not in body
                or exact and f"# numerical-settings {fingerprint(config)}" not in body
                or repr(native_source(config)) not in body):
            raise ConfigurationError("Missing or incompatible production numerical adapter")
    elif f"# {PROFILE} " in body:
        raise ConfigurationError("Production adapter cannot be used with a historical config")


def native_source(config):
    """Return a self-contained implementation for the pinned native process."""
    from diffeoforge import (
        pilot_transport,
        reference_production_native,
        reference_rk2,
        reference_surface_blocks,
    )

    if not active(config):
        return ""
    dense = ""
    batch = ""
    if config["runtime"].get("device") == "cuda":
        from diffeoforge import reference_joint_batch
        from diffeoforge.reference_joint_curvature import PROFILE as curvature
        from diffeoforge.reference_production_keops import DENSE

        dense = DENSE
        profile = config.get("optimization", {}).get("line_search_profile")
        if profile in (reference_joint_batch.PROFILE, curvature):
            batch = reference_joint_batch.SOURCE
    return (
        f"PROFILE = {PROFILE!r}\n"
        + reference_production_native.SOURCE
        + dense
        + reference_surface_blocks.native_source(config)
        + pilot_transport.rk2_source(config)
        + "\ninstall()\n"
        + reference_rk2.DOUBLE_EXPORT
        + batch
    )


def implementation(config):
    """Bind the deployed arithmetic, including the GA decision procedure."""
    source = native_source(config)
    if config.get("optimization", {}).get("method") == "gradient_ascent":
        from diffeoforge.reference_gradient_search import solver_source
        from diffeoforge.reference_joint_curvature import optimizer_source
        from diffeoforge.reference_morphospace_native import NATIVE_SOURCE, REPORT_VERSION
        from diffeoforge.reference_morphospace_stopping import metric_source

        # Observer-only changes have their own digest and do not identify
        # the arithmetic producing the saved gradient or optimizer history.
        source += solver_source(config) + optimizer_source(config) + metric_source(historical=True)
        source += NATIVE_SOURCE + str(REPORT_VERSION)
    source += "atlas-point-to-surface-v2"
    return hashlib.sha256(source.encode()).hexdigest()


def fingerprint(config):
    """Exact execution identity. The separate optimizer signature permits a new stop."""
    from diffeoforge.pilot_transport import PROFILE as screening

    settings = {key: config.get(key) for key in ("model", "optimization", "runtime")}
    project = config.get("project", {})
    settings["stop"] = project.get("atlas_stop")
    provenance = project.get("parameter_provenance", {})
    if "pilot_transport" in provenance and provenance["pilot_transport"] != screening:
        settings["pilot_transport"] = provenance["pilot_transport"]
    for key in ("execution_profile", "regional_fit", "regional_conditioning", "surface_gather"):
        settings[key] = provenance.get(key)
    settings["implementation"] = implementation(config)
    payload = json.dumps(settings, sort_keys=True, allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def adapter_source(config):
    """Fail closed even when Python's site module would swallow an error."""
    if not active(config):
        return ""
    return (
        f"\n# {PROFILE} {implementation(config)}\n"
        f"# numerical-settings {fingerprint(config)}\n"
        "try:\n"
        f"    exec({native_source(config)!r}, {{'__name__': '_df_production'}})\n"
        "except BaseException:\n"
        "    import os, traceback\n"
        "    traceback.print_exc()\n"
        "    os._exit(1)\n"
    )
