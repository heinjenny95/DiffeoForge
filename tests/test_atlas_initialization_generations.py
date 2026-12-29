"""Interrupt the real run-local adapter with a synthetic two-row optimizer."""

import json
import logging
import os
import pickle
import sys
import tempfile
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
import yaml
from test_pilot_cohort_handoff import handoff as handoff
from test_reference_atlas_handoff import cold_individual as cold_individual
from test_reference_atlas_handoff import preserved as preserved
from test_runs import abandon_prepared_run

from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_handoff import (
    EARLY_CHECK,
    INITIAL_SCREEN_VERSION,
    PROGRESS,
    adapter_source,
    initialization,
)
from diffeoforge.runs import (
    inspect_resume_source,
    prepare_resume_run,
    prepare_run,
    recover_run,
    verify_prepared_run,
)


class Interrupted(Exception):
    pass


def _driver(monkeypatch, run, start=None):
    manifest = verify_prepared_run(run)
    config = manifest["effective_config"]
    plan = initialization(config)
    labels = plan["subject_labels"]
    rows = np.zeros((len(labels), 2, 3))
    if start is not None:
        rows[:] = np.frombuffer(start, dtype=rows.dtype).reshape(rows.shape)

    class Model:
        def get_momenta(self):
            return self.fixed_effects["momenta"]

    class Gradient:
        def __init__(self, **options):
            self.__dict__.update(options)
            self.current_iteration = 0

        def _get_parameters(self):
            return self.statistical_model.get_momenta().copy()

        def _dump_state_file(self):
            Path(self.state_file).write_bytes(self.current_parameters.tobytes())

        def update(self):
            if getattr(self, "_df_individual_initialization", False):
                self.statistical_model.get_momenta()[:] = 1
                return
            raise Interrupted("joint")

    support = ModuleType("deformetrica.support")
    support.utilities = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "deformetrica.support", support)
    namespace = {
        "_df_ga": Gradient, "_df_os": os, "_df_tempfile": tempfile, "_df_logging": logging,
        "_df_log": logging.getLogger("test.atlas-generation"),
    }
    hashes = {Path(row["path"]).name: row["sha256"] for row in manifest["protected_artifacts"]
              if row["path"].startswith("resume/") and Path(row["path"]).name in {
                  PROGRESS, "early-atlas-pending.json",
              }}
    adapter = adapter_source(config, resume_hashes=hashes)
    installed = (run / "engine/sitecustomize.py").read_text(encoding="utf-8")
    assert f"_DF_ATLAS_RESUME_HASHES = {hashes!r}" in installed
    exec(adapter, namespace)
    model = Model()
    model.fixed_effects = {"momenta": rows}
    estimator = Gradient(
        statistical_model=model,
        dataset=SimpleNamespace(
            subject_ids=labels, deformable_objects=[None] * len(labels), times=[None] * len(labels),
        ),
        max_iterations=2, convergence_tolerance=1e-4, initial_step_size=0.01,
        scale_initial_step_size=True, max_line_search_iterations=10, line_search_shrink=0.5,
        line_search_expand=1.2, print_every_n_iters=1, save_every_n_iters=5, callback=None,
        output_dir=str(run / "output"), state_file=str(run / "output/deformetrica-state.p"),
    )
    abandon_prepared_run(run, checkpoint=start)
    return estimator, namespace


def _seal(run):
    return recover_run(run, reason="Interrupted synthetic fixture", confirm_process_stopped=True)


def _assert_first_row(run, name):
    successor = prepare_resume_run(run, run_id=name)
    config = verify_prepared_run(successor)["effective_config"]
    assert config["optimization"]["max_iterations"] == 2
    assert initialization(config)["completed_initialization_indices"] == [0]
    state = successor / "resume/source-checkpoint.p"
    progress = json.loads((successor / "resume" / PROGRESS).read_bytes())
    assert progress["completed_indices"] == [0]
    assert progress["checkpoint_sha256"] == sha256_file(state)
    np.testing.assert_array_equal(np.fromfile(state).reshape(2, 6), [[1.] * 6, [0.] * 6])
    return successor


@pytest.mark.parametrize("when", ["after_state", "before_activation"])
def test_crash_between_state_and_activation_keeps_last_matching_generation(
    cold_individual, monkeypatch, when,
):
    run = prepare_run(cold_individual[0], run_id="first")
    estimator, ns = _driver(monkeypatch, run)
    save = ns["_df_json_atomic"]

    def interrupt(path, record):
        if record.get("completed_indices") == [0, 1]:
            if when == "before_activation":
                save(path, record)
            raise Interrupted(when)
        save(path, record)

    ns["_df_json_atomic"] = interrupt
    with pytest.raises(Interrupted, match=when):
        estimator.update()
    assert _seal(run)["checkpoint"]["available"]
    before = {p: sha256_file(p) for p in run.rglob("*") if p.is_file()}
    successor = _assert_first_row(run, "recovered")
    assert before == {p: sha256_file(p) for p in run.rglob("*") if p.is_file()}

    # A second interruption before the next row must leave the same seed usable.
    state = (successor / "resume/source-checkpoint.p").read_bytes()
    retry, retry_ns = _driver(monkeypatch, successor, state)
    retry_ns["_df_json_atomic"] = interrupt
    with pytest.raises(Interrupted, match=when):
        retry.update()
    _seal(successor)
    _assert_first_row(successor, "recovered-again")


@pytest.mark.parametrize("damage", ["missing", "corrupt", "wrong-index", "state", "sealed"])
def test_corrupt_newest_generation_falls_back_to_the_verified_pair(
    cold_individual, monkeypatch, damage,
):
    run = prepare_run(cold_individual[0], run_id="cold")
    estimator, ns = _driver(monkeypatch, run)

    def stop(*args):
        raise Interrupted("before joint")

    ns["_df_copy_initial_file"] = stop
    with pytest.raises(Interrupted, match="before joint"):
        estimator.update()
    root = run / "output/atlas-initializers"
    assert sorted(p.name for p in root.iterdir()) == ["00000001", "00000002"]
    latest = root / "00000002"
    progress = latest / PROGRESS
    if damage == "sealed":
        _seal(run)
    if damage == "missing":
        progress.unlink()
    elif damage == "corrupt":
        progress.write_bytes(b"{")
    elif damage == "wrong-index":
        receipt = json.loads(progress.read_bytes())
        receipt["completed_indices"] = [True, 1]
        progress.write_text(json.dumps(receipt))
    else:
        (latest / "deformetrica-state.p").write_bytes(b"bad")
    if damage != "sealed":
        _seal(run)
    _assert_first_row(run, "fallback")
    (root / "00000001/deformetrica-state.p").write_bytes(b"corrupt too")
    with pytest.raises(ConfigurationError, match="verified atlas initialization generation"):
        inspect_resume_source(run)


def test_changed_staged_checkpoint_cannot_be_activated(cold_individual, monkeypatch):
    run = prepare_run(cold_individual[0], run_id="cold")
    estimator, ns = _driver(monkeypatch, run)
    save = ns["_df_json_atomic"]

    def damage(path, record):
        save(path, record)
        if record.get("generation") == 2:
            Path(path).with_name("deformetrica-state.p").write_bytes(b"torn")

    ns["_df_json_atomic"] = damage
    with pytest.raises(RuntimeError, match="verify"):
        estimator.update()
    assert not (run / "output/atlas-initializers/00000002").exists()
    _seal(run)
    _assert_first_row(run, "recovered")


def _pilot(preserved, **settings):
    config, path, _, _, _ = preserved
    initialization(config).update(settings)
    target = path.with_name("pilot.yaml")
    target.write_text(yaml.safe_dump(config), encoding="utf-8")
    return prepare_run(target, run_id="pilot")


@pytest.mark.parametrize("damage", [None, "changed", "nonzero"])
def test_production_first_derivative_can_restart_only_from_the_verified_seed(
    preserved, monkeypatch, damage,
):
    run = _pilot(preserved, early_review_enabled=False)
    assert "production_profile" in verify_prepared_run(run)["effective_config"]["runtime"]
    estimator, _ = _driver(monkeypatch, run)

    def dump_initializer():
        state = {"current_iteration": 1 if damage == "nonzero" else 0,
                 "current_parameters": {"momenta": estimator.current_parameters}}
        Path(estimator.state_file).write_bytes(pickle.dumps(state))

    estimator._dump_state_file = dump_initializer
    with pytest.raises(Interrupted, match="joint"):
        estimator.update()
    checkpoint = Path(estimator.state_file)
    if damage == "changed":
        checkpoint.write_bytes(pickle.dumps({"current_iteration": 0}))
    _seal(run)
    if damage is not None:
        with pytest.raises(ConfigurationError, match="Missing production gradient"):
            inspect_resume_source(run)
        return
    assert not inspect_resume_source(run).optimizer_state
    initial = checkpoint.read_bytes()
    for i in range(2):
        run = prepare_resume_run(run, run_id=f"first-gradient-{i}")
        assert (run / "resume/source-checkpoint.p").read_bytes() == initial
        plan = initialization(verify_prepared_run(run)["effective_config"])
        assert len(plan["completed_initialization_indices"]) == len(plan["subject_labels"])
        if not i:
            abandon_prepared_run(run, checkpoint=initial)
            _seal(run)


def test_interrupted_screen_must_run_again_before_any_joint_iterations(preserved, monkeypatch):
    run = _pilot(preserved, initial_fit_screen=INITIAL_SCREEN_VERSION)
    for index in range(2):
        state = (run / "resume/source-checkpoint.p").read_bytes() if index else None
        estimator, ns = _driver(monkeypatch, run, state)

        def stop(*args):
            raise Interrupted("required screen")

        ns["_df_screen_initial_fits"] = stop
        with pytest.raises(Interrupted, match="required screen"):
            estimator.update()
        _seal(run)
        run = prepare_resume_run(run, run_id=f"resume-{index}")
        plan = initialization(verify_prepared_run(run)["effective_config"])
        assert plan["initial_fit_screen"] == INITIAL_SCREEN_VERSION
        assert "initial_fit_screen_binding" not in plan
        assert not plan["early_review_approved"]


def test_production_flagged_seed_requires_review_before_its_first_joint_step(
    preserved, monkeypatch,
):
    from test_reference_atlas_handoff import _flagged_starting_fit

    from diffeoforge.reference_atlas_handoff import record_early_review

    run = _pilot(preserved, initial_fit_screen=INITIAL_SCREEN_VERSION)
    plan = initialization(verify_prepared_run(run)["effective_config"])
    estimator, ns = _driver(monkeypatch, run)
    reviewed = []

    def dump_initializer():
        state = {"current_iteration": 0, "current_parameters": estimator.current_parameters}
        Path(estimator.state_file).write_bytes(pickle.dumps(state))

    def screen(*args):
        flagged, _ = _flagged_starting_fit(
            run / "output", plan, preserved[-1].template.read_bytes(),
        )
        reviewed.append(plan["subject_labels"][flagged])
        raise KeyboardInterrupt

    estimator._dump_state_file = dump_initializer
    ns["_df_screen_initial_fits"] = screen
    with pytest.raises(KeyboardInterrupt):
        estimator.update()
    _seal(run)
    initial = Path(estimator.state_file).read_bytes()
    with pytest.raises(ConfigurationError, match="Review the flagged"):
        prepare_resume_run(run, run_id="unreviewed")
    record_early_review(run, approved=True, inspected_subjects=reviewed)
    for i in range(2):
        run = prepare_resume_run(run, run_id=f"approved-seed-{i}")
        assert (run / "resume/source-checkpoint.p").read_bytes() == initial
        plan = initialization(verify_prepared_run(run)["effective_config"])
        assert "initial_fit_screen_binding" in plan
        if not i:
            abandon_prepared_run(run, checkpoint=initial)
            _seal(run)


@pytest.mark.parametrize("native_stop", [False, True])
def test_joint_checkpoint_at_review_boundary_keeps_original_before_meshes(
    preserved, monkeypatch, native_stop,
):
    from test_reference_atlas_handoff import _historical_runtime

    # This fixture writes raw momentum bytes without any optimizer dictionary.
    _historical_runtime(preserved[0])
    run = _pilot(preserved, early_review_enabled=True)
    plan = initialization(verify_prepared_run(run)["effective_config"])
    estimator, ns = _driver(monkeypatch, run)
    mesh_bytes = preserved[-1].template.read_bytes()

    def shapes(estimator, phase):
        if phase == "after" and Path(estimator.output_dir) == first_output:
            raise Interrupted("before receipt")
        rows = []
        for i in plan["pilot_indices"]:
            name = f"early-atlas-{phase}/pilot-{i:04d}.vtk"
            path = Path(estimator.output_dir) / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(mesh_bytes)
            rows.append(dict(index=i, path=name, sha256=sha256_file(path)))
        return rows

    ns["_df_pilot_shapes"] = shapes
    first_output = run / "output"
    iteration = 5 if native_stop else plan["early_review_iteration"]
    state = np.full((len(plan["subject_labels"]), 2, 3), 9.0).tobytes()
    if native_stop:
        base = ns["_df_atlas_base_update"]

        def finish(estimator):
            if getattr(estimator, "_df_individual_initialization", False):
                return base(estimator)
            estimator.current_iteration = iteration
            estimator.statistical_model.get_momenta()[:] = 9.

        ns["_df_atlas_base_update"] = finish
    with pytest.raises(Interrupted, match="before receipt" if native_stop else "joint"):
        estimator.update()
    if not native_stop:
        (run / "output/deformetrica-state.p").write_bytes(state)
    _seal(run)
    for index in range(2):
        run = prepare_resume_run(run, run_id=f"joint-{index}")
        assert (run / "resume/source-checkpoint.p").read_bytes() == state
        resumed, ns = _driver(monkeypatch, run, state)
        resumed.current_iteration = iteration

        def after_only(estimator, phase, attempt=index):
            assert phase == "after"
            if not attempt:
                raise Interrupted("before receipt")
            return shapes(estimator, phase)

        ns["_df_pilot_shapes"] = after_only
        with pytest.raises(Interrupted if not index else KeyboardInterrupt):
            resumed.update()
        _seal(run)
    receipt = json.loads((run / "output" / EARLY_CHECK).read_bytes())
    assert receipt["iteration"] == iteration
    assert all((run / "output" / row["before"]["path"]).read_bytes() == mesh_bytes
               for row in receipt["meshes"])
    with pytest.raises(ConfigurationError, match="Review the early atlas"):
        prepare_resume_run(run, run_id="unreviewed")
    (run / "output" / EARLY_CHECK).unlink()
    with pytest.raises(ConfigurationError, match="Missing"):
        prepare_resume_run(run, run_id="bypass")


@pytest.mark.parametrize("changed", [False, True])
def test_early_review_preserves_the_optimizer_checkpoint_digest(preserved, monkeypatch, changed):
    run = _pilot(preserved, early_review_enabled=True)
    estimator, ns = _driver(monkeypatch, run)
    plan = initialization(preserved[0])
    state = Path(estimator.state_file)
    accepted = b"sealed joint state including gradient and next step"

    def finish(estimator):
        estimator.current_iteration = plan["early_review_iteration"]
        state.write_bytes(accepted)
        estimator._df_ms_session = SimpleNamespace(
            terminal={"checkpoint_sha256": sha256_file(state)},
        )
        if changed:
            state.write_bytes(b"changed")

    ns["_df_atlas_base_update"] = finish
    ns["_df_pilot_shapes"] = lambda *args: []
    review = ns["_df_early_joint_update"]
    if changed:
        with pytest.raises(RuntimeError, match="checkpoint changed before early review"):
            review(estimator, plan["subject_labels"], [])
        assert not (run / "output" / EARLY_CHECK).exists()
    else:
        with pytest.raises(KeyboardInterrupt):
            review(estimator, plan["subject_labels"], [])
        receipt = json.loads((run / "output" / EARLY_CHECK).read_bytes())
        assert receipt["checkpoint_sha256"] == sha256_file(state)
        assert state.read_bytes() == accepted


def test_joint_checkpoint_corruption_cannot_rewind_to_an_initializer(cold_individual, monkeypatch):
    run = prepare_run(cold_individual[0], run_id="cold")
    estimator, _ = _driver(monkeypatch, run)
    with pytest.raises(Interrupted, match="joint"):
        estimator.update()
    checkpoint = run / "output/deformetrica-state.p"
    checkpoint.write_bytes(b"native joint state")
    _seal(run)
    assert inspect_resume_source(run).checkpoint_path == checkpoint
    checkpoint.write_bytes(b"changed")
    with pytest.raises(ConfigurationError, match="differs from its inventory"):
        prepare_resume_run(run, run_id="rewind")
