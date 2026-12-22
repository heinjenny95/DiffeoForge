"""Only a child may load the native mesh plugins, including during qualification."""

import importlib.metadata
import json
import platform
import runpy
import sys
import tomllib
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
PIN = "pymeshlab==2025.7.post1"


def test_desktop_extras_and_both_builders_install_the_same_mesh_wheel():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert PIN in project["optional-dependencies"]["desktop"]
    assert not any("pymeshlab" in d.lower() for d in project["dependencies"])
    for filename in ("macos/desktop-requirements.txt", "windows/freeze-requirements.txt"):
        pins = (ROOT / "distribution" / filename).read_text(encoding="utf-8").splitlines()
        assert PIN in pins
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert '" pymeshlab pytest-xdist' not in workflow
    assert "python -m diffeoforge.mesh_filter_probe" in workflow


def test_slow_worker_start_can_use_the_remaining_probe_budget(monkeypatch):
    from types import SimpleNamespace

    from diffeoforge import mesh_filter_probe as probe

    now = [0]
    timeouts = []

    def slow(operation, timeout, **data):
        timeouts.append(timeout)
        now[0] += 40
        if operation == "distances":
            return {"distances": np.array([0., 1.])}
        assert operation == "intersections"
        return {"faces": np.array([] if len(data["faces"]) > 2 else [0, 1])}

    monkeypatch.setattr(probe, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(probe, "run_mesh_filter", slow)
    with pytest.raises(RuntimeError, match="timed out") as failure:
        probe.verify_mesh_filters()
    assert timeouts == [60, 60, 60, 30]
    assert "Reinstall" not in str(failure.value)


def test_native_probe_does_not_load_qt5_in_parent(tmp_path):
    from diffeoforge.mesh_filter_probe import main

    output = tmp_path / "Mäuse mit Leerzeichen.json"
    assert main([str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == {
        "schema_version": "0.1",
        "status": "passed",
        "architecture": platform.machine(),
        "pymeshlab_version": importlib.metadata.version("pymeshlab"),
        "distances": [0.0, 1.0],
        "closed_intersections": 0,
        "crossing_detected": True,
        "simplified": True,
        "repeated": True,
    }
    assert "pymeshlab" not in sys.modules


@pytest.mark.parametrize("target", ["windows", "macos"])
def test_worker_dispatch_preserves_existing_report(tmp_path, monkeypatch, target):
    from diffeoforge import mesh_filter_probe

    report = tmp_path / "prior.json"
    report.write_bytes(b"prior")
    entry = ROOT / "distribution" / target / "diffeoforge_worker.py"
    monkeypatch.syspath_prepend(str(entry.parent))
    monkeypatch.setattr(sys, "argv", [str(entry), "--mesh-filter-probe", str(report)])
    monkeypatch.setattr(mesh_filter_probe, "verify_mesh_filters", lambda: {})
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(entry), run_name="__main__")
    assert result.value.code == 2
    assert report.read_bytes() == b"prior"


@pytest.mark.parametrize("fault", ["plugin", "distance", "nan", "closed", "crossing",
                                   "unchanged", "bad-index", "cancelled"])
def test_native_failure_or_wrong_geometry_cannot_pass(monkeypatch, fault):
    from diffeoforge import mesh_filter_probe as probe

    def fake(operation, **data):
        if fault == "plugin":
            raise RuntimeError("Missing filter_sampling")
        if fault == "cancelled":
            raise InterruptedError("cancelled")
        if operation == "distances":
            return {"distances": np.array([0, {"nan": np.nan, "distance": 2}.get(fault, 1)])}
        if operation == "intersections":
            closed = len(data["faces"]) > 2
            detected = (closed and fault == "closed") or (not closed and fault != "crossing")
            return {"faces": np.array([0, 1] if detected else [], dtype=int)}
        assert operation == "decimate" and fault in {"unchanged", "bad-index"}
        if fault == "bad-index":
            return {"vertices": data["vertices"], "faces": data["faces"][:6] + 30}
        return data

    monkeypatch.setattr(probe, "run_mesh_filter", fake)
    if fault == "cancelled":
        with pytest.raises(InterruptedError, match="cancelled"):
            probe.verify_mesh_filters()
    else:
        with pytest.raises(RuntimeError, match="PyMeshLab") as failure:
            probe.verify_mesh_filters()
        if fault == "plugin":
            assert "filter_sampling" in str(failure.value)
            assert "desktop" in str(failure.value)
