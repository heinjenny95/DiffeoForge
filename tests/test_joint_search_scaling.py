"""Verify the proposal safeguard separately from Wolfe acceptance and stop policies."""

import hashlib
import math
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from test_production_surface_profile import fresh

from diffeoforge import reference_gradient_search as solver
from diffeoforge import reference_production as prod
from diffeoforge.config import ConfigurationError, validate_schema
from diffeoforge.reference_atlas_stop import MORPHOSPACE_STABILITY, independent_policy
from diffeoforge.reference_optimizer_state import optimizer_model_signature
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.reference_study_budget import set_study_iteration_budget
from diffeoforge.runs import prepare_run_against_plan, verify_prepared_run


def _surface_like_search(source, length, *, budget=10):
    """Negative Gaussian well with a flat, losing endpoint beyond the peak."""
    namespace = {}
    exec(source, namespace)
    trials = []

    def block(x):
        return {"momenta": np.array([x], dtype=np.float64)}

    def evaluate(params, *, with_grad):
        x = float(params["momenta"][0])
        assert with_grad
        trials.append(x)
        kernel = math.exp(-(x - 1.)**2)
        return kernel - 2., 0., block(2. * (1. - x) * kernel)

    gradient = block(2. / math.e)
    est = SimpleNamespace(
        current_attachment=math.exp(-1.) - 2., current_regularity=0.,
        current_parameters=block(0.), step={"momenta": length * math.e / 2.},
        max_line_search_iterations=budget, line_search_expand=1.5,
        _evaluate_model_fit=evaluate,
    )
    answer, stop = namespace["_df_sg_search"](est, gradient, gradient, lambda: None)
    if answer is not None:
        x = trials[-1]
        assert x == answer[0]["momenta"][0]
        assert math.exp(-(x - 1.)**2) - math.exp(-1.) >= 0.1 * x * 2. / math.e
        assert abs(2. * (1. - x) * math.exp(-(x - 1.)**2)) <= 1. / math.e
        assert answer[1] + answer[2] <= 0
    return trials, stop


@pytest.mark.parametrize("length", [12., 20., 25., 1000.])
def test_flat_rejected_upper_endpoint_does_not_consume_the_budget(length):
    old, reason = _surface_like_search(solver.SOURCE, length)
    assert reason == "line_search_exhausted" and len(old) == 10
    trials, reason = _surface_like_search(solver.BOUNDED_SOURCE, length)
    assert reason is None and len(trials) <= 10
    if length <= 20.:
        # A feasible unit prediction still tests the upper endpoint before zooming.
        assert trials[0] == pytest.approx(length)
        assert trials[1] <= trials[0] / 2.
    else:
        assert trials[0] * 2. / math.e == pytest.approx(0.1 * (2. - math.exp(-1.)))


def test_rejection_and_cancellation_remain_real_stops():
    trials, reason = _surface_like_search(solver.BOUNDED_SOURCE, 25., budget=1)
    assert len(trials) == 1 and reason == "line_search_exhausted"
    namespace = {}
    exec(solver.BOUNDED_SOURCE, namespace)
    est = SimpleNamespace(current_attachment=-1., current_regularity=0., step={"x": 100.},
                          max_line_search_iterations=10)

    def cancel():
        raise InterruptedError

    g = {"x": np.array([1.])}
    with pytest.raises(InterruptedError):
        namespace["_df_sg_search"](est, g, g, cancel)


def test_original_profile_and_fresh_joint_search_have_distinct_verified_identities(tmp_path):
    # The complete accepted v302 solver remains replayable byte for byte.
    assert hashlib.sha256(solver.SOURCE.encode()).hexdigest() == (
        "4519bb970e32856741389ebfcb1c688d870aab6f2877ebcb1cd55ec25f9dcfa2"
    )
    path, config = fresh(tmp_path)
    config["project"]["atlas_stop"] = independent_policy(MORPHOSPACE_STABILITY)
    path.write_text(yaml.safe_dump(config))
    source = path.read_bytes()
    plan = plan_reference_preparation(path, run_id="scaled")
    run = prepare_run_against_plan(path, plan)
    cfg = verify_prepared_run(run)["effective_config"]
    assert path.read_bytes() == source
    assert cfg["optimization"]["line_search_profile"] == solver.JOINT_SEARCH
    assert cfg["project"]["atlas_stop"] == config["project"]["atlas_stop"]
    assert cfg["optimization"]["max_line_search_iterations"] == 10
    prod.verify_source(run, cfg, exact=True)
    legacy = deepcopy(cfg)
    legacy["optimization"].pop("line_search_profile")
    assert solver.solver_source(legacy) == solver.SOURCE
    labels = ("subject-a.vtk", "subject-b.vtk")
    assert optimizer_model_signature(cfg, labels) != optimizer_model_signature(legacy, labels)
    with pytest.raises(ConfigurationError, match="incompatible"):
        prod.verify_source(run, legacy, exact=True)
    study = deepcopy(cfg)
    set_study_iteration_budget(study, 150)
    validate_schema(study)
    assert solver.solver_source(study) == solver.SOURCE
    assert study["optimization"]["max_iterations"] == 150
    del cfg["project"]["atlas_stop"]
    with pytest.raises(ConfigurationError):
        validate_schema(cfg)
    config["project"].pop("atlas_stop")
    solver.bind_joint_search(config)
    assert "line_search_profile" not in config["optimization"]
