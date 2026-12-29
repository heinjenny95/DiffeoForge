"""Analytical trajectory, continuous RK4 and complex-step fixed-state controls."""

import ast
import json
import math
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from synthetic_truth_v1 import GRIDS, OFFSET, ROTATION, octahedron, trajectories

from diffeoforge.mesh import write_vtk_polydata
from diffeoforge.reference_production import PROFILE, native_source
from diffeoforge.reference_rk2 import SOURCE
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

PROBE = Path(__file__).resolve().parents[1] / "tools/probe_surface_ground_truth.py"
BACKEND = os.getenv("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
OBJECTS = [("body", 0.83, 0.71), ("cap", 0.67, 1.13)]
ATLAS_GRID = 9


def _atlas():
    v, f = octahedron()
    fine, triangles = octahedron(1)
    scale = np.array([0.89, 0.71, 0.93])
    v = v * scale + OFFSET
    tip = v.copy()
    tip[2] += [0.23, -0.07, 0.19]
    cap = np.array([[.09, -.12, .14], [.86, .16, .15], [.08, .74, .03]])
    cf = np.array([[0, 1, 2]])
    subjects = (
        [(tip, f), (cap @ ROTATION, cf)],
        [(fine * scale * 1.17 + OFFSET, triangles), (cap + [.12, .17, -.03], cf)],
    )
    q, p, _ = trajectories()["coupled"]
    parameters = {
        "landmark_points": np.vstack((v, cap)),
        "control_points": q,
        "momenta": np.stack((p, -p / 2)),
    }
    return parameters, [(v, f), (cap, cf)], subjects


def test_native_probe_is_compatible_with_frozen_interpreter():
    ast.parse(PROBE.read_text(encoding="utf-8"), feature_version=(3, 8))
    ast.parse(native_source({"runtime": {"production_profile": PROFILE}}), feature_version=(3, 8))


@pytest.fixture(scope="module")
def observed(tmp_path_factory):
    if BACKEND is None:
        pytest.skip("Set DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON for the pinned CPU backend")
    assert Path(BACKEND).is_absolute()
    work = tmp_path_factory.mktemp("truth")
    parameters, template, subjects = _atlas()
    for prefix, rows in zip(("", "a", "b"), (template, *subjects), strict=True):
        for (label, _, _), (vertices, faces) in zip(OBJECTS, rows, strict=True):
            write_vtk_polydata(work / f"{prefix}{label}.vtk", vertices, faces)
    np.savetxt(work / "control.txt", parameters["control_points"])
    config = {"runtime": {"production_profile": PROFILE, "precision": "float64"}}
    adapter = work / "adapter.py"
    adapter.write_text(native_source(config), encoding="utf-8")
    inputs = {
        "grids": GRIDS, "objects": OBJECTS, "atlas_grid": ATLAS_GRID,
        "momenta": parameters["momenta"].tolist(),
        "trajectories": {
            name: [value.tolist() for value in trajectory]
            for name, trajectory in trajectories().items()
        },
    }
    process = subprocess.run(
        [BACKEND, "-IB", str(PROBE), str(adapter)],
        input=json.dumps(inputs, allow_nan=False),
        cwd=work, text=True, capture_output=True, timeout=120, check=False,
        env={**os.environ, "CUDA_VISIBLE_DEVICES": "-1", "USE_CUDA": "0"},
        **hidden_windows_process_kwargs(),
    )
    assert process.returncode == 0, process.stderr
    obs = json.loads(process.stdout)
    assert obs["deformetrica"] == "4.3.0"
    return obs


def _ring(order):
    # y = x - t/2 obeys dy/dt = -(1-exp(-y²-1/4))/2 on the ring.
    nodes, weights = np.polynomial.legendre.leggauss(order)
    low, high = 0., 0.5
    for _ in range(60):
        start = (low + high) / 2
        y = start + (nodes + 1) * (0.5 - start) / 2
        elapsed = (0.5 - start) * (weights @ (-1 / np.expm1(-y**2 - 0.25)))
        if elapsed > 1:
            low = start
        else:
            high = start
    _, p, x = trajectories()["ring"]
    x[0] = p[0]
    x[1:, 0] = start + 0.5
    return np.vstack((p, p, x))


def _coupled(intervals):
    # Explicit two-control Hamiltonian. For width 1 the only off-diagonal
    # coefficient is exp(-|q0-q1|²), and total momentum is conserved.
    state = np.vstack(trajectories()["coupled"])

    def derivative(state):
        a, b, u, v = state[:4]
        points = state[4:]
        rho = math.exp(-math.dist(a, b)**2)
        force = 2 * rho * (u @ v) * (a - b)
        first = np.exp(-np.sum((points - a)**2, axis=1))
        second = np.exp(-np.sum((points - b)**2, axis=1))
        flow = np.outer(first, u) + np.outer(second, v)
        return np.vstack((u + rho * v, v + rho * u, force, -force, flow))

    h = 1 / intervals
    result = [state]
    for _ in range(intervals):
        a = derivative(state)
        b = derivative(state + h / 2 * a)
        c = derivative(state + h / 2 * b)
        d = derivative(state + h * c)
        state = state + h / 6 * (a + 2 * b + 2 * c + d)
        result.append(state)
    return np.array(result)


@pytest.fixture(scope="module")
def references():
    ring = _ring(32)
    np.testing.assert_allclose(ring, _ring(16), atol=1e-12, rtol=0)
    coupled = _coupled(512)
    np.testing.assert_allclose(coupled[::2], _coupled(256), atol=1e-10, rtol=0)
    return {
        "ring": ring,
        "stationary": np.vstack(trajectories()["stationary"]),
        "coupled": coupled,
    }


def _error_series(name, solver, measured, references):
    expected = references[name]
    if name == "coupled":
        expected = expected[-1]
    measured = np.asarray(measured)
    assert measured.shape == (len(GRIDS), *expected.shape)
    errors = np.max(np.abs(measured - expected), axis=(1, 2))
    if name == "stationary":
        assert np.all(errors == 0)
        return
    if name == "ring":
        assert np.max(np.abs(measured[:, :3] - expected[:3])) <= 1e-12
    rate = np.log2(errors[-2] / errors[-1])
    print(name, solver, errors, "order", rate)
    assert np.all(np.diff(errors) < 0)
    if solver == "euler":
        assert 0.8 <= rate <= 1.2 and errors[-1] <= 1e-2
    else:
        assert 1.8 <= rate <= 2.2 and errors[-1] <= 1e-4


@pytest.mark.parametrize("name", list(trajectories()))
def test_stored_field_transport(name, references):
    namespace = {}
    exec(compile(SOURCE, "<heun>", "exec"), namespace)
    q, p, x = trajectories()[name]
    results = []
    for grid in GRIDS:
        if name == "coupled":
            exact = references[name][::512 // (grid - 1)]
            qt, pt = exact[:, :2], exact[:, 2:4]
        else:
            qt = np.linspace(q, q + p, grid)
            pt = np.repeat(p[None], grid, axis=0)
        exp = SimpleNamespace(
            number_of_time_points=grid, control_points_t=qt, momenta_t=pt,
            initial_template_points={"landmark_points": x}, shoot_is_modified=False,
            use_rk2_for_shoot=True, dense_mode=False,
            kernel=SimpleNamespace(convolve=lambda a, b, c: _kernel(a, b, 1.) @ c),
        )
        namespace["heun_flow"](exp)
        results.append(np.vstack((qt[-1], pt[-1], exp.template_points_t["landmark_points"][-1])))
    _error_series(name, "transport", results, references)


@pytest.mark.parametrize("solver", ["euler", "rk2"])
@pytest.mark.parametrize("name", list(trajectories()))
def test_native_shooting(name, solver, references, observed):
    _error_series(name, solver, observed[solver][name], references)


def _kernel(x, y, width):
    return np.exp(-np.sum((x[:, None] - y)**2, axis=2) / width**2)


def _flow(q, p, x, rk2):
    def equations(q, p):
        k = _kernel(q, q, 1.)
        force = 2 * np.einsum("ij,ijc->ic", k * (p @ p.T), q[:, None] - q)
        return k @ p, force

    h = 1 / (ATLAS_GRID - 1)
    for _ in range(ATLAS_GRID - 1):
        v = _kernel(x, q, 1.) @ p
        a, b = equations(q, p)
        if rk2:
            a, b = equations(q + h / 2 * a, p + h / 2 * b)
        q, p = q + h * a, p + h * b
        if rk2:
            v = (v + _kernel(x + h * v, q, 1.) @ p) / 2
        x = x + h * v
    return x


def _measure(u, v, width, kind):
    # One signed measure. No conjugates so the real formulas extend to C.
    a, b, c = np.vstack((u, v)).transpose(1, 0, 2)
    centers = (a + b + c) / 3
    normal = np.cross(b - a, c - a, axis=1) / 2
    products = normal @ normal.T
    if kind == "varifold":
        area = np.sqrt(np.diag(products))
        products = products**2 / np.outer(area, area)
    sign = np.r_[np.ones(len(u)), -np.ones(len(v))]
    return sign @ (_kernel(centers, centers, width) * products) @ sign


def _terms(kind, solver, state):
    _, template, subjects = _atlas()
    q = state["control_points"]
    attachment = energy = 0
    for p, targets in zip(state["momenta"], subjects, strict=True):
        endpoint = _flow(q, p, state["landmark_points"], solver == "rk2")
        start = 0
        for (_, width, noise), (v, f), (y, g) in zip(OBJECTS, template, targets, strict=True):
            attachment -= _measure(endpoint[start + f], y[g], width, kind) / noise**2
            start += len(v)
        energy -= np.sum(p * (_kernel(q, q, 1.) @ p))
    return np.array([attachment, energy])


@pytest.fixture(scope="module", params=[
    (kind, solver) for kind in ("current", "varifold") for solver in ("euler", "rk2")
])
def atlas(request):
    kind, solver = request.param
    state, _, _ = _atlas()
    terms = _terms(kind, solver, state)
    gradients = {}
    for key, values in state.items():
        grad = np.empty_like(values)
        for index in np.ndindex(values.shape):
            trial = values.astype(complex)
            trial[index] += 1e-20j
            grad[index] = _terms(kind, solver, {**state, key: trial}).sum().imag / 1e-20
        gradients[key] = grad
    return kind, solver, state, terms, gradients


def test_independent_complex_step_matches_real_directions(atlas):
    kind, solver, state, _, gradients = atlas
    for key, grad in gradients.items():
        direction = np.cos(np.arange(grad.size)).reshape(grad.shape) / math.sqrt(grad.size)
        slope = np.sum(grad * direction)
        for h in (2**-15, 2**-16):
            plus = _terms(kind, solver, {**state, key: state[key] + h * direction})
            minus = _terms(kind, solver, {**state, key: state[key] - h * direction})
            assert abs((plus - minus).sum() / (2 * h) - slope) <= 1e-7


def test_native_two_object_atlas_terms_and_derivatives(atlas, observed):
    kind, solver, state, terms, gradients = atlas
    for row in observed[solver][kind]:
        np.testing.assert_allclose(row["terms"], terms, atol=1e-10, rtol=0)
        errors = {"terms": float(np.max(np.abs(terms - row["terms"])))}
        assert row["gradient"].keys() == state.keys()
        for key, values in row["gradient"].items():
            np.testing.assert_allclose(values, gradients[key], atol=1e-9, rtol=0)
            errors[key] = float(np.max(np.abs(gradients[key] - values)))
        print(kind, solver, errors)
