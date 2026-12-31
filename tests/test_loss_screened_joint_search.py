"""Verify that skipping a discarded upper derivative preserves the bounded search."""

import hashlib
import logging
import pickle
from pathlib import Path

import numpy as np
import pytest
import yaml
from test_production_surface_profile import fresh
from test_reference_gradient_search import _install

from diffeoforge import reference_gradient_search as solver
from diffeoforge import reference_production as prod
from diffeoforge.config import ConfigurationError
from diffeoforge.reference_atlas_stop import MORPHOSPACE_STABILITY, independent_policy
from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY, optimizer_model_signature
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.runs import prepare_run_against_plan, verify_prepared_run
from diffeoforge.scientific_report import _numerical_methods


@pytest.fixture(autouse=True)
def isolate_logging(monkeypatch):
    log = logging.getLogger("deformetrica.core.estimators.gradient_ascent")
    monkeypatch.setattr(log, "filters", list(log.filters))


def test_new_solver_cannot_replace_the_sealed_bounded_solver(tmp_path):
    assert hashlib.sha256(solver.BOUNDED_SOURCE.encode()).hexdigest() == (
        "5e963d7fc6c418c6f424cb620a7613ea03b42e4b0c2f958ce0272562403c17ca"
    )
    path, source = fresh(tmp_path)
    source["project"]["atlas_stop"] = independent_policy(MORPHOSPACE_STABILITY)
    signatures = set()
    for profile in (solver.BOUNDED_SEARCH, solver.SCREENED_SEARCH):
        source["optimization"]["line_search_profile"] = profile
        path.write_text(yaml.safe_dump(source))
        plan = plan_reference_preparation(path, run_id=profile)
        run = prepare_run_against_plan(path, plan)
        config = verify_prepared_run(run)["effective_config"]
        assert config["optimization"]["line_search_profile"] == profile
        methods = _numerical_methods("deformetrica_reference", config)
        assert profile in methods
        assert ("omit the backward pass" in methods) == (profile == solver.SCREENED_SEARCH)
        signatures.add(optimizer_model_signature(config, ("a", "b")))
        prod.verify_source(run, config, exact=True)
    assert len(signatures) == 2
    config["optimization"]["line_search_profile"] = solver.BOUNDED_SEARCH
    with pytest.raises(ConfigurationError, match="incompatible"):
        prod.verify_source(run, config, exact=True)


def _fit(monkeypatch, path, *, screened, cap=40, resume=None, processes=1, scale=0.1):
    forwards, backwards = [], []

    class Atlas:
        number_of_processes = processes

        @staticmethod
        def _compute_gradients(att, reg, data, *args):
            if not args[-1]:
                return att, reg
            backwards.append(data.tobytes())
            return att, reg, {"momenta": -data}

    est, scope = _install(monkeypatch, path, "iteration_target", maximum=cap,
                          resume=resume, screened=screened, bounded=not screened,
                          model_type=Atlas)
    model = Atlas()
    model.__dict__.update(vars(est.statistical_model))
    est.statistical_model = model
    if not resume:
        est.current_parameters = {"momenta": np.array([1., 0.35 / 3000.])}
    est._initialize_step_size = lambda g: {"momenta": scale}

    def evaluate(params, *, with_grad):
        assert with_grad  # same forward computation as the regular solver
        est._set_parameters(params)
        x = params["momenta"]
        gx = np.array([1., 3000.]) * x
        forwards.append(gx.tobytes())
        return model._compute_gradients(-0.5 * np.sum(gx * x), 0., gx,
                                        False, x, False, None, False, None, False, None, True)

    est._evaluate_model_fit = evaluate
    est.update()
    est.write()
    saved = Path(est.state_file).read_bytes()
    payload = pickle.loads(saved)[OPTIMIZER_KEY]
    assert payload["iteration"] == cap
    assert np.array_equal(payload["gradient"]["momenta"],
                          -np.array([1., 3000.]) * est.current_parameters["momenta"])
    assert (-payload["gradient"]["momenta"]).tobytes() in backwards
    if screened:
        assert getattr(scope["_df_sg_active"], "owner", None) is None
    return forwards, backwards, saved


@pytest.mark.parametrize("scale", [0.1, 0.01, 1.e-6, 1.e6])
def test_every_proposed_point_and_final_gradient_match(monkeypatch, tmp_path, scale):
    old, full, a = _fit(monkeypatch, tmp_path / "old", screened=False, scale=scale)
    new, reduced, b = _fit(monkeypatch, tmp_path / "new", screened=True, scale=scale)
    assert old == new == full
    assert 41 <= len(reduced) < len(full)
    left, right = [pickle.loads(data)[OPTIMIZER_KEY] for data in (a, b)]
    for key in ("attachment", "regularity", "parameters_sha256", "step"):
        assert left[key] == right[key]
    assert np.array_equal(left["gradient"]["momenta"], right["gradient"]["momenta"])


def test_restart_reuses_gradient_and_matches_every_evaluation(monkeypatch, tmp_path):
    f, b, whole = _fit(monkeypatch, tmp_path / "single", screened=True)
    f1, b1, checkpoint = _fit(monkeypatch, tmp_path / "split", screened=True, cap=17)
    f2, b2, last = _fit(monkeypatch, tmp_path / "resume", screened=True, resume=checkpoint)
    assert f == f1 + f2 and b == b1 + b2
    assert pickle.loads(whole)[OPTIMIZER_KEY]["step"] == pickle.loads(last)[OPTIMIZER_KEY]["step"]


def test_partial_worker_objective_must_never_trigger_screening(monkeypatch, tmp_path):
    f, b, _ = _fit(monkeypatch, tmp_path / "workers", screened=True, processes=2)
    assert f == b


def test_native_failure_clears_screen_and_propagates(monkeypatch, tmp_path):
    class Atlas:
        number_of_processes = 1

        @staticmethod
        def _compute_gradients(*args):
            raise RuntimeError("CUDA runtime failure")

    est, scope = _install(monkeypatch, tmp_path / "fault", "iteration_target",
                          screened=True, model_type=Atlas)
    est.statistical_model = Atlas()

    def evaluate(params, *, with_grad):
        return est.statistical_model._compute_gradients(
            -5., 0., {}, False, {}, False, None, False, None, False, None, with_grad)

    est._evaluate_model_fit = evaluate
    with pytest.raises(RuntimeError, match="CUDA runtime failure"):
        scope["_df_sg_trial"](est, {"momenta": np.array([3.])}, 1.)
    assert scope["_df_sg_active"].owner is None
    assert not est._df_sg_pending
    assert est._df_sg_preview is None


def test_screen_only_unambiguous_losses():
    scope = {}
    exec(solver.SCREENED_SOURCE, scope)

    class Estimator:
        current_attachment = -10.
        current_regularity = -2.

    loss = scope["_df_sg_losing"]
    assert loss(Estimator(), -9., -4.)
    assert not loss(Estimator(), -11., -0.5)
    assert not loss(Estimator(), np.nextafter(-10., -np.inf), -2.)
    assert not loss(Estimator(), -15., 0.1)
    with pytest.raises(FloatingPointError):
        loss(Estimator(), -np.inf, -1.)
