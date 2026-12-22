from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from diffeoforge import subprocess_policy

ROOT = Path(__file__).resolve().parents[1]


class _StartupInfo:
    def __init__(self) -> None:
        self.dwFlags = 0
        self.wShowWindow = -1


@pytest.fixture
def windows_policy(monkeypatch) -> None:
    monkeypatch.setattr(subprocess_policy, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        subprocess_policy.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False
    )
    monkeypatch.setattr(
        subprocess_policy.subprocess, "STARTF_USESHOWWINDOW", 0x00000001, raising=False
    )
    monkeypatch.setattr(subprocess_policy.subprocess, "SW_HIDE", 0, raising=False)
    monkeypatch.setattr(
        subprocess_policy.subprocess, "STARTUPINFO", _StartupInfo, raising=False
    )


def _assert_hidden(options, extra_flags=0):
    assert options["creationflags"] == 0x08000000 | extra_flags
    assert options["startupinfo"].dwFlags & 0x00000001
    assert options["startupinfo"].wShowWindow == 0


def test_hidden_windows_process_kwargs_combine_flags_and_hide_window(windows_policy) -> None:
    options = subprocess_policy.hidden_windows_process_kwargs(creationflags=0x00000200)
    _assert_hidden(options, 0x00000200)


def test_hidden_launch_preserves_only_the_requested_leases(windows_policy) -> None:
    handles = [17, 26]
    options = subprocess_policy.hidden_windows_process_kwargs(
        creationflags=0x00000200, handle_list=handles,
    )
    handles.append(35)
    _assert_hidden(options, 0x00000200)
    assert options["startupinfo"].lpAttributeList == {"handle_list": [17, 26]}


def test_mesh_filter_launch_is_hidden(windows_policy, monkeypatch) -> None:
    from diffeoforge import mesh_filter_worker

    launch = Mock(side_effect=OSError("synthetic launch failure"))
    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(OSError, match="synthetic launch failure"):
        mesh_filter_worker.run_mesh_filter("distances")
    _assert_hidden(launch.call_args.kwargs)


def test_assistant_launch_is_hidden_and_below_normal_priority(
    windows_policy, monkeypatch, tmp_path
) -> None:
    from diffeoforge import pilot_assistant_model as assistant

    monkeypatch.setattr(assistant, "_home", lambda: tmp_path)
    monkeypatch.setattr(assistant, "_verified_model", lambda root: root / "model.gguf")
    monkeypatch.setattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000, raising=False)
    launch = Mock(side_effect=OSError("synthetic launch failure"))
    monkeypatch.setattr(subprocess, "run", launch)
    assert assistant.generate("How do I review this fit?", (), "") is None
    _assert_hidden(launch.call_args.kwargs, subprocess.BELOW_NORMAL_PRIORITY_CLASS)


def test_hidden_windows_process_kwargs_are_empty_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(subprocess_policy, "os", SimpleNamespace(name="posix"))

    assert subprocess_policy.hidden_windows_process_kwargs(creationflags=123) == {}


@pytest.mark.skipif(os.name != "nt", reason="Windows console-allocation evidence")
def test_hidden_windows_process_kwargs_prevent_child_console_allocation() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import ctypes; print(int(ctypes.windll.kernel32.GetConsoleWindow()))",
        ],
        capture_output=True,
        text=True,
        check=False,
        **subprocess_policy.hidden_windows_process_kwargs(),
    )

    assert completed.returncode == 0
    assert completed.stdout.strip() == "0"


def test_every_production_subprocess_call_uses_hidden_windows_policy() -> None:
    violations: list[str] = []
    source_root = ROOT / "src" / "diffeoforge"
    for path in sorted(source_root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        def is_launcher(value):
            return (
                isinstance(value, ast.Attribute)
                and isinstance(value.value, ast.Name)
                and value.value.id == "subprocess"
                and value.attr in {"run", "Popen"}
            )

        aliases = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = node.args
                positional = [*args.posonlyargs, *args.args]
                defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
                for arg, default in zip(
                    [*positional, *args.kwonlyargs], [*defaults, *args.kw_defaults], strict=True
                ):
                    if is_launcher(default):
                        aliases.add(arg.arg)
            elif isinstance(node, ast.Assign) and is_launcher(node.value):
                aliases.update(t.id for t in node.targets if isinstance(t, ast.Name))
            elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                aliases.update(n.asname or n.name for n in node.names
                               if n.name in {"run", "Popen"})
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not (is_launcher(node.func)
                    or isinstance(node.func, ast.Name) and node.func.id in aliases):
                continue
            guarded = any(
                keyword.arg is None
                and isinstance(keyword.value, ast.Call)
                and isinstance(keyword.value.func, ast.Name)
                and keyword.value.func.id == "hidden_windows_process_kwargs"
                for keyword in node.keywords
            )
            if not guarded:
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno}")

    assert violations == []
