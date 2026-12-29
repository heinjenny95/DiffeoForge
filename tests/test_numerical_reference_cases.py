"""Synthetic controls for the unmodified Deformetrica 4.3.0 CPU algorithms.

Set DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON to the absolute path of the frozen
interpreter to run the same checks against Deformetrica as well as NumPy.
"""

import ast
import json
import math
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

PROBE = Path(__file__).resolve().parents[1] / "tools/probe_numerical_reference.py"
NATIVE_PYTHON = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
TRIANGLE = [(-1 / 3, -1 / 3, 0), (2 / 3, -1 / 3, 0), (-1 / 3, 2 / 3, 0)]

# Observations on these synthetic inputs. These are legacy regression values,
# separate from the analytical targets for a corrected implementation.
FLOAT32_CURRENT = {
    0.0: 0.0,
    1.0: 0.31606027483940125,
    2**-4: 0.001949310302734375,
    2**-8: 7.62939453125e-06,
    2**-12: 2.9802322387695312e-08,
    2**-16: 0.0,
    2**-20: 0.0,
    2**-24: 0.0,
}
RK2_ENDPOINT = {
    10: 0.49991439828733175,
    20: 0.4999908910389675,
    30: 0.4999974377501583,
    61: 0.49999971065819554,
    121: 0.49999996383133194,
}


def test_cpu_probe_supports_frozen_python():
    ast.parse(PROBE.read_text(encoding="utf-8"), feature_version=(3, 8))


@pytest.fixture(
    scope="module",
    params=["independent", "native"] if NATIVE_PYTHON is not None else ["independent"],
)
def native(request, tmp_path_factory):
    if request.param == "independent":
        return None
    assert Path(NATIVE_PYTHON).is_absolute(), "Specify an absolute interpreter path"
    result = subprocess.run(
        [NATIVE_PYTHON, "-IB", str(PROBE)],
        cwd=tmp_path_factory.mktemp("numerical-reference"),
        env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "MKL_CBWR": "COMPATIBLE"},
        input=json.dumps(
            {
                "triangle": TRIANGLE,
                "shifts": list(FLOAT32_CURRENT),
                "grids": list(RK2_ENDPOINT),
            }
        ),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    observations = json.loads(result.stdout)
    assert observations["deformetrica"] == "4.3.0"
    return observations


def _current(z, dtype):
    target = np.array(TRIANGLE, dtype=dtype)
    source = target + np.array([0, 0, z], dtype=dtype)
    a, b, c = np.stack([source, target], axis=1)
    u, v = np.cross(b - a, c - a) / dtype(2)
    delta = source.mean(axis=0) - target.mean(axis=0)
    # Round the Gaussian before subtracting the cross term. Its derivative
    # with respect to a rigid translation still contributes after cancellation.
    kernel = dtype(math.exp(-float(delta @ delta)))
    cross = kernel * (u @ v)
    return u @ u + v @ v - dtype(2) * cross, dtype(4) * delta[2] * cross


@pytest.mark.parametrize("z,observed", FLOAT32_CURRENT.items())
def test_translated_triangle_current_and_derivative(native, z, observed):
    # Both area normals are (0, 0, 1/2), the Gaussian width is one.
    exact = -0.5 * math.expm1(-(z**2))
    derivative = z * math.exp(-(z**2))
    if native is None:
        single, double = _current(z, np.float32), _current(z, np.float64)
    else:
        single, double = native["current"][str(z)]
    assert abs(double[0] - exact) <= 1e-12
    assert double[0] == pytest.approx(exact, rel=1e-9, abs=0)
    assert double[1] == pytest.approx(derivative, rel=1e-12, abs=0)
    assert single[0] == pytest.approx(observed, rel=2e-7, abs=0)
    assert single[1] == pytest.approx(derivative, rel=5e-7, abs=0)
    if 0 < z <= 2**-16:
        assert single[0] == 0 < exact
        assert single[1] > 0


def _heun(grid, momentum, *, extra_final_step):
    # One control has constant momentum and q(t) = momentum * t.
    h = 1 / (grid - 1)
    x = 0.0
    for i in range(1, grid):
        start = momentum * (i - 1) * h
        end = momentum * i * h
        if extra_final_step and i == grid - 1:
            end += momentum * h
        v = momentum * math.exp(-((x - start) ** 2))
        predicted = x + h * v
        w = momentum * math.exp(-((predicted - end) ** 2))
        x += h * (v + w) / 2
    return x


@pytest.mark.parametrize("grid,observed", RK2_ENDPOINT.items())
def test_comoving_point_and_last_rk2_interval(native, grid, observed):
    h = 1 / (grid - 1)
    # A correction using q(1+h) sees a spurious separation of h/2 at t=1.
    error = h / 4 * math.expm1(-(h**2) / 4)
    assert error < -1e-12
    if native is None:
        assert _heun(grid, 0.5, extra_final_step=False) == pytest.approx(0.5, abs=1e-12)
        assert _heun(grid, 0.0, extra_final_step=True) == 0
        endpoint = _heun(grid, 0.5, extra_final_step=True)
    else:
        flow = native["flow"][str(grid)]
        for mode, speed in (("euler", 0.5), ("rk2", 0.5), ("zero", 0.0)):
            momentum = np.array([speed, 0, 0])
            expected = np.linspace(np.zeros(3), momentum, grid)
            assert flow[mode]["momentum"] == pytest.approx(np.tile(momentum, (grid, 1)), abs=1e-12)
            assert flow[mode]["control"] == pytest.approx(expected, abs=1e-12)
            if mode == "rk2":
                # Only the final sample of the transported point may diverge.
                expected[-1, 0] += error
            assert flow[mode]["point"] == pytest.approx(expected, abs=1e-12)
        endpoint = flow["rk2"]["point"][-1][0]
    assert endpoint == pytest.approx(observed, abs=1e-12)
    assert endpoint - 0.5 == pytest.approx(error, abs=1e-12)
