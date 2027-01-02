"""Offline tests for the managed first-fit cache. No compiler or GPU required."""

import ast
import os
import runpy
import signal
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from diffeoforge import reference_runtime
from diffeoforge.reference_production_keops import DENSE

SCRIPT = Path(__file__).parents[1] / "distribution/windows/warm-kernels.py"


@pytest.fixture
def helper():
    return runpy.run_path(str(SCRIPT))["prepare"].__globals__


def test_cache_expressions_match_production(helper):
    ast.parse(SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 8))
    names = {"FORMULA", "ALIASES", "CURRENT_FORMULA", "CURRENT_ALIASES"}
    for node in ast.parse(DENSE).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in names:
                assert helper[name] == ast.literal_eval(node.value)
                names.remove(name)
    assert not names


@pytest.mark.parametrize("gpu", [True, False])
@pytest.mark.parametrize("status", [0, 1])
def test_prepare_uses_selected_interpreter_and_child_only_environment(
    helper, monkeypatch, gpu, status
):
    popen = MagicMock()
    child = popen.return_value.__enter__.return_value
    child.wait.return_value = status
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setenv("USE_CUDA", "0")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "3")
    assert helper["prepare"](gpu) is (status == 0)
    args = popen.call_args.args[0]
    engine = (reference_runtime.MANAGED_GPU_EXECUTABLE if gpu
              else reference_runtime.MANAGED_WSL_EXECUTABLE)
    assert Path(args[0]) == Path(engine).with_name("python")
    assert args[1:] == ["-I", "-B", str(SCRIPT), "gpu" if gpu else "cpu", "--worker"]
    env = popen.call_args.kwargs["env"]
    assert env["OMP_NUM_THREADS"] == "1"
    if gpu:
        assert env["CUDA_VISIBLE_DEVICES"] == "0" and "USE_CUDA" not in env
        assert env["CC"] == "/usr/bin/gcc-12"
        assert env["CXX"] == env["CUDAHOSTCXX"] == "/usr/bin/g++-12"
    else:
        assert env["CUDA_VISIBLE_DEVICES"] == "-1" and env["USE_CUDA"] == "0"
    assert os.environ["CUDA_VISIBLE_DEVICES"] == "3" and os.environ["USE_CUDA"] == "0"


def test_preparation_timeout_is_confined_to_its_compiler_group(helper, monkeypatch):
    popen = MagicMock()
    child = popen.return_value.__enter__.return_value
    child.wait.side_effect = subprocess.TimeoutExpired("warmup", 1200)
    stop = MagicMock()
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(os, "killpg", stop, raising=False)
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    assert not helper["prepare"](True)
    assert popen.call_args.kwargs["start_new_session"] is True
    child.wait.assert_called_once_with(timeout=1200)
    stop.assert_called_once_with(child.pid, signal.SIGKILL)
