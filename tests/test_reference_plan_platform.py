"""Reference plans must not open WMI while identifying Windows."""

import json
import platform
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_reference_preparation_plan import ROOT, _project, _tree_inventory

from diffeoforge import preparation_platform as host
from diffeoforge.reference_preparation_plan import (
    plan_reference_preparation,
    render_reference_preparation_plan_html,
)


def _windows(monkeypatch, build=26200, product_type=1):
    win = SimpleNamespace(
        major=10,
        minor=0,
        build=build,
        product_type=product_type,
        service_pack_major=0,
        service_pack_minor=0,
        # The kernel DLL can report a different build than the running OS.
        platform_version=(10, 0, 26100),
    )
    monkeypatch.setattr(
        host, "sys", SimpleNamespace(platform="win32", getwindowsversion=lambda: win)
    )
    return win


@pytest.mark.parametrize(
    ("build", "product_type", "release"),
    [
        (19045, 1, "10"),
        (21999, 1, "10"),
        (22000, 1, "11"),
        (17763, 3, "2019Server"),
        (20348, 2, "2022Server"),
        (26100, 3, "2025Server"),
    ],
)
def test_windows_release_boundaries(monkeypatch, build, product_type, release):
    _windows(monkeypatch, build, product_type)
    if sys.version_info < (3, 12):
        # The 3.11 platform string groups these NT 10.0 builds under Windows-10.
        release = "10"
    elif (
        release == "2025Server" and ((10, 0, 26100), release) not in platform._WIN32_SERVER_RELEASES
    ):
        # Early 3.12 and 3.13 patch releases used the previous server label.
        release = "2022Server"
    assert host.planner_platform() == f"Windows-{release}-10.0.{build}-SP0"


def test_planner_keeps_the_os_build_and_service_pack(monkeypatch):
    win = _windows(monkeypatch)
    win.service_pack_major = 1
    win.service_pack_minor = 2
    release, pack = ("10", "1") if sys.version_info < (3, 12) else ("11", "1.2")
    assert host.planner_platform() == f"Windows-{release}-10.0.26200-SP{pack}"


def test_missing_release_tables_keep_product_family_and_build_without_wmi(monkeypatch):
    monkeypatch.setattr(host, "_CLIENTS", ())
    monkeypatch.setattr(host, "_SERVERS", ())
    win = _windows(monkeypatch)
    assert host.planner_platform() == "Windows-Client-10.0.26200-SP0"
    win.product_type = 3
    assert host.planner_platform() == "Windows-Server-10.0.26200-SP0"


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_other_systems_keep_the_interpreter_description(monkeypatch, system):
    monkeypatch.setattr(host, "sys", SimpleNamespace(platform=system))
    monkeypatch.setattr(platform, "platform", lambda: f"{system}-native")
    assert host.planner_platform() == f"{system}-native"


@pytest.mark.parametrize("operation", ["plan", "report", "repeat"])
def test_windows_planning_never_probes_wmi(tmp_path, monkeypatch, operation):
    root = _project(tmp_path)
    before = _tree_inventory(root)
    _windows(monkeypatch)

    def unexpected(*args, **kwargs):
        pytest.fail("Planning must not query Windows through platform or WMI")

    for name in ("platform", "uname", "machine", "win32_ver", "_wmi_query"):
        monkeypatch.setattr(platform, name, unexpected, raising=False)

    plan = plan_reference_preparation(root / "atlas.yaml", run_id="offline")
    release = "10" if sys.version_info < (3, 12) else "11"
    assert plan["planner"]["platform"] == f"Windows-{release}-10.0.26200-SP0"
    if operation == "report":
        assert plan["planner"]["platform"] in render_reference_preparation_plan_html(plan)
    if operation == "repeat":
        assert plan_reference_preparation(root / "atlas.yaml", run_id="offline") == plan
    assert _tree_inventory(root) == before


@pytest.mark.parametrize("html", [False, True])
def test_reference_plan_cli_blocks_windows_probes_in_the_child(tmp_path: Path, html):
    root = _project(tmp_path)
    config, report = root / "atlas.yaml", root / "review.html"
    # This guard must run in the subprocess, before importing the CLI. Simulate
    # only the metadata source on non-Windows hosts, keeping real path semantics.
    bootstrap = """
import platform, runpy, sys
from types import SimpleNamespace
from diffeoforge import preparation_platform as host

def forbidden(*args, **kwargs):
    raise AssertionError("Unexpected Windows platform lookup")

if sys.platform != "win32":
    win = SimpleNamespace(major=10, minor=0, build=26200, product_type=1,
                          service_pack_major=0, service_pack_minor=0)
    host.sys = SimpleNamespace(platform="win32", getwindowsversion=lambda: win)
else:
    # On Unix, uuid legitimately calls uname() while importing the CLI.
    platform.uname = forbidden
platform._wmi_query = platform.platform = forbidden
runpy.run_module("diffeoforge", run_name="__main__", alter_sys=True)
"""
    command = [sys.executable, "-c", bootstrap, "reference-plan", str(config), "--run-id", "probe"]
    if html:
        command.extend(["--report", str(report)])
    result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    plan = json.loads(result.stdout.decode("ascii"))
    assert plan["planner"]["platform"].startswith("Windows-")
    assert not (root / "runs").exists()
    if html:
        assert report.read_bytes().decode("utf-8") == render_reference_preparation_plan_html(plan)
    else:
        assert not report.exists() and not result.stderr
