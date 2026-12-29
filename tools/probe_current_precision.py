"""Run the opt-in Current adapter in an isolated, pinned Deformetrica process."""

import math
import runpy
import sys
from types import SimpleNamespace
from unittest import TestCase

import numpy as np
import torch
from deformetrica.core import GpuMode
from deformetrica.core.estimators.gradient_ascent import GradientAscent
from deformetrica.core.model_tools.attachments.multi_object_attachment import MultiObjectAttachment
from deformetrica.core.model_tools.deformations.exponential import Exponential
from deformetrica.core.models.deterministic_atlas import DeterministicAtlas
from deformetrica.core.observations.deformable_objects.deformable_multi_object import (
    DeformableMultiObject,
)
from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import SurfaceMesh
from deformetrica.support.kernels.torch_kernel import TorchKernel

XYZ = np.array([[-1 / 3, -1 / 3, 0], [2 / 3, -1 / 3, 0], [-1 / 3, 2 / 3, 0]])
FACE = np.array([[0, 1, 2]])


def kernel(width):
    return TorchKernel(gpu_mode=GpuMode.NONE, kernel_width=width)


def translations():
    target = SurfaceMesh(XYZ.copy(), FACE)
    for z in [0.0] + [2.0**-k for k in range(0, 25, 4)]:
        source = SurfaceMesh(XYZ + [0, 0, z], FACE)
        points = torch.tensor(source.points, requires_grad=True)
        value = MultiObjectAttachment.current_distance(points, source, target, kernel(1.0))
        (grad,) = torch.autograd.grad(value, points)
        assert value.dtype == grad.dtype == torch.float64 and torch.isfinite(grad).all()
        expected = -0.5 * math.expm1(-(z**2))
        assert math.isclose(value.item(), expected, rel_tol=1e-9)
        assert math.isclose(grad[:, 2].sum().item(), z * math.exp(-(z**2)), rel_tol=1e-12)
        if z == 0:
            assert grad.abs().max().item() <= 1e-12
        rev = MultiObjectAttachment.current_distance(
            torch.tensor(target.points), target, source, kernel(1.0)
        )
        assert rev.item() == value.item()


def cache_and_orientation():
    xyz = np.vstack((XYZ, [0.137, -0.87, 0.9123456789]))
    triangles = np.array([[0, 1, 2], [0, 3, 1], [1, 3, 2]])
    a, b, c = xyz[triangles].transpose(1, 0, 2)
    normals = np.cross(b - a, c - a) / 2
    for first in (torch.FloatTensor, torch.DoubleTensor):
        target = SurfaceMesh(xyz.copy(), triangles.copy())
        assert target.normals.dtype == target.centers.dtype == torch.float64
        second = torch.FloatTensor if first is torch.DoubleTensor else torch.DoubleTensor
        for dtype in (first, second):
            _, view = target.get_centers_and_normals(tensor_scalar_type=dtype)
            assert view.type() == dtype().type()
            np.testing.assert_array_equal(view.numpy(), normals.astype(view.numpy().dtype))
        # Poison both native caches. Deliberately never call set_points.
        target.norm = torch.tensor(123.0)
        target.centers.fill_(37)
        target.normals.zero_()
        source = SurfaceMesh(xyz, triangles[::-1].copy())
        points = torch.tensor(xyz, requires_grad=True)
        same = MultiObjectAttachment.current_distance(points, source, target, kernel(0.7))
        (grad,) = torch.autograd.grad(same, points)
        assert abs(same.item()) <= 1e-12 and grad.abs().max().item() <= 1e-12
        target.connectivity[:] = triangles[:, ::-1]
        centers = (a + b + c) / 3
        for width in (0.7, 1.21, 0.7):
            squared = ((centers[:, None] - centers) ** 2).sum(axis=-1)
            expected = 4 * (np.exp(-squared / width**2) * (normals @ normals.T)).sum()
            value = MultiObjectAttachment.current_distance(points, source, target, kernel(width))
            assert abs(value.item() - expected) <= 1e-12
        target.points[3, 0] += 0.2
        moved = MultiObjectAttachment.current_distance(points, source, target, kernel(width))
        assert abs(moved.item() - value.item()) > 1e-4
        fresh = SurfaceMesh(target.points.copy(), target.connectivity.copy())
        check = MultiObjectAttachment.current_distance(points, source, fresh, kernel(width))
        assert moved.item() == check.item()


def weights_and_guards():
    source = SurfaceMesh(XYZ.copy(), FACE)
    base = DeformableMultiObject([source, source])
    moved = DeformableMultiObject([SurfaceMesh(XYZ + [0, 0, z], FACE) for z in (0.25, 0.125)])
    points = torch.tensor(np.vstack((XYZ, XYZ)), requires_grad=True)
    data = {"landmark_points": points}
    metric = MultiObjectAttachment(["current", "current"], [kernel(1.0), kernel(0.5)])
    values = metric.compute_distances(data, base, moved)
    assert values.dtype == torch.float64
    exact = -0.5 * math.expm1(-(0.25**2))
    np.testing.assert_allclose(values.detach().numpy(), [exact, exact], rtol=0, atol=1e-14)
    weights = [0.034567891, 0.123456789]
    total = metric.compute_weighted_distance(data, base, moved, weights)
    assert abs(total.item() - sum(exact / w for w in weights)) <= 1e-14
    (grad,) = torch.autograd.grad(total, points)
    assert grad.dtype == torch.float64 and (grad[:, 2] < 0).all()
    for bad in ([1], [0, 1], [float("inf"), 1]):
        with TestCase().assertRaises(RuntimeError):
            metric.compute_weighted_distance(data, base, moved, bad)
    for invalid in (points.float(), points * float("nan")):
        with TestCase().assertRaisesRegex(RuntimeError, "CPU Float64"):
            metric.compute_weighted_distance({"landmark_points": invalid}, base, moved, weights)


def gradient_guards():
    points = torch.tensor(XYZ, requires_grad=True)
    controls = points.detach().clone().requires_grad_()
    momenta = torch.zeros_like(controls, requires_grad=True)
    state = SimpleNamespace(
        initial_control_points=controls, initial_momenta=momenta.float(), kernel=kernel(0.7)
    )
    with TestCase().assertRaisesRegex(RuntimeError, "initial momenta"):
        Exponential.get_norm_squared(state)
    state.initial_momenta = momenta
    regularity = -Exponential.get_norm_squared(state)
    surface = {"landmark_points": points}
    # A finite objective can still have an infinite derivative at zero.
    attachment = -torch.sqrt(points[0, 2])
    with TestCase().assertRaisesRegex(RuntimeError, "raw gradient landmark_points"):
        DeterministicAtlas._compute_gradients(
            attachment,
            regularity,
            surface,
            False,
            surface,
            False,
            controls,
            False,
            momenta,
            False,
            None,
            with_grad=True,
        )


def decisions(values):
    # Feed exact objectives to the original optimizer. Gradient evaluations
    # repeat the accepted objective. Only trial evaluations consume a new one.
    trials = iter(values)

    class Sequence(GradientAscent):
        def _get_parameters(self):
            return {"x": np.array([0.0])}

        def _set_parameters(self, parameters):
            pass

        def _evaluate_model_fit(self, parameters, with_grad=False):
            if with_grad:
                return self.value, np.float64(0), {"x": np.array([1.0])}
            self.value = np.float64(next(trials))
            return self.value, np.float64(0)

    fit = Sequence(
        object(),
        None,
        optimization_method_type="GradientAscent",
        max_iterations=100,
        convergence_tolerance=1e-4,
        max_line_search_iterations=10,
        initial_step_size=1.0,
        print_every_n_iters=101,
        save_every_n_iters=101,
        load_state_file=False,
    )
    fit.value = np.float64(next(trials))
    fit.update()
    return fit.current_iteration, fit.current_log_likelihood


def stopping():
    dx = 2.0**-40
    assert decisions([-1.0, -1.0 + dx] + [-1.0] * 10) == (2, -1.0 + dx)
    assert decisions([-1.0] * 11) == (1, -1.0)
    # Strict inequality. At 1 == 0.0001 * 10000 the next step must run.
    assert decisions([-10001, -2, -1, -0.5]) == (3, -0.5)
    assert decisions([-10001, -1.5, -1]) == (2, -1)
    assert decisions(range(-100, 1)) == (100, 0)


if __name__ == "__main__":
    torch.set_num_threads(1)
    runpy.run_path(sys.argv[1])["install"]()
    translations()
    cache_and_orientation()
    weights_and_guards()
    gradient_guards()
    stopping()
