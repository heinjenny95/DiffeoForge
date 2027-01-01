"""Offline Windows setup tests. Never call WSL, pip, CUDA or a download server."""

import hashlib
import io
import json
import runpy
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from diffeoforge import reference_runtime as runtime
from diffeoforge.config import load_config
from diffeoforge.desktop import project_setup as setup

ROOT = Path(__file__).parents[1]


@pytest.fixture
def helper():
    script = ROOT / "distribution/windows/install-gpu.py"
    return runpy.run_path(str(script))["provision"].__globals__


def test_pins_match_desktop_receipt(helper):
    assert helper["IDENTITY"] == runtime.GPU_PACKAGE_ID
    assert (helper["GPU"] / "bin/deformetrica").as_posix() == runtime.MANAGED_GPU_EXECUTABLE
    pins = helper["PINS"]
    assert sum(i["size"] for i in pins.values()) == 984821942
    for pin in pins.values():
        u = urlsplit(pin["url"])
        assert u.scheme == "https"
        assert u.netloc in {"developer.download.nvidia.com", "files.pythonhosted.org"}
        assert len(bytes.fromhex(pin["sha256"])) == 32


def test_r5_rechecks_existing_r4_engine_without_downloading_or_replacing_it(staged):
    executable = "/home/df/df-gpu-r4/bin/deformetrica"
    assert runtime.MANAGED_GPU_EXECUTABLE == executable
    receipt = "99e18bc6b91c3da9712982d835940ada8962ff4a6bdecacceaa5454215f91190"
    existing = staged["GPU"]
    existing.mkdir()
    (existing / "packages.sha256").write_text(receipt)
    checked = []
    staged.update(verify=checked.append, fetch=lambda *a: pytest.fail("duplicate download"))
    assert staged["provision"]() == "ready"
    assert checked == [existing]
    assert (existing / "packages.sha256").read_text() == receipt


@pytest.mark.parametrize("data", [b"abc", b"abd", b"ab", b"abcd"])
def test_verify_bytes_before_extraction(monkeypatch, helper, tmp_path, data):
    item = dict(size=3, sha256=hashlib.sha256(b"abc").hexdigest(), url="https://test.invalid/a")
    response = io.BytesIO(data)
    response.geturl = lambda: item["url"]
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: response)
    args = item, tmp_path, time.monotonic() + 10
    if data == b"abc":
        assert helper["fetch"](*args).read_bytes() == data
    else:
        with pytest.raises(ValueError):
            helper["fetch"](*args)


@pytest.fixture
def staged(monkeypatch, helper, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    cpu = tmp_path / "cpu"
    (cpu / "bin").mkdir(parents=True)
    (cpu / "bin/deformetrica").write_text("#!cpu\nprint(1)")
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(
        LOCK_EX=2, LOCK_NB=4, flock=lambda *a: None))
    helper.update(
        os=SimpleNamespace(getuid=lambda: 1000), sys=SimpleNamespace(prefix=str(cpu)),
        GPU=home / "gpu", CPU=cpu, supported=lambda: True,
        shutil=SimpleNamespace(disk_usage=lambda d: SimpleNamespace(free=10**11)),
        prepare=lambda stage, files: (stage / "bin").mkdir(parents=True),
        fetch=lambda *a: None, verify=lambda p: None,
    )
    return helper


def test_no_gpu_never_fetches(staged):
    staged.update(supported=lambda: False, fetch=lambda *a: pytest.fail("download"))
    assert staged["provision"]() == "device"


def test_failed_download_preserves_cpu(staged):
    def offline(*args):
        raise TimeoutError

    staged.update(fetch=offline, prepare=lambda *a: pytest.fail("untrusted package"))
    assert staged["provision"]() == "download"
    assert not staged["GPU"].exists()
    assert (staged["CPU"] / "bin/deformetrica").read_text().startswith("#!cpu")


def test_failed_relocated_gpu_check_does_not_publish(staged):
    def verify(path):
        assert not (path / "packages.sha256").exists()
        if path == staged["GPU"]:
            raise ValueError("failed reduction")

    staged.update(verify=verify)
    with pytest.raises(ValueError, match="failed reduction"):
        staged["provision"]()
    assert not staged["GPU"].exists()
    assert (staged["CPU"] / "bin/deformetrica").is_file()


def test_recheck_keeps_existing_files(staged):
    assert staged["provision"]() == "ready"
    staged.update(fetch=lambda *a: pytest.fail("duplicate download"))
    assert staged["provision"]() == "ready"
    receipt = staged["GPU"] / "packages.sha256"
    receipt.write_text("other")
    assert staged["provision"]() == "conflict"
    assert receipt.read_text() == "other"


@pytest.mark.parametrize("receipt", [b"", b"bad", runtime.GPU_PACKAGE_ID.encode()])
@pytest.mark.parametrize("success", [True, False])
def test_auto_uses_separate_engine_only_after_verified_result(
    monkeypatch, tmp_path, receipt, success
):
    cpu = runtime.managed_wsl_launcher()
    gpu = {**cpu, "executable": runtime.MANAGED_GPU_EXECUTABLE}
    monkeypatch.setattr(setup, "select_preferred_reference_launcher", lambda: cpu)
    monkeypatch.setattr(runtime, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: name)
    monkeypatch.setattr(runtime, "probe_wsl_launcher", lambda env: SimpleNamespace(ready=True))

    def fake_run(args, **kw):
        if "/bin/cat" in args:
            return subprocess.CompletedProcess(args, 0, stdout=receipt)
        assert receipt == runtime.GPU_PACKAGE_ID.encode()
        info = dict(available=True, smoke_ok=success, device_count=1, nvcc="nvcc",
                    gcc12="gcc", gxx12="g++", device_name="test")
        data = "DIFFEOFORGE_GPU_PROBE=" + json.dumps(info)
        return subprocess.CompletedProcess(args, 0, stdout=data.encode())

    monkeypatch.setattr(runtime, "_run_wsl", fake_run)
    result = setup.create_project(setup.ProjectSetupRequest(
        mesh_directory=ROOT / "examples/synthetic/meshes",
        project_directory=tmp_path / "case", units="unitless", reference_acceleration="auto",
    ))
    config = load_config(result.config_path)["runtime"]
    if success and receipt == runtime.GPU_PACKAGE_ID.encode():
        assert config["device"] == "cuda" and config["launcher"] == gpu
    else:
        assert config["device"] == "cpu" and config["launcher"] == cpu
        assert any("selected CPU" in notice for notice in result.notices)
