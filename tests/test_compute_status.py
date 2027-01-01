"""Run device information must come from the fit, not the global GPU load."""

import json
from types import SimpleNamespace

import pytest

from diffeoforge.desktop.compute_device import launch_evidence
from diffeoforge.desktop.reference_worker_protocol import DesktopReferenceWorkerEvent


def _started(folder, **check):
    payload = {"probe_status": "verified", "acceleration": check}
    started = dict(event="started", backend_environment=payload)
    (folder / "events.jsonl").write_text(
        '{"event":"prepared"}\n' + json.dumps(started) + "\n", encoding="utf-8"
    )


def test_confirm_device_from_current_launch_only(tmp_path):
    assert launch_evidence(tmp_path, "cuda") == {}
    check = dict(mode="cuda", gpu_mode="kernel", available=True, device_name="Example\nGPU")
    _started(tmp_path, **check)
    assert launch_evidence(tmp_path, "cuda") == {}
    _started(tmp_path, **check, kernel_smoke_verified=True)
    assert launch_evidence(tmp_path, "cuda") == dict(mode="cuda", name="Example GPU")
    assert launch_evidence(tmp_path, "cpu") == {}
    _started(tmp_path, mode="cpu", gpu_mode="none")
    assert launch_evidence(tmp_path, "cpu") == {"mode": "cpu"}
    assert launch_evidence(tmp_path, "cuda") == {}
    for broken in ("{", "[]", "x" * 140000, '{"event":"started"}'):
        (tmp_path / "events.jsonl").write_text(broken, encoding="utf-8")
        assert launch_evidence(tmp_path, "cpu") == {}


@pytest.fixture
def app(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication(["device-test"])


def test_fallback_is_local_and_bound_to_unchanged_project(app, tmp_path):
    from PySide6.QtCore import QSettings

    from diffeoforge.desktop.compute_status import DeviceChoice

    path = tmp_path / "atlas.yaml"
    path.write_text("test", encoding="utf-8")
    settings = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    result = SimpleNamespace(
        config_path=path, acceleration_fallback="GPU runtime unavailable.", reopened=False
    )
    choice = DeviceChoice.from_project(result, "cpu", settings)
    assert "automatically" in choice.label() and "runtime unavailable" in choice.label()
    result.reopened = True
    result.acceleration_fallback = None
    assert DeviceChoice.from_project(result, "cpu", settings) == choice
    assert DeviceChoice.from_project(result, "cuda", settings).fallback == ""
    path.write_text("different", encoding="utf-8")
    assert DeviceChoice.from_project(result, "cpu", settings).label() == "CPU only"


def _sample(request, iteration, mode="cuda"):
    device = {"mode": mode}
    if mode == "cuda":
        device["name"] = "Example GPU"
    return DesktopReferenceWorkerEvent(
        request, 7, "activity", {
            "execution_device": device,
            "elapsed_seconds": 21.0,
            "maximum_iterations": 120,
            "last_iteration": iteration,
            "latest_message": "Preparing fit",
            "log_source": None,
            "state": "computing_first_iteration" if iteration is None else "optimizing",
        },
    )


def test_pilot_rejects_stale_device_and_clears_on_checks(app):
    from diffeoforge.desktop.compute_status import ComputeStatus, DeviceChoice

    label = ComputeStatus()
    label.reset(DeviceChoice("cuda"))
    assert "selected" in label.text()
    label.pilot({"event": "candidate_started", "request_id": "trial-1"})
    assert "Checking" in label.text()

    def update(sample):
        label.pilot({"event": "candidate_worker_event", "worker_event": sample.as_dict()})

    update(_sample("trial-1", None))
    assert "GPU verified" in label.text()
    update(_sample("trial-1", 1))
    assert "GPU kernels" in label.text() and "Example GPU" in label.text()
    label.pilot({"event": "candidate_started", "request_id": "trial-2"})
    update(_sample("trial-1", 2))
    assert "Example" not in label.text()
    update(_sample("trial-2", 1, "cpu"))
    assert label.text() == "CPU only"
    label.pilot({"event": "qualification_phase"})
    assert label.text().startswith("Project")
    label.pilot({"event": "candidate_started", "qualification_only": True})
    assert label.request is None
    label.close()


def test_atlas_status_is_independent_of_preview_and_workstation_load(app):
    from diffeoforge.desktop.compute_status import DeviceChoice
    from diffeoforge.desktop.widgets import DiffeoForgeWindow

    window = DiffeoForgeWindow()
    try:
        label = window.run_device
        label.reset(DeviceChoice("cpu", "CUDA unavailable"))
        label.begin("atlas")
        window._reference_atlas_event(_sample("atlas", 1, "cpu"))
        assert "CPU only" in label.text() and "CUDA unavailable" in label.text()
        label.reset(DeviceChoice("cuda"))
        label.begin("resumed")
        window._reference_atlas_event(_sample("resumed", 20))
        assert "Example GPU" in label.text() and "CPU" in label.text()
        window._reference_atlas_event(DesktopReferenceWorkerEvent(
            "resumed", 8, "phase", {"phase": "finalize", "message": "Saving"}
        ))
        assert "Example" not in label.text()
        assert label.request is None
    finally:
        window.close()


def test_unconfirmed_evidence_and_unrelated_telemetry_never_claim_gpu(app):
    from diffeoforge.desktop.compute_status import ComputeStatus

    label = ComputeStatus()
    label.begin("r")
    label.worker("r", "resources", {"gpu": {"utilization_percent": 100}})
    assert label.text() == "Checking compute device…"
    label.worker("r", "progress", {"iteration": 1})
    assert "unconfirmed" in label.text()
    label.worker("r", "terminal", {})
    assert label.isHidden()
