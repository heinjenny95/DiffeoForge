"""Unsmoothed gradients of a two-subject Float64 Current atlas on CPU."""

import ast
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from diffeoforge.mesh import write_vtk_polydata

PROBE = Path(__file__).resolve().parents[1] / "tools/probe_current_gradients.py"
NATIVE_PYTHON = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
GRID = 10
DEFORMATION_WIDTH = 1.17
CURRENT_WIDTH = 0.63
NOISE_STD = 0.71
STEP = 2**-15
STEPS = (STEP, -STEP, STEP / 2, -STEP / 2)

# The two subjects share the template and controls, but have distinct momenta.
# Non-binary coordinates make pre-rounding to Float32 observable.
FACES = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
TEMPLATE = np.array(
    [[0.08, 0.03, -0.07], [1.01, 0.13, 0.11], [-0.05, 0.91, 0.02], [0.19, 0.02, 0.93]]
)
TARGETS = (
    TEMPLATE + [0.1, -0.16, 0.19],
    TEMPLATE * [0.93, 1.12, 0.84] + [-0.03, 0.18, 0.09],
)
CONTROL = np.array([[0.16, 0.27, 0.03], [0.78, -0.04, 0.57]])
MOMENTA = np.array(
    [[[0.13, 0.12, -0.09], [0.04, 0.07, 0.08]], [[-0.09, 0.11, 0.05], [0.12, -0.07, 0.06]]]
)
PARAMETERS = {"landmark_points": TEMPLATE, "control_points": CONTROL, "momenta": MOMENTA}
DIRECTIONS = {
    "landmark_points": np.array([[1, 0, -2], [3, 1, 0], [1, -2, 2], [0, 2, 1]]) / 6,
    "control_points": np.array([[1, 2, -1], [2, -3, 1]]) / 5,
    "momenta": np.array([[[1, 1, 2], [0, -2, 1]], [[-3, 1, 0], [2, 1, 3]]]) / 6,
}
# Preserve the Float64 CPU observations for runs without Torch. "rk2" keeps the
# historical final interval while "corrected_rk2" uses its actual endpoint.
DIRECTIONAL_DERIVATIVES = {
    "landmark_points": {
        "euler": -0.3143183194323747,
        "rk2": -0.3151552674248061,
        "corrected_rk2": -0.3149205991567894,
    },
    "control_points": {
        "euler": -0.025453439638318042,
        "rk2": -0.025138501435254947,
        "corrected_rk2": -0.025252391232536957,
    },
    "momenta": {
        "euler": 0.4824644794826124,
        "rk2": 0.4812976258409539,
        "corrected_rk2": 0.48151506765397334,
    },
}


def _kernel(x, y, width):
    # Avoid conjugation so that the real squared norm extends analytically
    # for complex-step differentiation.
    return np.exp(-np.sum((x[:, None] - y) ** 2, axis=-1) / width**2)


def _field(q, p):
    kernel = _kernel(q, q, DEFORMATION_WIDTH)
    weights = 2 * kernel * (p @ p.T) / DEFORMATION_WIDTH**2
    return kernel @ p, np.sum(weights[..., None] * (q[:, None] - q), axis=1)


def _shoot(q, p, dt, rk2):
    dq, dp = _field(q, p)
    if rk2:
        dq, dp = _field(q + dt * dq / 2, p + dt * dp / 2)
    return q + dt * dq, p + dt * dp


def _flow(x, q, p, solver):
    dt = 1 / (GRID - 1)
    rk2 = solver in ("rk2", "corrected_rk2")
    for i in range(1, GRID):
        velocity = _kernel(x, q, DEFORMATION_WIDTH) @ p
        q, p = _shoot(q, p, dt, rk2)
        if rk2:
            # Only historical 4.3.0 samples the last field at t = 1 + dt.
            if solver == "rk2" and i == GRID - 1:
                q, p = _shoot(q, p, dt, rk2)
            predicted = x + dt * velocity
            velocity = (velocity + _kernel(predicted, q, DEFORMATION_WIDTH) @ p) / 2
        x = x + dt * velocity
    return x


def _current(source, target):
    # A single signed surface gives the full quadratic form, including both
    # cross terms, independently of the backend's cached scalar products.
    a, b, c = np.concatenate((source[FACES], target[FACES[:, ::-1]])).transpose(1, 0, 2)
    centers = (a + b + c) / 3
    normals = np.cross(b - a, c - a) / 2
    return np.sum(_kernel(centers, centers, CURRENT_WIDTH) * (normals @ normals.T))


def _terms(solver, landmark_points, control_points, momenta):
    attachment = regularity = 0
    for p, target in zip(momenta, TARGETS, strict=True):
        end = _flow(landmark_points, control_points, p, solver)
        attachment -= _current(end, target) / NOISE_STD**2
        regularity -= np.sum(p * (_kernel(control_points, control_points, DEFORMATION_WIDTH) @ p))
    return np.array([attachment, regularity])


def _two_control_regularity():
    # Each subject contributes -(a.a + b.b + 2 k a.b), for momenta a and b.
    delta = CONTROL[0] - CONTROL[1]
    k = np.exp(-(delta @ delta) / DEFORMATION_WIDTH**2)
    cross = np.sum(MOMENTA[:, 0] * MOMENTA[:, 1])
    value = -np.sum(MOMENTA**2) - 2 * k * cross
    dq = 4 * k * cross * delta / DEFORMATION_WIDTH**2
    return value, {
        "landmark_points": np.zeros_like(TEMPLATE),
        "control_points": np.stack([dq, -dq]),
        "momenta": -2 * (MOMENTA + k * MOMENTA[:, ::-1]),
    }


def _term_gradients(solver, name):
    # Complex steps avoid subtracting two nearly equal objective values.
    result = np.empty((2, *PARAMETERS[name].shape))
    for index in np.ndindex(PARAMETERS[name].shape):
        perturbed = PARAMETERS[name].astype(complex)
        perturbed[index] += 1e-20j
        result[:, *index] = _terms(solver, **{**PARAMETERS, name: perturbed}).imag / 1e-20
    return result


def test_gradient_probe_supports_frozen_python():
    ast.parse(PROBE.read_text(encoding="utf-8"), feature_version=(3, 8))


@pytest.fixture(
    scope="module",
    params=["independent", "native"] if NATIVE_PYTHON is not None else ["independent"],
)
def native(request, tmp_path_factory):
    if request.param == "independent":
        return None
    from diffeoforge.reference_current_precision import SOURCE
    from diffeoforge.reference_rk2 import SOURCE as RK2_SOURCE

    assert Path(NATIVE_PYTHON).is_absolute(), "Specify an absolute interpreter path"
    work = tmp_path_factory.mktemp("current-gradients")
    adapter = work / "adapter.py"
    adapter.write_text(SOURCE, encoding="utf-8")
    rk2_adapter = work / "rk2.py"
    rk2_adapter.write_text(RK2_SOURCE, encoding="utf-8")
    write_vtk_polydata(work / "template.vtk", TEMPLATE, FACES)
    subjects = ["first", "second"]
    for name, points in zip(subjects, TARGETS, strict=True):
        write_vtk_polydata(work / f"{name}.vtk", points, FACES)
    np.savetxt(work / "control.txt", CONTROL)
    case = {
        "subjects": subjects,
        "momenta": MOMENTA.tolist(),
        "grid": GRID,
        "current_width": CURRENT_WIDTH,
        "deformation_width": DEFORMATION_WIDTH,
        "noise_std": NOISE_STD,
        "directions": {key: value.tolist() for key, value in DIRECTIONS.items()},
        "steps": STEPS,
    }
    result = subprocess.run(
        [NATIVE_PYTHON, "-IB", str(PROBE), str(adapter), str(rk2_adapter)],
        cwd=work,
        env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "MKL_CBWR": "COMPATIBLE"},
        input=json.dumps(case),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    observations = json.loads(result.stdout)
    assert observations["deformetrica"] == "4.3.0"
    return observations


@pytest.mark.parametrize("solver", ["euler", "rk2", "corrected_rk2"])
@pytest.mark.parametrize("name", DIRECTIONS)
def test_unsmoothed_atlas_gradient_and_regularity(native, solver, name):
    direction = DIRECTIONS[name]
    value, exact = _two_control_regularity()
    attachment_grad, regularity_grad = _term_gradients(solver, name)
    terms = _terms(solver, **PARAMETERS)
    assert terms[1] == pytest.approx(value, abs=1e-14)
    np.testing.assert_allclose(regularity_grad, exact[name], rtol=0, atol=1e-14)
    if native is None:
        gradient = attachment_grad + regularity_grad
        samples = np.array(
            [
                _terms(solver, **{**PARAMETERS, name: PARAMETERS[name] + h * direction})
                for h in STEPS
            ]
        )
    else:
        measured = native[solver]
        np.testing.assert_allclose(measured["terms"], terms, rtol=0, atol=1e-12)
        if name != "landmark_points":
            np.testing.assert_allclose(
                measured["regularity_gradient"][name], exact[name], rtol=0, atol=1e-14
            )
        gradient = np.array(measured["gradient"][name])
        np.testing.assert_allclose(gradient, attachment_grad + exact[name], rtol=0, atol=1e-12)
        samples = np.array(measured["trials"][name])
    assert np.isfinite(gradient).all() and np.isfinite(samples).all()
    derivative = np.sum(gradient * direction)
    attachment = np.sum(attachment_grad * direction)
    regularity = np.sum(exact[name] * direction)
    assert derivative == pytest.approx(DIRECTIONAL_DERIVATIVES[name][solver], abs=1e-12)
    coarse = (samples[0] - samples[1]) / (2 * STEP)
    fine = (samples[2] - samples[3]) / STEP
    for difference in (coarse, fine):
        assert difference[0] == pytest.approx(attachment, abs=1e-9)
        assert difference[1] == pytest.approx(regularity, abs=1e-10)
        assert difference.sum() * derivative > 0
        assert difference.sum() == pytest.approx(derivative, abs=1e-9)
    np.testing.assert_allclose(coarse, fine, rtol=0, atol=1e-9)
