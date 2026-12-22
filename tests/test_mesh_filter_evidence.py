"""The evidence jobs must exercise each packaged worker and check its actual results."""

import hashlib
import importlib.util
import json
import platform
import subprocess
from pathlib import Path

import pytest

from diffeoforge.desktop.mesh_filter_evidence import run_mesh_filter_probe

ROOT = Path(__file__).resolve().parents[1]


def _report():
    return {
        "schema_version": "0.1",
        "architecture": platform.machine(),
        "pymeshlab_version": "2025.7.post1",
        "status": "passed",
        "distances": [0.0, 1.0],
        "closed_intersections": 0,
        "crossing_detected": True,
        "simplified": True,
        "repeated": True,
    }


def test_probe_needs_fresh_output_even_on_exit_zero(tmp_path, monkeypatch):
    worker = tmp_path / "DiffeoForgeWorker.exe"
    worker.write_bytes(b"frozen")
    outputs = []
    report = _report()

    def launch(command, **kwargs):
        assert command[:2] == [str(worker), "--mesh-filter-probe"]
        path = Path(command[2])
        assert path.is_absolute() and not path.exists()
        assert path.parent == Path(kwargs["cwd"]).resolve()
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["check"] and 0 < kwargs["timeout"] <= 180
        assert "PYTHONPATH" not in kwargs["env"]
        if not outputs:
            path.write_text(json.dumps(report), encoding="utf-8")
        outputs.append(path)

    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", launch)
    assert run_mesh_filter_probe(worker) == {
        "worker_sha256": hashlib.sha256(worker.read_bytes()).hexdigest(),
        **report,
    }
    with pytest.raises(ValueError, match="regular report"):
        run_mesh_filter_probe(worker)
    assert len(set(outputs)) == 2 and not any(p.exists() for p in outputs)


@pytest.mark.parametrize("changes", [
    {"schema_version": "0.2"}, {"status": "failed"}, {"distances": [1.0, 0.0]},
    {"closed_intersections": False}, {"crossing_detected": False}, {"simplified": 1},
    {"repeated": False}, {"architecture": "other"}, {"pymeshlab_version": "unknown"},
    {"worker_sha256": "0" * 64},
])
def test_probe_rejects_wrong_results_on_exit_zero(tmp_path, monkeypatch, changes):
    worker = tmp_path / "DiffeoForgeWorker"
    worker.touch()
    report = _report() | changes

    def launch(command, **kwargs):
        Path(command[2]).write_text(json.dumps(report), encoding="utf-8")

    monkeypatch.setattr(subprocess, "run", launch)
    with pytest.raises(ValueError, match="mesh filter probe"):
        run_mesh_filter_probe(worker)


def _script(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frozen_inventory_and_downloaded_manifest_verify_mesh_worker_bytes(tmp_path, monkeypatch):
    from test_desktop_freeze_evidence import SOURCE_COMMIT, VERSIONS, _bundle, _rewrite_manifest

    from diffeoforge.desktop import freeze_evidence as freeze

    root = _bundle(tmp_path)
    cli = _script(ROOT / "tools/desktop_bundle_evidence.py")
    assert "pymeshlab" in freeze._PACKAGE_DISTRIBUTIONS
    monkeypatch.setattr(platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(platform, "platform", lambda: "Windows-test")
    monkeypatch.setattr(
        freeze, "_default_package_versions", lambda: VERSIONS | {"pymeshlab": "2025.7.post1"}
    )
    worker = root / "DiffeoForgeWorker.exe"
    launched = []

    def launch(command, **kwargs):
        assert command[:2] == [str(worker), "--mesh-filter-probe"]
        launched.append(command[2])
        Path(command[2]).write_text(json.dumps(_report()), encoding="utf-8")

    monkeypatch.setattr(subprocess, "run", launch)
    create = ["create", str(root), "--source-commit", SOURCE_COMMIT, "--mesh-filter-probe"]
    verify = ["verify", str(root), "--require-mesh-filter-probe"]
    assert cli.main(create) == cli.main(verify) == 0
    path = root / freeze.MANIFEST_NAME
    manifest = freeze.verify_desktop_freeze_evidence_document(
        path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest()
    )
    assert len(launched) == 1
    assert manifest["mesh_filter_probe"] == {
        "worker_sha256": hashlib.sha256(worker.read_bytes()).hexdigest(),
        **_report(),
    }
    manifest["mesh_filter_probe"]["worker_sha256"] = "0" * 64
    _rewrite_manifest(root, manifest)
    assert cli.main(verify) == 2
    with pytest.raises(freeze.DesktopFreezeEvidenceError, match="mesh filter"):
        freeze.verify_desktop_freeze_evidence_document(
            path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest()
        )
    del manifest["mesh_filter_probe"]
    _rewrite_manifest(root, manifest)
    assert cli.main(verify) == 2
    assert len(launched) == 1


@pytest.mark.parametrize("architecture", ["arm64", "x86_64"])
def test_mac_checks_the_relocated_and_downloaded_workers(tmp_path, monkeypatch, architecture):
    builder = _script(ROOT / "distribution/macos/build-package.py")
    verifier = _script(ROOT / "distribution/macos/verify-downloaded-package.py")
    monkeypatch.setattr(platform, "machine", lambda: architecture)
    launched = []

    def launch(command, **kwargs):
        launched.append(Path(command[0]))
        Path(command[2]).write_text(json.dumps(_report()), encoding="utf-8")

    monkeypatch.setattr(subprocess, "run", launch)
    apps = [tmp_path / stage / "DiffeoForge.app" for stage in ("dist", "Käfer 1", "Käfer 2")]
    workers = [app / "Contents/MacOS/DiffeoForgeWorker" for app in apps]
    for worker in workers:
        worker.parent.mkdir(parents=True)
        worker.write_bytes(b"signed")
    proof = {
        "mesh_filter_probe": builder.mesh_filter_check(apps[0], {}),
        "installed_mesh_filter_probe": builder.mesh_filter_check(apps[1], {}),
    }
    live = verifier.verify_mesh_filter_probes(builder, apps[2], {}, proof)
    assert live["architecture"] == architecture
    assert launched == workers
    for key in proof:
        with pytest.raises(ValueError, match="mesh filter probe"):
            verifier.verify_mesh_filter_probes(builder, apps[2], {}, proof | {key: None})
    workers[-1].write_bytes(b"replaced")
    with pytest.raises(ValueError, match="mesh filter probe"):
        verifier.verify_mesh_filter_probes(builder, apps[2], {}, proof)
