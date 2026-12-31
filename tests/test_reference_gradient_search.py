"""Independent analytic controls and native-protocol tests for production GA."""

import ast
import hashlib
import inspect
import json
import logging
import pickle
import sys
import textwrap
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from diffeoforge import reference_gradient_search as solver
from diffeoforge import reference_morphospace_native as atlas
from diffeoforge.analysis.reference_convergence_visualization import detect_reference_stop_evidence
from diffeoforge.reference_atlas_stop import stop_policy
from diffeoforge.reference_checkpoint_schedule import render_adapter
from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY, optimizer_model_signature
from diffeoforge.reference_production import PROFILE
from diffeoforge.reference_scipy_compat import estimator_adapter_source


@pytest.fixture(autouse=True)
def isolate_native_logging(monkeypatch, caplog):
    logger = logging.getLogger("deformetrica.core.estimators.gradient_ascent")
    monkeypatch.setattr(logger, "filters", list(logger.filters))
    caplog.set_level(logging.INFO, logger=logger.name)


@pytest.fixture(params=[solver.SOURCE, solver.BOUNDED_SOURCE, solver.SCREENED_SOURCE],
                ids=["legacy", "bounded", "screened"])
def native(request):
    scope = {}
    ast.parse(request.param, feature_version=(3, 8))
    exec(request.param, scope)
    return SimpleNamespace(**{k[7:]: v for k, v in scope.items() if k.startswith("_df_sg_")})


def _scalar(value):
    return {"momenta": np.array([value], dtype=np.float64)}


def _quadratic(x):
    return -0.5 * (1 - x)**2, 0., _scalar(1 - x)


def _ray(length, function=_quadratic, *, limit=10):
    calls = []

    def evaluate(parameters, *, with_grad):
        assert with_grad
        x = float(parameters["momenta"][0])
        calls.append(x)
        return function(x)

    return SimpleNamespace(
        current_attachment=-0.5, current_regularity=0., current_parameters=_scalar(0),
        max_line_search_iterations=limit, step={"momenta": length},
        line_search_expand=1.5, _evaluate_model_fit=evaluate, calls=calls,
    )


@pytest.mark.parametrize("length", [1.e-12, 0.125, 0.5, 1., 1.5, 1.99, 2.-1.e-8, 1.e6])
def test_strong_wolfe_against_quadratic_optimum(native, length):
    est = _ray(length)
    answer, stop = native.search(est, _scalar(1), _scalar(1), lambda: None)
    assert stop is None and 1 <= len(est.calls) <= 10
    x = float(answer[0]["momenta"][0])
    gain = x - 0.5 * x**2
    assert gain >= 0.1 * x
    assert gain >= 0.75 * 0.5 - 1e-10
    assert abs(1. - x) <= 0.5
    assert est.calls[-1] == x
    assert answer[3]["momenta"][0] == 1 - x
    if 1.5 < length < 2:
        first_gain = length - 0.5 * length**2
        assert first_gain > 0 and gain > 10 * first_gain
        if length == 1.99:
            # Standard Armijo with a small constant also accepts this overshoot.
            assert first_gain >= 1e-4 * length
    if length > 1024:
        # Ten plain halvings cannot reach the positive-gain interval.
        assert length / 2**10 > 2


def test_preconditioned_direction_is_distinct_from_raw_slope(native):
    est = _ray(1.)
    # F = -(1-x)^2/2. If the smoothed direction 20 were used as the
    # derivative, Armijo would demand a gain of two at the exact maximizer.
    answer, stop = native.search(est, _scalar(1), _scalar(20), lambda: None)
    assert stop is None and answer[0]["momenta"][0] == pytest.approx(1.0)
    with pytest.raises(FloatingPointError, match="downhill"):
        native.search(est, _scalar(1), _scalar(-20), lambda: None)


@pytest.mark.parametrize("bad", ["gradient", "attachment", "regularity", "value_error"])
def test_invalid_trials_do_not_commit(native, bad):
    # Leave enough objective headroom for the initial proposal to reach the
    # model in both profiles. The constant changes neither derivative nor gain.
    def evaluate(x):
        if x < 2:
            attachment, _, gradient = _quadratic(x)
            return attachment, -1., gradient
        if bad == "value_error":
            raise RuntimeError("Failure of the gradient_ascent algorithm: invalid geometry")
        return (np.nan if bad == "attachment" else -0.1,
                np.inf if bad == "regularity" else 0.,
                _scalar(np.nan if bad == "gradient" else 0.))

    est = _ray(8., evaluate)
    est.current_regularity = -1.
    answer, stop = native.search(est, _scalar(1), _scalar(1), lambda: None)
    assert stop is None and answer[0]["momenta"][0] == 1.
    assert est.calls == [8., 1.]
    est.max_line_search_iterations = 1
    with pytest.raises(FloatingPointError, match="No admissible"):
        native.search(est, _scalar(1), _scalar(1), lambda: None)


def test_refuse_silent_precision_loss_and_backend_errors(native):
    est = _ray(1.)
    with pytest.raises(RuntimeError, match="Float64"):
        native.arrays(_scalar(1), {"momenta": np.zeros(1, np.float32)})
    with pytest.raises(RuntimeError, match="Float64"):
        native.terms(np.float32(0.), 0.)
    with pytest.raises(FloatingPointError):
        native.arrays(_scalar(1), _scalar(np.inf))
    with pytest.raises(FloatingPointError):
        native.rates(_scalar(1), {"momenta": 0.})

    def fault(*args, **kwargs):
        raise RuntimeError("backend error")

    est._evaluate_model_fit = fault
    with pytest.raises(RuntimeError, match="backend error"):
        native.search(est, _scalar(1), _scalar(1), lambda: None)


def test_resolution_and_budget_exhaustion_are_distinct(native):
    est = _ray(4., limit=1)
    assert native.search(est, _scalar(1), _scalar(1), lambda: None) == (
        None, "line_search_exhausted")
    assert est.calls == [4.]
    assert native.search(est, _scalar(0), _scalar(0), lambda: None) == (
        None, "numerical_stagnation")
    # Positive one-ulp cancellation falls inside the conservative error floor.
    est = _ray(1., lambda _: (-1.e12, np.nextafter(-1.e12, 0.), _scalar(0)))
    est.current_attachment = est.current_regularity = -1.e12
    assert native.search(est, _scalar(1), _scalar(1), lambda: None) == (
        None, "numerical_stagnation")


def _surface_model(estimator):
    def weighted():
        pass

    estimator.statistical_model = SimpleNamespace(
        multi_object_attachment=SimpleNamespace(compute_weighted_distance=weighted),
        objects_noise_variance=[0.01, 0.04],
    )
    targets = [[SimpleNamespace(object_list=[
        SimpleNamespace(_df_target=(2.,)), SimpleNamespace(_df_target=(4.,))
    ])] for _ in range(2)]
    estimator.dataset = SimpleNamespace(deformable_objects=targets)
    return targets, weighted


def test_surface_resolution_includes_all_subjects_objects_and_variances(native):
    est = _ray(1.)
    targets, weighted = _surface_model(est)
    old, new = (-4., -1., -5.), (-1., -1., -2.)
    eps = 64 * np.finfo(float).eps
    expected = (2 * np.sqrt(600) + 2)**2
    assert native.floor(est, old, new) == pytest.approx(eps * expected, abs=1.e-24)
    assert native.floor(est, new, old) == native.floor(est, old, new)
    targets[1][0].object_list[0]._df_target = None
    with pytest.raises(RuntimeError, match="surface norm"):
        native.floor(est, old, new)
    weighted._df_residual = True
    assert native.floor(est, old, new) == pytest.approx(eps * (2*np.sqrt(200)+2)**2, abs=1.e-24)


@pytest.mark.parametrize("endpoint", [-1.e-13, 8.61e-14])
def test_cancellation_inside_a_distance_does_not_count_as_progress(native, endpoint):
    est = _ray(1., lambda _: (endpoint, 0., _scalar(0.)))
    _surface_model(est)
    est.current_attachment = -1.e-12
    # Above the old objective-only floor, with zero final directional derivative.
    # The actual products are on a much larger scale.
    assert native.search(est, _scalar(1.e-6), _scalar(1.e-6), lambda: None) == (
        None, "numerical_stagnation")
    assert np.array_equal(est.current_parameters["momenta"], [0.])
    est = _ray(1.)
    _surface_model(est)
    assert native.search(est, _scalar(1.), _scalar(1.), lambda: None)[1] is None


@pytest.mark.parametrize("tol", [1e-4, 1e-6])
def test_stationarity_is_inclusive_and_independent_of_a_tiny_gain(native, tol):
    # x=4 and F-F0=2, hence |g| <= tol/2.
    assert native.stationary(_scalar(4), _scalar(tol/2), -8., -10., tol)
    assert not native.stationary(
        _scalar(4), _scalar(np.nextafter(tol/2, np.inf)), -8., -10., tol)
    assert not native.stationary(_scalar(4), _scalar(1.), -8., -10., tol)
    assert native.stationary(_scalar(0), _scalar(0), -1., -1., tol)


def _config(mode):
    return {
        "runtime": {"production_profile": PROFILE},
        "optimization": {"method": "gradient_ascent", "convergence_tolerance": 1.e-6},
        "model": {"deformation": {"kernel_width": 2.}},
        "project": {"atlas_stop": stop_policy(mode)} if mode else {},
        "output": {"checkpoint_mode": "compact_final_export"},
    }


def test_production_code_and_signature_are_bound_only_to_new_ga(monkeypatch):
    cfg = _config("optimizer_convergence")
    labels = ("a", "b")
    fresh = estimator_adapter_source(cfg, labels)
    assert "_df_sg_install(" in fresh
    original = optimizer_model_signature(cfg, labels)
    historical = dict(cfg, runtime={})
    old = optimizer_model_signature(historical, labels)
    assert old != original and estimator_adapter_source(historical, labels) == ""
    monkeypatch.setattr(solver, "SOURCE", solver.SOURCE + "\n# changed\n")
    assert optimizer_model_signature(cfg, labels) != original
    assert optimizer_model_signature(historical, labels) == old
    assert solver.adapter_source(dict(cfg, optimization={"method": "lbfgs"})) == ""


def _install(monkeypatch, path, mode, *, resume=None, initial=0., maximum=3,
             convergence_only=False, bounded=False, screened=False, model_type=None):
    class Base:
        def update(self):
            self.calls = 0

    class Estimator(Base):
        callback = None
        callback_ret = True
        max_line_search_iterations = 10
        line_search_expand = 1.5
        save_every_n_iters = print_every_n_iters = 1
        convergence_tolerance = 1.e-6

        def update(self):
            raise AssertionError("Production must not call historical GradientAscent")

        def _initialize_step_size(self, gradient):
            return {"momenta": 1.99999999}

        def _set_parameters(self, parameters):
            self.model_parameters = parameters

        def _evaluate_model_fit(self, parameters, with_grad):
            self.calls += 1
            self._set_parameters(parameters)
            return _quadratic(float(parameters["momenta"][0]))

        def print(self):
            pass

        def _dump_state_file(self):
            Path(self.state_file).write_bytes(pickle.dumps(dict(
                current_parameters=self.current_parameters, current_iteration=self.current_iteration
            )))

        def write(self):
            self._dump_state_file()

    class Exponential:
        def write_flow(self):
            pass

    for name, cls, attribute in (
        ("deformetrica.core.estimators.gradient_ascent", Estimator, "GradientAscent"),
        ("deformetrica.core.model_tools.deformations.exponential", Exponential, "Exponential"),
        ("deformetrica.core.models.deterministic_atlas",
         model_type or SimpleNamespace(_compute_gradients=None), "DeterministicAtlas"),
    ):
        module = ModuleType(name)
        setattr(module, attribute, cls)
        monkeypatch.setitem(sys.modules, name, module)
    native_source = textwrap.dedent(inspect.getsource(Estimator.update))
    digest = hashlib.sha256(native_source.encode()).hexdigest()
    monkeypatch.setattr(solver, "UPDATE_SHA256", digest)
    monkeypatch.setattr(atlas, "UPDATE_SHA256", digest)
    cfg = _config(mode)
    if bounded:
        cfg["optimization"]["line_search_profile"] = solver.BOUNDED_SEARCH
    if screened:
        cfg["optimization"]["line_search_profile"] = solver.SCREENED_SEARCH
    labels = ("a", "b")
    src = render_adapter(
        solver.adapter_source(cfg, labels, restore_optimizer=resume is not None),
        convergence_only=convergence_only,
        morphospace_source=atlas.adapter_source(cfg, labels, optimizer_state=resume is not None),
    )
    ast.parse(src, feature_version=(3, 8))
    scope = {}
    exec(src.replace("os._exit(1)", "raise"), scope)
    path.mkdir()
    estimator = Estimator()
    estimator.output_dir = str(path)
    estimator.state_file = str(path / "state.p")
    estimator.dataset = SimpleNamespace(subject_ids=labels)
    estimator.statistical_model = SimpleNamespace(
        exponential=Exponential(),
        get_control_points=lambda: np.zeros((1, 3)),
        get_momenta=lambda: np.zeros((2, 1, 3)),
    )
    if resume:
        Path(estimator.state_file).write_bytes(resume)
        saved = pickle.loads(resume)
        estimator.current_parameters = saved["current_parameters"]
        estimator.current_iteration = saved["current_iteration"]
    else:
        estimator.current_parameters = _scalar(initial)
        estimator.current_iteration = 0
    estimator.max_iterations = maximum
    estimator._set_parameters(estimator.current_parameters)
    return estimator, scope


@pytest.mark.parametrize("mode", [None, "optimizer_convergence"])
def test_restored_stationarity_is_retested_without_an_extra_trial(monkeypatch, tmp_path, mode):
    first, _ = _install(monkeypatch, tmp_path / "first", mode)
    first.update()
    first.write()
    assert first.current_iteration == 1
    state = Path(first.state_file).read_bytes()
    restored, _ = _install(monkeypatch, tmp_path / "restored", mode, resume=state)
    restored.update()
    restored.write()
    assert restored.current_iteration == 1 and restored.calls == 0
    if mode:
        assert restored._df_ms_session.reason == "native_tolerance"
    payload = pickle.loads(Path(restored.state_file).read_bytes())[OPTIMIZER_KEY]
    assert payload["initial_log_likelihood"] == -0.5
    assert payload["gradient"]["momenta"][0] == pytest.approx(0.)


@pytest.mark.parametrize("mode", ["iteration_target", "morphospace_stability"])
def test_other_modes_ignore_stationarity(monkeypatch, tmp_path, mode):
    est, _ = _install(monkeypatch, tmp_path / "est", mode, maximum=1)
    est.convergence_tolerance = 1.e2
    est.update()
    assert est.current_iteration == 1
    report = json.loads((Path(est.output_dir) / atlas.REPORT_NAME).read_text())
    assert report["terminal"]["reason"] == "iteration_limit"
    flat, _ = _install(monkeypatch, tmp_path / "flat", mode, initial=1.)
    flat.update()
    assert flat.current_iteration == 0
    assert flat._df_ms_session.reason == "numerical_stagnation"


@pytest.mark.parametrize("bounded", [False, True])
def test_rejected_proposal_rolls_back_model_and_checkpoint(monkeypatch, tmp_path, bounded):
    est, _ = _install(monkeypatch, tmp_path / "est", "optimizer_convergence", bounded=bounded)
    est.max_line_search_iterations = 1
    est.update()
    assert est._df_ms_session.reason == "line_search_exhausted"
    assert est.current_iteration == 0
    assert est.model_parameters is est.current_parameters
    assert est.current_parameters["momenta"][0] == 0.
    saved = pickle.loads(Path(est.state_file).read_bytes())[OPTIMIZER_KEY]
    assert saved["iteration"] == 0 and saved["step"]["momenta"] == 1.99999999


def test_assembled_initializer_gets_first_complete_state_before_search(monkeypatch, tmp_path):
    est, scope = _install(monkeypatch, tmp_path / "est", "optimizer_convergence")
    est._dump_state_file()
    checkpoint = Path(est.state_file)
    assert OPTIMIZER_KEY not in pickle.loads(checkpoint.read_bytes())
    search = scope["_df_sg_search"]

    def checked(*args):
        state = pickle.loads(checkpoint.read_bytes())[OPTIMIZER_KEY]
        assert state["iteration"] == 0
        assert state["gradient"]["momenta"][0] == 1.
        return search(*args)

    scope["_df_sg_search"] = checked
    est.update()
    assert est.current_iteration == 1


def test_recovery_rejects_an_optimizer_origin_conflicting_with_bound_history(monkeypatch, tmp_path):
    first, _ = _install(monkeypatch, tmp_path / "first", "optimizer_convergence")
    first.update()
    state = Path(first.state_file).read_bytes()
    restored, scope = _install(monkeypatch, tmp_path / "restored", "optimizer_convergence",
                               resume=state)
    scope["_df_opt_objective_origin"] = {"origin_iteration": 0, "initial_log_likelihood": -8.}
    with pytest.raises(RuntimeError, match="origin differs"):
        restored.update()
    assert Path(restored.state_file).read_bytes() == state


def test_restore_log_is_valid_without_changing_other_records(native):
    record = logging.LogRecord("ga", logging.INFO, "native", 1,
                               "State file loaded, it was at iteration", (12,), None)
    assert native.format_restore(record)
    assert record.getMessage() == "State file loaded, it was at iteration 12"
    assert native.format_restore(record)
    assert record.getMessage().endswith("iteration 12")


def test_convergence_only_export_remains_available_with_quiet_logging(
        monkeypatch, tmp_path, caplog):
    est, _ = _install(monkeypatch, tmp_path / "est", None, convergence_only=True)
    caplog.set_level(logging.ERROR, logger="deformetrica.core.estimators.gradient_ascent")
    est.update()
    assert est._df_native_stop == "tolerance_threshold"


def test_explicit_stop_signals_do_not_confuse_stagnation_with_cap_or_tolerance():
    def reason(log):
        return detect_reference_stop_evidence(log, final_iteration=3, maximum_iterations=3)
    assert reason("DiffeoForge safeguarded-ascent-v1 numerical stagnation").signal == (
        "numerical_stagnation")
    stop = reason("DiffeoForge safeguarded-ascent-v1 scaled gradient tolerance satisfied\n"
                  "Tolerance threshold met. Stopping the optimization process.")
    assert stop.signal == "tolerance_threshold" and "scaled raw gradient" in stop.summary
    assert "objective-change" in reason("Tolerance threshold met").summary
    assert reason("Number of line search loops exceeded").signal == "line_search_exhausted"
    assert reason("").signal == "maximum_iterations"
