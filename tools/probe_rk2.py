"""Exercise native shooting, landmark transport and export with the CPU RK2 adapter."""

import json
import runpy
import sys
from pathlib import Path
from unittest import TestCase

import numpy as np
import torch
from deformetrica.core import GpuMode
from deformetrica.core.model_tools.deformations.exponential import Exponential
from deformetrica.core.observations.deformable_objects.deformable_multi_object import (
    DeformableMultiObject,
)
from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import SurfaceMesh
from deformetrica.support.kernels.torch_kernel import TorchKernel
from vtk import vtkPolyDataReader
from vtk.util.numpy_support import vtk_to_numpy


def solve(case, rk2):
    exp = Exponential(
        dense_mode=False,
        kernel=TorchKernel(gpu_mode=GpuMode.NONE, kernel_width=1.0),
        number_of_time_points=case["grid"],
        initial_control_points=torch.tensor(case["controls"], dtype=torch.float64),
        initial_momenta=torch.tensor(case["momenta"], dtype=torch.float64),
        initial_template_points={"landmark_points": torch.tensor(case["x"], dtype=torch.float64)},
        use_rk2_for_shoot=rk2,
        use_rk2_for_flow=rk2,
    )
    exp.update()
    return exp


def trajectory(exp):
    return torch.stack(exp.template_points_t["landmark_points"])


def check(case, historical, euler):
    exp = solve(case, True)
    actual = trajectory(exp)
    assert torch.equal(actual[:-1], trajectory(historical)[:-1])
    assert torch.equal(torch.stack(exp.control_points_t), torch.stack(historical.control_points_t))
    assert torch.equal(torch.stack(exp.momenta_t), torch.stack(historical.momenta_t))
    assert torch.equal(trajectory(solve(case, False)), trajectory(euler))
    if case["moving"]:
        assert not torch.equal(actual[-1], trajectory(historical)[-1])
    # Reuse a completed shot and then recompute from the initial parameters.
    exp.set_initial_template_points(exp.initial_template_points)
    exp.update()
    assert torch.equal(actual, trajectory(exp))
    exp.set_initial_momenta(exp.initial_momenta)
    exp.update()
    assert torch.equal(actual, trajectory(exp))
    assert torch.equal(exp.get_template_points()["landmark_points"], actual[-1])
    return exp


def main():
    torch.set_num_threads(1)
    cases = json.load(sys.stdin)
    old = [(solve(case, True), solve(case, False)) for case in cases]
    install = runpy.run_path(sys.argv[1])["install"]
    install()
    corrected = [check(case, *old[i]) for i, case in enumerate(cases)]
    mesh = SurfaceMesh(np.array(cases[-1]["x"]), np.array([[0, 1, 2]]))
    template = DeformableMultiObject([mesh])
    runpy.run_path(sys.argv[2])
    corrected[-1].write_flow(["mesh"], [".vtk"], template, template.get_data(), str(Path.cwd()))
    for i, expected in enumerate(trajectory(corrected[-1])):
        reader = vtkPolyDataReader()
        reader.SetFileName(f"mesh__tp_{i}.vtk")
        reader.Update()
        surface = reader.GetOutput()
        actual = vtk_to_numpy(surface.GetPoints().GetData())
        assert actual.dtype == np.float64 and surface.GetNumberOfPolys() == 1
        np.testing.assert_array_equal(actual, expected.numpy())
    install(require_rk2=True)
    with TestCase().assertRaisesRegex(RuntimeError, "Euler transport"):
        solve(cases[0], False)
    fresh = solve(cases[-1], True)
    assert torch.equal(trajectory(fresh), trajectory(corrected[-1]))
    json.dump([trajectory(exp).tolist() for exp in corrected], sys.stdout, allow_nan=False)


if __name__ == "__main__":
    main()
