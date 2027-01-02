"""Explicit NEW regional-run finite accepted guard composition.

Historical prepared runs and ordinary atlas/PCA processes retain their exact
rendered bytes. Native finite objective/gradient/line-search values are untouched.
"""

import hashlib
import json
from pathlib import Path

from diffeoforge.config import ConfigurationError
from diffeoforge.reference_guard_assets import C5_SOURCE, RUNTIME_PROFILE, RUNTIME_SOURCE

VERSION = "new-regional-c5-v1"
DECLARATION = {"version": VERSION, "scope": "new_single_specimen_probe", "recovery": "none"}
C5_SHA256 = "c5acaa4fa961d2f413978dd798d8576c9c89ec49e793d4700acd1e597196b58e"
POINTER_POLICY = "atomic-windows-retry-v1"
_POINTER_SHA256 = "8042dc43d3f0d3a93b0bbff4ebb2342042ae524d8c5449e03ce55467fd266cff"

# The standalone Python 3.8 runtime cannot import the desktop atomic I/O module.
# Only retry publication of the identical, already sealed pointer. A permanent
# failure still reaches the guard's terminal best_state_persistence_failed path.
_PUBLISH_POINTER = b"""            try:
                for attempt in range(12):
                    try:
                        os.replace(temporary,self.root/'best-latest.json')
                        break
                    except PermissionError as error:
                        if attempt == 11 or getattr(error,'winerror',None) not in (5,32,33):
                            raise
                        import time
                        time.sleep(min(0.01 * 2**attempt, 0.25))
            except BaseException:
                try:
                    temporary.unlink()
                except OSError:
                    pass
                raise
"""


def observer_source(config):
    """Keep earlier prepared runs byte-identical and bind new writes to the policy."""
    if hashlib.sha256(C5_SOURCE).hexdigest() != C5_SHA256:
        raise ConfigurationError("Packaged qualified C5 source differs")
    provenance = config.get("project", {}).get("parameter_provenance", {})
    if "guard_pointer_policy" not in provenance:
        return C5_SOURCE
    from diffeoforge.reference_ordinary_guard import DECLARATION as ORDINARY

    if (provenance["guard_pointer_policy"] != POINTER_POLICY
            or declaration(config) not in (DECLARATION, ORDINARY)):
        raise ConfigurationError("Invalid guarded pointer publication policy")
    rename = b"            os.replace(temporary,self.root/'best-latest.json')\n"
    if C5_SOURCE.count(rename) != 1:
        raise ConfigurationError("Cannot identify the guarded pointer publication")
    source = C5_SOURCE.replace(rename, _PUBLISH_POINTER)
    if hashlib.sha256(source).hexdigest() != _POINTER_SHA256:
        raise ConfigurationError("Guarded pointer publication source differs")
    return source


def declaration(config):
    return config.get("project", {}).get("parameter_provenance", {}).get("finite_accepted_guard")


def clear_runtime_markers(config):
    """Remove the complete regional runtime contract from a cohort staging config."""
    from diffeoforge.reference_python_child_isolation import declaration as child_isolation
    from diffeoforge.reference_surface_gather import DOUBLE_GATHER

    child_isolation(config)
    provenance = config.get("project", {}).get("parameter_provenance", {})
    if (provenance.get("surface_gather") == DOUBLE_GATHER
            and "production_profile" not in config.get("runtime", {})):
        # Float64 applies only to this regional adaptive optimization.
        config["runtime"]["precision"] = "float32"
    for name in (
        "finite_accepted_guard", "pilot_review", "pilot_live_preview", "pilot_transport",
        "surface_gather", "regional_conditioning", "python_child_isolation",
        "execution_profile", "guard_pointer_policy",
    ):
        provenance.pop(name, None)


def mark_new_configuration(config):
    """Called only while writing a newly created candidate configuration."""
    from diffeoforge.regional_fit import declaration as regional
    from diffeoforge.regional_fit import read_plan

    provenance = config["project"].get("parameter_provenance", {})
    from diffeoforge.reference_ordinary_guard import DECLARATION as ORDINARY

    if provenance.get("finite_accepted_guard") == ORDINARY:
        from diffeoforge.reference_ordinary_guard import validate

        validate(config)
        return
    if not regional(config):
        clear_runtime_markers(config)
        return
    plan = read_plan(config)
    if (
        plan["execution_scope"] != "single_specimen_probe"
        or config["optimization"]["method"] != "lbfgs"
        or not config["optimization"]["freeze_template"]
        or not config["optimization"]["freeze_control_points"]
    ):
        raise ConfigurationError("New regional guard requires frozen single-form L-BFGS")
    if not config["model"]["deformation"].get("initial_control_points"):
        raise ConfigurationError(
            "New guarded regional runs require explicit recoverable original control points"
        )
    provenance["finite_accepted_guard"] = dict(DECLARATION)
    # New attempts run to their native stop/cap without a timed review pause.
    # A seed can carry the old declaration; never inherit it into a new plan.
    # Rendering an already prepared historical plan still honors its contract.
    provenance.pop("pilot_review", None)
    from diffeoforge.reference_surface_gather import DECLARATION as GATHER

    provenance["surface_gather"] = dict(GATHER)


def extend_engine_files(config, subject_count, rendered):
    from diffeoforge.reference_python_child_isolation import validate as validate_children
    from diffeoforge.reference_surface_gather import validate_execution_profile

    validate_children(config)
    profile = validate_execution_profile(config)
    entry = declaration(config)
    from diffeoforge.reference_ordinary_guard import DECLARATION as ORDINARY

    if entry == ORDINARY:
        from diffeoforge.reference_ordinary_guard import extend_engine_files as ordinary

        return ordinary(config, subject_count, rendered)
    if entry is None:
        provenance = config.get("project", {}).get("parameter_provenance", {})
        if "guard_pointer_policy" in provenance:
            raise ConfigurationError("Pointer publication requires an accepted-state guard")
        if any(provenance.get(k) for k in (
            "pilot_review", "surface_gather", "regional_conditioning",
        )):
            raise ConfigurationError(
                "Review/surface indexing requires the regional finite accepted guard"
            )
        return rendered
    from diffeoforge.regional_fit import read_plan

    if (
        entry != DECLARATION
        or subject_count != 1
        or read_plan(config) is None
        or config["optimization"]["method"] != "lbfgs"
        or not config["optimization"]["freeze_template"]
        or not config["optimization"]["freeze_control_points"]
    ):
        raise ConfigurationError("Invalid explicitly guarded regional run")
    if not config["model"]["deformation"].get("initial_control_points"):
        raise ConfigurationError("Guard requires explicit recoverable original control points")
    result = dict(rendered)
    body = result.get("sitecustomize.py", b"").decode("utf-8")
    if "_df_message_compat" not in body or "_df_minimize" not in body:
        raise ConfigurationError("Guard requires the existing message compatibility adapter")
    result["finite_accepted_guard.py"] = observer_source(config)
    result["regional_guard_runtime.py"] = RUNTIME_SOURCE
    policy = {
        "version": VERSION,
        "scope": dict(DECLARATION),
        "initializer": (
            "staged_momenta"
            if config["model"]["deformation"].get("initial_momenta")
            else "native_zero"
        ),
        "modules": {
            name: hashlib.sha256(result[name]).hexdigest()
            for name in ("finite_accepted_guard.py", "regional_guard_runtime.py")
        },
        "runtime": RUNTIME_PROFILE,
    }
    gather = config["project"].get("parameter_provenance", {}).get("surface_gather")
    if gather is not None:
        from diffeoforge import reference_surface_gather as surface

        if gather == surface.DOUBLE_GATHER:
            from diffeoforge.reference_python_child_isolation import declaration as isolation

            if not isolation(config) or config["runtime"]["precision"] != "float64":
                raise ConfigurationError("Guarded Float64 surfaces require isolated Float64 runs")
            source = surface.DOUBLE_SOURCE
        elif gather == surface.LEGACY_DECLARATION:
            source = surface.LEGACY_SOURCE
        elif gather == surface.DECLARATION:
            source = surface.SOURCE
        else:
            raise ConfigurationError("Unsupported deterministic CPU surface gather declaration")
        if "production_profile" in config["runtime"]:
            if gather == surface.LEGACY_DECLARATION:
                raise ConfigurationError("Historical axes cannot be mixed with production")
            source = surface.production_source(gather)
        result["cpu_surface_gather.py"] = source
        policy["surface_gather"] = dict(
            declaration=dict(gather), sha256=hashlib.sha256(source).hexdigest()
        )
    if profile:
        from diffeoforge.reference_varifold import LOCAL_PROFILE, source_for

        if profile == LOCAL_PROFILE:
            plan = read_plan(config)
            kinds = {obj["id"]: obj["kind"] for obj in plan["objects"]}
            if (not plan.get("residual") or kinds.get("focus") != "SurfaceMesh"
                    or kinds.get("protect") != "Landmark"):
                raise ConfigurationError("Local probes require a residual, focus and protection")
        payload = source_for(profile, config)
        result["fused_varifold.py"] = payload
        policy["fused_varifold"] = dict(
            profile=profile, sha256=hashlib.sha256(payload).hexdigest()
        )
    coordinates = config['project'].get('parameter_provenance', {}).get('regional_conditioning')
    if coordinates:
        policy['coordinates'] = dict(coordinates,
            physical_gradient_stopping='coordinate_gtol=physical_gtol*lambda_min/sqrt(3N)',
            native_objective_and_gradient_unchanged=True)
    result["guard-policy.json"] = (
        json.dumps(policy, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode()
    body += "\nfrom pathlib import Path as _df_guard_Path\n"
    conditioning = config['project'].get('parameter_provenance', {}).get('regional_conditioning')
    if conditioning:
        from diffeoforge.regional_coordinate_assets import SOURCE as CONDITION_SOURCE
        from diffeoforge.regional_coordinates import validate

        validate(config)
        source = Path(conditioning['matrix'])
        payload = source.read_bytes()
        if hashlib.sha256(payload).hexdigest() != conditioning['sha256']:
            raise ConfigurationError('Conditioning matrix identity changed')
        result['linear_conditioning.py'] = CONDITION_SOURCE
        result['conditioning.npy'] = payload
        body += "from linear_conditioning import bind as _df_condition_bind\n"
        body += "from deformetrica.core.estimators import scipy_optimize as _df_condition_native\n"
        body += (
            "if (_df_condition_native.minimize is not _df_message_compat\n"
            "        and _df_condition_native.minimize is not _df_minimize):\n"
            "    raise ValueError('Unexpected pre-conditioning native alias')\n"
            "_df_message_compat = _df_condition_bind(\n"
            "    _df_message_compat,\n"
            "    _df_guard_Path(__file__).resolve().parent / 'conditioning.npy',\n"
            + "    " + repr(conditioning['sha256']) + ",\n"
            "    trace_path=_df_guard_Path(__file__).resolve().parent.parent\n"
            "        / 'logs/conditioning-receipt.json')\n"
        )
        body += "_df_scipy.minimize = _df_message_compat\n"
        body += "_df_condition_native.minimize = _df_message_compat\n"
    body += "import finite_accepted_guard as _df_guard\n"
    body += "from regional_guard_runtime import install as _df_guard_install\n"
    body += (
        "_df_guard_context = _df_guard_install(_df_guard_Path(__file__).resolve().parent, "
        "_df_guard, compatible_minimize=_df_message_compat, raw_minimize=_df_minimize)\n"
    )
    if gather is not None:
        body += "from cpu_surface_gather import install as _df_gather_install\n"
        body += "_df_gather_install(_df_guard_context)\n"
    if profile:
        body += "from fused_varifold import install as _df_varifold_install\n"
        body += "_df_varifold_install(_df_guard_context)\n"
    review = config["project"].get("parameter_provenance", {}).get("pilot_review")
    if review is not None:
        from diffeoforge.pilot_review_assets import DECLARATION as REVIEW
        from diffeoforge.pilot_review_assets import SOURCE

        if review != REVIEW:
            raise ConfigurationError("Unsupported pilot review declaration")
        result["pilot_review_runtime.py"] = SOURCE
        body += "from pilot_review_runtime import install as _df_review_install\n"
        body += "_df_review_install(_df_guard_context, _df_guard)\n"
    from diffeoforge.reference_python_child_isolation import after_parent_setup

    body = after_parent_setup(config, body)
    result["sitecustomize.py"] = (
        '"""New regional finite accepted guard v1; fail-closed setup."""\ntry:\n'
        + "\n".join("    " + line for line in body.splitlines())
        + "\nexcept BaseException:\n    import os, sys, traceback\n"
        "    try:\n        traceback.print_exc()\n        sys.stderr.flush()\n"
        "    finally:\n        os._exit(1)\n"
    ).encode()
    return result


def reject_guarded_resume(config):
    if declaration(config) is not None:
        raise ConfigurationError(
            "A guarded regional trial has no automatic restore/resume contract. "
            "Its immutable best accepted parameters remain saved; a separately "
            "authorized NEW trial can explicitly use that state without claiming "
            "restored SciPy Hessian or line-search memory."
        )
