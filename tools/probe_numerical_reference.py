"""CPU measurements for tests/test_numerical_reference_cases.py in frozen Python 3.8."""

import json
import sys
from importlib.metadata import version

import numpy as np
import torch
from deformetrica.core import GpuMode
from deformetrica.core.model_tools.attachments.multi_object_attachment import MultiObjectAttachment
from deformetrica.core.model_tools.deformations.exponential import Exponential
from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import SurfaceMesh
from deformetrica.support.kernels.torch_kernel import TorchKernel


def current(vertices, z, dtype):
    triangles = np.array([[0, 1, 2]], dtype=np.int64)
    source = SurfaceMesh(vertices.copy(), triangles)
    target = SurfaceMesh(vertices.copy(), triangles)
    # Isolate cancellation in the scalar products from the constructor's
    # float32 geometry cache. Rebuild the target in the requested precision.
    target.set_points(vertices.copy())
    shift = torch.tensor(z, dtype=dtype, requires_grad=True)
    points = torch.tensor(vertices, dtype=dtype) + shift * torch.tensor([0, 0, 1], dtype=dtype)
    kernel = TorchKernel(gpu_mode=GpuMode.NONE, kernel_width=1.0)
    distance = MultiObjectAttachment.current_distance(points, source, target, kernel)
    (derivative,) = torch.autograd.grad(distance, shift)
    return distance.item(), derivative.item()


def flow(grid, momentum, rk2):
    origin = torch.zeros((1, 3), dtype=torch.float64)
    model = Exponential(
        dense_mode=False,
        kernel=TorchKernel(gpu_mode=GpuMode.NONE, kernel_width=1.0),
        number_of_time_points=grid,
        initial_control_points=origin,
        initial_momenta=torch.tensor([[momentum, 0, 0]], dtype=torch.float64),
        initial_template_points={"landmark_points": origin.clone()},
        use_rk2_for_shoot=rk2,
        use_rk2_for_flow=rk2,
    )
    model.update()
    return {
        "control": torch.cat(model.control_points_t).tolist(),
        "momentum": torch.cat(model.momenta_t).tolist(),
        "point": torch.cat(model.template_points_t["landmark_points"]).tolist(),
    }


def main():
    torch.set_num_threads(1)
    cases = json.load(sys.stdin)
    vertices = np.array(cases["triangle"], dtype=np.float64)
    observations = {
        "deformetrica": version("deformetrica"),
        "current": {
            str(z): [current(vertices, z, dtype) for dtype in (torch.float32, torch.float64)]
            for z in cases["shifts"]
        },
        "flow": {
            str(grid): {
                "euler": flow(grid, 0.5, False),
                "rk2": flow(grid, 0.5, True),
                "zero": flow(grid, 0.0, True),
            }
            for grid in cases["grids"]
        },
    }
    json.dump(observations, sys.stdout, allow_nan=False)


if __name__ == "__main__":
    main()
