"""Synthetic terminal reports, independent point-to-triangle sampling and pairing."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
import yaml
from test_result_report import completed_example_run, prepared_example_run

from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.runs import prepare_run, run_io_path

script = Path(__file__).parents[1] / "tools" / "compare_pilot_strategies.py"
module = importlib.util.spec_from_file_location(script.stem, script)
comparison = importlib.util.module_from_spec(module)
module.loader.exec_module(comparison)


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_reconstruction_paths_use_the_same_windows_root_and_stay_under_output(tmp_path):
    name = "Atlas__Reconstruction__surface__subject_trial.vtk"
    run = tmp_path / "run"
    output = run_io_path(run / "output")
    output.mkdir(parents=True)
    (output / name).write_bytes(b"fixture")
    report = SimpleNamespace(run_directory=run, inventory=[dict(path=name, sha256="test")])
    assert list(comparison._reconstructions(report, "surface").values()) == [
        (output / name, "test")
    ]
    with patch.object(comparison, "_safe_output_path", return_value=run_io_path(run / name)):
        with pytest.raises(ValueError, match="Reconstruction outside run"):
            comparison._reconstructions(report, "surface")


def _run(folder, offset):
    run = completed_example_run(folder)
    inventory_path = run / "output-inventory.json"
    files = _read(inventory_path)["files"]
    for row in _read(run / "manifest.json")["inputs"]:
        if row["role"] != "subject":
            continue
        source = run / row["staged_path"]
        original = read_vtk_polydata(source)
        name = f"Atlas__Reconstruction__surface__subject_{source.name}.vtk"
        fit = write_vtk_polydata(
            run / "output" / name,
            [(x + offset, y, z) for x, y, z in original.vertices],
            original.triangles,
        )
        files.append(dict(path=name, bytes=fit.stat().st_size, sha256=sha256_file(fit)))
    _write(inventory_path, {**_read(inventory_path), "files": files})
    result = _read(run / "result.json")
    result["outputs"].update(
        file_count=len(files),
        total_bytes=sum(row["bytes"] for row in files),
        inventory_sha256=sha256_file(inventory_path),
    )
    _write(run / "result.json", result)
    return run


@pytest.fixture(scope="module")
def source_runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic-comparison")
    return {arm: _run(root / arm, (2 - i) * 0.1) for i, arm in enumerate(comparison.ARMS)}


@pytest.fixture
def study(tmp_path, source_runs):
    runs = {arm: str(shutil.copytree(run, tmp_path / arm)) for arm, run in source_runs.items()}
    spec = comparison.draft(Path(runs["defaults"]))
    spec["runs"] = runs
    for target in spec["subjects"].values():
        target["regions"] = {
            "tip": {"shape": "box", "bounds": [0, 3, -3, 3, -3, 3]},
            "tiny": {"shape": "sphere", "center": [7, 7, 7], "radius": 1e-8},
        }
    return _write(tmp_path / "study.json", {"protocol": comparison.PROTOCOL, "development": spec})


@pytest.fixture
def isolated_filters(monkeypatch):
    def distances(groups, vertices, faces):
        return [np.full(len(g), 0.1) for g in groups]

    monkeypatch.setattr(comparison, "grouped_surface_distances", distances)
    monkeypatch.setattr(comparison, "run_mesh_filter", lambda *a, **k: {"faces": []})


def test_paired_from_real_terminal_format_read_only(study, capsys, isolated_filters):
    before = {p: sha256_file(p) for p in study.parent.rglob("*") if p.is_file()}
    assert comparison.main([str(study)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["plan_sha256"] == sha256_file(study)
    assert data["held_out"] is None
    split = data["development"]
    assert split["paired"]
    assert len(split["comparisons"]) == 3
    assert split["arms"]["marked"]["final_iteration"] == 2
    assert split["arms"]["global"]["duration_seconds"] == 60
    assert split["arms"]["defaults"]["model"]["attachment"]["type"] == "current"
    areas = split["comparisons"]["global_to_marked"]["areas"]
    for key in ("whole", "tip", "outside"):
        assert areas[key]["equal"] == areas[key]["planned"] > 0
    assert areas["tiny"]["paired"] == 0 and areas["tiny"]["median_delta"] is None
    assert before == {p: sha256_file(p) for p in study.parent.rglob("*") if p.is_file()}


def test_real_mesh_filters_bidirectional_known_gap(tmp_path):
    triangles = [(0, 1, 2)]

    def surface(z):
        return read_vtk_polydata(
            write_vtk_polydata(tmp_path / f"{z}.vtk", [(0, 0, z), (3, 0, z), (0, 4, z)], triangles)
        )

    row = comparison.measure(
        surface(0), surface(0.5), {"left": {"shape": "sphere", "center": [0, 0, 0], "radius": 2.0}}
    )
    assert row["fit_qc"]["boundary_edges"] == 3
    assert row["fit_qc"]["intersecting_faces"] == 0
    for area in ("whole", "outside", "left"):
        result = row["areas"][area]
        for direction in ("original_to_fit", "fit_to_original"):
            samples = result[direction]
            assert len(samples) == 2
            assert all(x["mean"] == pytest.approx(10, abs=1e-4) for x in samples)
        assert result["worst_p95"] == pytest.approx(10, abs=1e-4)


@pytest.mark.parametrize(
    "kind",
    [
        "input",
        "output",
        "cap",
        "identity",
        "reused",
        "missing",
        "failed",
        "interrupted",
        "wrong_run",
        "resume",
        "engine",
        "reset",
    ],
)
def test_no_pairing_when_evidence_inadequate(study, kind):
    plan = _read(study)
    spec = plan["development"]
    runs = spec["runs"]
    run = Path(runs["global"])
    if kind == "input":
        row = _read(run / "manifest.json")["inputs"][0]
        (run / row["staged_path"]).write_text("changed")
    elif kind == "output":
        next((run / "output").glob("*Reconstruction*")).write_text("changed")
    elif kind == "cap":
        spec["max_iterations"] += 1
    elif kind == "identity":
        next(iter(spec["subjects"].values()))["sha256"] = "0" * 64
    elif kind == "reused":
        runs["global"] = runs["defaults"]
    elif kind == "missing":
        runs["global"] = None
    elif kind == "reset":
        log = run / "logs" / "convergence.csv"
        log.write_text(log.read_text().replace("2,-2", "0,-2"))
    elif kind in {"wrong_run", "resume", "engine"}:
        result = _read(run / "result.json")
        if kind == "resume":
            result["resume"] = {"checkpoint": "from-earlier-run"}
        elif kind == "engine":
            result["backend_environment"]["packages"]["deformetrica"] = "different"
        else:
            result["run_id"] = "other"
        _write(run / "result.json", result)
    else:
        _write(
            run / "result.json",
            {**_read(run / "result.json"), "status": kind, "return_code": 1},
        )
        events = run / "events.jsonl"
        lines = events.read_text().splitlines()
        lines[-1] = json.dumps({**json.loads(lines[-1]), "event": kind, "return_code": 1})
        events.write_text("\n".join(lines) + "\n")
    split = comparison.compare(_write(study, plan))["development"]
    assert not split["paired"] and not split["comparisons"]
    if kind == "reused":
        assert "reused" in split["reason"]
    elif kind == "engine":
        assert "runtime" in split["reason"]
    else:
        assert split["arms"]["global"]["status"] == (
            kind if kind in {"failed", "missing", "interrupted"} else "incomparable"
        )


def test_draft_and_split_integrity(tmp_path, capsys):
    source = prepared_example_run(tmp_path)
    assert comparison.main(["--draft", str(source)]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["development"]["runs"]["global"] is None
    plan["held_out"] = plan["development"]
    with pytest.raises(ValueError, match="overlap"):
        comparison.validate_plan(plan)
    study = tmp_path / "study.json"
    with pytest.raises(ValueError, match="duplicate"):
        study.write_text('{"a":1,"a":2}')
        comparison.compare(study)


def test_held_out_requires_matching_frozen_basis(study):
    spec = _read(study)["development"]
    report = comparison._report(Path(spec["runs"]["defaults"]))
    cfg = report.manifest["effective_config"]
    _, info = comparison._describe(report, spec, None, set())
    prior = dict(status="completed", **info)
    with pytest.raises(ValueError, match="frozen"):
        comparison._describe(report, spec, prior, set())
    cfg["optimization"].update(freeze_control_points=True, freeze_template=True)
    cfg["model"]["deformation"]["initial_control_points"] = "controls.txt"
    report.manifest["protected_artifacts"].append(
        {"path": "input/control-points/controls.txt", "sha256": "1" * 64}
    )
    with pytest.raises(ValueError, match="basis"):
        comparison._describe(report, spec, prior, set())
    prior["eligible_bases"] = [[prior["starting_template_sha256"], "1" * 64]]
    comparison._describe(report, spec, prior, set())
    cfg["model"]["noise_std"] = 2.0
    with pytest.raises(ValueError, match="model"):
        comparison._describe(report, spec, prior, set())
    with pytest.raises(ValueError, match="template"):
        comparison._describe(report, spec, None, {prior["starting_template_sha256"]})


def test_distinct_held_out_cohort_frozen_basis(tmp_path, isolated_filters):
    examples = script.parents[1] / "examples"
    meshes = examples / "synthetic" / "meshes"
    plan = {"protocol": comparison.PROTOCOL}
    for split, numbers in (("development", (1, 2)), ("held_out", (3, 4))):
        root = tmp_path / split
        folder = root / "meshes"
        folder.mkdir(parents=True)
        shutil.copyfile(meshes / "template.vtk", folder / "template.vtk")
        for i in numbers:
            name = f"subject-{i:02}.vtk"
            shutil.copyfile(meshes / name, folder / name)
        config = yaml.safe_load((examples / "minimal-atlas.yaml").read_text())
        config["input"].update(directory="./meshes", template="./meshes/template.vtk")
        config["model"]["deformation"]["initial_control_points"] = "./controls.txt"
        (root / "controls.txt").write_text("0 0 0\n1 1 1\n")
        config["optimization"].update(freeze_control_points=True, freeze_template=True)
        cfg = root / "run.yaml"
        runs = {}
        for i, arm in enumerate(comparison.ARMS):
            config["model"]["noise_std"] = 0.1 + 0.01 * i
            cfg.write_text(yaml.safe_dump(config))
            prepared = prepare_run(cfg, run_id="report-test", output_directory=root / arm)
            with patch("test_result_report.prepared_example_run", return_value=prepared):
                runs[arm] = str(_run(root / arm, i * 0.1))
        plan[split] = dict(comparison.draft(Path(runs["defaults"])), runs=runs)
    study = _write(tmp_path / "plan.json", plan)
    results = comparison.compare(study)
    for key in ("development", "held_out"):
        assert results[key]["paired"], results[key]
        assert set(results[key]["original_qc"]) == set(plan[key]["subjects"])

    # Swapping two otherwise valid checks must not silently relabel a learned model.
    runs = plan["held_out"]["runs"]
    runs["marked"], runs["global"] = runs["global"], runs["marked"]
    results = comparison.compare(_write(study, plan))
    assert results["development"]["paired"]
    assert not results["held_out"]["paired"]
    assert "model" in results["held_out"]["arms"]["global"]["reason"]


def test_signed_paired_changes_and_denominators():
    def row(scores):
        return {
            "subjects": {
                name: {"areas": {"tip": {"worst_p95": value}}} for name, value in scores.items()
            },
            "duration_seconds": 60,
        }

    before = row({"A": 4, "B": 3, "C": 1, "D": None})
    after = row({"A": 1, "B": 2, "C": 3, "D": 0})
    tip = comparison._summarize(before, after)["areas"]["tip"]
    assert tip["planned"] == 4 and tip["paired"] == 3
    assert tip["median_delta"] == -1 and tip["max_delta"] == 2
    assert tip["lower"] == 2 and tip["higher"] == 1
    assert tip["delta_by_subject"]["D"] is None
