"""Windows path limits must not depend on the machine-wide long-path policy."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_runs import abandon_prepared_run, write_run_config

from diffeoforge import runs
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_calibration_metrics import _safe_output_path
from diffeoforge.result_report import collect_run_report


def _pilot(tmp_path):
    # The final pilot fits in MAX_PATH. The private control file would not.
    config = write_run_config(tmp_path)
    points = tmp_path / "method-controls.txt"
    points.write_text("0 0 0\n1 1 1\n", encoding="ascii")
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    data["model"]["deformation"]["initial_control_points"] = "./" + points.name
    data["optimization"]["freeze_template"] = True
    data["optimization"]["freeze_control_points"] = True
    config.write_text(yaml.safe_dump(data), encoding="utf-8")
    root = tmp_path / ("pilot-" + "x" * max(1, 142 - len(str(tmp_path)))) / "runs"
    return config, root


def test_pilot_control_file_and_resume_keep_public_paths(tmp_path, monkeypatch):
    config, root = _pilot(tmp_path)
    original = runs.shutil.copy2
    observed = []

    def copy(source, destination, *args, **kwargs):
        if Path(destination).name == "method-controls.txt":
            observed.append(str(destination))
        return original(source, destination, *args, **kwargs)

    monkeypatch.setattr(runs.shutil, "copy2", copy)
    first = runs.prepare_run(config, output_directory=root, run_id="pilot-attempt-01")
    abandon_prepared_run(first, checkpoint=b"opaque-test-checkpoint")
    runs.recover_run(first, reason="test", confirm_process_stopped=True)
    second = runs.prepare_resume_run(first, run_id="pilot-attempt-02")
    assert len(observed) == 2
    assert all(len(path) >= 260 for path in observed)
    if os.name == "nt":
        assert all(path.startswith("\\\\?\\") for path in observed)
    assert first == root / "pilot-attempt-01"
    assert second == root / "pilot-attempt-02"
    manifest = runs.verify_prepared_run(second)
    assert manifest["effective_config"]["output"]["directory"] == str(root)
    assert ".diffeoforge-preparing-" not in json.dumps(manifest)
    points = second / "input" / "control-points" / "method-controls.txt"
    assert points.read_bytes() == (tmp_path / points.name).read_bytes()


def test_long_staging_cleanup_keeps_sibling(tmp_path, monkeypatch):
    config, root = _pilot(tmp_path)
    sibling = root / ".diffeoforge-preparing-other"
    sibling.mkdir(parents=True)

    def fail(source, destination):
        assert (source / "manifest.json").is_file()
        raise OSError("injected before publication")

    monkeypatch.setattr(runs, "publish_directory_exclusive", fail)
    with pytest.raises(OSError, match="injected"):
        runs.prepare_run(config, output_directory=root, run_id="pilot-attempt-01")
    assert list(root.iterdir()) == [sibling]


def test_missing_windows_copy_reports_the_input_and_recovery(tmp_path, monkeypatch):
    def missing(source, destination):
        error = FileNotFoundError("path not found")
        error.winerror = 3
        raise error

    monkeypatch.setattr(runs.shutil, "copy2", missing)
    with pytest.raises(ConfigurationError, match=r"method-controls\.txt.*shorter project folder"):
        runs._copy_and_verify(tmp_path / "method-controls.txt", tmp_path / "staged", "")


def test_long_reconstruction_is_inventoried_and_verified(tmp_path):
    config, root = _pilot(tmp_path)
    run = runs.prepare_run(config, output_directory=root, run_id="pilot-attempt-01")
    abandon_prepared_run(run)
    name = "DeterministicAtlas__Reconstruction__surface__subject_" + "x" * 50 + ".vtk"
    mesh = runs.run_io_path(run / "output" / name)
    assert len(str(mesh)) >= 260
    mesh.write_bytes(b"synthetic-output")
    runs.recover_run(run, reason="test", confirm_process_stopped=True)
    report = collect_run_report(run)
    assert any(row["path"] == name for row in report.inventory)
    assert _safe_output_path(run, name).read_bytes() == mesh.read_bytes()
    assert all(check.status == "pass" for check in report.checks)
    mesh.write_bytes(b"tampered")
    assert any(check.status == "fail" for check in collect_run_report(run).checks)
    mesh.unlink()  # Allow test cleanup with an unprefixed Windows temp root.


def test_pilot_preview_reads_the_same_long_reconstruction(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from diffeoforge import reference_calibration_study
    from diffeoforge.desktop import reference_calibration_dialog as ui
    from diffeoforge.desktop.pilot_preview import load_pilot_preview

    config, root = _pilot(tmp_path)
    run = runs.prepare_run(config, output_directory=root, run_id="pilot-attempt-01")
    subjects = tmp_path / "inputs" / "subjects"
    templates = tmp_path / "inputs" / "template"
    subjects.mkdir(parents=True)
    templates.mkdir()
    original = subjects / ("subject-" + "x" * 50 + ".vtk")
    template = templates / "template.vtk"
    original.write_bytes((tmp_path / "meshes" / "subject-a.vtk").read_bytes())
    template.write_bytes((tmp_path / "meshes" / "template.vtk").read_bytes())
    name = "DeterministicAtlas__Reconstruction__surface__subject_" + original.name + ".vtk"
    mesh = runs.run_io_path(run / "output" / name)
    atlas = runs.run_io_path(run / "output" / "D__EstimatedParameters__Template_surface.vtk")
    mesh.write_bytes(original.read_bytes())
    atlas.write_bytes(template.read_bytes())
    inputs = dict(
        subjects=[dict(filename=original.name, sha256=sha256_file(original))],
        template=dict(sha256=sha256_file(template)),
    )
    monkeypatch.setattr(
        reference_calibration_study, "_verify_manifest", lambda _: dict(inputs=inputs)
    )
    monkeypatch.setattr(ui, "calibration_candidate_run_directory", lambda _: run)
    abandon_prepared_run(run)
    runs.recover_run(run, reason="test", confirm_process_stopped=True)
    candidate = SimpleNamespace(run_directory=run, config_path=config, metrics={})
    _, pair = ui.collect_calibration_qc_pairs(tmp_path, candidate)
    assert pair.reconstruction_sha256 == sha256_file(original)
    assert pair.reconstruction_path.read_bytes() == original.read_bytes()
    assert load_pilot_preview(pair.reconstruction_path) is not None
    mesh.unlink()


@pytest.mark.skipif(os.name != "nt", reason="Windows path syntax")
def test_windows_io_paths_are_idempotent_and_keep_unc_roots(tmp_path):
    shared = Path(r"\\server\share\Pilot Käfer")
    assert runs.run_io_path(shared) == Path(r"\\?\UNC\server\share\Pilot Käfer")
    extended = runs.run_io_path(tmp_path)
    assert runs.run_io_path(extended) == extended
    with pytest.raises(ConfigurationError, match="resolved"):
        runs.run_io_path(tmp_path / ".." / "unsafe")
