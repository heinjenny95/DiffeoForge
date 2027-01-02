"""Exact controls for first hits, independent decisions and immutable native evidence."""

import ast
import contextlib
import csv
import hashlib
import inspect
import json
import logging
import math
import os
import pathlib
import pickle
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
import yaml
from test_runs import write_run_config

from diffeoforge import reference_gradient_search as solver
from diffeoforge import reference_morphospace_native as atlas
from diffeoforge import reference_stopping_native as observer
from diffeoforge.config import load_config
from diffeoforge.reference_atlas_stop import independent_policy, stop_policy
from diffeoforge.reference_checkpoint_schedule import render_adapter
from diffeoforge.reference_convergence_context import UPDATE_SHA256
from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY, optimizer_model_signature
from diffeoforge.reference_stopping import read_stopping_report, verified_snapshot
from diffeoforge.runs import execute_run, prepare_run


@pytest.fixture
def native():
    scope = {"_df_ms_np": np, "_df_ms_math": math, "_df_ms_Session": object,
             "_df_ms_contextlib": contextlib, "_df_ms_os": os, "_df_ms_tempfile": tempfile,
             "_df_ms_pathlib": pathlib, "_df_ms_shutil": shutil}
    ast.parse(observer.SOURCE, feature_version=(3, 8))
    exec(observer.SOURCE, scope)
    return SimpleNamespace(**{key[7:]: value for key, value in scope.items()
                              if key.startswith("_df_st_")})


@pytest.mark.parametrize("tol", [1.e-4, 1.e-6])
def test_strict_change_and_inclusive_raw_gradient_at_float64_neighbours(native, tol):
    change = {"mode": "deformetrica_convergence", "tolerance": tol}
    gradient = {"mode": "gradient_convergence", "tolerance": tol}
    for value in (np.nextafter(tol, 0.), tol, np.nextafter(tol, np.inf)):
        # x=2, |F-F0|=2, F=0. Powers of two preserve an exact tie.
        row = native.metrics({"x": np.array([2.])}, {"x": np.array([value])},
                             0., -2.*value, -2., True)
        assert row["relative_change"] == row["gradient_measure"] == value
        assert native.test(change, row) is bool(value < tol)
        assert native.test(gradient, row) is bool(value <= tol)


def test_ratio_is_never_the_decision(native):
    rule = {"mode": "deformetrica_convergence", "tolerance": 1.e-4}

    def measure(previous, origin):
        return native.metrics({}, {}, 0., previous, origin, False)

    assert native.test(rule, measure(None, 0.)) is None
    assert native.test(rule, measure(-1., -1.)) is False
    zero = measure(0., 0.)
    assert zero["relative_change"] is None and native.test(rule, zero) is False
    # The product underflows to zero, although the descriptive ratio is zero.
    tiny = measure(0., -float.fromhex("0x1p-1074"))
    assert tiny["relative_change"] == 0. and native.test(rule, tiny) is False
    for invalid in (math.inf, -math.inf, math.nan):
        with pytest.raises(FloatingPointError):
            measure(invalid, -1.)
        with pytest.raises(FloatingPointError):
            measure(-1., invalid)


def test_morphospace_cannot_use_provisional_unavailable_or_stale_windows(native):
    rule = independent_policy("morphospace_stability")
    long = dict(status="measured", window_iterations=400, stable=True)
    short = dict(status="measured", window_iterations=200, stable=True, long_window=long)
    row = {"morphospace": short}
    assert native.test(rule, row) is True
    assert native.test(rule, {"morphospace": None}) is None
    for window in (short, long):
        window["stable"] = False
        assert native.test(rule, row) is False
        window["stable"] = True
        window["status"] = "unavailable"
        assert native.test(rule, row) is None
        window["status"] = "measured"
        window["window_iterations"] -= 1
        assert native.test(rule, row) is None
        window["window_iterations"] += 1


def test_directory_commit_is_exclusive_and_failed_staging_is_invisible(native, tmp_path):
    parent = tmp_path / observer.STATE_DIRECTORY
    parent.mkdir()

    def save(directory):
        (directory / "state.json").write_bytes(b"sealed")

    def fail(directory):
        save(directory)
        raise OSError(28, "disk full")

    native.publish_directory(tmp_path, 3, save)
    with pytest.raises(RuntimeError, match="overwrite"):
        native.publish_directory(tmp_path, 3, fail)
    with pytest.raises(OSError, match="disk full"):
        native.publish_directory(tmp_path, 4, fail)
    assert list(parent.iterdir()) == [parent / "iteration-3"]
    assert (parent / "iteration-3/state.json").read_bytes() == b"sealed"


def _config(policy):
    return {
        "runtime": {"production_profile": "surface-f64-v1"},
        "optimization": {"method": "gradient_ascent", "convergence_tolerance": 0.01},
        "model": {"deformation": {"kernel_width": 2.}},
        "project": {"atlas_stop": policy},
        "output": {"checkpoint_mode": "compact_final_export"},
    }


def test_new_policy_requires_bound_joint_context():
    labels = ("a", "b")
    old = atlas.adapter_source(_config(stop_policy("iteration_target")), labels)
    assert "_df_st_install" not in old
    policy = independent_policy("iteration_target")
    with pytest.raises(ValueError, match="context"):
        atlas.adapter_source(_config(policy), labels)
    with pytest.raises(ValueError, match="context"):
        atlas.adapter_source(_config(policy), labels,
                             stopping={"version": 1, "model_signature": "wrong"})


def _joint(monkeypatch, path, mode, *, monitor=True, tol=None, cap=3, value=0., step=1.,
           unlimited=False):
    """Use a frozen template/control and a one-coordinate concave objective."""
    class Base:
        def update(self):
            self.calls = 0

    class Estimator(Base):
        callback = None
        callback_ret = True
        max_line_search_iterations = 10
        line_search_expand = 1.5
        save_every_n_iters = print_every_n_iters = 1
        convergence_tolerance = 0.01

        def update(self):
            raise AssertionError("Unexpected historical optimizer")

        def _initialize_step_size(self, gradient):
            return {"momenta": step}

        def _set_parameters(self, parameters):
            self.accepted = parameters

        def _evaluate_model_fit(self, parameters, with_grad):
            assert with_grad
            self.calls += 1
            g = np.zeros_like(parameters["momenta"])
            g[0, 0, 0] = 1. - parameters["momenta"][0, 0, 0]
            return -0.5 * g[0, 0, 0]**2, 0., {"momenta": g}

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

    logger = logging.getLogger("deformetrica.core.estimators.gradient_ascent")
    monkeypatch.setattr(logger, "filters", list(logger.filters))
    for module, name, cls in (
        ("estimators.gradient_ascent", "GradientAscent", Estimator),
        ("model_tools.deformations.exponential", "Exponential", Exponential),
        ("models.deterministic_atlas", "DeterministicAtlas",
         SimpleNamespace(_compute_gradients=None)),
    ):
        full = "deformetrica.core." + module
        stub = ModuleType(full)
        setattr(stub, name, cls)
        monkeypatch.setitem(sys.modules, full, stub)
    original = textwrap.dedent(inspect.getsource(Estimator.update))
    digest = hashlib.sha256(original.encode()).hexdigest()
    monkeypatch.setattr(solver, "UPDATE_SHA256", digest)
    monkeypatch.setattr(atlas, "UPDATE_SHA256", digest)
    cfg = _config(independent_policy(mode, tolerance=tol, monitor=monitor,
                                     unlimited_iterations=unlimited))
    labels = ("left", "right")
    context = dict(version=1, iteration_limit=None if unlimited else cap,
                   atlas_id="atlas", run_id="one",
                   seed_sha256=None, model_signature=optimizer_model_signature(cfg, labels))
    source = render_adapter(
        solver.adapter_source(cfg, labels),
        morphospace_source=atlas.adapter_source(cfg, labels, stopping=context),
    )
    scope = {}
    exec(source.replace("os._exit(1)", "raise"), scope)
    path.mkdir()
    estimator = Estimator()
    estimator.output_dir = str(path)
    estimator.state_file = str(path / "deformetrica-state.p")
    estimator.dataset = SimpleNamespace(subject_ids=labels)
    estimator.statistical_model = SimpleNamespace(
        exponential=Exponential(), freeze_template=True, freeze_control_points=True,
        freeze_momenta=False, get_template_data=lambda: {"landmark_points": np.eye(3)},
        get_control_points=lambda: np.zeros((1, 3)),
        get_momenta=lambda: estimator.current_parameters["momenta"],
    )
    estimator.current_parameters = {"momenta": np.zeros((2, 1, 3))}
    estimator.current_parameters["momenta"][0, 0, 0] = value
    estimator.current_iteration = 0
    estimator.max_iterations = cap
    return estimator, scope


def _result(estimator):
    estimator.update()
    estimator.write()
    return json.loads((Path(estimator.output_dir) / observer.REPORT_NAME).read_text())


@pytest.mark.parametrize("mode", ["deformetrica_convergence", "morphospace_stability",
                                  "iteration_target"])
def test_secondary_gradient_at_exact_stationarity_does_not_fake_primary(
    monkeypatch, tmp_path, mode,
):
    est, _ = _joint(monkeypatch, tmp_path / "atlas", mode, value=1.)
    result = _result(est)
    assert result["hits"] == {"gradient_1e-6": 0}
    assert result["terminal"]["reason"] == "exact_stationarity"
    assert result["terminal"]["criterion"] is None
    assert est.calls == 1 and est.current_iteration == 0
    assert list(result["states"]) == ["0"]


def test_fixed_and_gradient_hits_share_the_accepted_state_without_extra_evaluation(
    monkeypatch, tmp_path,
):
    path = tmp_path / "on"
    est, _ = _joint(monkeypatch, path, "iteration_target", cap=1)
    result = _result(est)
    assert result["hits"] == {"gradient_1e-6": 1, "iteration_target_1": 1}
    assert result["terminal"]["criterion"] == "iteration_target_1"
    assert list(result["states"]) == ["0", "1"]
    assert est.calls == 2
    state = path / observer.STATE_DIRECTORY / "iteration-1"
    point = json.loads((state / "state.json").read_text())
    assert point["measurement"]["morphospace"] is None
    assert point["measurement"]["previous_objective"] == -0.5
    assert set(point["criteria"]) == set(result["hits"])
    saved = pickle.loads((state / "deformetrica-state.p").read_bytes())
    assert saved[observer.CHECKPOINT_KEY]["previous_objective"] == -0.5
    assert set(saved[observer.FIXED_KEY]) == {"control_points", "landmark_points"}
    with (path / observer.CSV_NAME).open(encoding="utf-8", newline="") as stream:
        rows = {r["criterion"]: r for r in csv.DictReader(stream)}
    assert rows["gradient_1e-6"]["cohort_percent_200"] == "NA"
    assert rows["morphospace_stability"]["status"] == "not_evaluable"
    assert rows["deformetrica_1e-4"]["status"] == "not_reached"
    off, _ = _joint(monkeypatch, tmp_path / "off", "iteration_target", cap=1, monitor=False)
    direct = _result(off)
    assert direct["states"] == {} and direct["hits"] == {"iteration_target_1": 1}
    assert not (tmp_path / "off" / observer.STATE_DIRECTORY).exists()
    assert off.calls == est.calls
    other = pickle.loads(Path(off.state_file).read_bytes())
    for name in ("step", "gradient"):
        np.testing.assert_array_equal(saved[OPTIMIZER_KEY][name]["momenta"],
                                      other[OPTIMIZER_KEY][name]["momenta"])


def _controlled_acceptances(scope, *, second_derivative=0.2):
    # A large derivative survives both tiny improvements. The second accepted
    # state crosses both change tolerances, the third crosses neither.
    observations = iter((
        (-0.25, 0.1), (-0.2499999, second_derivative), (-0.15, 0.3), (-0.14999999, 0.1),
    ))

    def search(estimator, gradient, direction, check_interrupt):
        objective, derivative = next(observations)
        momenta = estimator.current_parameters["momenta"].copy()
        momenta[0, 0, 0] += 1.
        grad = {"momenta": np.full_like(momenta, derivative)}
        return ({"momenta": momenta}, objective, 0., grad, estimator.step.copy()), None

    scope["_df_sg_search"] = search


@pytest.mark.parametrize("mode,criterion", [
    ("deformetrica_convergence", "deformetrica_1e-4"),
    ("gradient_convergence", "gradient_1e-6"),
])
@pytest.mark.parametrize("monitor", [True, False])
def test_joint_unlimited_ignores_only_the_cap(monkeypatch, tmp_path, mode, criterion, monitor):
    states = []
    for cap, unlimited in ((1, False), (1, True), (3, False)):
        est, scope = _joint(
            monkeypatch, tmp_path / f"{cap}-{unlimited}", mode, monitor=monitor,
            cap=cap, unlimited=unlimited,
        )
        _controlled_acceptances(scope, second_derivative=1e-8)
        report = _result(est)
        assert report["primary"] == criterion
        if not unlimited and cap == 1:
            assert report["terminal"]["reason"] == "iteration_limit"
            assert report["terminal"]["iteration"] == 1
            assert criterion not in report["hits"]
            continue
        assert report["terminal"]["reason"] == "native_tolerance"
        assert report["terminal"]["criterion"] == criterion
        assert report["terminal"]["iteration"] == report["hits"][criterion] == 2
        latest = {k: v for k, v in report["latest"].items() if not k.endswith("_seconds")}
        states.append((latest, est.current_parameters["momenta"].tobytes(), est.calls))
    assert states[0] == states[1]


def test_transient_simultaneous_first_hits_and_separate_deformetrica_stop(monkeypatch, tmp_path):
    path = tmp_path / "long"
    est, scope = _joint(monkeypatch, path, "iteration_target", cap=4)
    est.save_every_n_iters = 100
    _controlled_acceptances(scope)
    result = _result(est)
    df = {"deformetrica_1e-4": 2, "deformetrica_1e-6": 2}
    assert result["hits"] == dict(df, iteration_target_4=4)
    assert list(result["states"]) == ["0", "2", "4"]
    folder = path / observer.STATE_DIRECTORY / "iteration-2"
    frozen = pickle.loads((folder / "deformetrica-state.p").read_bytes())
    assert frozen[observer.CHECKPOINT_KEY]["previous_objective"] == -0.25
    assert frozen[OPTIMIZER_KEY]["initial_log_likelihood"] == -0.5
    assert frozen[OPTIMIZER_KEY]["attachment"] == -0.2499999
    for tolerance in (1e-4, 1e-6):
        est, scope = _joint(monkeypatch, tmp_path / str(tolerance), "deformetrica_convergence",
                            monitor=False, tol=tolerance, cap=4)
        _controlled_acceptances(scope)
        direct = _result(est)
        assert direct["terminal"]["reason"] == "native_tolerance"
        assert direct["terminal"]["iteration"] == 2
        assert direct["latest"]["gradient_measure"] is None  # Passive observer disabled.
        assert float(np.max(frozen[OPTIMIZER_KEY]["gradient"]["momenta"])) > 0.1
        assert json.loads((folder / "state.json").read_text())["measurement"][
            "gradient_measure"] == 0.4
        assert direct["latest"]["relative_change"] == abs(-0.25+0.2499999)/abs(-0.5+0.2499999)
        saved = pickle.loads(Path(est.state_file).read_bytes())
        assert saved["current_parameters"]["momenta"].tobytes() == (
            frozen["current_parameters"]["momenta"].tobytes())
        for name in ("step", "gradient"):
            np.testing.assert_array_equal(saved[OPTIMIZER_KEY][name]["momenta"],
                                          frozen[OPTIMIZER_KEY][name]["momenta"])


def test_custom_gradient_convergence_precedes_the_default_with_no_zero_order_claim(
    monkeypatch, tmp_path,
):
    est, scope = _joint(monkeypatch, tmp_path / "gradient", "gradient_convergence", tol=0.1)
    _controlled_acceptances(scope)
    result = _result(est)
    assert result["primary"] == "gradient_0.1"
    assert result["hits"] == {"gradient_0.1": 1}
    assert result["latest"]["relative_change"] == 1.
    assert result["terminal"]["criterion"] == "gradient_0.1"
    assert result["terminal"]["reason"] == "native_tolerance"


@pytest.mark.parametrize("reason", ["line_search_exhausted", "numerical_stagnation"])
@pytest.mark.parametrize("unlimited", [False, True])
def test_failed_search_never_advances_or_certifies_convergence(
    monkeypatch, tmp_path, reason, unlimited,
):
    est, scope = _joint(monkeypatch, tmp_path / "failure", "deformetrica_convergence",
                        unlimited=unlimited)
    scope["_df_sg_search"] = lambda *args: (None, reason)
    result = _result(est)
    assert result["terminal"]["reason"] == reason
    assert result["terminal"]["criterion"] is None
    assert result["latest"]["iteration"] == 0
    assert not result["hits"]


def test_disabled_and_enabled_unmet_rules_both_retain_the_cap(monkeypatch, tmp_path):
    for enabled in (False, True):
        est, scope = _joint(monkeypatch, tmp_path / str(enabled), "morphospace_stability",
                            monitor=enabled, cap=3)
        _controlled_acceptances(scope)
        result = _result(est)
        assert result["terminal"]["reason"] == "iteration_limit"
        assert result["terminal"]["criterion"] is None
        assert result["latest"]["iteration"] == 3
        assert ("3" in result["states"]) == enabled
        assert "morphospace_stability" not in result["hits"]


def test_failed_snapshot_is_visible_and_reference_survives(monkeypatch, tmp_path):
    path = tmp_path / "disk"
    est, scope = _joint(monkeypatch, path, "iteration_target", cap=4)
    _controlled_acceptances(scope)
    copy = scope["_df_st_copy"]

    def full(*args):
        copy(*args)
        if est.current_iteration:
            raise OSError(28, "disk full")

    scope["_df_st_copy"] = full
    with pytest.raises(OSError, match="disk full"):
        est.update()
    result = json.loads((path / observer.REPORT_NAME).read_text())
    assert result["failed"] and result["terminal"]["reason"] == "backend_failure"
    assert list(result["states"]) == ["0"]
    assert result["hits"]["deformetrica_1e-4"] == 2
    assert not (path / observer.STATE_DIRECTORY / "iteration-2").exists()
    assert pickle.loads(Path(est.state_file).read_bytes())["current_iteration"] == 2
    original = path / observer.STATE_DIRECTORY / "iteration-0" / "deformetrica-state.p"
    assert hashlib.sha256(original.read_bytes()).hexdigest() == (
        result["states"]["0"]["checkpoint_sha256"])


def _scheduled_fit(est, scope, missing, *, maximum=900):
    """Keep optimizing, varying only the diagnostic and a shared translation."""
    est.save_every_n_iters = 97
    metric = scope["distance_matrix"]

    def search(estimator, gradient, direction, check_interrupt):
        i = estimator.current_iteration + 1
        assert i <= maximum, "Unbounded optimizer failed to notice missing measurements"
        p = np.full((2, 1, 3), 0.001 * i)
        p[0, 0, 0] += 1.
        return ({"momenta": p}, float(i), 0., gradient, estimator.step.copy()), None

    def measure(*args):
        if missing(est.current_iteration):
            raise ValueError("Synthetic unavailable deformation metric")
        return metric(*args)

    scope["_df_sg_search"] = search
    scope["distance_matrix"] = measure


@pytest.mark.parametrize("monitor", [True, False])
def test_unlimited_unmeasurable_atlas_preserves_complete_failed_state(
    tmp_path, monkeypatch, monitor,
):
    path = tmp_path / "atlas"
    est, scope = _joint(monkeypatch, path, "morphospace_stability", monitor=monitor,
                        unlimited=True)
    _scheduled_fit(est, scope, lambda i: i > 0, maximum=75)
    with pytest.raises(RuntimeError, match="three consecutive distance matrices"):
        est.update()
    report = json.loads((path / observer.REPORT_NAME).read_text())
    end = report["terminal"]
    assert report["failed"] and end["iteration"] == report["latest"]["iteration"] == 75
    assert end["reason"] == "backend_failure" and end["export"] == "not_started"
    assert end["monitor_error"] == "missing_distances"
    assert end["criterion"] is None and report["primary"] not in report["hits"]
    state = Path(est.state_file).read_bytes()
    assert hashlib.sha256(state).hexdigest() == end["checkpoint_sha256"]
    saved = pickle.loads(state)
    assert saved["current_iteration"] == saved[observer.CHECKPOINT_KEY]["iteration"] == 75
    assert saved[observer.CHECKPOINT_KEY]["previous_objective"] == 74.
    assert saved[OPTIMIZER_KEY]["step"] == {"momenta": 1.}
    assert saved[OPTIMIZER_KEY]["gradient"]["momenta"][0, 0, 0] == 1.
    assert ("75" in report["states"]) == monitor
    if monitor:
        retained = path / observer.STATE_DIRECTORY / "iteration-75" / "deformetrica-state.p"
        assert retained.read_bytes() == state
    with (path / observer.CSV_NAME).open(encoding="utf-8", newline="") as stream:
        criterion = next(r for r in csv.DictReader(stream) if r["criterion"] == report["primary"])
        assert criterion["status"] == "evaluation_failed"


def test_unlimited_bad_anchor_and_intermittent_loss_allow_recovery(monkeypatch, tmp_path):
    est, scope = _joint(monkeypatch, tmp_path / "atlas", "morphospace_stability", unlimited=True)
    # Origin has zero momenta. Two lost observations delay the first full
    # long comparison until 475. Losing another later pair must reset cleanly.
    _scheduled_fit(est, scope, lambda i: i in (25, 50, 100, 125))
    result = _result(est)
    assert result["terminal"]["reason"] == "morphospace_stable"
    assert result["hits"][result["primary"]] == 475
    assert "monitor_error" not in result["terminal"]
    assert result["terminal"]["iteration"] == 475


def test_unlimited_intermittent_unmeasurable_triplets_cannot_loop(monkeypatch, tmp_path):
    path = tmp_path / "atlas"
    est, scope = _joint(monkeypatch, path, "morphospace_stability", unlimited=True)
    # A missing matrix at every third tick prevents every 0/200/400 triplet.
    _scheduled_fit(est, scope, lambda i: i % 75 == 0, maximum=800)
    with pytest.raises(RuntimeError, match="entire additional window"):
        est.update()
    report = json.loads((path / observer.REPORT_NAME).read_text())
    assert report["terminal"]["monitor_error"] == "missing_comparisons"
    assert report["terminal"]["iteration"] == 800
    assert report["primary"] not in report["hits"]


@pytest.mark.parametrize("mode", ["morphospace_stability", "iteration_target"])
def test_unavailable_secondary_or_capped_measurements_keep_limit(monkeypatch, tmp_path, mode):
    est, scope = _joint(monkeypatch, tmp_path / "atlas", mode, cap=100)
    _scheduled_fit(est, scope, lambda i: True)
    result = _result(est)
    assert result["terminal"]["reason"] == "iteration_limit"
    assert result["terminal"]["iteration"] == 100
    assert not result["failed"] and "monitor_error" not in result["terminal"]


def test_unlimited_measured_unstable_progress_has_no_implicit_cap(monkeypatch, tmp_path):
    est, scope = _joint(monkeypatch, tmp_path / "atlas", "morphospace_stability", unlimited=True)
    _scheduled_fit(est, scope, lambda i: False)
    metric = scope["distance_matrix"]
    scope["distance_matrix"] = lambda *a: metric(*a) * (1. + min(est.current_iteration, 450))
    result = _result(est)
    assert result["terminal"]["reason"] == "morphospace_stable"
    assert result["terminal"]["iteration"] == 850
    assert result["hits"][result["primary"]] == 850


@pytest.fixture
def pinned_python():
    executable = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
    if not executable:
        pytest.skip("Set DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON for the pinned CPU backend")
    return Path(executable)


def test_installed_deformetrica_comparator_across_binary64_exponents(pinned_python, native):
    code = (
        "import inspect, textwrap\n"
        "from importlib.metadata import version\n"
        "from deformetrica.core.estimators.gradient_ascent import GradientAscent\n"
        "assert version('deformetrica') == '4.3.0'\n"
        "print(textwrap.dedent(inspect.getsource(GradientAscent.update)), end='')"
    )
    original = subprocess.check_output([pinned_python, "-I", "-B", "-c", code], text=True)
    assert hashlib.sha256(original.encode()).hexdigest() == UPDATE_SHA256
    loop, = [node for node in ast.walk(ast.parse(original)) if isinstance(node, ast.While)]
    first, = [i for i, stmt in enumerate(loop.body)
              if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name)
              and stmt.targets[0].id == "delta_f_current"]
    change, reference, branch = loop.body[first:first+3]
    assert isinstance(branch, ast.If)
    extract = ast.Module(body=[
        change, reference, ast.Assign(targets=[ast.Name(id="hit", ctx=ast.Store())],
                                     value=branch.test),
    ], type_ignores=[])
    test = compile(ast.fix_missing_locations(extract), "<deformetrica-4.3.0>", "exec")
    for tolerance in (1e-4, 1e-6):
        rule = {"mode": "deformetrica_convergence", "tolerance": tolerance}
        scope = {"self": SimpleNamespace(convergence_tolerance=tolerance), "math": math}
        for exponent in range(-1074, 1024):
            scale = math.ldexp(1., exponent)
            tie = tolerance*scale
            for change in (math.nextafter(tie, 0.), tie, math.nextafter(tie, math.inf)):
                scope.update(initial_log_likelihood=-scale, last_log_likelihood=-change,
                             current_log_likelihood=0.)
                exec(test, scope)
                row = native.metrics({}, {}, 0., -change, -scale, False)
                assert native.test(rule, row) is scope["hit"]


# Axis-aligned faces have exactly representable normals and areas. At width
# .005, interactions between different face centroids underflow to zero.
_CUBE = """# vtk DataFile Version 3.0
unit cube
ASCII
DATASET POLYDATA
POINTS 8 double
0 0 0
1 0 0
1 1 0
0 1 0
0 0 1
1 0 1
1 1 1
0 1 1
POLYGONS 12 48
3 0 2 1
3 0 3 2
3 4 5 6
3 4 6 7
3 0 1 5
3 0 5 4
3 1 2 6
3 1 6 5
3 2 3 7
3 2 7 6
3 3 0 4
3 3 4 7
"""


@pytest.mark.parametrize("kind", ["current", "varifold"])
def test_real_joint_atlas_exact_stationarity_without_an_artificial_step(
    tmp_path, pinned_python, kind,
):
    path = write_run_config(tmp_path)
    for mesh in (tmp_path / "meshes").glob("*.vtk"):
        mesh.write_text(_CUBE, encoding="ascii")
    cfg = load_config(path)
    cfg["runtime"].update(production_profile="surface-f64-v1", precision="float64",
                          threads=1, kernel_backend="torch")
    cfg["runtime"]["launcher"]["executable"] = str(pinned_python.with_name("deformetrica"))
    cfg["output"]["checkpoint_mode"] = "compact_final_export"
    cfg["model"]["noise_std"] = .125
    cfg["model"]["attachment"].update(type=kind, kernel_width=.005)
    cfg["model"]["deformation"].update(kernel_width=.5, initial_control_point_spacing=.5,
                                        use_rk2=True)
    cfg["project"]["atlas_stop"] = independent_policy("deformetrica_convergence")
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    run = prepare_run(path, run_id="identical-surfaces")
    assert execute_run(run) == 0
    report = read_stopping_report(run)
    assert report["terminal"]["reason"] == "exact_stationarity"
    assert report["terminal"]["iteration"] == 0
    assert report["hits"] == {"gradient_1e-6": 0}
    assert report["latest"]["relative_change"] is None
    state = verified_snapshot(run, 0)
    assert state["attachment"] == state["regularity"] == 0.
    assert all(not np.any(raw) for raw in state["gradient"].values())
