"""Scientific snapshot export, isolation and failure boundaries."""

import ast
import csv
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml

from diffeoforge import _snapshot_export as native
from diffeoforge import _snapshot_metrics as metrics
from diffeoforge import reference_snapshot_analysis as analysis
from diffeoforge import reference_stopping
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import read_vtk_polydata, sha256_file

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def state(tmp_path, monkeypatch):
    cfg = yaml.safe_load((EXAMPLES / "minimal-atlas.yaml").read_text(encoding="utf-8"))
    cfg["runtime"].update(
        production_profile="surface-f64-v1", precision="float64", kernel_backend="torch", threads=1,
    )
    paths = []
    for name in ("template.vtk", "subject-02.vtk", "subject-01.vtk"):
        mesh = tmp_path / name
        shutil.copyfile(EXAMPLES / "synthetic/meshes" / name, mesh)
        role = "template" if name.startswith("template") else "subject"
        paths.append(dict(role=role, staged_path=name,
                          geometry=dict(sha256=sha256_file(mesh), bytes=mesh.stat().st_size)))
    manifest = dict(effective_config=cfg, inputs=paths, run_id="continued",
                    input_count=dict(subjects=2))
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    template = read_vtk_polydata(tmp_path / "template.vtk")
    q = np.array(template.vertices, dtype=float)[:4]
    p = np.random.default_rng(42).standard_normal((2, len(q), 3))*0.01
    parameters = dict(landmark_points=np.array(template.vertices), control_points=q, momenta=p)
    checkpoint = tmp_path / "deformetrica-state.p"
    checkpoint.write_bytes(b"Never unpickle a checkpoint in the native export")
    item = {
        "run_id": "original", "iteration": 19, "criteria": ["deformetrica_4"],
        "checkpoint_sha256": sha256_file(checkpoint),
        "measurement": {"objective": -3.0, "attachment": -2.0, "regularity": -1.0},
        "policy": {"mode": "iteration_target"},
        "subject_labels": [item["staged_path"] for item in paths[1:]],
    }
    source = tmp_path / "state.json"
    source.write_text(json.dumps(item), encoding="utf-8")
    snapshot = dict(state=dict(item, sha256=sha256_file(source)), checkpoint=checkpoint,
                    manifest=manifest, parameters=parameters,
                    report={"terminal": {"iteration": 60, "reason": "iteration_limit"}})
    monkeypatch.setattr(reference_stopping, "verified_snapshot", lambda run, k: snapshot)
    return snapshot


def fake_export(work, run, snapshot, cancelled):
    output = work / "output"
    output.mkdir()
    template = run / "template.vtk"
    atlas = output / "estimated.vtk"
    shutil.copyfile(template, atlas)
    subjects = [run / name for name in snapshot["state"]["subject_labels"]]
    return template, subjects, atlas, [atlas, atlas], np.zeros(2), {"optimization_executed": False}


def test_snapshot_rejects_replaced_target_before_measurement(tmp_path, state, monkeypatch):
    def replaced(*args):
        result = fake_export(*args)
        result[1][0].write_bytes(result[1][1].read_bytes())
        return result

    monkeypatch.setattr(analysis, "export_state", replaced)
    with pytest.raises(ConfigurationError, match="changed during geometry review"):
        analysis.analyse_snapshot(tmp_path, 19)


def test_snapshot_isolated_from_final_reused_and_verified(tmp_path, state, monkeypatch):
    monkeypatch.setattr(analysis, "export_state", fake_export)
    later = tmp_path / "analysis"
    later.mkdir()
    (later / "pca-scores.csv").write_bytes(b"later")
    (tmp_path / "review.json").write_bytes(b"approved")
    out = analysis.analyse_snapshot(tmp_path, 19)
    record = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert record["source"]["original_run_id"] == "original"
    assert record["source"]["containing_run_id"] == "continued"
    assert record["source"]["iteration"] == 19
    assert record["containing_run_termination"]["iteration"] == 60
    assert record["anatomical_approval"] is False
    assert record["visual_review"] == "not_reviewed"
    assert (out / "state.json").read_bytes() == (tmp_path / "state.json").read_bytes()
    assert not (out / "review.json").exists()
    assert (later / "pca-scores.csv").read_bytes() == b"later"
    assert (out / "analysis/pca-scores.csv").read_bytes() != b"later"
    qc = json.loads((out / "analysis/surface-qc.json").read_text(encoding="utf-8"))
    assert [s["subject"] for s in qc["subjects"]] == state["state"]["subject_labels"]
    for row in qc["subjects"]:
        local = np.load(out / row["local"], allow_pickle=False)
        assert local.shape == (2, 2, 8192, 4)
        assert local.dtype == np.float64 and np.isfinite(local).all()
        assert row["prioritize_inspection"] is True
        for quantile in (95, 99):
            assert row[f"p{quantile}"] == np.percentile(
                local[..., 3], quantile, axis=2,
            ).max()
    monkeypatch.setattr(analysis, "export_state", lambda *args: pytest.fail("unwanted replay"))
    assert analysis.analyse_snapshot(tmp_path, 19) == out
    with pytest.raises(ConfigurationError, match="Incompatible"):
        analysis.analyse_snapshot(tmp_path, 20)
    for artifact in ("output/estimated.vtk", "analysis/surface-qc.csv", "analysis/pca-scores.csv",
                     "manifest.json", "state.json"):
        path = out / artifact
        original = path.read_bytes()
        path.write_bytes(b"stale or foreign")
        with pytest.raises(ConfigurationError):
            analysis.analyse_snapshot(tmp_path, 19)
        assert path.read_bytes() == b"stale or foreign"
        path.write_bytes(original)
    (out / "analysis/distances.csv").unlink()
    with pytest.raises(ConfigurationError):
        analysis.analyse_snapshot(tmp_path, 19)


@pytest.mark.parametrize("stage", ["export_state", "morphospace", "surface_metrics"])
def test_failed_analysis_never_publishes_or_modifies_state(tmp_path, state, stage, monkeypatch):
    def failed(*args):
        raise OSError("No space left on device")

    monkeypatch.setattr(analysis, "export_state", fake_export)
    monkeypatch.setattr(analysis, stage, failed)
    with pytest.raises(OSError, match="No space"):
        analysis.analyse_snapshot(tmp_path, 19)
    assert not list((tmp_path / "snapshot-analysis").iterdir())
    assert sha256_file(state["checkpoint"]) == state["state"]["checkpoint_sha256"]
    assert sha256_file(tmp_path / "state.json") == state["state"]["sha256"]


def test_cancellation_and_foreign_concurrent_publication(tmp_path, state, monkeypatch):
    with pytest.raises(InterruptedError):
        analysis.analyse_snapshot(tmp_path, 19, cancelled=lambda: True)
    assert not list((tmp_path / "snapshot-analysis").iterdir())

    def foreign(stage, target):
        target.mkdir()
        (target / "manifest.json").write_bytes(b"other writer")
        raise ConfigurationError("concurrent publication")

    monkeypatch.setattr(analysis, "export_state", fake_export)
    monkeypatch.setattr(analysis, "surface_metrics",
                        lambda *a: dict(subjects=[], distortion_p95=0,
                                        invalid_face_count=0, protocol={}))
    monkeypatch.setattr(analysis, "publish_directory_exclusive", foreign)
    with pytest.raises(ConfigurationError, match="Incomplete"):
        analysis.analyse_snapshot(tmp_path, 19)
    foreign = tmp_path / "snapshot-analysis" / state["state"]["sha256"]
    assert (foreign / "manifest.json").read_bytes() == b"other writer"


def test_zero_variance_has_no_axes_or_invented_neighbour_order(tmp_path):
    p = np.zeros((3, 2, 3))
    q = np.eye(3)[:2]
    result = metrics.morphospace(tmp_path, dict(momenta=p, control_points=q),
                                 0.6, ("one", "two", "three"))
    assert result["status"] == "unavailable_zero_variance"
    assert not (tmp_path / "analysis/pca-scores.csv").exists()
    with (tmp_path / "analysis/nearest-neighbours.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 6 and all(row["tie_count"] == "2" for row in rows)
    assert all(row["subject"] != row["nearest_neighbour"] for row in rows)


def test_snapshot_identical_momenta_keep_ties_across_roundoff(tmp_path, monkeypatch):
    p = np.zeros((4, 2, 3))
    p[0, 0, 0] = 1.0
    p[3, 0, 0] = -np.spacing(1.0)
    q = np.eye(3)[:2]
    d = metrics.distance_matrix(p, q, 0.6)
    d[0, 2] = d[2, 0] = np.nextafter(d[0, 1], 0.0)
    assert d[0, 3] > d[0, 1] > d[0, 2]
    monkeypatch.setattr(metrics, "distance_matrix", lambda *args: d)
    metrics.morphospace(tmp_path, dict(momenta=p, control_points=q),
                        0.6, ("one", "two", "three", "four"))
    with (tmp_path / "analysis/nearest-neighbours.csv").open(newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["subject"] == "one"]
    assert [r["nearest_neighbour"] for r in rows] == ["two", "three"]
    assert all(r["tie_count"] == "2" for r in rows)
    with (tmp_path / "analysis/distances.csv").open(newline="") as stream:
        matrix = list(csv.DictReader(stream))
    assert matrix[0]["two"] == matrix[0]["three"] == matrix[2]["one"]
    assert float(matrix[0]["four"]) > float(matrix[0]["two"])
    assert d[0, 1] > d[0, 2]


def test_native_source_only_accepts_original_subject_order(tmp_path, state):
    ast.parse(native.WRITER, feature_version=(3, 8))
    work = tmp_path / "staging"
    work.mkdir()
    state["state"]["subject_labels"].reverse()
    with pytest.raises(ConfigurationError, match="specimen order"):
        native.export_state(work, tmp_path, state, lambda: False)


@pytest.mark.parametrize("kind", ["current", "varifold"])
def test_native_snapshot_without_optimizer_or_pickle(tmp_path, state, kind):
    python = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
    if not python:
        pytest.skip("Set DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON for the pinned CPU backend")
    cfg = state["manifest"]["effective_config"]
    cfg["runtime"]["launcher"]["executable"] = str(Path(python).with_name("deformetrica"))
    cfg["model"]["attachment"]["type"] = kind
    cfg["model"]["deformation"]["use_rk2"] = True
    cfg["optimization"].update(freeze_control_points=True, freeze_template=True)
    job = tmp_path / "work"
    job.mkdir()
    template, subjects, atlas, meshes, residuals, receipt = native.export_state(
        job, tmp_path, state, lambda: False,
    )
    assert receipt["optimization_executed"] is False and receipt["deformetrica"] == "4.3.0"
    assert read_vtk_polydata(template).vertices == read_vtk_polydata(atlas).vertices
    assert len(subjects) == len(meshes) == len(residuals) == 2
    assert all(read_vtk_polydata(p).vertices != read_vtk_polydata(atlas).vertices for p in meshes)
    assert not (job / "output/deformetrica-state.p").exists()
