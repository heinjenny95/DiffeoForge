"""Regression checks for the accepted-state joint curvature profile."""

import ast
import copy
import hashlib
import pickle
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from test_production_surface_profile import fresh

from diffeoforge import reference_gradient_search as solver
from diffeoforge import reference_production as prod
from diffeoforge import reference_snapshot_checkpoint as snapshots
from diffeoforge.config import ConfigurationError
from diffeoforge.reference_atlas_stop import MORPHOSPACE_STABILITY, independent_policy
from diffeoforge.reference_joint_curvature import optimizer_source
from diffeoforge.reference_optimizer_state import OPTIMIZER_SOURCE, optimizer_model_signature
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.runs import prepare_run_against_plan, verify_prepared_run
from diffeoforge.scientific_report import _numerical_methods


def test_prepared_solver_identity_and_methods(tmp_path):
    path, source = fresh(tmp_path)
    source["project"]["atlas_stop"] = independent_policy(MORPHOSPACE_STABILITY)
    source["optimization"]["line_search_profile"] = solver.CURVATURE_SEARCH
    path.write_text(yaml.safe_dump(source))
    plan = plan_reference_preparation(path, run_id="joint-curvature")
    run = prepare_run_against_plan(path, plan)
    config = verify_prepared_run(run)["effective_config"]
    prod.verify_source(run, config, exact=True)
    assert "limited-memory BFGS" in _numerical_methods("deformetrica_reference", config)
    assert "pairs" in optimizer_source(config)
    assert "_df_lb_restore" in (run / "engine/sitecustomize.py").read_text()
    signature = optimizer_model_signature(config, ("x", "y"))
    config["optimization"]["line_search_profile"] = solver.SCREENED_SEARCH
    assert optimizer_source(config) == OPTIMIZER_SOURCE
    assert signature != optimizer_model_signature(config, ("x", "y"))
    assert hashlib.sha256(solver.solver_source(config).encode()).hexdigest() == (
        "294a6ee853cfb9b6b3c62f2b6af3226a2d9ecf563042d53c1323e49195ade11b"
    )


@pytest.fixture
def scope():
    ns = {}
    ast.parse(solver.CURVATURE_SOURCE, feature_version=(3, 8))
    exec(solver.CURVATURE_SOURCE, ns)
    return SimpleNamespace(**{key[4:]: v for key, v in ns.items() if key.startswith("_df_")})


def quadratic(alg, steps, *, resume=None, baseline=False):
    # A rotated quadratic with interacting parameter blocks.
    weights = np.geomspace(1.0, 3000.0, 12)

    def evaluate(x, with_grad=True):
        assert with_grad
        a, b = x["control_points"], x["momenta"]
        y = (a - 0.1 * b) * weights
        z = b * weights[::-1]
        loss = np.sum(y * (a - 0.1 * b) + z * b)
        return -0.5 * loss, -1.0, {"control_points": -y, "momenta": 0.1 * y - z}

    est = SimpleNamespace(
        current_iteration=0,
        line_search_expand=1.5,
        current_parameters=dict(control_points=1.0 / weights, momenta=1.0 / weights[::-1]),
        statistical_model=SimpleNamespace(),
        max_line_search_iterations=10,
        _evaluate_model_fit=evaluate,
        step=dict(control_points=0.1, momenta=0.05),
    )
    est.current_attachment, est.current_regularity, g = evaluate(est.current_parameters)
    if resume:
        (
            est.current_iteration,
            est.current_parameters,
            est.current_attachment,
            g,
            est.step,
            pairs,
        ) = resume
        alg.lb_restore(est, pairs)
    trace = []
    for _ in range(steps):
        d = alg.sg_direction(est, g) if baseline else alg.lb_direction(est, g)
        v = {k: est.step[k] * d[k] for k in g}
        slope = alg.sg_slope(g, v)
        assert slope > 0.0
        accepted, reason = alg.sg_search(est, g, d, lambda: None)
        assert reason is None
        x, att, reg, raw, rates = accepted
        dx = {k: x[k] - est.current_parameters[k] for k in x}
        assert att - est.current_attachment >= 0.1 * alg.sg_slope(g, dx)
        assert abs(alg.sg_slope(raw, v)) <= 0.5 * slope
        if not baseline:
            before = alg.lb_at(est)
            accepted = alg.lb_accept(est, g, accepted)
            assert all(a is b for a, b in zip(before, alg.lb_at(est), strict=True))
        est.current_parameters, est.current_attachment, est.current_regularity, g, est.step = (
            accepted
        )
        est.current_iteration += 1
        trace.append((att, est.step, tuple(arr.tobytes() for arr in g.values())))
    return trace, copy.deepcopy(
        (
            est.current_iteration,
            est.current_parameters,
            est.current_attachment,
            g,
            est.step,
            alg.lb_at(est),
        )
    )


def test_progress_under_same_wolfe_checks_and_exact_restart(scope):
    base, _ = quadratic(scope, 28, baseline=True)
    trial, last = quadratic(scope, 28)
    assert trial[0][0] == base[0][0]
    assert -trial[-1][0] < -base[-1][0] / 2
    assert len(last[-1]) == 10
    first, prefix = quadratic(scope, 13)
    second, _ = quadratic(scope, 15, resume=prefix)
    assert first + second == trial


@pytest.mark.parametrize("damage", ["indefinite", "nan", "wrong_shape", "missing", "extra"])
def test_invalid_history_fails_closed(scope, damage):
    _, state = quadratic(scope, 3)
    pairs = state[-1]
    dx, dy = pairs[-1]
    if damage == "indefinite":
        for key in dy:
            dy[key] = -dx[key]
    if damage == "nan":
        dy["momenta"][0] = np.nan
    if damage == "wrong_shape":
        dy["momenta"] = dy["momenta"][:1]
    if damage == "missing":
        del dy["control_points"]
    if damage == "extra":
        pairs.append(pairs[0])
    with pytest.raises((FloatingPointError, RuntimeError)):
        quadratic(scope, 1, resume=state)


@pytest.mark.parametrize("protocol", [4, 5])
def test_snapshot_reader_checks_curvature_profile_and_numeric_history(tmp_path, protocol):
    p = tmp_path / "atlas.p"
    x = dict(control_points=np.ones((3, 3)), landmark_points=np.ones((11, 3)),
             momenta=np.ones((2, 3, 3)))
    g = {k: -v for k, v in x.items()}
    opt = dict(iteration=13, signature="atlas", parameters_sha256=snapshots._signature(x),
               initial_log_likelihood=-4., attachment=-2., regularity=-1.,
               gradient=g, step={k: 1. for k in g}, pairs=[(g, g)] * 10)
    state = {"current_iteration": 13, "current_parameters": x, snapshots.OPTIMIZER_KEY: opt}

    def read(curvature):
        blob = pickle.dumps(state, protocol=protocol)
        p.write_bytes(blob)
        return snapshots.read_blocks(p, hashlib.sha256(blob).hexdigest(),
                                     13, "atlas", 2, curvature=curvature)

    assert read(True)["attachment"] == -2.
    with pytest.raises(ConfigurationError):
        read(False)
    for bad in ([(g, x)], [(g, {})], [(g, g)] * 11, [(g, dict(g, momenta=g["momenta"][:1]))]):
        opt["pairs"] = bad
        with pytest.raises(ConfigurationError):
            read(True)
    del opt["pairs"]
    with pytest.raises(ConfigurationError):
        read(True)
    assert read(False)["regularity"] == -1.
