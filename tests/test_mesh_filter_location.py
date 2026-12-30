"""The filter command and regional receipts must refer to the same worker."""

import os
import sys
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace

import pytest

from diffeoforge import _mesh_filter_location as location
from diffeoforge import _qualification_cache as receipts
from diffeoforge import mesh_filter_worker as worker
from diffeoforge.mesh import sha256_file


def _executable(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(0o755)
    return path.resolve()


@pytest.fixture(params=[("win32", "AMD64"), ("darwin", "x86_64"), ("darwin", "arm64")])
def bundled(request, tmp_path, monkeypatch):
    platform, architecture = request.param
    directory = tmp_path / f"Installation Käfer {architecture}"
    if platform == "darwin":
        directory /= "DiffeoForge.app/Contents/MacOS"
        app, helper, foreign = "DiffeoForge", "DiffeoForgeWorker", "DiffeoForgeWorker.exe"
    else:
        app, helper, foreign = "DiffeoForge.exe", "DiffeoForgeWorker.exe", "DiffeoForgeWorker"
    desktop = _executable(directory / app, b"desktop")
    runtime = SimpleNamespace(frozen=True, platform=platform, executable=str(desktop))
    monkeypatch.setattr(location, "sys", runtime)
    monkeypatch.setattr(metadata, "version", {"pymeshlab": "2025.7"}.get)
    # Both a foreign sibling and a matching name in PATH / cwd must be ignored.
    _executable(directory / foreign, b"foreign")
    decoy = _executable(tmp_path / "other" / helper, b"decoy")
    monkeypatch.setenv("PATH", str(decoy.parent))
    monkeypatch.chdir(decoy.parent)
    return _executable(directory / helper, architecture.encode())


@pytest.fixture
def scope(tmp_path, monkeypatch):
    monkeypatch.setenv("DIFFEOFORGE_STATE_HOME", str(tmp_path / "local"))
    root = tmp_path / "study"
    run = root / "run"
    run.mkdir(parents=True)
    (root / "study.json").write_text("{}")
    for name in ("manifest.json", "result.json", "output-inventory.json"):
        (run / name).write_text("{}")
    return root, run, "candidate"


def test_source_command_and_identity_use_the_python_module(monkeypatch):
    monkeypatch.setattr(metadata, "version", {"pymeshlab": "2025.7"}.get)
    assert worker._worker_command() == [sys.executable, "-m", "diffeoforge.mesh_filter_worker"]
    assert receipts._worker_identity() == ("2025.7", sha256_file(Path(worker.__file__)))


def test_source_filter_cannot_run_a_different_checkout(tmp_path, monkeypatch):
    if Path(worker.__file__).resolve().parents[1].name != "src":
        pytest.skip("Only applies to a source checkout")
    other = tmp_path / "diffeoforge"
    other.mkdir()
    (other / "__init__.py").write_text("")
    (other / "mesh_filter_worker.py").write_text("raise RuntimeError('wrong worker')")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    result = worker.run_mesh_filter(
        "distances", points=[[0.2, 0.25, 0.123456789]],
        vertices=[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]], faces=[[0, 1, 2]],
    )
    assert result["distances"][0] == pytest.approx(0.123456789, abs=1e-14)
    assert os.environ["PYTHONPATH"] == str(tmp_path)
    assert Path.cwd() == tmp_path


def test_moved_installation_uses_exact_sibling_for_launch_and_hash(bundled):
    assert worker._worker_command() == [str(bundled), "--mesh-filter-worker"]
    assert worker._worker_environment(worker._worker_command()) is None
    assert receipts._worker_identity() == ("2025.7", sha256_file(bundled))


@pytest.mark.parametrize("defect", ["missing", "directory", "not executable"])
def test_unusable_sibling_cannot_launch_or_supply_receipts(bundled, defect, scope, monkeypatch):
    if defect == "not executable":
        if os.name == "nt":
            # Windows chmod cannot remove the POSIX execute bit.
            denied = SimpleNamespace(X_OK=os.X_OK, access=lambda path, mode: False)
            monkeypatch.setattr(location, "os", denied)
        else:
            bundled.chmod(0o644)
    else:
        bundled.unlink()
        if defect == "directory":
            bundled.mkdir()
    with pytest.raises(RuntimeError, match="mesh worker"):
        worker._worker_command()
    with receipts.qualification_cache(*scope) as cache:
        assert cache.directory is None


@pytest.mark.parametrize("change", ["worker", "runtime", "missing metadata"])
def test_receipts_require_the_same_worker_bytes_and_native_version(
    bundled, scope, change, monkeypatch,
):
    with receipts.qualification_cache(*scope) as cache:
        cache.save("contacts", "key", b"measurement")
    with receipts.qualification_cache(*scope) as retry:
        assert retry.load("contacts", "key") == b"measurement"

    if change == "worker":
        original = bundled.stat()
        bundled.write_bytes(b"x" * original.st_size)
        os.utime(bundled, ns=(original.st_atime_ns, original.st_mtime_ns))
    elif change == "runtime":
        monkeypatch.setattr(metadata, "version", {"pymeshlab": "2025.7.post1"}.get)
    else:
        def missing(name):
            raise metadata.PackageNotFoundError(name)

        monkeypatch.setattr(metadata, "version", missing)
    with receipts.qualification_cache(*scope) as changed:
        assert changed.load("contacts", "key") is None
        assert (changed.directory is None) == (change == "missing metadata")
