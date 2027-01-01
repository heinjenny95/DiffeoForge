"""Cross the boundary between the pinned optimizer and the host without trusting pickle."""

import csv
import os
import pickle
from pathlib import Path

import numpy as np
import pytest
import yaml
from test_runs import write_run_config

from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_CONVERGENCE,
    GRADIENT_CONVERGENCE,
    INDEPENDENT_MODES,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    independent_policy,
    stop_policy,
)
from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY, optimizer_model_signature
from diffeoforge.reference_production import PROFILE, default_stop, fingerprint, implementation
from diffeoforge.reference_quality_continuation import QualityContinuation
from diffeoforge.reference_snapshot_checkpoint import _signature, read_blocks
from diffeoforge.reference_stopping import (
    CHECKPOINT,
    STATES,
    read_stopping_report,
    verified_snapshot,
    verify_terminal,
)
from diffeoforge.runs import execute_run, prepare_resume_run, prepare_run, verify_prepared_run


def _config(path):
    cfg = load_config(path)
    cfg["runtime"].update(production_profile=PROFILE, precision="float64", threads=1,
                          kernel_backend="torch")
    cfg["output"]["checkpoint_mode"] = "compact_final_export"
    return cfg


def test_new_joint_default_and_fixed_phase11_arithmetic(tmp_path):
    cfg = _config(write_run_config(tmp_path))
    default_stop(cfg, 2)
    assert cfg["project"]["atlas_stop"] == independent_policy(MORPHOSPACE_STABILITY)
    assert cfg["project"]["atlas_stop"]["unlimited_iterations"] is True
    assert cfg["optimization"]["convergence_tolerance"] == 1e-4
    for device, expected in {
        "cpu": "222c2ddc16ade1eba2bc8f1e5f6ed2b78f2b26e89cb2265c204a32295c17e3ec",
        "cuda": "c4ce4dacd3c6efa6b8ad617366580facb7d9227e075b3f55af3c1f5bc688dcf0",
    }.items():
        cfg["runtime"]["device"] = device
        signatures, executions = set(), set()
        for rule in INDEPENDENT_MODES:
            cfg["project"]["atlas_stop"] = independent_policy(rule)
            assert implementation(cfg) == expected
            signatures.add(optimizer_model_signature(cfg, ("a", "b")))
            executions.add(fingerprint(cfg))
        assert len(signatures) == 1
        assert len(executions) == 4


def test_preserve_old_policies_and_exclude_nonjoint_stages(tmp_path):
    cfg = _config(write_run_config(tmp_path))
    default_stop(cfg, 1)
    assert "atlas_stop" not in cfg["project"]
    cfg["project"]["parameter_provenance"] = {"recommendation": {}}
    default_stop(cfg, 2)
    assert "atlas_stop" not in cfg["project"]
    del cfg["project"]["parameter_provenance"]
    cfg["project"]["atlas_stop"] = old = stop_policy("optimizer_convergence")
    default_stop(cfg, 2)
    assert cfg["project"]["atlas_stop"] == old


@pytest.mark.parametrize("source", INDEPENDENT_MODES)
@pytest.mark.parametrize("target", INDEPENDENT_MODES)
def test_distinct_continuation_preserves_policy_even_with_same_scalar(source, target):
    policy = independent_policy(target, unlimited_iterations=False)
    plan = QualityContinuation(target, 1600, 100, "iteration_limit", source, 1600,
                               1e-6, "a" * 64, "b" * 64, policy)
    assert plan.resume_options() == {"iteration_limit": 1700, "joint_policy": policy}
    assert QualityContinuation(**plan.record()) == plan
    with pytest.raises(ConfigurationError):
        QualityContinuation(**dict(plan.record(), mode="optimizer_convergence"))


def test_missing_terminal_ledger_is_not_a_success(tmp_path):
    path = write_run_config(tmp_path)
    path.write_text(yaml.safe_dump(_config(path)))
    run = prepare_run(path, run_id="joint")
    manifest = verify_prepared_run(run)
    assert "stopping-criteria.json" in (run / "engine/sitecustomize.py").read_text()
    with pytest.raises(ConfigurationError, match="stopping-criteria.json"):
        verify_terminal(run, manifest)


def test_successor_allows_only_current_and_exact_prior_observer(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from diffeoforge import reference_stopping as stopping

    previous = "1feaa7ad42e1d38bf1ce2a3b5e9d09dbd71795d5b0aa6d243d9f9d61d3213dad"
    current = stopping._implementation()
    assert previous != current
    evidence = SimpleNamespace(terminal_status="completed", inventory={"files": []})
    report = dict(policy={"monitor": True}, states={}, hits={})
    monkeypatch.setattr(stopping, "_index", lambda *a, **k: report)
    for digest in (previous, "1752a8177044e09c8b4fa997613d2da3a02fcd94bc40f1511fb1cfb5ff3cbe18",
                   current):
        output = tmp_path / digest
        (output / "engine").mkdir(parents=True)
        report["context"] = {"implementation_sha256": digest}
        artifacts = []
        stopping._stage_seed(tmp_path, output, {}, evidence, 0, artifacts)
        assert json.loads(artifacts[0].read_text()) == report
    report["context"] = {"implementation_sha256": "0" * 64}
    with pytest.raises(ConfigurationError, match="Incompatible stopping implementation"):
        stopping._stage_seed(tmp_path, tmp_path, {}, evidence, 0, [])


@pytest.mark.parametrize("cancelled,reason", [(True, "interrupted"), (False, "backend_failure")])
def test_hard_exit_closes_only_the_unsealed_live_table(tmp_path, cancelled, reason):
    from diffeoforge.reference_stopping import SUMMARY
    from diffeoforge.reference_stopping_recovery import close_unfinished_summary

    path = write_run_config(tmp_path)
    path.write_text(yaml.safe_dump(_config(path)))
    run = prepare_run(path, run_id="aborted")
    manifest = verify_prepared_run(run)
    table = run / "output" / SUMMARY
    live = ("criterion,status,storage_status,stop_reason\n"
            "gradient_1e-6,not_reached,not_applicable,running\n")
    table.write_text(live)
    close_unfinished_summary(run, manifest, interrupted=cancelled)
    assert list(csv.DictReader(table.read_text().splitlines())) == [{
        "criterion": "gradient_1e-6", "status": "evaluation_failed",
        "storage_status": "unconfirmed", "stop_reason": reason,
    }]
    before = table.read_bytes()
    close_unfinished_summary(run, manifest, interrupted=not cancelled)
    assert table.read_bytes() == before
    table.write_text(live)
    (run / "output-inventory.json").write_text("{}")
    close_unfinished_summary(run, manifest, interrupted=cancelled)
    assert table.read_text() == live


def test_cli_resume_requires_explicit_rule_and_matching_threshold(tmp_path, monkeypatch):
    from diffeoforge import cli

    calls = []

    def observe(source, **options):
        calls.append(options)
        raise ConfigurationError("No backend needed for this parsing test")

    monkeypatch.setattr(cli, "prepare_resume_run", observe)
    args = ["resume", str(tmp_path), "--iteration-limit", "300", "--joint-tolerance", "1e-6"]
    assert cli.main(args) == 2
    assert not calls
    for rule in (DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE):
        assert cli.main([*args, "--joint-stop", rule]) == 2
        assert calls[-1]["joint_policy"] == independent_policy(rule, tolerance=1e-6)
        assert calls[-1]["iteration_limit"] == 300
    assert len(calls) == 2
    change = ["resume", str(tmp_path), "--joint-stop", MORPHOSPACE_STABILITY]
    for budget in ([], ["--unlimited"], ["--iteration-limit", "300"]):
        assert cli.main(change + budget) == 2
        capped = "--iteration-limit" in budget
        assert calls[-1]["joint_policy"] == independent_policy(
            MORPHOSPACE_STABILITY, unlimited_iterations=not capped
        )
        assert calls[-1]["iteration_limit"] == (300 if capped else None)
    for mode in (GRADIENT_CONVERGENCE, DEFORMETRICA_CONVERGENCE, ITERATION_TARGET):
        assert cli.main(["resume", str(tmp_path), "--joint-stop", mode]) == 2
    assert len(calls) == 5
    assert cli.main(["resume", str(tmp_path)]) == 2
    assert "joint_policy" not in calls[-1]


def _checkpoint():
    free = {"momenta": np.arange(12.).reshape(2, 2, 3)}
    return {
        "current_iteration": 3, "current_parameters": free,
        "diffeoforge_fixed_parameters_v1": {
            "control_points": np.ones((2, 3)), "landmark_points": np.zeros((4, 3)),
        },
        OPTIMIZER_KEY: {
            "signature": "model", "iteration": 3, "parameters_sha256": _signature(free),
            "gradient": {"momenta": -free["momenta"]}, "step": {"momenta": .1},
            "attachment": np.asarray(-3.), "regularity": np.asarray(-.4),
            "initial_log_likelihood": np.float64(-5.),
        },
    }


def test_joint_source_rejects_mixed_fields_or_optimizer_from_another_run(tmp_path):
    import hashlib

    from diffeoforge.reference_stopping import _check_joint_checkpoint

    cfg = _config(write_run_config(tmp_path))
    payload = _checkpoint()
    fields = payload["current_parameters"]
    payload["diffeoforge_stopping_v1"] = dict(version=1, iteration=3, run_id="first")
    payload[OPTIMIZER_KEY]["signature"] = optimizer_model_signature(cfg, ("a", "b"))
    manifest = dict(effective_config=cfg, run_id="first", protected_artifacts=[],
                    inputs=[dict(role="subject", staged_path=s) for s in ("a", "b")])
    path = tmp_path / CHECKPOINT
    raw = pickle.dumps(payload, protocol=4)
    digest = hashlib.sha256(raw).hexdigest()
    path.write_bytes(raw)
    row = dict(iteration=3, checkpoint={"path": "x.npz"}, objective=-3.4, weighted_fit_error=3.,
               previous_iteration=None, long_window=dict(previous_iteration=None))
    fields = {**fields, "control_points": np.ones((2, 3))}
    np.savez(tmp_path / "x.npz", **fields)

    def check():
        history = {"observations": [row], "deformation_kernel_width": 1.0}
        _check_joint_checkpoint(manifest, path, digest, 3, history, tmp_path)

    check()
    manifest["run_id"] = "second"
    with pytest.raises(ConfigurationError, match="different run"):
        check()
    manifest["protected_artifacts"] = [dict(path="resume/source-checkpoint.p", sha256=digest)]
    check()  # A second interruption may leave the exact parent state untouched.
    fields["momenta"][0] += 1.
    np.savez(tmp_path / "x.npz", **fields)
    with pytest.raises(ConfigurationError, match="field and checkpoint differ"):
        check()
    for broken in (raw[:-1], raw + raw, raw[:32]):
        path.write_bytes(broken)
        digest = hashlib.sha256(broken).hexdigest()
        with pytest.raises(ConfigurationError, match="Invalid numeric"):
            check()


def test_recheck_bound_matrices_refuses_a_false_stability_decision(tmp_path):
    from diffeoforge._atlas_distance_metric import compare_distances
    from diffeoforge.reference_morphospace_history import verify_distance_decisions

    labels = tuple("abcd")
    matrix = np.ones((4, 4)) - np.eye(4)
    vertices = np.array([[1., 1., 1.], [1., -1., -1.], [-1., 1., -1.], [-1., -1., 1.]])
    for i, d in ((0, 100.), (200, 101.)):
        np.savez(tmp_path / f"{i}.npz", distances=d * matrix, control_points=np.zeros((1, 3)),
                 momenta=vertices[:, None, :] * (d / np.sqrt(8.)))
    change = compare_distances(100 * matrix, 101 * matrix, labels)
    row = dict(**change, iteration=200, previous_iteration=0, window_iterations=200,
               checkpoint={"path": "200.npz"})
    row["long_window"] = dict(row)
    first = dict(iteration=0, previous_iteration=None, checkpoint={"path": "0.npz"},
                 long_window=dict(previous_iteration=None))
    history = {"observations": [first, row], "deformation_kernel_width": 1.}
    verify_distance_decisions(tmp_path, history, labels, 203, {})
    row.update(cohort_percent=np.nextafter(1., 0.), stable=True)
    with pytest.raises(ConfigurationError, match="differ from the retained matrices"):
        verify_distance_decisions(tmp_path, history, labels, 203, {})


@pytest.mark.parametrize("scale", [1., 1.e-30])
@pytest.mark.parametrize("changed", [0, 200, 400])
def test_stale_matrix_cannot_hide_drift_in_a_stability_window(tmp_path, scale, changed):
    from diffeoforge._atlas_distance_metric import compare_distances, distance_matrix
    from diffeoforge.reference_morphospace_history import verify_distance_decisions

    labels = tuple("abc")
    points = np.zeros((1, 3))
    momenta = scale * np.eye(3)[:, None, :]
    matrix = distance_matrix(momenta, points, 1.)
    rows = []
    for k in (0, 200, 400):
        name = f"{k}.npz"
        parameters = dict(momenta=momenta, control_points=points)
        np.savez(tmp_path / name, distances=matrix, **parameters)
        windows = []
        for lag in (200, 400):
            change = compare_distances(matrix if k else None, matrix, labels)
            change["stable"] = change["stable"] and k >= lag
            windows.append(dict(previous_iteration=max(0, k - lag) if k else None,
                                window_iterations=min(k, lag), **change))
        rows.append(dict(iteration=k, checkpoint={"path": name}, objective=-1.,
                         weighted_fit_error=1., **windows[0], long_window=windows[1]))
    history = dict(observations=rows, deformation_kernel_width=1.)
    state = dict(parameters=parameters, attachment=-1., regularity=0.)
    verify_distance_decisions(tmp_path, history, labels, 400, state)
    drift = dict(momenta=1.1 * momenta, control_points=points)
    np.savez(tmp_path / f"{changed}.npz", distances=matrix, **drift)
    if changed == 400:
        state["parameters"] = drift
    with pytest.raises(ConfigurationError, match="disagrees with the retained fields"):
        verify_distance_decisions(tmp_path, history, labels, 400, state)


@pytest.mark.parametrize("protocol", [4, 5])
def test_verified_blocks_preserve_precision_and_reject_invalid_evidence(tmp_path, protocol):
    import hashlib

    path = tmp_path / CHECKPOINT

    def read(payload):
        raw = pickle.dumps(payload, protocol=protocol)
        path.write_bytes(raw)
        return read_blocks(path, hashlib.sha256(raw).hexdigest(), 3, "model", 2)

    original = _checkpoint()
    blocks = read(original)
    assert blocks["parameters"]["momenta"].tobytes() == np.arange(12.).tobytes()
    assert blocks["parameters"]["landmark_points"].shape == (4, 3)
    assert blocks["attachment"] == -3.
    with pytest.raises(ConfigurationError, match="checksum"):
        read_blocks(path, "a" * 64, 3, "model", 2)
    for key, invalid in [
        ("gradient", {"momenta": np.zeros((2, 2, 3), dtype="f4")}),
        ("signature", "other"), ("step", {"momenta": 0.}), ("regularity", np.nan),
        ("parameters_sha256", "0" * 64), ("attachment", Path),
    ]:
        broken = _checkpoint()
        broken[OPTIMIZER_KEY][key] = invalid
        with pytest.raises(ConfigurationError):
            read(broken)


@pytest.mark.parametrize("metric", ["current", "varifold"])
def test_optional_limit_preserves_secondary_rules_on_extension(tmp_path, metric):
    path = _native_cohort(tmp_path, metric)
    config = load_config(path)
    config["optimization"]["max_iterations"] = 2
    config["project"]["atlas_stop"] = independent_policy(
        MORPHOSPACE_STABILITY, unlimited_iterations=False
    )
    path.write_text(yaml.safe_dump(config))
    run = prepare_run(path, run_id="bounded")
    assert execute_run(run) == 0
    original = read_stopping_report(run)
    assert original["policy"] == config["project"]["atlas_stop"]
    assert original["terminal"]["reason"] == "iteration_limit"
    assert original["terminal"]["iteration"] == 2
    assert original["primary"] not in original["hits"]
    with (run / "output" / "Stopping criteria summary.csv").open() as stream:
        rows = {r["criterion"]: r for r in csv.DictReader(stream)}
    assert set(rows) == {
        "deformetrica_1e-4", "deformetrica_1e-6", "gradient_1e-6", MORPHOSPACE_STABILITY,
    }
    assert rows[MORPHOSPACE_STABILITY]["status"] == "not_evaluable"
    assert all(r["stop_reason"] == "iteration_limit" for r in rows.values())
    extension = prepare_resume_run(run, run_id="extension", additional_iterations=300)
    inherited = verify_prepared_run(extension)["effective_config"]
    assert inherited["project"]["atlas_stop"] == original["policy"]
    assert inherited["optimization"]["max_iterations"] == 302
    changed = prepare_resume_run(run, run_id="different", iteration_limit=4,
                                 joint_policy=independent_policy(GRADIENT_CONVERGENCE))
    assert execute_run(changed) == 0
    later = read_stopping_report(changed)
    assert later["primary"] == "gradient_1e-6"
    assert later["latest"]["initial_objective"] == original["latest"]["initial_objective"]
    assert later["states"]["0"] == original["states"]["0"]
    assert read_stopping_report(run) == original


def test_prior_comparison_observer_resumes_with_verified_distances(tmp_path, monkeypatch):
    from diffeoforge import reference_morphospace_stopping as metric
    from diffeoforge import reference_stopping as stopping

    path = _native_cohort(tmp_path, "varifold")
    config = load_config(path)
    config["optimization"]["max_iterations"] = 2
    config["project"]["atlas_stop"] = independent_policy(
        MORPHOSPACE_STABILITY, unlimited_iterations=False
    )
    path.write_text(yaml.safe_dump(config))
    digest = "1752a8177044e09c8b4fa997613d2da3a02fcd94bc40f1511fb1cfb5ff3cbe18"
    original_source = metric.metric_source
    with monkeypatch.context() as old:
        old.setattr(stopping, "_implementation", lambda: digest)
        old.setattr(metric, "metric_source", lambda *, legacy=False, historical=False:
                    original_source(legacy=legacy, historical=True))
        run = prepare_run(path, run_id="previous-policy")
        assert execute_run(run) == 0
    original = read_stopping_report(run)
    assert original["context"]["implementation_sha256"] == digest
    extension = prepare_resume_run(run, run_id="verified-successor", iteration_limit=3,
                                   joint_policy=original["policy"])
    assert execute_run(extension) == 0
    later = read_stopping_report(extension)
    assert later["context"]["implementation_sha256"] == stopping._implementation()
    assert later["terminal"]["iteration"] == 3
    assert later["states"]["0"] == original["states"]["0"]
    assert read_stopping_report(run) == original


def _native_cohort(tmp_path, metric):
    python = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
    if not python:
        pytest.skip("Set DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON for the pinned CPU backend")
    path = write_run_config(tmp_path)
    cfg = _config(path)
    subject = tmp_path / "meshes/subject-b.vtk"
    subject.write_text(subject.read_text().replace("1 0 0", "1.01 0 0"))
    cfg["runtime"]["launcher"]["executable"] = str(Path(python).with_name("deformetrica"))
    cfg["model"]["attachment"].update(type=metric, kernel_width=.5)
    cfg["model"]["deformation"].update(kernel_width=.8, initial_control_point_spacing=.8,
                                         use_rk2=True)
    path.write_text(yaml.safe_dump(cfg))
    return path


def test_identical_targets_stop_unmeasurable_atlas_and_restore_accepted_state(tmp_path):
    """Identical moving fields yield zero distances, despite a changing objective."""
    path = _native_cohort(tmp_path, "varifold")
    (tmp_path / "meshes/subject-a.vtk").write_bytes(
        (tmp_path / "meshes/subject-b.vtk").read_bytes()
    )
    cfg = load_config(path)
    cfg["project"]["atlas_stop"] = independent_policy(MORPHOSPACE_STABILITY)
    path.write_text(yaml.safe_dump(cfg))
    run = prepare_run(path, run_id="zero-distances")
    assert execute_run(run) != 0
    before = read_stopping_report(run)
    assert before["terminal"]["monitor_error"] == "missing_distances"
    assert before["terminal"]["iteration"] == 75
    assert before["terminal"]["export"] == "not_started"
    assert before["primary"] not in before["hits"]
    snapshot = verified_snapshot(run, 75)
    assert snapshot["state"]["measurement"]["iteration"] == 75
    # A retry cannot invent a useful baseline or turn this into stability.
    retry = prepare_resume_run(run, run_id="restore")
    assert execute_run(retry) != 0
    after = read_stopping_report(retry)
    assert after["terminal"]["monitor_error"] == "missing_distances"
    assert after["terminal"]["iteration"] == 100
    assert after["primary"] not in after["hits"]
    assert verified_snapshot(retry, 75)["state"] == snapshot["state"]
    assert verified_snapshot(retry, 100)["initial_objective"] == snapshot["initial_objective"]
    assert read_stopping_report(run) == before


@pytest.mark.parametrize("metric", ["current", "varifold"])
def test_real_joint_atlas_restore_and_first_hit_identity(tmp_path, metric):
    path = _native_cohort(tmp_path, metric)
    cfg = load_config(path)
    cfg["project"]["atlas_stop"] = independent_policy(GRADIENT_CONVERGENCE, tolerance=1e6)
    path.write_text(yaml.safe_dump(cfg))
    first = prepare_run(path, run_id="origin")
    assert execute_run(first) == 0
    before = read_stopping_report(first)
    assert before["terminal"]["iteration"] == before["hits"][before["primary"]] == 0
    original = verified_snapshot(first, 0)
    second = prepare_resume_run(first, run_id="fixed", iteration_limit=2,
                                joint_policy=independent_policy(ITERATION_TARGET))
    assert execute_run(second) == 0
    after = read_stopping_report(second)
    assert after["terminal"]["iteration"] == 2
    assert after["states"]["0"] == before["states"]["0"]
    assert verified_snapshot(second, 2)["initial_objective"] == original["initial_objective"]
    assert verified_snapshot(second, 0)["state"] == original["state"]
    assert verified_snapshot(second, 2)["state"]["measurement"]["morphospace"] is None
    terminal_file = second / "output" / CHECKPOINT
    original_terminal = terminal_file.read_bytes()
    terminal_file.write_bytes(b"damaged later result")
    assert verified_snapshot(second, 0)["state"] == original["state"]
    with pytest.raises(ConfigurationError):
        read_stopping_report(second)
    terminal_file.write_bytes(original_terminal)
    with pytest.raises(ConfigurationError):
        verified_snapshot(second, 1)
    checkpoint = second / "output" / STATES / "iteration-0" / CHECKPOINT
    checkpoint.write_bytes(checkpoint.read_bytes()[:-1])
    with pytest.raises(ConfigurationError):
        verified_snapshot(second, 0)
    with pytest.raises(ConfigurationError):
        prepare_resume_run(second, run_id="bad", iteration_limit=5,
                           joint_policy=independent_policy(
                               MORPHOSPACE_STABILITY, unlimited_iterations=False
                           ))
    assert not (second.parent / "bad").exists()
    assert verified_snapshot(first, 0)["state"] == original["state"]
