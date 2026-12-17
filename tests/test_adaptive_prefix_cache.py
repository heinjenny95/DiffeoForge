"""Live adaptive dispatch reuses only byte-verified fixed prefix surface shots."""

import copy
import shutil
from pathlib import Path

import pytest
from test_adaptive_first_review import _desktop
from test_pilot_adaptive_run import action as action
from test_regional_endpoint_cache import case as case

from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import regional_evaluation as evaluation
from diffeoforge import regional_fit
from diffeoforge.mesh import sha256_file


@pytest.fixture
def chain(case):
    parent = case.runs["parent"].path
    case.plans["child"] = dict(residual=dict(
        parent_run=str(parent), parent_manifest_sha256=sha256_file(parent / "manifest.json")))
    return case.runs["child"].path


def test_scoped_to_continuation_after_review(action, case, chain, monkeypatch):
    original = action.Runner.run_current_stage
    rows = []

    def stage(self, **kwargs):
        rows.append(evaluation.evaluate(chain, case.root / f"step-{len(rows)}", _cache={}))
        return original(self, **kwargs)

    monkeypatch.setattr(action.Runner, "run_current_stage", stage)
    action.errors[:] = [10.] * 20
    first = action.prepare_iterative(action.arguments)
    first = runner.run(_desktop(action, first))
    token = runner.presentation(first)["next_stage"]
    runner.run(_desktop(action, first, token))
    assert len(rows) >= 3
    assert all("native_endpoint_reuse" not in row for row in rows)
    assert all("native_endpoint_reuse" not in row["prefix"] for row in rows[:2])
    for row in rows[2:]:
        proof = row["prefix"]["native_endpoint_reuse"]
        assert not proof["native_process_started"] and "adaptive run" in proof["scope"]
        assert proof["source"] == str((case.root / "step-1-prefix").resolve())
        assert row["prefix"]["endpoint"]["sha256"] == rows[1]["prefix"]["endpoint"]["sha256"]
        assert row["prefix"]["endpoint"]["path"] != rows[1]["prefix"]["endpoint"]["path"]
    assert evaluation._SIBLING_PREFIXES.get() is None
    assert len(case.calls) == len(rows) + 2


def test_grid_time_field_and_point_cloud_stay_separate(case, chain):
    grid = case.root / "grid.vtk"
    regional_fit._save(grid, case.vertices + 1, case.faces)
    with evaluation.sibling_prefix_cache():
        for i, opts in enumerate(({}, {"count": 37}, {"_source": grid})):
            row = evaluation.evaluate(chain, case.root / f"s-{i}", _cache={}, **opts)
            assert "native_endpoint_reuse" not in row["prefix"]
        case.runs["parent"].momenta_path.write_text("3")
        row = evaluation.evaluate(chain, case.root / "other", _cache={})
        assert "native_endpoint_reuse" not in row["prefix"]
        for i in range(2):
            point = evaluation.evaluate_points(
                chain, case.vertices, case.root / f"p-{i}", count=73, _cache={})
            assert "native_endpoint_reuse" not in point["prefix"]
    assert len(case.calls) == 12


def test_distinct_children_replay_common_parent_and_fit_their_own_fields(case, chain):
    other = shutil.copytree(chain, case.root / "other-child")
    field = case.runs[other.name] = copy.deepcopy(case.runs["child"])
    field.path = other
    field.momenta_path = other / "momenta.txt"
    field.control_points_path = other / "controls.txt"
    field.momenta_path.write_text("4")
    with evaluation.sibling_prefix_cache():
        first = evaluation.evaluate(chain, case.root / "first", _cache={})
        second = evaluation.evaluate(other, case.root / "second", _cache={})
    assert [row[0] for row in case.calls] == [case.runs["parent"].path, chain, other]
    assert first["prefix"]["endpoint"]["sha256"] == second["prefix"]["endpoint"]["sha256"]
    assert first["endpoint"]["sha256"] != second["endpoint"]["sha256"]
    assert "native_endpoint_reuse" not in second


def test_altered_shared_artifacts_refuse_reuse_and_clear_scope(case, chain):
    with pytest.raises(ValueError, match="cached fixed Shooting artifact"):
        with evaluation.sibling_prefix_cache():
            first = evaluation.evaluate(chain, case.root / "first", _cache={})
            Path(first["prefix"]["endpoint"]["path"]).write_bytes(b"tampered")
            evaluation.evaluate(chain, case.root / "second", _cache={})
    assert evaluation._SIBLING_PREFIXES.get() is None
    assert not (case.root / "second-prefix").exists() and len(case.calls) == 2


def test_capacity_is_bounded(case, chain, monkeypatch):
    monkeypatch.setattr(evaluation, "_MAX_PREFIXES", 2)
    with evaluation.sibling_prefix_cache():
        for i, n in enumerate((37, 73, 37, 145, 73)):
            row = evaluation.evaluate(chain, case.root / f"check-{i}", _cache={}, count=n)
            assert ("native_endpoint_reuse" in row["prefix"]) == (i == 2)
            assert len(evaluation._SIBLING_PREFIXES.get()) <= 2
