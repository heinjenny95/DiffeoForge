"""Independent references for the isolated 37-point Varifold experiment."""

import ast
import json
import os
import runpy
import subprocess
from pathlib import Path

import numpy as np
import pytest

from diffeoforge.mesh import write_vtk_polydata

PROBE = Path(__file__).resolve().parents[1] / "tools/qualify_varifold.py"
FACES = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
X = np.array([[0.08, 0.03, -0.07], [1.01, 0.13, 0.11], [-0.05, 0.91, 0.02], [0.19, 0.02, 0.93]])
Q = np.array([[0.16, 0.27, 0.03], [0.78, -0.04, 0.57]])
P = np.array(
    [[[0.13, 0.12, -0.09], [0.04, 0.07, 0.08]], [[-0.09, 0.11, 0.05], [0.12, -0.07, 0.06]]]
)
TARGETS = (X + [0.1, -0.16, 0.19], X * [0.93, 1.12, 0.84] + [-0.03, 0.18, 0.09])
KEYS = ("landmark_points", "control_points", "momenta")
WIDTH = 1.17
COUNT = 37
NATIVE = {key: os.getenv(f"DIFFEOFORGE_VARIFOLD_{key.upper()}_PYTHON") for key in ("cpu", "gpu")}


def kernel(x, y, width):
    return np.exp(-np.sum((x[:, None] - y) ** 2, axis=-1) / width**2)


def varifold(x, y, width, faces=FACES, target_faces=FACES):
    # A single signed sum of rank-one tensors. Do not square the sign.
    a, b, c = np.vstack((x[faces], y[target_faces])).transpose(1, 0, 2)
    centers = (a + b + c) / 3
    area_vectors = np.cross(b - a, c - a) / 2
    sizes = np.sqrt(np.sum(area_vectors**2, axis=1))
    tensor = area_vectors[:, :, None] * area_vectors[:, None, :] / sizes[:, None, None]
    tensor[len(faces) :] *= -1
    flat = tensor.reshape(len(tensor), 9)
    return np.sum(kernel(centers, centers, width) * (flat @ flat.T))


def flow(x, q, p, corrected):
    h = 1 / (COUNT - 1)

    def field(q, p):
        k = kernel(q, q, WIDTH)
        w = k * (p @ p.T)
        return k @ p, 2 * np.sum(w[..., None] * (q[:, None] - q), axis=1) / WIDTH**2

    def step(q, p):
        dq, dp = field(q, p)
        dq, dp = field(q + h * dq / 2, p + h * dp / 2)
        return q + h * dq, p + h * dp

    for j in range(1, COUNT):
        v = kernel(x, q, WIDTH) @ p
        q, p = step(q, p)
        if not corrected and j == COUNT - 1:
            q, p = step(q, p)
        x = x + h / 2 * (v + kernel(x + h * v, q, WIDTH) @ p)
    return x


def terms(x, q, momenta, corrected):
    # Closed form for two controls, without a kernel matrix.
    cross = np.sum(momenta[:, 0] * momenta[:, 1])
    k = np.exp(-np.sum((q[0] - q[1]) ** 2) / WIDTH**2)
    reg = -np.sum(momenta**2) - 2 * k * cross
    loss = sum(
        varifold(flow(x, q, p, corrected), y, 0.63) for p, y in zip(momenta, TARGETS, strict=True)
    )
    return np.array([-loss / 0.71**2, reg])


def derivative(corrected, block):
    # Analytic extension, with no complex conjugates in the reference.
    params = [X, Q, P]
    result = np.empty_like(params[block])
    for index in np.ndindex(result.shape):
        trial = params.copy()
        trial[block] = params[block].astype(complex)
        trial[block][index] += 1e-20j
        result[index] = terms(*trial, corrected).sum().imag / 1e-20
    return result


def test_probe_stays_separate_and_supports_reference_interpreter():
    ast.parse(PROBE.read_text(encoding="utf-8"), feature_version=(3, 8))
    scope = runpy.run_path(str(PROBE))
    assert len(set(scope["PROFILES"].values())) == 4
    with pytest.raises(ValueError):
        scope["configure"]("unknown", "gpu")


@pytest.fixture(scope="module", params=["independent"] + [k for k, v in NATIVE.items() if v])
def probe(request, tmp_path_factory):
    backend = request.param
    if backend == "independent":
        return {}
    python = NATIVE[backend]
    assert Path(python).is_absolute()
    work = tmp_path_factory.mktemp("varifold")
    for name, points in zip(("template", "first", "second"), (X, *TARGETS), strict=True):
        write_vtk_polydata(work / f"{name}.vtk", points, FACES)
    np.savetxt(work / "control.txt", Q)
    case = dict(width=WIDTH, attachment_width=0.63, noise_std=0.71, grid=COUNT, momenta=P.tolist())
    result = {}
    for arm in ("baseline", "precision", "rk2", "combined"):
        proc = subprocess.run(
            [python, "-IB", str(PROBE), arm, backend],
            cwd=work,
            input=json.dumps(case),
            capture_output=True,
            text=True,
            timeout=180,
            env={**os.environ, "CUDA_VISIBLE_DEVICES": "0" if backend == "gpu" else ""},
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        data = json.loads(proc.stdout)
        assert bool(data["cuda_calls"]) == (backend == "gpu")
        assert data["terms"] == data["repeated"]
        result[arm] = data
    assert len({data["profile"] for data in result.values()}) == 4
    return result


def test_translation_winding_and_cancellation(probe):
    x = np.eye(3)
    x[2] = 0
    z = 1e-4
    faces = np.array([[0, 1, 2]])
    expected = [-0.5 * np.expm1(-(z**2)), -z * np.exp(-(z**2))]
    y = x + [0, 0, z]
    for winding in (faces, faces[:, ::-1]):
        np.testing.assert_allclose(varifold(x, y, 1.0, faces, winding), expected[0], atol=1e-16)
    for arm, data in probe.items():
        for actual in data["triangle"]:
            if arm in ("baseline", "rk2"):
                assert actual[0] == 0 and actual[1] < 0
            else:
                np.testing.assert_allclose(actual, expected, rtol=2e-8, atol=1e-16)


def test_three_faces_and_target_self_after_width_and_coordinate_changes(probe):
    x = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.19, 0.02, 0.93]]) + [
        0.08,
        0.03,
        0.07,
    ]
    y = (x + [0.02, -0.01, 0.018]) * [1.05, 1.0, 0.98]
    moved = y.copy()
    moved[2, 0] += 0.051
    faces = FACES[:3]
    for i, (w, target) in enumerate(((0.41, y), (1.19, y), (1.19, y), (1.19, moved))):
        ref = varifold(x, target, w, faces, faces)
        dz = varifold(x + [0, 0, 1e-20j], target, w, faces, faces).imag / 1e-20
        assert ref > 0
        for arm in ("precision", "combined"):
            if probe:
                np.testing.assert_allclose(probe[arm]["cache"][i], [ref, dz], atol=1e-11, rtol=0)


@pytest.mark.parametrize("corrected", [False, True])
def test_atlas_terms_and_all_parameter_gradients(probe, corrected):
    ref = terms(X, Q, P, corrected)
    # Frozen KeOps observations also exercised when no native engine is present.
    attachment = -2.183947908259017 if corrected else -2.1839527191718062
    np.testing.assert_allclose(ref, [attachment, -0.08754580158589226], rtol=0, atol=1e-12)
    projections = (
        [-1.5356148808055603, -0.020756064633376346, -3.503879113054446]
        if corrected
        else [-1.5356020403282535, -0.02069991655200538, -3.503958575798041]
    )
    native = probe.get("combined" if corrected else "precision")
    if native:
        np.testing.assert_allclose(native["terms"], ref, rtol=0, atol=1e-10)
    rng = np.random.default_rng(20260715)
    for i, key in enumerate(KEYS):
        grad = derivative(corrected, i)
        params = [X, Q, P]
        direction = rng.normal(size=grad.shape)
        direction /= np.linalg.norm(direction)
        np.testing.assert_allclose(np.sum(grad * direction), projections[i], rtol=0, atol=1e-10)
        for h in (2**-15, 2**-16):
            plus, minus = params.copy(), params.copy()
            plus[i] = params[i] + h * direction
            minus[i] = params[i] - h * direction
            central = (terms(*plus, corrected) - terms(*minus, corrected)).sum() / (2 * h)
            np.testing.assert_allclose(central, np.sum(grad * direction), rtol=0, atol=1e-7)
        if native:
            np.testing.assert_allclose(native["gradient"][key], grad, rtol=0, atol=1e-9)
            if i == 0:
                smooth = kernel(X, X, WIDTH) @ grad
                np.testing.assert_allclose(native["smooth"], smooth, rtol=0, atol=1e-9)
