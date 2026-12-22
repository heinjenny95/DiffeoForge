"""Exercise the actual pytest XML writer in a fresh interpreter."""

import os
import shutil
import socket
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest


@pytest.mark.parametrize("hostname_error", [False, True])
def test_junit_export_avoids_windows_platform_probes(tmp_path, hostname_error):
    shutil.copyfile(Path(__file__).with_name("conftest.py"), tmp_path / "conftest.py")
    (tmp_path / "test_sample.py").write_text("def test_sample(): pass\n", encoding="utf-8")
    # A cached uname() can hide WMI access. Guard the entry point itself, and
    # check that other plugins still see the original binding during export.
    probe = """
import platform, socket, sys
import pytest
from _pytest import junitxml

def node():
    if sys.platform == "win32":
        raise AssertionError("JUnit requested a Windows platform probe")
    return "native-host"

def unavailable():
    raise OSError("hostname unavailable")

class Observer:
    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self):
        assert platform.node is node
        if sys.argv[1] == "True":
            socket.gethostname = unavailable

platform.node = node
rc = pytest.main(["-q", "--junitxml=report.xml"], plugins=[Observer()])
assert junitxml.platform is platform and platform.node is node
sys.exit(rc)
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(hostname_error)],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_ADDOPTS": ""},
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).decode(errors="replace")
    suite = ET.parse(tmp_path / "report.xml").find("testsuite")
    assert suite is not None and suite.attrib["tests"] == "1"
    expected = "native-host"
    if sys.platform == "win32":
        expected = "" if hostname_error else socket.gethostname()
    assert suite.attrib["hostname"] == expected
