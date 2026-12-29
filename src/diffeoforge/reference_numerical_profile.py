"""Opt-in, fresh CPU experiments with separate precision and transport contracts."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from textwrap import indent

import yaml

from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.mesh import sha256_file, vtk_point_type
from diffeoforge.reference_current_precision import SOURCE
from diffeoforge.reference_rk2 import DOUBLE_EXPORT
from diffeoforge.reference_rk2 import SOURCE as RK2_SOURCE

VERSION = "current-cpu-baseline-v1"
FLOAT64_VERSION = "current-cpu-f64-v1"
RK2_VERSION = "current-cpu-rk2-v1"
FLOAT64_RK2_VERSION = "current-cpu-f64-rk2-v1"
_DOUBLE = (FLOAT64_VERSION, FLOAT64_RK2_VERSION)
_CORRECTED_RK2 = (RK2_VERSION, FLOAT64_RK2_VERSION)
CONTRACT = "engine/numerical-profile.json"
START = "output/numerical-start.json"
# SHA-256 of sorted JSON mapping relative *.py names to their file SHA-256.
# All 91 sources of the tested distribution, including SurfaceMesh and RK2.
BACKEND = {
    "sources_sha256": "6a1ba4a861148cdad3f7a3ca0b7817dc7c5a64a2a307fcc0973cc7e015637be5",
    "packages": {
        "deformetrica": "4.3.0",
        "numpy": "1.24.4",
        "scipy": "1.10.1",
        "torch": "1.6.0+cpu",
        "pykeops": "1.4.1",
    },
}


def validate(config):
    """Also used for programmatic configurations which bypass the outer schema."""
    runtime = config["runtime"]
    if "numerical_profile" not in runtime:
        return
    profile = runtime["numerical_profile"]
    if (
        not isinstance(profile, dict)
        or set(profile) != {"version", "initial_log_likelihood"}
        or profile["version"] not in (VERSION, FLOAT64_VERSION, *_CORRECTED_RK2)
    ):
        raise ConfigurationError("Invalid numerical experiment profile")
    initial = profile["initial_log_likelihood"]
    double = profile["version"] in _DOUBLE
    limit = sys.float_info.max if double else 3.4028234663852886e38
    if type(initial) not in (int, float) or not -limit <= initial <= 0:
        raise ConfigurationError("Invalid numerical experiment starting objective")
    if profile["version"] in _CORRECTED_RK2:
        deformation = config["model"]["deformation"]
        grid = deformation.get("timepoints")
        if deformation.get("use_rk2") is not True or type(grid) is not int or grid < 2:
            raise ConfigurationError("Corrected RK2 requires RK2 and at least two timepoints")
    optim = config["optimization"]
    provenance = config["project"].get("parameter_provenance", {})
    if (
        runtime["device"] != "cpu"
        or runtime["kernel_backend"] != "torch"
        or runtime["precision"] != ("float64" if double else "float32")
        or any(type(runtime[k]) is not int or runtime[k] != 1 for k in ("threads", "processes"))
        or config["model"]["attachment"]["type"] != "current"
        or optim["method"] != "gradient_ascent"
        or optim["freeze_template"] is not False
        or optim["freeze_control_points"] is not False
        or optim["max_iterations"] != 100
        or optim["max_line_search_iterations"] != 10
        or optim["convergence_tolerance"] != 0.0001
        or config["output"].get("checkpoint_mode", "compact_final_export") != "compact_final_export"
        or any(
            k in provenance
            for k in (
                "execution_profile",
                "finite_accepted_guard",
                "regional_fit",
                "surface_gather",
                "pilot_live_preview",
                "pilot_review",
                "regional_conditioning",
            )
        )
        or "atlas_stop" in config["project"]
    ):
        raise ConfigurationError("Numerical experiment requires the matching joint CPU settings")


def _retains_experiment(root: Path) -> bool:
    """Detect an experiment even after removing its manifest declaration and contract."""
    if (root / START).exists():
        return True
    for name in (
        "engine/sitecustomize.py",
        "config/effective-config.yaml",
        "config/source-config.yaml",
    ):
        path = root / name
        if not path.is_file():
            continue
        if not path.resolve().is_relative_to(root.resolve()):
            raise ConfigurationError("Numerical experiment evidence escapes the run directory")
        payload = path.read_bytes()
        if name == "engine/sitecustomize.py":
            if b"def _df_baseline_backend(" in payload:
                return True
        elif b"numerical_profile" in payload:
            # Historical YAML may predate the current schema. A comment or file name
            # mentioning the field does not declare a profile.
            try:
                value = yaml.safe_load(payload)
            except yaml.YAMLError as error:
                raise ConfigurationError("Cannot verify numerical profile declaration") from error
            runtime = value.get("runtime") if isinstance(value, dict) else None
            if isinstance(runtime, dict) and "numerical_profile" in runtime:
                return True
    return False


def reject_experimental_shooting(config, source_run: Path):
    """A replay may supply its own config independently of the source field."""
    if (
        "numerical_profile" in config.get("runtime", {})
        or (source_run / CONTRACT).exists()
        or _retains_experiment(source_run)
    ):
        raise ConfigurationError("Numerical experiments are limited to fresh estimation")


def validate_surfaces(config, paths):
    """VTK rounds ASCII coordinates to the declared type before the backend sees them."""
    if config["runtime"]["numerical_profile"]["version"] in _DOUBLE:
        for path in paths:
            if vtk_point_type(path) != "double":
                raise ConfigurationError(f"Float64 experiments require VTK POINTS double: {path}")


def contract(config, artifacts):
    """Same ordered inputs and engine bytes in the dry run and actual preparation."""
    validate(config)
    model = config["model"]
    deformation = model["deformation"]
    runtime = config["runtime"]
    record = {
        "profile": runtime["numerical_profile"],
        "backend": BACKEND,
        "precision": runtime["precision"],
        "target_geometry_precision": runtime["precision"],
        "seed": runtime["random_seed"],
        "attachment": model["attachment"],
        "solver": "rk2" if deformation["use_rk2"] else "euler",
        "timepoints": deformation["timepoints"],
        "optimization": config["optimization"],
        "artifacts": [
            {"path": row["path"], "sha256": row["sha256"]}
            for row in artifacts
            if row["path"] != CONTRACT
        ],
    }
    version = runtime["numerical_profile"]["version"]
    if version in _DOUBLE:
        record["current_adapter_sha256"] = hashlib.sha256(SOURCE.encode()).hexdigest()
        record["target_cache"] = "recompute_from_coordinates"
    if version in _CORRECTED_RK2:
        record["rk2_adapter_sha256"] = hashlib.sha256(RK2_SOURCE.encode()).hexdigest()
        record["transport"] = "heun_stored_endpoints"
    if version == FLOAT64_RK2_VERSION:
        record["surface_export_sha256"] = hashlib.sha256(DOUBLE_EXPORT.encode()).hexdigest()
    return (json.dumps(record, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def verify_contract(root, manifest, *, before_launch=False):
    """Reject upgrades or downgrades of a prepared run, including detached copies."""
    # Metadata-only recovery can verify a subset of a historical manifest.
    # Check for the opt-in or its protected asset before requiring a full config.
    config = manifest.get("effective_config", {})
    artifacts = manifest["protected_artifacts"]
    asset = root / CONTRACT
    if "numerical_profile" not in config.get("runtime", {}):
        if asset.exists() or any(row["path"] == CONTRACT for row in artifacts):
            raise ConfigurationError("Numerical experiment contract mismatch")
        if _retains_experiment(root):
            raise ConfigurationError("Numerical experiment declaration was removed")
        return
    validate(config)
    paths = {r["path"]: r["sha256"] for r in artifacts}
    if (
        len(paths) != len(artifacts)
        or not {
            CONTRACT,
            "config/source-config.yaml",
            "config/effective-config.yaml",
            "engine/sitecustomize.py",
        }
        <= paths.keys()
        or not asset.is_file()
        or asset.resolve() != asset
        or asset.read_bytes() != contract(config, artifacts)
    ):
        raise ConfigurationError("Numerical experiment contract mismatch")
    staged = load_config(root / "config/effective-config.yaml")
    original = load_config(root / "config/source-config.yaml")
    if (
        json.dumps(staged, sort_keys=True) != json.dumps(config, sort_keys=True)
        or original["runtime"] != config["runtime"]
        or original["optimization"] != config["optimization"]
        or manifest["source_config"]["sha256"] != paths["config/source-config.yaml"]
    ):
        raise ConfigurationError("Numerical experiment configuration mismatch")
    rows = manifest["inputs"]
    ordered = [
        r["path"]
        for r in artifacts
        if r["path"].startswith(
            (
                "input/template/",
                "input/subjects/",
            )
        )
    ]
    if (
        len(rows) < 3
        or len(rows) != manifest["input_count"]["subjects"] + 1
        or ordered != [r["staged_path"] for r in rows]
        or any(paths[p] != r["geometry"]["sha256"] for p, r in zip(ordered, rows, strict=True))
        or [r["role"] for r in rows] != ["template"] + ["subject"] * (len(rows) - 1)
    ):
        raise ConfigurationError("Numerical experiment input order or identity changed")
    validate_surfaces(config, (root / p for p in ordered))
    from diffeoforge.backends.deformetrica_reference import render_engine_file_bytes

    deformation = config["model"]["deformation"]

    def staged_input(key, folder):
        if not deformation.get(key):
            return None
        name = f"input/{folder}/{Path(deformation[key]).name}"
        if name not in paths:
            raise ConfigurationError("Numerical experiment lacks protected initialization")
        return Path("..") / name

    expected = render_engine_file_bytes(
        config,
        Path("..") / ordered[0],
        [Path("..") / p for p in ordered[1:]],
        staged_input("initial_control_points", "control-points"),
        staged_input("initial_momenta", "momenta"),
    )
    if any(
        f"engine/{name}" not in paths or (root / "engine" / name).read_bytes() != payload
        for name, payload in expected.items()
    ):
        raise ConfigurationError("Numerical experiment engine differs from the frozen settings")
    if (root / "resume").exists():
        raise ConfigurationError("Numerical experiments require a fresh run")
    if (root / "result.json").is_file() and not before_launch:
        result = json.loads((root / "result.json").read_bytes())
        if result.get("status") == "completed":
            verify_backend(result.get("backend_environment", {}))
            if not verify_start(root, config):
                raise ConfigurationError("Inconsistent numerical start record")


# The probe runs before the started event. Repeat it in the estimator interpreter
# because the Python executable beside a launcher is not proof of what it runs.
_PROBE = f"""
import hashlib, importlib.metadata, importlib.util, json, pathlib
def _df_baseline_backend():
    base = pathlib.Path(importlib.util.find_spec("deformetrica").origin).parent
    files = {{path.relative_to(base).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in base.rglob("*.py")}}
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    packages = {tuple(BACKEND["packages"])!r}
    return dict(sources_sha256=digest,
                packages={{name: importlib.metadata.version(name) for name in packages}})
"""

PROBE = _PROBE + "value['numerical_backend'] = _df_baseline_backend()\n"


def verify_backend(probe):
    if (
        not isinstance(probe, dict)
        or probe.get("probe_status") != "verified"
        or probe.get("numerical_backend") != BACKEND
        or probe.get("packages") != BACKEND["packages"]
    ):
        raise ConfigurationError("Numerical experiment backend unavailable or changed")


def _start(config, digest):
    profile = config["runtime"]["numerical_profile"]
    return dict(
        version=profile["version"],
        contract_sha256=digest,
        initial_log_likelihood=float(profile["initial_log_likelihood"]),
    )


def verify_start(root, config):
    """A launcher that skipped the run-local adapter cannot report success."""
    path = root / START
    try:
        expected = _start(config, sha256_file(root / CONTRACT))
        return (
            path.resolve() == path
            and path.read_bytes() == json.dumps(expected, sort_keys=True).encode()
        )
    except OSError:
        return False


def observer(config):
    """Observe the native first evaluation before any proposal. Never replace its value."""
    validate(config)
    profile = config["runtime"]["numerical_profile"]
    expected = float(profile["initial_log_likelihood"])
    extension = ""
    if profile["version"] in _DOUBLE:
        extension = (
            "_df_current = {}\n"
            f"exec(compile({SOURCE!r}, '<{FLOAT64_VERSION}>', 'exec'), _df_current)\n"
            "_df_current['install']()\n"
        )
    if profile["version"] in _CORRECTED_RK2:
        extension += (
            "_df_rk2 = {}\n"
            f"exec(compile({RK2_SOURCE!r}, '<{RK2_VERSION}>', 'exec'), _df_rk2)\n"
            "_df_rk2['install'](require_rk2=True)\n"
        )
    if profile["version"] == FLOAT64_RK2_VERSION:
        extension += f"exec(compile({DOUBLE_EXPORT!r}, '<double-surface-export>', 'exec'), {{}})\n"
    body = (
        _PROBE
        + f"""
if _df_baseline_backend() != {BACKEND!r}:
    raise RuntimeError("Numerical experiment backend changed")
"""
        + extension
        + f"""\
from deformetrica.core.estimators.gradient_ascent import GradientAscent as _df_baseline_ga
_df_original_evaluate = _df_baseline_ga._evaluate_model_fit
def _df_check_start(self, parameters, with_grad=False):
    result = _df_original_evaluate(self, parameters, with_grad=with_grad)
    if not getattr(self, '_df_start_seen', False):
        initial = float(result[0] + result[1])
        if not with_grad or self.current_iteration != 0 or initial != {expected!r}:
            raise RuntimeError("Numerical experiment starting objective mismatch")
        digest = hashlib.sha256(pathlib.Path({CONTRACT!r}).read_bytes()).hexdigest()
        record = dict(version={profile["version"]!r}, contract_sha256=digest,
                      initial_log_likelihood=initial)
        with open({START!r}, 'xb') as f:
            f.write(json.dumps(record, sort_keys=True).encode())
        self._df_start_seen = True
    return result
_df_baseline_ga._evaluate_model_fit = _df_check_start
"""
    )
    return (
        "try:\n" + indent(body, "    ") + "\nexcept BaseException:\n    import os, traceback\n"
        "    traceback.print_exc()\n    os._exit(1)\n"
    )
