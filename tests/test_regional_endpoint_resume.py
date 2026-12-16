"""Synthetic fixed-field retries must keep new evidence and verify old bytes."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_regional_endpoint_cache import case as case

from diffeoforge import _qualification_cache, reference_fixed_shooting
from diffeoforge import regional_evaluation as evaluation
from diffeoforge.desktop import recent_projects
from diffeoforge.mesh import sha256_file


def test_real_cache_across_attempts_with_windows_artifacts(case, monkeypatch):
    root = case.root
    run = case.runs["parent"].path
    tree = root / "regional-evaluations"
    (root / "study.json").write_text("{}")
    monkeypatch.setattr(recent_projects, "default_store_path", lambda: root / "local/store.json")
    monkeypatch.setattr(_qualification_cache, "_worker_identity", lambda: "synthetic")
    shoot = reference_fixed_shooting.shoot

    def windows_layout(*args, **kwargs):
        paths, protected = shoot(*args, **kwargs)
        destination = args[3]
        adapter = destination / "engine/sitecustomize.py"
        adapter.write_text(reference_fixed_shooting.ADAPTER)
        protected["engine/sitecustomize.py"] = sha256_file(adapter)
        (destination / "engine/__pycache__").mkdir()
        (destination / "engine/__pycache__/sitecustomize.pyc").write_bytes(b"not evidence")
        (destination / "output/temporary_info.log").write_text("extra log")
        return paths, {path.replace("/", "\\"): d for path, d in protected.items()}

    monkeypatch.setattr(reference_fixed_shooting, "shoot", windows_layout)
    with _qualification_cache.qualification_cache(root, run, "candidate") as cache:
        first = evaluation.evaluate(run, tree / "first", _cache={})
        assert cache.hits["shoot"] == 0
    with _qualification_cache.qualification_cache(root, run, "candidate") as cache:
        second = evaluation.evaluate(run, tree / "second", _cache={})
        assert cache.hits["shoot"] == 1
        assert first["protected"] == second["protected"]
        assert (tree / "second/engine/sitecustomize.py").is_file()
        assert not (tree / "second/engine/__pycache__").exists()
        assert not (tree / "second/output/temporary_info.log").exists()
    with _qualification_cache.qualification_cache(root, run, "different") as cache:
        evaluation.evaluate(run, tree / "third", _cache={})
        assert cache.hits["shoot"] == 0
    assert len(case.calls) == 2


@pytest.fixture
def retry(case, monkeypatch):
    rows = {}

    def save(namespace, key, payload):
        assert namespace == "shoot" and len(key) == 64
        rows[namespace, key] = payload

    store = SimpleNamespace(load=lambda namespace, key: rows.get((namespace, key)), save=save,
                            hits={"shoot": 0})
    monkeypatch.setattr(_qualification_cache, "current_cache", lambda: store)
    tree = case.root / "regional-evaluations"
    run = case.runs["parent"].path

    def evaluate(name, **options):
        return evaluation.evaluate(run, tree / name, _cache={}, **options)

    return SimpleNamespace(rows=rows, tree=tree, run=run, evaluate=evaluate)


def test_retry_reuses_surface_and_prefix_but_has_its_own_receipt(case, retry):
    child = case.runs["child"].path
    case.plans["child"] = dict(residual=dict(parent_run=str(retry.run),
        parent_manifest_sha256=sha256_file(retry.run / "manifest.json")))
    first = evaluation.evaluate(child, retry.tree / "first", _cache={})
    assert len(retry.rows) == 2
    prior = retry.tree / "first/evaluation.json"
    digest = sha256_file(prior)
    (prior.parent / "quality.json").write_text("never copy")
    (prior.parent / "engine/unrelated.py").write_text("never copy")
    second = evaluation.evaluate(child, retry.tree / "second", _cache={})
    assert len(case.calls) == 2
    assert sha256_file(prior) == digest
    for row in (second, second["prefix"]):
        assert row["native_endpoint_reuse"]["native_process_started"] is False
        assert row["optimizer_updates"] == 0
        assert row["endpoint"]["sha256"] == sha256_file(Path(row["endpoint"]["path"]))
    assert second["endpoint"]["sha256"] == first["endpoint"]["sha256"]
    assert second["endpoint"]["path"] != first["endpoint"]["path"]
    assert json.loads((retry.tree / "second/evaluation.json").read_text()) == second
    assert not (retry.tree / "second/quality.json").exists()
    assert not (retry.tree / "second/engine/unrelated.py").exists()


def test_retry_reuses_incremental_points_only_on_exact_grid_and_field(case, retry):
    def points(name, xyz, count=73):
        dest = retry.tree / name / "level-1/new-material-points"
        dest.parent.mkdir(parents=True)
        return evaluation.evaluate_points(retry.run, xyz, dest, count=count, _cache={})

    first = points("first", case.vertices)
    second = points("retry", case.vertices)
    assert second["native_endpoint_reuse"]["native_process_started"] is False
    assert first["endpoint"]["sha256"] == second["endpoint"]["sha256"]
    points("different-order", case.vertices[::-1])
    points("different-grid", case.vertices, count=145)
    (retry.run / "momenta.txt").write_text("3")
    points("different-field", case.vertices)
    assert len(case.calls) == 4


@pytest.mark.parametrize("change", ["endpoint", "protected", "grid", "missing", "link"])
def test_unusable_prior_artifacts_never_supply_an_endpoint(case, retry, change):
    first = retry.evaluate("first")
    endpoint = Path(first["endpoint"]["path"])
    if change == "endpoint":
        endpoint.write_bytes(b"changed")
    elif change == "protected":
        (retry.tree / "first/source/control-points.txt").write_bytes(b"changed")
    elif change == "grid":
        (retry.tree / "first/output/Shooting__grid.json").write_text("{}")
    elif change == "missing":
        endpoint.unlink()
    elif change == "link":
        (case.root / "linked.vtk").hardlink_to(endpoint)
    second = retry.evaluate("retry")
    assert "native_endpoint_reuse" not in second
    assert len(case.calls) == 2


@pytest.mark.parametrize("change", ["unsealed", "broken", "path", "relative", "identity", "scope"])
def test_unbound_or_out_of_scope_index_never_copies_files(case, retry, change):
    retry.evaluate("first")
    key, payload = next(iter(retry.rows.items()))
    row = json.loads(payload)
    if change == "unsealed":
        retry.rows.clear()
    elif change == "broken":
        retry.rows[key] = b"{"
    else:
        if change == "path":
            row["directory"] = str(retry.tree / "first")
        elif change == "relative":
            row["directory"] = "../regional-evaluations/first"
        elif change == "identity":
            row["identity"][1] = "a" * 64
        elif change == "scope":
            extra = retry.tree / "first/source/unrelated.txt"
            extra.write_text("unrelated")
            row["files"]["source/unrelated.txt"] = sha256_file(extra)
        retry.rows[key] = json.dumps(row).encode()
    second = retry.evaluate("second")
    assert "native_endpoint_reuse" not in second
    assert not (retry.tree / "second/source/unrelated.txt").exists()
    assert len(case.calls) == 2


def test_interrupted_shot_never_publishes_and_retry_can_cancel(case, retry, monkeypatch):
    shoot = reference_fixed_shooting.shoot

    def interrupted(*args, **kwargs):
        shoot(*args, **kwargs)
        raise InterruptedError("synthetic stop")

    with monkeypatch.context() as patch:
        patch.setattr(reference_fixed_shooting, "shoot", interrupted)
        with pytest.raises(InterruptedError, match="synthetic stop"):
            retry.evaluate("aborted")
    assert not retry.rows
    retry.evaluate("first")
    with pytest.raises(InterruptedError, match="cancelled"):
        retry.evaluate("cancelled", cancelled=iter([False, True]).__next__)
    assert not (retry.tree / "cancelled").exists()
    assert len(case.calls) == 2
