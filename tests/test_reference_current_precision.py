"""Run-local Float64 Current contract and optional pinned CPU integration checks."""

import ast
import hashlib
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_reference_numerical_profile import experiment, reseal

from diffeoforge import reference_numerical_profile as profile
from diffeoforge import runs
from diffeoforge.backends.deformetrica_reference import validate_reference_config
from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_current_precision import SOURCE
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

PROBE = Path(__file__).resolve().parents[1] / "tools/probe_current_precision.py"
NATIVE_PYTHON = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")


def corrected(tmp_path, rk2=True):
    path = experiment(tmp_path, rk2=rk2)
    config = load_config(path)
    config["runtime"]["precision"] = "float64"
    config["runtime"]["numerical_profile"]["version"] = "current-cpu-f64-v1"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    for mesh in (tmp_path / "meshes").glob("*.vtk"):
        mesh.write_bytes(mesh.read_bytes().replace(b"POINTS 4 float", b"POINTS 4 double"))
    return path


def test_baseline_observer_remains_byte_identical(tmp_path):
    observer = profile.observer(load_config(experiment(tmp_path)))
    assert hashlib.sha256(observer.encode()).hexdigest() == (
        "2d4b8e3a0b1ccc1f3939247e1af222f445a6b22233068020f3ab000a7d287227"
    )


@pytest.mark.parametrize("rk2", [False, True])
def test_double_assets_bound_to_profile_and_start(tmp_path, rk2):
    path = corrected(tmp_path, rk2)
    plan = plan_reference_preparation(path, run_id="corrected")
    run = runs.prepare_run_against_plan(path, plan)
    manifest = runs.verify_prepared_run(run)
    record = json.loads((run / profile.CONTRACT).read_bytes())
    assert record["target_geometry_precision"] == record["precision"] == "float64"
    assert record["current_adapter_sha256"] == hashlib.sha256(SOURCE.encode()).hexdigest()
    assert record["target_cache"] == "recompute_from_coordinates"
    assert record["solver"] == ("rk2" if rk2 else "euler")
    assert b"<dtype>float64</dtype>" in (run / "engine/model.xml").read_bytes()
    hook = (run / "engine/sitecustomize.py").read_text(encoding="utf-8")
    assert repr(SOURCE) in hook
    ast.parse(hook, feature_version=(3, 8))
    config = manifest["effective_config"]
    start = dict(
        version=profile.FLOAT64_VERSION,
        initial_log_likelihood=-1.125,
        contract_sha256=sha256_file(run / profile.CONTRACT),
    )
    for version in (profile.VERSION, profile.FLOAT64_VERSION):
        start["version"] = version
        (run / profile.START).write_bytes(json.dumps(start, sort_keys=True).encode())
        assert profile.verify_start(run, config) == (version == profile.FLOAT64_VERSION)


@pytest.mark.parametrize("change", ["baseline", "remove", "single", "varifold", "cuda"])
def test_double_is_opt_in_current_cpu_only(tmp_path, change):
    config = load_config(corrected(tmp_path))
    runtime = config["runtime"]
    if change == "baseline":
        runtime["numerical_profile"]["version"] = profile.VERSION
    elif change == "remove":
        del runtime["numerical_profile"]
    elif change == "single":
        runtime["precision"] = "float32"
    elif change == "varifold":
        config["model"]["attachment"]["type"] = "varifold"
    else:
        runtime["device"] = "cuda"
    with pytest.raises(ConfigurationError):
        validate_schema(config)
    if change != "remove":
        with pytest.raises(ConfigurationError):
            validate_reference_config(config)


@pytest.mark.parametrize("name", ["template.vtk", "subject-b.vtk"])
def test_double_rejects_vtk_rounding_before_launch(tmp_path, name):
    path = corrected(tmp_path)
    mesh = tmp_path / "meshes" / name
    raw = mesh.read_bytes().replace(b"POINTS 4 double", b"POINTS 4 float")
    mesh.write_bytes(raw)
    for prepare in (plan_reference_preparation, runs.prepare_run):
        with pytest.raises(ConfigurationError, match="VTK POINTS double"):
            prepare(path, run_id="rounded")
        assert mesh.read_bytes() == raw


def test_resealed_hook_cannot_disable_double_arithmetic(tmp_path):
    run = runs.prepare_run(corrected(tmp_path), run_id="corrected")
    manifest = runs.verify_prepared_run(run)
    hook = run / "engine/sitecustomize.py"
    hook.write_bytes(hook.read_bytes().replace(b"_df_current['install']()", b"pass"))
    artifacts = manifest["protected_artifacts"]
    for path in (hook, run / profile.CONTRACT):
        if path != hook:
            path.write_bytes(profile.contract(manifest["effective_config"], artifacts))
        row = next(item for item in artifacts if item["path"] == path.relative_to(run).as_posix())
        row.update(sha256=sha256_file(path), bytes=path.stat().st_size)
    reseal(run, manifest)
    with pytest.raises(ConfigurationError, match="engine differs"):
        runs.verify_prepared_run(run)


def test_current_source_and_probe_support_frozen_python():
    for source in (SOURCE, PROBE.read_text(encoding="utf-8")):
        ast.parse(source, feature_version=(3, 8))


@pytest.fixture(scope="module")
def current():
    pytest.importorskip("torch")
    namespace = {}
    exec(compile(SOURCE, "<current>", "exec"), namespace)
    return namespace["_current"]


@pytest.mark.parametrize("shift", [0.0] + [2.0**-k for k in range(0, 25, 4)])
def test_current_and_derivative_with_stale_target(current, shift):
    import math

    import torch

    class Gaussian:
        width = 1.0

        def convolve(self, x, y, p):
            squared = ((x[:, None] - y) ** 2).sum(dim=-1)
            return torch.exp(-squared / self.width**2) @ p

    xyz = torch.tensor([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=torch.float64)
    source = SimpleNamespace(points=xyz, connectivity=[[0, 1, 2]])
    target = SimpleNamespace(points=xyz.clone(), connectivity=[[0, 1, 2]], norm=torch.tensor(37.0))
    kernel = Gaussian()
    delta = torch.tensor(shift, dtype=torch.float64, requires_grad=True)
    points = xyz + delta * xyz.new_tensor([0, 0, 1])
    value = current(points, source, target, kernel)
    (grad,) = torch.autograd.grad(value, delta)
    assert grad.dtype == value.dtype == torch.float64
    assert value.item() == pytest.approx(-0.5 * math.expm1(-(shift**2)), rel=1e-9, abs=0)
    assert grad.item() == pytest.approx(shift * math.exp(-(shift**2)), rel=1e-12, abs=0)
    target.points[:, 2] += shift
    assert current(points, source, target, kernel).item() == 0
    target.connectivity[0].reverse()
    assert current(points, source, target, kernel).item() == pytest.approx(1.0, abs=1e-14)
    target.points[:, 2] += 0.125
    for kernel.width in (1.0, 0.5, 1.0):
        expected = 0.5 * (1 + math.exp(-((0.125 / kernel.width) ** 2)))
        assert current(points, source, target, kernel).item() == pytest.approx(expected, abs=1e-14)


if NATIVE_PYTHON is not None:

    def test_native_current_precision_and_optimizer(tmp_path):
        assert Path(NATIVE_PYTHON).is_absolute()
        adapter = tmp_path / "adapter.py"
        adapter.write_text(SOURCE, encoding="utf-8")
        result = subprocess.run(
            [NATIVE_PYTHON, "-IB", str(PROBE), str(adapter)],
            cwd=tmp_path,
            env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "MKL_CBWR": "COMPATIBLE"},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            **hidden_windows_process_kwargs(),
        )
        assert result.returncode == 0, result.stderr
