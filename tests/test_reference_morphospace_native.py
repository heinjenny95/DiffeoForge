"""Accepted-step and final-export checks against the native adapter protocol."""

import hashlib
import inspect
import json
import math
import pickle
import signal
import sys
import textwrap
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from diffeoforge import reference_morphospace_native as native
from diffeoforge.reference_checkpoint_schedule import SITECUSTOMIZE
from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY, has_optimizer_state


class Exponential:
    def write_flow(self):
        self.flows += 1


class BaseEstimator:
    def update(self):
        self.invocations += 1


def _adapt(monkeypatch, mode, *, long_window=400, unlimited_iterations=False):
    class Gradient(BaseEstimator):
        def __init__(self, folder, *, origin=0, maximum=325, pattern=None, subjects=3):
            self.output_dir = str(folder)
            self.state_file = str(folder / "deformetrica-state.p")
            self.current_iteration = origin
            self.max_iterations = maximum
            self.convergence_tolerance = 0.1
            self.current_parameters = {"iteration": origin, "momenta": np.zeros(1)}
            self.callback_ret = True
            self.callback = None
            self.invocations = 0
            self.line_search_failure = None
            self.bad_trial = None
            self.numerical_failure = None
            self.cancel_at = None
            self.printed = []
            self.gradient_iterations = []
            self.step_initializations = 0
            self.exports = []
            self.dataset = SimpleNamespace(subject_ids=[f"specimen-{i}" for i in range(subjects)])
            self.base_momenta = np.zeros((subjects, 1, 3))
            self.base_momenta[:, 0, 0] = np.arange(subjects)
            exponential = Exponential()
            exponential.flows = 0
            self.statistical_model = SimpleNamespace(
                exponential=exponential,
                get_momenta=lambda: self.momenta,
                get_control_points=lambda: np.zeros((1, 3)),
            )
            self.pattern = pattern or (lambda momenta, iteration: momenta)
            self._set_parameters(self.current_parameters)

        def _set_parameters(self, parameters):
            self.momenta = self.pattern(self.base_momenta.copy(), parameters["iteration"])

        def _initialize_step_size(self, gradient):
            self.step_initializations += 1
            return {"momenta": 0.01}

        def _evaluate_model_fit(self, parameters, with_grad=False):
            self._set_parameters(parameters)
            iteration = parameters["iteration"]
            if iteration == self.cancel_at:
                raise KeyboardInterrupt
            objective = -40.0 if iteration == 0 else -10.0 + iteration * 0.005
            if with_grad:
                self.gradient_iterations.append(iteration)
                gradient = (math.nan if iteration == self.numerical_failure
                            else 0.01 / (1 + iteration))
                return objective, 0.0, {"momenta": np.array([gradient])}
            if iteration == self.bad_trial:
                objective = -math.inf
            return objective, 0.0

        def print(self):
            self.printed.append(self.current_iteration)

        def _dump_state_file(self):
            Path(self.state_file).write_bytes(pickle.dumps({
                "current_parameters": self.current_parameters,
                "current_iteration": self.current_iteration,
            }))

        def write(self):
            self.exports.append((self.current_iteration, self.momenta.copy()))
            for _ in self.dataset.subject_ids:
                self.statistical_model.exponential.write_flow()
            self._dump_state_file()

        def update(self):
            super().update()
            self.current_attachment, self.current_regularity, gradient = self._evaluate_model_fit(
                self.current_parameters, with_grad=True)
            self.current_log_likelihood = self.current_attachment + self.current_regularity
            self.print()
            initial_log_likelihood = self.current_log_likelihood
            last_log_likelihood = initial_log_likelihood
            self.step = self._initialize_step_size(gradient)
            while self.callback_ret and self.current_iteration < self.max_iterations:
                assert gradient["momenta"].shape == (1,)
                self.current_iteration += 1
                new_parameters = {"iteration": self.current_iteration,
                                  "momenta": self.current_parameters["momenta"]
                                  + self.step["momenta"] * gradient["momenta"]}
                new_attachment, new_regularity = self._evaluate_model_fit(new_parameters)
                found_min = (self.current_iteration != self.line_search_failure
                             and new_attachment > -math.inf)
                if not found_min:
                    self._set_parameters(self.current_parameters)
                    break
                self.step = {"momenta": self.step["momenta"] * 1.001}
                self.current_attachment = new_attachment
                self.current_regularity = new_regularity
                self.current_log_likelihood = new_attachment + new_regularity
                self.current_parameters = new_parameters
                self._set_parameters(self.current_parameters)
                delta_f_current = last_log_likelihood - self.current_log_likelihood
                delta_f_initial = initial_log_likelihood - self.current_log_likelihood
                if (math.fabs(delta_f_current)
                        < self.convergence_tolerance * math.fabs(delta_f_initial)):
                    break
                self.print()
                if self.current_iteration % 40 == 0:
                    self.write()
                if self.callback is not None:
                    self.callback_ret = self.callback()
                last_log_likelihood = self.current_log_likelihood
                if not self.current_iteration == self.max_iterations:
                    gradient = self._evaluate_model_fit(self.current_parameters, with_grad=True)[2]
                if self.current_iteration % 40 == 0:
                    self._dump_state_file()

    for name, cls, attribute in (
        ("deformetrica.core.estimators.gradient_ascent", Gradient, "GradientAscent"),
        ("deformetrica.core.model_tools.deformations.exponential", Exponential, "Exponential"),
    ):
        module = ModuleType(name)
        setattr(module, attribute, cls)
        monkeypatch.setitem(sys.modules, name, module)
    source = textwrap.dedent(inspect.getsource(Gradient.update))
    monkeypatch.setattr(native, "UPDATE_SHA256", hashlib.sha256(source.encode()).hexdigest())

    def install(subjects=3, *, reference=None, require_saved=False, previous_reference=None,
                optimizer_state=False, history_sha256=None, objective_origin=None):
        from diffeoforge.reference_checkpoint_schedule import render_adapter

        config = {
            "project": {"atlas_stop": {"mode": mode, "check_interval": 25,
                                       "window_iterations": 200, "cohort_threshold_percent": 1.0,
                                       "specimen_threshold_percent": 2.0}},
            "output": {"checkpoint_mode": "compact_final_export"},
            "optimization": {"method": "gradient_ascent", "convergence_tolerance": 1e-6},
            "model": {"deformation": {"kernel_width": 1.0}},
        }
        if long_window is not None:
            config["project"]["atlas_stop"]["long_window_iterations"] = long_window
        if unlimited_iterations:
            config["project"]["atlas_stop"]["unlimited_iterations"] = True
        labels = tuple(f"specimen-{i}" for i in range(subjects))
        scope = {}
        # Make a failed hook raise during tests instead of exiting the Python process.
        source = render_adapter(morphospace_source=native.adapter_source(
            config, labels, reference=reference, require_saved=require_saved,
            previous_reference=previous_reference, optimizer_state=optimizer_state,
            history_sha256=history_sha256, objective_origin=objective_origin,
        ))
        exec(source.replace("os._exit(1)", "raise"), scope)
        return scope

    return Gradient, install


def _report(folder):
    return json.loads((folder / native.REPORT_NAME).read_text(encoding="utf-8"))


@pytest.mark.parametrize("winerror,failures,success", [
    (5, 5, True), (32, 6, True), (33, 99, False), (123, 1, False),
])
def test_observation_rename_retries_only_transient_windows_locks(
    monkeypatch, tmp_path, winerror, failures, success,
):
    _, install = _adapt(monkeypatch, "morphospace_stability")
    scope = install()
    system = scope["_df_ms_os"]
    delays, written, attempts = [], [], []
    path = tmp_path / native.REPORT_NAME
    path.write_bytes(b"old")

    def write(stream):
        written.append(stream.write(b"new"))

    def replace(temporary, destination):
        assert path.read_bytes() == b"old" and Path(temporary).read_bytes() == b"new"
        attempts.append(temporary)
        if len(attempts) <= failures:
            error = PermissionError("locked")
            error.winerror = winerror
            raise error
        system.replace(temporary, destination)

    scope["_df_ms_os"] = SimpleNamespace(
        fdopen=system.fdopen, fsync=system.fsync, path=system.path, unlink=system.unlink,
        replace=replace,
    )
    scope["_df_ms_time"] = SimpleNamespace(sleep=delays.append)
    if success:
        scope["_df_ms_atomic"](path, write)
        assert path.read_bytes() == b"new"
    else:
        with pytest.raises(PermissionError, match="locked"):
            scope["_df_ms_atomic"](path, write)
        assert path.read_bytes() == b"old"
    assert written == [3] and len(set(attempts)) == 1
    assert not list(tmp_path.glob(".df-morphospace-*"))
    assert len(attempts) == 1 + len(delays)
    assert len(delays) == (min(6, failures) if winerror in (5, 32, 33) else 0)
    assert sum(delays) <= .63


def _staged_optimizer(monkeypatch, folder, mode, maximum, *, checkpoint=None, history_sha256=None):
    folder.mkdir()
    gradient, install = _adapt(monkeypatch, mode)
    install(optimizer_state=checkpoint is not None, history_sha256=history_sha256)
    state = pickle.loads(checkpoint) if checkpoint else None
    origin = state["current_iteration"] if state else 0
    estimator = gradient(folder, origin=origin, maximum=maximum)
    if state:
        estimator.current_parameters = state["current_parameters"]
        estimator._set_parameters(estimator.current_parameters)
        Path(estimator.state_file).write_bytes(checkpoint)
    return estimator


def _production_quadratic(monkeypatch, folder, *, checkpoint=None, seed=None):
    """Run the actual generated search and observer on a slow, exact quadratic."""
    from diffeoforge import reference_gradient_search as search
    from diffeoforge.reference_atlas_stop import stop_policy
    from diffeoforge.reference_checkpoint_schedule import render_adapter
    from diffeoforge.reference_production import PROFILE

    mode = "morphospace_stability"
    gradient, _ = _adapt(monkeypatch, mode)
    monkeypatch.setattr(search, "UPDATE_SHA256", native.UPDATE_SHA256)
    module = ModuleType("deformetrica.core.models.deterministic_atlas")
    module.DeterministicAtlas = SimpleNamespace(_compute_gradients=None)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    config = {
        "runtime": {"production_profile": PROFILE},
        "project": {"atlas_stop": stop_policy(mode)},
        "output": {"checkpoint_mode": "compact_final_export"},
        "optimization": {"method": "gradient_ascent", "convergence_tolerance": 1e-4},
        "model": {"deformation": {"kernel_width": 1.0}},
    }
    labels = ("specimen-0", "specimen-1")
    source = render_adapter(
        search.adapter_source(config, labels), morphospace_source=native.adapter_source(
            config, labels, optimizer_state=checkpoint is not None, history_sha256=seed,
        ),
    )
    scope = {}
    exec(source.replace("os._exit(1)", "raise"), scope)
    assert scope["distance_matrix"] is not scope["distance_matrix_legacy"]
    folder.mkdir()
    state = pickle.loads(checkpoint) if checkpoint else None
    estimator = gradient(folder, origin=state["current_iteration"] if state else 0,
                         maximum=1200, subjects=2)
    estimator.convergence_tolerance = 1e-4
    estimator.max_line_search_iterations = 32
    estimator.line_search_expand = 1.5
    estimator.print_every_n_iters = 25
    estimator.save_every_n_iters = 40
    weight = 2.0 ** -10
    offset = np.zeros((2, 1, 3))
    offset[1, 0, 0] = 50.
    initial = offset.copy()
    initial[1, 0, :2] += [2. - weight, weight]
    estimator.current_parameters = state["current_parameters"] if state else {"momenta": initial}
    if checkpoint:
        Path(estimator.state_file).write_bytes(checkpoint)
    estimator._initialize_step_size = lambda gradient: {"momenta": 1.}
    estimator._set_parameters = lambda p: setattr(estimator, "momenta", p["momenta"])
    estimator._set_parameters(estimator.current_parameters)

    def likelihood(parameters, with_grad):
        assert with_grad
        if estimator.current_iteration == estimator.cancel_at:
            raise KeyboardInterrupt
        estimator._set_parameters(parameters)
        delta = parameters["momenta"] - offset
        derivative = -delta * np.array([weight, 2. - weight, 1.])
        return 0.5 * np.sum(delta * derivative), 0., {"momenta": derivative}

    estimator._evaluate_model_fit = likelihood
    return estimator


@pytest.mark.parametrize("at_decision", [False, True])
def test_production_search_preserves_dual_window_decision_after_interrupt(
    monkeypatch, tmp_path, at_decision,
):
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_morphospace_history import MorphospaceHistory, stage_history

    direct = _production_quadratic(monkeypatch, tmp_path / "direct")
    direct.update()
    direct.write()
    result = _report(tmp_path / "direct")
    assert result["version"] == 2 and result["terminal"]["reason"] == "morphospace_stable"
    assert result["terminal"]["iteration"] > 400
    distances, passes = {}, []
    for row in result["observations"]:
        i = row["iteration"]
        with np.load(tmp_path / "direct" / row["checkpoint"]["path"]) as data:
            # With one control, the Gaussian is exactly 1 for both subjects.
            distances[i] = math.dist(*data["momenta"][:, 0, :])
        for span, window in ((200, row), (400, row["long_window"])):
            if i >= span:
                change = 100 * abs(distances[i] / distances[i - span] - 1)
                assert window["cohort_percent"] == pytest.approx(change, abs=1e-12)
                assert window["max_subject_percent"] == pytest.approx(change, abs=1e-12)
        if i >= 400 and all(abs(distances[i] / distances[i - w] - 1) < .01 for w in (200, 400)):
            passes.append(i)
    assert any(r["stable"] for r in result["observations"] if r["iteration"] < 400)
    assert not result["observations"][16]["long_window"]["stable"]
    assert passes == [direct.current_iteration]

    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    (second / "resume").mkdir(parents=True)
    stopped = _production_quadratic(monkeypatch, first / "output")
    boundary = direct.current_iteration if at_decision else 237
    if at_decision:
        def interrupt_callback(*args):
            if stopped.current_iteration == boundary:
                raise KeyboardInterrupt

        stopped.callback = stopped._call_user_callback = interrupt_callback
    else:
        stopped.cancel_at = boundary
    with pytest.raises(KeyboardInterrupt):
        stopped.update()
    checkpoint = Path(stopped.state_file)
    report = _report(first / "output")
    assert report["terminal"]["iteration"] == boundary
    assert report["terminal"]["reason"] == "cancelled"
    digest = stage_history(MorphospaceHistory(0, boundary, report), first, second,
                           report["policy"], sha256_file(checkpoint), [])
    replay = _production_quadratic(monkeypatch, second / "output",
                                   checkpoint=checkpoint.read_bytes(), seed=digest)
    replay.update()
    replay.write()
    resumed = _report(second / "output")
    assert resumed["observations"][:len(report["observations"])] == report["observations"]
    scheduled = [r for r in resumed["observations"] if r["iteration"] % 25 == 0]
    assert scheduled == result["observations"]
    # Pickle memoization can differ after a reload. Verify each file against
    # its own digest, then compare every saved value and optimizer block.
    for estimator, evidence in ((direct, result), (replay, resumed)):
        assert evidence["terminal"]["checkpoint_sha256"] == sha256_file(Path(estimator.state_file))
    for key in ("reason", "iteration", "export"):
        assert resumed["terminal"][key] == result["terminal"][key]
    np.testing.assert_equal(pickle.loads(Path(replay.state_file).read_bytes()),
                            pickle.loads(Path(direct.state_file).read_bytes()))
    np.testing.assert_array_equal(replay.momenta, direct.momenta)


@pytest.mark.parametrize("recorded_boundary", [True, False])
def test_off_grid_stage_uses_original_quality_windows(monkeypatch, tmp_path, recorded_boundary):
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_morphospace_history import MorphospaceHistory, stage_history

    continuous = _staged_optimizer(monkeypatch, tmp_path / "continuous", "iteration_target", 450)
    continuous.update()
    continuous.write()
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (second / "resume").mkdir()
    one = _staged_optimizer(monkeypatch, first / "output", "iteration_target", 431)
    one.update()
    one.write()
    report = _report(first / "output")
    rows = report["observations"]
    history = MorphospaceHistory(0, 431, dict(report, observations=(
        rows if recorded_boundary else rows[:-1])))
    assert history.next_full_check == 450
    checkpoint = Path(one.state_file)
    history_digest = stage_history(history, first, second, report["policy"],
                                   sha256_file(checkpoint), [])
    two = _staged_optimizer(monkeypatch, second / "output", "morphospace_stability", 900,
                            checkpoint=checkpoint.read_bytes(), history_sha256=history_digest)
    two.update()
    two.write()
    resumed = _report(second / "output")
    prefix = report["observations"]
    assert resumed["joint_origin_iteration"] == 0
    assert resumed["observations"][:-1] == prefix
    assert resumed["terminal"]["reason"] == "morphospace_stable"
    end = resumed["observations"][-1]
    assert (end["iteration"], end["previous_iteration"],
            end["long_window"]["previous_iteration"]) == (450, 250, 50)
    assert end == _report(tmp_path / "continuous")["observations"][-1]
    assert all(sha256_file(second / "output" / row["checkpoint"]["path"])
               == row["checkpoint"]["sha256"] for row in prefix)


def test_stopping_rule_switches_preserve_cadence_across_off_grid_interrupt(monkeypatch, tmp_path):
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_atlas_stop import stop_policy
    from diffeoforge.reference_morphospace_history import MorphospaceHistory, stage_history

    # At 402, off-grid snapshots at 2 and 202 supply both full comparisons.
    # Only the next scheduled check at 425 can end a quality stage.
    stages = [
        ("optimizer_convergence", 450, 2, "native_tolerance"),
        ("morphospace_stability", 450, 202, "cancelled"),
        ("iteration_target", 401, 401, "iteration_limit"),
        ("morphospace_stability", 402, 402, "iteration_limit"),
        ("morphospace_stability", 500, 425, "morphospace_stable"),
    ]
    history = source = checkpoint = None
    for mode, budget, expected, reason in stages:
        folder = tmp_path / str(expected)
        (folder / "resume").mkdir(parents=True)
        kwargs = {}
        if history is not None:
            digest = stage_history(history, source, folder, stop_policy(mode),
                                   sha256_file(checkpoint), [])
            kwargs.update(history_sha256=digest, checkpoint=checkpoint.read_bytes())
        estimator = _staged_optimizer(monkeypatch, folder / "output", mode, budget, **kwargs)
        if reason == "cancelled":
            estimator.cancel_at = expected + 1
            with pytest.raises(KeyboardInterrupt):
                estimator.update()
        else:
            estimator.update()
            estimator.write()
        report = _report(folder / "output")
        rows = report["observations"]
        if history is not None:
            prefix = history.report["observations"]
            assert rows[:len(prefix)] == prefix
        assert report["joint_origin_iteration"] == 0
        assert report["terminal"]["reason"] == reason
        assert report["terminal"]["iteration"] == expected
        if expected in (402, 425):
            assert rows[-1]["stable"] and rows[-1]["long_window"]["stable"]
        source = folder
        checkpoint = Path(estimator.state_file)
        history = MorphospaceHistory(0, expected, report)
        if expected < 400:
            assert history.next_full_check == 400
    assert [r["iteration"] for r in rows if r["iteration"] % 25 == 0] == list(range(0, 426, 25))


@pytest.mark.parametrize("first_mode", ["iteration_target", "optimizer_convergence"])
def test_saved_optimizer_reproduces_uninterrupted_steps(monkeypatch, tmp_path, first_mode):
    direct = _staged_optimizer(monkeypatch, tmp_path / "direct", "iteration_target", 83)
    direct.update()
    direct.write()
    first = _staged_optimizer(monkeypatch, tmp_path / "first", first_mode, 41)
    first.update()
    first.write()
    boundary = first.current_iteration
    assert boundary == (2 if first_mode == "optimizer_convergence" else 41)
    checkpoint = Path(first.state_file)
    assert has_optimizer_state(checkpoint)
    assert first.gradient_iterations == list(range(boundary + 1))
    second = _staged_optimizer(monkeypatch, tmp_path / "second", "iteration_target", 83,
                               checkpoint=checkpoint.read_bytes())
    second.update()
    second.write()
    assert second.step_initializations == 0
    assert second.gradient_iterations == list(range(boundary + 1, 84))
    expected = pickle.loads(Path(direct.state_file).read_bytes())
    actual = pickle.loads(Path(second.state_file).read_bytes())
    assert actual["current_iteration"] == expected["current_iteration"] == 83
    np.testing.assert_array_equal(
        actual["current_parameters"]["momenta"], expected["current_parameters"]["momenta"])
    left, right = actual[OPTIMIZER_KEY], expected[OPTIMIZER_KEY]
    assert left["step"] == right["step"]
    for k in ("parameters_sha256", "attachment", "regularity", "initial_log_likelihood"):
        assert left[k] == right[k]
    np.testing.assert_array_equal(left["gradient"]["momenta"], right["gradient"]["momenta"])


@pytest.mark.parametrize("corruption", ["stale", "parameters", "signature", "step", "gradient"])
def test_invalid_full_optimizer_state_rejected(monkeypatch, tmp_path, corruption):
    first = _staged_optimizer(monkeypatch, tmp_path / "first", "iteration_target", 3)
    first.update()
    state = pickle.loads(Path(first.state_file).read_bytes())
    saved = state[OPTIMIZER_KEY]
    if corruption == "stale":
        saved["iteration"] -= 1
    elif corruption == "parameters":
        state["current_parameters"]["momenta"] += 1
    elif corruption == "signature":
        saved["signature"] = "0" * 64
    elif corruption == "step":
        saved["step"]["momenta"] = 0
    else:
        saved["gradient"]["momenta"] = np.array([np.nan])
    second = _staged_optimizer(monkeypatch, tmp_path / "second", "iteration_target", 6,
                               checkpoint=pickle.dumps(state))
    with pytest.raises(RuntimeError, match="Optimizer state differs|Invalid saved optimizer"):
        second.update()
    assert second.gradient_iterations == []
    assert not _report(tmp_path / "second")["observations"]


def test_periodic_state_tracks_accepted_gradient_and_steps(monkeypatch, tmp_path):
    first = _staged_optimizer(monkeypatch, tmp_path / "first", "iteration_target", 83)
    checkpoint = Path(first.state_file)
    captured = []

    def capture_periodic():
        if first.current_iteration == 41:
            captured.append(checkpoint.read_bytes())
        return True

    first.callback = capture_periodic
    first.update()
    state = pickle.loads(captured[0])
    assert state["current_iteration"] == 40
    assert state[OPTIMIZER_KEY]["gradient"]["momenta"][0] == 0.01 / 41
    second = _staged_optimizer(monkeypatch, tmp_path / "second", "iteration_target", 83,
                               checkpoint=captured[0])
    second.update()
    np.testing.assert_array_equal(second.current_parameters["momenta"],
                                  first.current_parameters["momenta"])
    assert 40 not in second.gradient_iterations


@pytest.mark.parametrize(("phase", "boundary"), [
    ("callback", 13), ("gradient", 13), ("invalid_retry", 24), ("forced_exit", 24),
    ("periodic_write", 40),
])
def test_cancel_preserves_next_step_across_acceptance_and_write(
    monkeypatch, tmp_path, phase, boundary,
):
    class ForcedExit(BaseException):
        pass

    folder = tmp_path / "first"
    first = _staged_optimizer(monkeypatch, folder, "iteration_target", 83)
    checkpoint = Path(first.state_file)
    evaluate = first._evaluate_model_fit
    attempts = []

    def interrupt_callback():
        if first.current_iteration == 13:
            raise KeyboardInterrupt
        return True

    def interrupt_gradient(parameters, with_grad=False):
        index = parameters["iteration"]
        if with_grad and index == (13 if phase == "gradient" else 25):
            attempts.append(index)
            if len(attempts) == 1:
                raise KeyboardInterrupt
            # The supervisor may kill the process without another Python callback.
            backup = pickle.loads(checkpoint.read_bytes())
            assert backup["current_iteration"] == backup[OPTIMIZER_KEY]["iteration"] == index - 1
            assert backup[OPTIMIZER_KEY]["gradient"]["momenta"][0] == 0.01 / index
            if phase == "forced_exit":
                raise ForcedExit
            if phase == "invalid_retry":
                first.numerical_failure = index
        return evaluate(parameters, with_grad=with_grad)

    if phase == "callback":
        first.callback = interrupt_callback
    elif phase == "periodic_write":
        dump = pickle.dump

        def interrupt_write(state, stream, **kwargs):
            if state["current_iteration"] == 40 and not attempts:
                attempts.append(40)
                stream.write(b"partial")
                raise KeyboardInterrupt
            dump(state, stream, **kwargs)

        monkeypatch.setattr(pickle, "dump", interrupt_write)
    else:
        first._evaluate_model_fit = interrupt_gradient

    with pytest.raises(ForcedExit if phase == "forced_exit" else KeyboardInterrupt):
        first.update()
    assert Path(first.state_file) == checkpoint
    assert has_optimizer_state(checkpoint)
    assert not list(folder.glob(".df-checkpoint-*"))
    report = _report(folder)
    if phase == "forced_exit":
        assert report["terminal"] is None
        assert report["observations"][-1]["iteration"] == 25
    else:
        assert report["terminal"]["reason"] == "cancelled"
        assert report["terminal"]["iteration"] == boundary
        assert report["observations"][-1]["iteration"] == boundary
        assert report["terminal"]["checkpoint_sha256"] == hashlib.sha256(
            checkpoint.read_bytes()).hexdigest()

    second = _staged_optimizer(monkeypatch, tmp_path / "second", "iteration_target", 83,
                               checkpoint=checkpoint.read_bytes())
    assert second.current_iteration == boundary
    second.update()
    assert second.step_initializations == 0
    assert second.gradient_iterations == list(range(boundary + 1, 84))
    direct = _staged_optimizer(monkeypatch, tmp_path / "direct", "iteration_target", 83)
    direct.update()
    expected = pickle.loads(Path(direct.state_file).read_bytes())
    actual = pickle.loads(Path(second.state_file).read_bytes())
    np.testing.assert_equal(actual, expected)


def test_cancel_before_step_restoration_leaves_staged_checkpoint_intact(monkeypatch, tmp_path):
    first = _staged_optimizer(monkeypatch, tmp_path / "first", "iteration_target", 13)
    first.update()
    checkpoint = Path(first.state_file).read_bytes()
    second = _staged_optimizer(monkeypatch, tmp_path / "second", "iteration_target", 83,
                               checkpoint=checkpoint)

    def interrupt():
        raise KeyboardInterrupt

    second.print = interrupt
    with pytest.raises(KeyboardInterrupt):
        second.update()
    assert Path(second.state_file).read_bytes() == checkpoint
    assert second.step_initializations == 0
    assert second.gradient_iterations == []


@pytest.mark.parametrize("with_grad", [False, True])
def test_sigint_waits_for_model_boundary_and_restores_handler(monkeypatch, tmp_path, with_grad):
    estimator = _staged_optimizer(monkeypatch, tmp_path / "first", "iteration_target", 83)
    checkpoint = Path(estimator.state_file)
    evaluate = estimator._evaluate_model_fit
    handlers = {signal.SIGINT: signal.default_int_handler}
    monkeypatch.setattr(signal, "getsignal", handlers.get)
    monkeypatch.setattr(signal, "signal", handlers.__setitem__)
    completed = []

    def interrupt_inside_model(parameters, with_grad=False):
        index = parameters["iteration"]
        if index == 1 and not with_grad:
            assert pickle.loads(checkpoint.read_bytes())[OPTIMIZER_KEY]["iteration"] == 0
        if (index, with_grad) == interrupt_at:
            try:
                handlers[signal.SIGINT](signal.SIGINT, None)
            except KeyboardInterrupt as exc:
                # The pinned torch backward pass can mask an asynchronous exception.
                raise RuntimeError("python_error") from exc
            completed.append(index)
        return evaluate(parameters, with_grad)

    interrupt_at = (13, with_grad)
    estimator._evaluate_model_fit = interrupt_inside_model
    with pytest.raises(KeyboardInterrupt):
        estimator.update()
    assert handlers[signal.SIGINT] is signal.default_int_handler
    assert completed == [13]
    saved = pickle.loads(checkpoint.read_bytes())[OPTIMIZER_KEY]
    assert saved["iteration"] == (13 if with_grad else 12)
    assert estimator.gradient_iterations == list(range(saved["iteration"] + 1))


@pytest.mark.parametrize(("mode", "stop"), [
    ("optimizer_convergence", 2), ("morphospace_stability", 400),
])
def test_interrupt_at_terminal_gradient_replays_stop_decision(monkeypatch, tmp_path, mode, stop):
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_morphospace_history import MorphospaceHistory, stage_history

    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    (second / "resume").mkdir(parents=True)
    one = _staged_optimizer(monkeypatch, first / "output", mode, 450)
    evaluate = one._evaluate_model_fit

    def interrupt_terminal(parameters, with_grad=False):
        if with_grad and parameters["iteration"] == stop:
            raise KeyboardInterrupt
        return evaluate(parameters, with_grad)

    one._evaluate_model_fit = interrupt_terminal
    with pytest.raises(KeyboardInterrupt):
        one.update()
    report = _report(first / "output")
    assert report["terminal"]["iteration"] == stop - 1
    checkpoint = Path(one.state_file)
    digest = stage_history(MorphospaceHistory(0, stop - 1, report), first, second,
                           report["policy"], sha256_file(checkpoint), [])
    two = _staged_optimizer(monkeypatch, second / "output", mode, 450,
                            checkpoint=checkpoint.read_bytes(), history_sha256=digest)
    two.update()
    assert two.current_iteration == stop
    assert two.step_initializations == 0
    assert _report(second / "output")["terminal"]["reason"] == (
        "native_tolerance" if stop == 2 else "morphospace_stable")


def test_rollback_retains_off_grid_long_window_anchor(monkeypatch, tmp_path):
    from diffeoforge.mesh import sha256_file
    from diffeoforge.reference_morphospace_history import MorphospaceHistory, stage_history

    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    (second / "resume").mkdir(parents=True)
    one = _staged_optimizer(monkeypatch, first / "output", "iteration_target", 24)
    one.update()
    checkpoint = Path(one.state_file)
    report = _report(first / "output")
    digest = stage_history(MorphospaceHistory(0, 24, report), first, second, report["policy"],
                           sha256_file(checkpoint), [])
    two = _staged_optimizer(monkeypatch, second / "output", "iteration_target", 450,
                            checkpoint=checkpoint.read_bytes(), history_sha256=digest)

    def interrupt():
        if two.current_iteration == 425:
            raise KeyboardInterrupt
        return True

    two.callback = interrupt
    two.numerical_failure = 425
    with pytest.raises(KeyboardInterrupt):
        two.update()
    last = _report(second / "output")["observations"][-1]
    assert last["iteration"] == 424
    assert last["long_window"]["previous_iteration"] == 24
    assert last["long_window"]["window_iterations"] == 400


def test_terminal_derivative_failure_preserves_fit_without_stale_optimizer(monkeypatch, tmp_path):
    estimator = _staged_optimizer(monkeypatch, tmp_path / "first", "iteration_target", 8)
    estimator.numerical_failure = 8
    estimator.update()
    estimator.write()
    assert _report(tmp_path / "first")["terminal"]["export"] == "complete"
    checkpoint = Path(estimator.state_file)
    assert pickle.loads(checkpoint.read_bytes())["current_iteration"] == 8
    assert not has_optimizer_state(checkpoint)


def test_legacy_checkpoint_starts_one_new_search_with_original_objective(monkeypatch, tmp_path):
    first = tmp_path / "legacy_resume"
    first.mkdir()
    gradient, install = _adapt(monkeypatch, "iteration_target")
    origin = dict(version=1, origin_iteration=0, initial_log_likelihood=-20000.125,
                  origin_checkpoint_sha256="a" * 64, convergence_tolerance=1e-6)
    install(objective_origin=origin)
    estimator = gradient(first, origin=38, maximum=41)
    checkpoint = Path(estimator.state_file)
    checkpoint.write_bytes(pickle.dumps(dict(
        current_parameters=estimator.current_parameters, current_iteration=38)))
    estimator.update()
    assert estimator.step_initializations == 1
    assert estimator.gradient_iterations == [38, 39, 40, 41]
    assert pickle.loads(checkpoint.read_bytes())[OPTIMIZER_KEY][
        "initial_log_likelihood"] == origin["initial_log_likelihood"]
    second = _staged_optimizer(monkeypatch, tmp_path / "new_resume", "iteration_target", 44,
                               checkpoint=checkpoint.read_bytes())
    second.update()
    assert second.step_initializations == 0
    assert second.gradient_iterations == [42, 43, 44]
    assert pickle.loads(Path(second.state_file).read_bytes())[OPTIMIZER_KEY][
        "initial_log_likelihood"] == origin["initial_log_likelihood"]


@pytest.mark.parametrize("saved", [False, True])
def test_cap_resume_uses_original_denominator_and_current_step(monkeypatch, tmp_path, saved):
    gradient, install = _adapt(monkeypatch, "optimizer_convergence")
    reference = dict(version=1, origin_iteration=0, initial_log_likelihood=-20000.125,
                     origin_checkpoint_sha256="a" * 64, convergence_tolerance=1e-6)
    install(reference=reference, require_saved=saved)
    estimator = gradient(tmp_path, origin=1600, maximum=1900)
    estimator.convergence_tolerance = 1e-6
    state = dict(current_parameters=estimator.current_parameters, current_iteration=1600)
    if saved:
        state["diffeoforge_convergence_reference"] = reference
    Path(estimator.state_file).write_bytes(pickle.dumps(state))
    estimator.update()
    estimator.write()
    report = _report(tmp_path)
    # The step gains 0.005. Only the original denominator permits an immediate stop.
    assert estimator.current_iteration == 1601
    assert report["terminal"]["reason"] == "native_tolerance"
    assert report["terminal"]["export"] == "complete"
    assert report["joint_origin_iteration"] == 1600
    assert report["observations"][0]["objective"] == -2.0
    assert pickle.loads(Path(estimator.state_file).read_bytes())[
        "diffeoforge_convergence_reference"] == reference


@pytest.mark.parametrize("alter_origin", [False, True])
def test_staged_tolerance_rebinds_only_the_verified_threshold(monkeypatch, tmp_path, alter_origin):
    gradient, install = _adapt(monkeypatch, "optimizer_convergence")
    previous = dict(version=1, origin_iteration=0, initial_log_likelihood=-20000.125,
                    origin_checkpoint_sha256="a" * 64, convergence_tolerance=1e-4)
    chosen = dict(previous, convergence_tolerance=1e-6)
    install(reference=chosen, previous_reference=previous, require_saved=True)
    estimator = gradient(tmp_path, origin=1600, maximum=1773)
    estimator.convergence_tolerance = 1e-6
    state = dict(current_parameters=estimator.current_parameters, current_iteration=1600,
                 diffeoforge_convergence_reference=dict(previous))
    if alter_origin:
        state["diffeoforge_convergence_reference"]["origin_iteration"] += 1
    Path(estimator.state_file).write_bytes(pickle.dumps(state))
    if alter_origin:
        with pytest.raises(RuntimeError, match="Incoming objective reference differs"):
            estimator.update()
        return
    estimator.update()
    estimator.write()
    assert _report(tmp_path)["terminal"]["iteration"] == 1601
    assert pickle.loads(Path(estimator.state_file).read_bytes())[
        "diffeoforge_convergence_reference"] == chosen


def test_fixed_iteration_target_continues_past_tolerance_and_stability(monkeypatch, tmp_path):
    gradient, install = _adapt(monkeypatch, "iteration_target")
    install()
    estimator = gradient(tmp_path, maximum=475)
    estimator.update()
    estimator.write()
    report = _report(tmp_path)
    assert any(row["stable"] and row["long_window"]["stable"] and row["iteration"] == 400
               for row in report["observations"])
    assert report["terminal"]["reason"] == "iteration_limit"
    assert report["terminal"]["iteration"] == 475
    assert report["terminal"]["export"] == "complete"


def test_tolerance_terminal_includes_last_accepted_step_not_printed(monkeypatch, tmp_path):
    gradient, install = _adapt(monkeypatch, "optimizer_convergence")
    install()
    estimator = gradient(tmp_path)
    estimator.update()
    assert estimator.printed == [0, 1]
    assert estimator.invocations == 1
    assert estimator.exports == []
    estimator.write()
    report = _report(tmp_path)
    assert report["terminal"]["reason"] == "native_tolerance"
    assert report["terminal"]["iteration"] == 2
    assert report["terminal"]["export"] == "complete"
    row = report["observations"][-1]
    assert row["window_iterations"] == 2
    assert row["cohort_percent"] == 0.0
    assert not row["stable"]
    assert row["objective"] > report["observations"][0]["objective"]


@pytest.mark.parametrize("maximum", [400, 525])
def test_auto_exports_exact_accepted_checkpoint_in_one_invocation(monkeypatch, tmp_path, maximum):
    gradient, install = _adapt(monkeypatch, "morphospace_stability")
    install()
    estimator = gradient(tmp_path, maximum=maximum)
    estimator.update()
    assert estimator.invocations == 1
    assert estimator.current_iteration == 400
    assert estimator.exports == []
    estimator.write()
    report = _report(tmp_path)
    row = report["observations"][-1]
    assert report["version"] == 2
    assert row["previous_iteration"] == 200
    assert row["window_iterations"] == 200
    assert row["stable"]
    assert row["long_window"]["previous_iteration"] == 0
    assert row["long_window"]["window_iterations"] == 400
    assert row["long_window"]["stable"]
    assert estimator.exports[0][0] == report["terminal"]["iteration"] == row["iteration"]
    assert report["terminal"]["reason"] == "morphospace_stable"
    assert report["terminal"]["checkpoint_sha256"] == hashlib.sha256(
        Path(estimator.state_file).read_bytes()).hexdigest()
    with np.load(tmp_path / row["checkpoint"]["path"], allow_pickle=False) as archive:
        np.testing.assert_array_equal(archive["momenta"], estimator.exports[0][1])


@pytest.mark.parametrize("maximum", [200, 325, 399])
def test_short_window_alone_never_confers_quality_at_a_cap(monkeypatch, tmp_path, maximum):
    gradient, install = _adapt(monkeypatch, "morphospace_stability")
    install()
    estimator = gradient(tmp_path, maximum=maximum)
    estimator.update()
    report = _report(tmp_path)
    assert report["observations"][8]["stable"]
    assert all(not row["long_window"]["stable"] for row in report["observations"])
    assert report["terminal"]["reason"] == "iteration_limit"
    assert report["terminal"]["iteration"] == maximum


@pytest.mark.parametrize("unlimited", [False, True])
def test_slow_drift_passes_at_200_but_fails_at_400(monkeypatch, tmp_path, unlimited):
    gradient, install = _adapt(monkeypatch, "morphospace_stability",
                               unlimited_iterations=unlimited)
    install()

    def pattern(momenta, iteration):
        return momenta * (1.0 + 0.00003 * min(iteration, 400))

    estimator = gradient(tmp_path, maximum=50 if unlimited else 600, pattern=pattern)
    estimator.update()
    report = _report(tmp_path)
    rows = {r["iteration"]: r for r in report["observations"]}
    assert list(rows) == list(range(0, 476, 25))
    assert rows[200]["stable"] and rows[400]["stable"]
    assert rows[400]["long_window"]["cohort_percent"] == pytest.approx(1.2)
    assert not rows[400]["long_window"]["stable"]
    assert rows[475]["stable"] and rows[475]["long_window"]["stable"]
    assert report["terminal"]["reason"] == "morphospace_stable"
    assert report["terminal"]["iteration"] == 475


@pytest.mark.parametrize("case", ["one_subject", "cohort"])
def test_auto_both_thresholds_required_and_terminal_shorter_window(monkeypatch, tmp_path, case):
    gradient, install = _adapt(monkeypatch, "morphospace_stability")
    install(subjects=100)

    def pattern(momenta, iteration):
        if case == "one_subject":
            momenta[-1, 0, 0] += 1.8 * iteration / 200
        else:
            momenta *= 1.0 + 0.015 * iteration / 200
        return momenta

    estimator = gradient(tmp_path, maximum=222, pattern=pattern, subjects=100)
    estimator.update()
    report = _report(tmp_path)
    before_cap, terminal = report["observations"][-2:]
    assert not before_cap["stable"]
    assert before_cap["iteration"] == 200
    if case == "one_subject":
        assert before_cap["cohort_percent"] < 1.0
        assert before_cap["max_subject_percent"] >= 2.0
        assert before_cap["worst_subjects"] == ["specimen-99"]
    else:
        assert before_cap["cohort_percent"] > 1.0
        assert before_cap["max_subject_percent"] < 2.0
    assert report["terminal"]["reason"] == "iteration_limit"
    assert terminal["iteration"] == 222
    assert terminal["window_iterations"] == 197


@pytest.mark.parametrize("degenerate_origin", [False, True])
def test_long_window_blocks_stop_when_primary_passes(monkeypatch, tmp_path, degenerate_origin):
    gradient, install = _adapt(monkeypatch, "morphospace_stability")
    install()

    def pattern(momenta, iteration):
        if iteration == 0 and degenerate_origin:
            return np.zeros_like(momenta)
        return momenta * (1.04 if iteration >= 200 else 1.0)

    estimator = gradient(tmp_path, maximum=700, pattern=pattern)
    estimator.update()
    estimator.write()
    report = _report(tmp_path)
    at_400 = next(row for row in report["observations"] if row["iteration"] == 400)
    assert at_400["stable"]
    assert at_400["long_window"]["previous_iteration"] == 0
    assert at_400["long_window"]["window_iterations"] == 400
    assert not at_400["long_window"]["stable"]
    if degenerate_origin:
        assert at_400["long_window"]["status"] == "unavailable"
    else:
        assert at_400["long_window"]["cohort_percent"] == pytest.approx(4.0)
    last = report["observations"][-1]
    assert last["stable"] and last["long_window"]["stable"]
    assert last["long_window"]["previous_iteration"] == 200
    assert report["terminal"]["reason"] == "morphospace_stable"
    assert report["terminal"]["iteration"] == 600
    assert estimator.invocations == 1
    assert estimator.exports[0][0] == 600


def test_cap_at_400_with_long_window_open_is_budget_stop(monkeypatch, tmp_path):
    gradient, install = _adapt(monkeypatch, "morphospace_stability")
    install()

    def pattern(momenta, iteration):
        return momenta * (1.04 if iteration >= 200 else 1.0)

    estimator = gradient(tmp_path, maximum=400, pattern=pattern)
    estimator.update()
    report = _report(tmp_path)
    assert report["observations"][-1]["stable"]
    assert not report["observations"][-1]["long_window"]["stable"]
    assert report["terminal"]["reason"] == "iteration_limit"


def test_unlimited_joint_run_checks_both_windows_past_declared_budget(monkeypatch, tmp_path):
    gradient, install = _adapt(
        monkeypatch, "morphospace_stability", unlimited_iterations=True,
    )
    install()

    def pattern(momenta, iteration):
        return momenta * (1.04 if iteration >= 200 else 1.0)

    estimator = gradient(tmp_path, maximum=400, pattern=pattern)
    estimator.update()
    estimator.write()
    report = _report(tmp_path)
    at_declared_limit = next(row for row in report["observations"] if row["iteration"] == 400)
    assert at_declared_limit["stable"]
    assert not at_declared_limit["long_window"]["stable"]
    assert report["policy"]["unlimited_iterations"] is True
    assert report["terminal"]["reason"] == "morphospace_stable"
    assert report["terminal"]["iteration"] == 600
    assert report["terminal"]["export"] == "complete"
    assert report["observations"][-1]["long_window"]["stable"]
    assert estimator.invocations == 1
    assert estimator.max_iterations == 400
    assert 400 in estimator.gradient_iterations
    assert estimator.exports[0][0] == 600


def test_unlimited_joint_run_respects_explicit_optimizer_callback(monkeypatch, tmp_path):
    gradient, install = _adapt(
        monkeypatch, "morphospace_stability", unlimited_iterations=True,
    )
    install()
    estimator = gradient(tmp_path, maximum=10)
    estimator.callback = lambda: estimator.current_iteration < 60
    estimator.update()
    report = _report(tmp_path)
    assert report["terminal"]["reason"] == "optimizer_callback"
    assert report["terminal"]["iteration"] == 60
    assert estimator.invocations == 1


def test_unlimited_native_tolerance_policy_is_rejected(monkeypatch):
    _, install = _adapt(monkeypatch, "optimizer_convergence", unlimited_iterations=True)
    with pytest.raises(ValueError, match="require automatic morphospace stopping"):
        install()


def test_cannot_stage_a_new_adapter_with_a_short_only_policy(monkeypatch):
    _, install = _adapt(monkeypatch, "morphospace_stability", long_window=None)
    with pytest.raises(ValueError, match="200/400"):
        install()


@pytest.mark.parametrize(("mode", "unlimited_iterations"), [
    ("optimizer_convergence", False),
    ("morphospace_stability", False),
    ("morphospace_stability", True),
])
def test_prior_iterations_and_individual_fits_do_not_count(
    monkeypatch, tmp_path, mode, unlimited_iterations,
):
    gradient, install = _adapt(monkeypatch, mode, unlimited_iterations=unlimited_iterations)
    install()
    individual = gradient(tmp_path, subjects=1, maximum=1)
    individual._df_individual_initialization = True
    individual.update()
    assert individual.current_iteration == 1
    assert not (tmp_path / native.REPORT_NAME).exists()
    estimator = gradient(tmp_path, origin=100, maximum=501)
    estimator.update()
    report = _report(tmp_path)
    assert report["joint_origin_iteration"] == 100
    assert report["observations"][0]["iteration"] == 100
    if mode == "morphospace_stability":
        assert report["terminal"]["iteration"] == 500
    else:
        assert report["terminal"]["iteration"] == 111


@pytest.mark.parametrize(("failure", "reason", "accepted"), [
    ("line_search_failure", "line_search_exhausted", 50),
    ("bad_trial", "numerical_failure", 50),
    ("numerical_failure", "numerical_failure", 51),
    ("cancel_at", "cancelled", 50),
])
@pytest.mark.parametrize("unlimited_iterations", [False, True])
def test_failure_and_cancellation_keep_true_accepted_iteration(
    monkeypatch, tmp_path, failure, reason, accepted, unlimited_iterations,
):
    gradient, install = _adapt(
        monkeypatch, "morphospace_stability", unlimited_iterations=unlimited_iterations,
    )
    install()
    estimator = gradient(tmp_path, maximum=10 if unlimited_iterations else 325)
    setattr(estimator, failure, 51)
    if failure == "cancel_at":
        with pytest.raises(KeyboardInterrupt):
            estimator.update()
    elif reason == "numerical_failure":
        with pytest.raises(RuntimeError, match="Nonfinite atlas gradient|No finite atlas"):
            estimator.update()
    else:
        estimator.update()
    report = _report(tmp_path)
    assert report["terminal"]["reason"] == reason
    assert report["terminal"]["iteration"] == accepted
    checkpoint = Path(estimator.state_file)
    state = pickle.loads(checkpoint.read_bytes())
    assert state["current_iteration"] == accepted
    if failure == "numerical_failure":
        # At iteration 51 the model was accepted, but its derivative was nonfinite.
        assert OPTIMIZER_KEY not in state
    else:
        # A rejected/interrupted proposal must restore the previous parameter values,
        # objective, derivative and the step sizes from before the failed search.
        saved = state[OPTIMIZER_KEY]
        assert saved["iteration"] == accepted
        assert saved["attachment"] == -10.0 + accepted * 0.005
        assert saved["gradient"]["momenta"][0] == 0.01 / (accepted + 1)
        resumed = _staged_optimizer(monkeypatch, tmp_path / "resumed", "iteration_target",
                                    53, checkpoint=checkpoint.read_bytes())
        resumed.update()
        direct = _staged_optimizer(monkeypatch, tmp_path / "direct", "iteration_target", 53)
        direct.update()
        np.testing.assert_array_equal(resumed.current_parameters["momenta"],
                                      direct.current_parameters["momenta"])


def test_cancel_during_flow_export_is_distinct_from_stable_fit(monkeypatch, tmp_path):
    gradient, install = _adapt(monkeypatch, "morphospace_stability")
    install()
    estimator = gradient(tmp_path, maximum=450)
    estimator.update()

    def interrupt():
        raise KeyboardInterrupt

    monkeypatch.setattr(estimator.statistical_model.exponential, "write_flow", interrupt)
    with pytest.raises(KeyboardInterrupt):
        estimator.write()
    report = _report(tmp_path)
    assert report["observations"][-1]["stable"]
    assert report["terminal"]["reason"] == "cancelled"
    assert report["terminal"]["export"] == "failed"


def test_legacy_schedule_does_not_include_optional_instrumentation():
    from diffeoforge.reference_checkpoint_schedule import render_adapter

    assert native.adapter_source({}, ()) == ""
    assert "_df_ms_" not in render_adapter()
    assert all(line in render_adapter() for line in SITECUSTOMIZE.splitlines())
