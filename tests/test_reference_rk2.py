"""Regression controls for the stored-endpoint Heun step in the CPU experiments."""

import ast
import json
import math
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from test_numerical_reference_cases import RK2_ENDPOINT

from diffeoforge.analysis.reference_grid_sensitivity import compare_step
from diffeoforge.mesh import read_vtk_points
from diffeoforge.reference_rk2 import DOUBLE_EXPORT, SOURCE
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

PROBE = Path(__file__).resolve().parents[1] / "tools/probe_rk2.py"
NATIVE_PYTHON = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
GRIDS = (2, *RK2_ENDPOINT)


@pytest.fixture(scope="module")
def flow():
    namespace = {}
    exec(compile(SOURCE, "<rk2>", "exec"), namespace)
    return namespace["heun_flow"]


def test_source_and_native_probe_support_pinned_python():
    for source in (SOURCE, DOUBLE_EXPORT, PROBE.read_text(encoding="utf-8")):
        ast.parse(source, feature_version=(3, 8))


def kernel(x, y, p):
    squared = np.sum((x[:, None] - y) ** 2, axis=-1)
    return np.exp(-squared) @ p


def comoving(grid, speed):
    p = np.array([[speed, 0.0, 0.0]])
    return SimpleNamespace(
        number_of_time_points=grid,
        control_points_t=np.linspace(np.zeros_like(p), p, grid),
        momenta_t=np.repeat(p[None], grid, axis=0),
        initial_template_points={"landmark_points": np.zeros_like(p)},
        kernel=SimpleNamespace(convolve=kernel),
        shoot_is_modified=False,
        flow_is_modified=True,
        use_rk2_for_shoot=True,
        dense_mode=False,
    )


@pytest.mark.parametrize("grid", GRIDS)
@pytest.mark.parametrize("speed", [0.0, 0.5])
def test_comoving_flow_uses_every_stored_interval_once(flow, grid, speed):
    exp = comoving(grid, speed)
    calls = []

    def convolve(x, q, p):
        calls.append((q.copy(), p.copy()))
        return kernel(x, q, p)

    exp.kernel.convolve = convolve
    flow(exp)
    assert not exp.flow_is_modified
    actual = np.stack(exp.template_points_t["landmark_points"])
    np.testing.assert_allclose(actual, exp.control_points_t, rtol=0, atol=1e-12)
    indices = [j for i in range(grid - 1) for j in (i, i + 1)]
    np.testing.assert_array_equal([q for q, _ in calls], exp.control_points_t[indices])
    np.testing.assert_array_equal([p for _, p in calls], exp.momenta_t[indices])


@pytest.mark.parametrize(
    "change",
    [
        {"shoot_is_modified": True},
        {"number_of_time_points": 1},
        {"control_points_t": [None]},
        {"momenta_t": None},
        {"dense_mode": True},
        {"use_rk2_for_shoot": False},
        {"initial_template_points": {"image_points": None}},
    ],
)
def test_incompatible_or_stale_trajectories_do_not_clear_modified_flag(flow, change):
    exp = comoving(2, 0.5)
    vars(exp).update(change)
    with pytest.raises(RuntimeError, match="RK2"):
        flow(exp)
    assert exp.flow_is_modified
    assert not hasattr(exp, "template_points_t")


def test_final_corrector_uses_both_stored_controls_and_momenta(flow):
    exp = comoving(2, 0.5)
    exp.initial_template_points["landmark_points"] = np.array([[0.5, 0, 0], [1.0, 0, 0]])
    exp.control_points_t[1, 0] = [0.6, 0.3, 0]
    exp.momenta_t[1, 0] = [0, 0.7, 0]
    flow(exp)
    for x, row in zip((0.5, 1.0), exp.template_points_t["landmark_points"][-1], strict=True):
        first = 0.5 * math.exp(-(x**2))
        second = 0.7 * math.exp(-((x + first - 0.6) ** 2 + 0.3**2))
        np.testing.assert_allclose(row, [x + first / 2, second / 2, 0], rtol=0, atol=1e-14)


@pytest.mark.parametrize("grid", [20, 30])
def test_same_parameter_step_can_reverse_sign_on_a_finer_euler_grid(flow, grid):
    # All three vertices have the same radius about the control's x-axis.
    # This rigid translation preserves the triangle's area of 1/4.
    def objective(speed, rk2):
        exp = comoving(grid, speed)
        x = np.array([[0.5, 0.5, 0], [0.5, 0, 0.5], [0.5, -0.5, 0]])
        if rk2:
            exp.initial_template_points["landmark_points"] = x
            flow(exp)
            x = exp.template_points_t["landmark_points"][-1]
        else:
            for i in range(grid - 1):
                x = x + kernel(x, exp.control_points_t[i], exp.momenta_t[i]) / (grid - 1)
        shift = float(x[:, 0].mean()) - 0.7595
        distance = -2 * 0.25**2 * math.expm1(-(shift**2))
        return -distance / 0.01**2 - speed**2

    euler = objective(0.401, False) - objective(0.4, False)
    rk2 = objective(0.401, True) - objective(0.4, True)
    assert euler > 0 if grid == 20 else euler < 0
    assert rk2 < 0


@pytest.mark.parametrize("grid,target,decisions", [
    (30, 0.76012482, ("tolerance_threshold", "reject", "reject")),
    (20, 0.76012429, ("continue", "continue", "tolerance_threshold")),
    (10, 0.7602, ("reject", "reject", "reject")),
])
def test_nested_rk2_grids_can_reverse_a_step_or_only_the_stop(flow, grid, target, decisions):
    # One comoving control translates a triangle of area 1/4. The squared Current
    # distance and initial energy nearly cancel in the change of log likelihood.
    def objective(speed, count):
        exp = comoving(count, speed)
        exp.initial_template_points["landmark_points"] = np.array(
            [[0.5, 0.5, 0], [0.5, 0, 0.5], [0.5, -0.5, 0]]
        )
        flow(exp)
        offset = float(exp.template_points_t["landmark_points"][-1][:, 0].mean()) - target
        return 2 * 0.25**2 * math.expm1(-(offset**2)) / 0.01**2 - speed**2

    check = compare_step(
        grid, objective, initial=0.399, previous=0.401, proposal=0.4, tolerance=0.0001,
    )
    assert tuple(row.decision for row in check.evaluations) == decisions
    assert check.decision_changed == (len(set(decisions)) > 1)


@pytest.mark.parametrize("gain,decision", [
    (0.0, "reject"),
    (math.nextafter(0.125, 0), "tolerance_threshold"),
    (0.125, "continue"),
    (math.nextafter(0.125, 1), "continue"),
])
def test_grid_probe_uses_each_grid_start_and_strict_boundaries(gain, decision):
    calls = []

    def evaluate(state, n):
        calls.append((state, n))
        return {"start": -float(n), "previous": -gain, "proposal": 0.0}[state]

    result = compare_step(
        2, evaluate, initial="start", previous="previous", proposal="proposal", tolerance=1/16,
    )
    assert calls == [(s, n) for n in (2, 3, 5) for s in ("start", "previous", "proposal")]
    assert [r.threshold for r in result.evaluations] == [2/16, 3/16, 5/16]
    assert result.evaluations[0].decision == decision


@pytest.mark.parametrize("grid,tolerance,bad", [
    (1, 1e-4, 0), (2.5, 1e-4, 0), (2, 0, 0), (2, math.nan, 0),
    (2, 1e-4, False), (2, 1e-4, math.inf), (2, 1e-4, math.nan), (2, 1e-4, 1e308),
])
def test_grid_probe_rejects_invalid_or_incomplete_evidence(grid, tolerance, bad):
    def evaluate(state, n):
        return bad if n == 5 and state == "proposal" else -1e308

    with pytest.raises(ValueError):
        compare_step(
            grid, evaluate, initial="start", previous="previous", proposal="proposal",
            tolerance=tolerance,
        )


def _multifield(case):
    # Independent midpoint shooting and endpoint-averaged transport.
    q, p, x = (np.array(case[key]) for key in ("controls", "momenta", "x"))
    dt = 1 / (case["grid"] - 1)
    points = [x]

    def field(q, p):
        delta = q[:, None] - q
        k = np.exp(-np.sum(delta**2, axis=-1))
        return k @ p, 2 * np.sum((k * (p @ p.T))[..., None] * delta, axis=1)

    for _ in range(case["grid"] - 1):
        velocity = kernel(x, q, p)
        dq, dp = field(q, p)
        dq, dp = field(q + dt * dq / 2, p + dt * dp / 2)
        q, p = q + dt * dq, p + dt * dp
        end = kernel(x + dt * velocity, q, p)
        x = x + dt * (velocity + end) / 2
        points.append(x)
    return np.array(points)


if NATIVE_PYTHON is not None:

    def test_native_flow_reshooting_and_export(tmp_path):
        assert Path(NATIVE_PYTHON).is_absolute()
        cases = [
            dict(
                grid=grid,
                controls=[[0, 0, 0]],
                momenta=[[speed, 0, 0]],
                x=[[0, 0, 0]],
                moving=bool(speed),
            )
            for grid in GRIDS
            for speed in (0.0, 0.5)
        ]
        cases.append(
            dict(
                grid=10,
                controls=[[0.1, 0.6, 0.2], [0.7, -0.6, -0.1]],
                momenta=[[0.31, 0.25, 0.1], [0.02, -0.1, -0.27]],
                x=[[0, 0, 0], [0.1, 0.2, 1], [0.8, 0.3, 0.1]],
                moving=True,
            )
        )
        adapter = tmp_path / "rk2.py"
        adapter.write_text(SOURCE, encoding="utf-8")
        export = tmp_path / "export.py"
        export.write_text(DOUBLE_EXPORT, encoding="utf-8")
        result = subprocess.run(
            [NATIVE_PYTHON, "-IB", str(PROBE), str(adapter), str(export)],
            cwd=tmp_path,
            env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "MKL_CBWR": "COMPATIBLE"},
            input=json.dumps(cases),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            **hidden_windows_process_kwargs(),
        )
        assert result.returncode == 0, result.stderr
        for case, actual in zip(cases, json.loads(result.stdout), strict=True):
            if len(case["controls"]) == 1:
                expected = np.linspace(case["controls"], case["momenta"], case["grid"])
            else:
                expected = _multifield(case)
                for i, points in enumerate(expected):
                    exported = read_vtk_points(tmp_path / f"mesh__tp_{i}.vtk")
                    np.testing.assert_allclose(exported, points, rtol=0, atol=1e-12)
            np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-12)
