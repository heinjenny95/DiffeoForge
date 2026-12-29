"""Run the production adapter against original synthetic controls in Python 3.8."""

import json
import runpy
import sys
from importlib.metadata import version

import numpy as np
import torch
from deformetrica.core import GpuMode, default
from deformetrica.core.model_tools.deformations.exponential import Exponential
from deformetrica.core.models.deterministic_atlas import DeterministicAtlas
from deformetrica.in_out.dataset_functions import create_dataset
from deformetrica.support.kernels.torch_kernel import TorchKernel


def endpoint(values, count, rk2):
    q, p, x = [torch.tensor(value, dtype=torch.float64) for value in values]
    exp = Exponential(
        dense_mode=False,
        kernel=TorchKernel(gpu_mode=GpuMode.NONE, kernel_width=1.0),
        number_of_time_points=count,
        initial_control_points=q,
        initial_momenta=p,
        initial_template_points={"landmark_points": x},
        use_rk2_for_shoot=rk2,
        use_rk2_for_flow=rk2,
    )
    exp.update()
    result = [
        exp.control_points_t[-1],
        exp.momenta_t[-1],
        exp.template_points_t["landmark_points"][-1],
    ]
    assert all(value.dtype == torch.float64 for value in result)
    return torch.cat(result).tolist()


def atlas(case, kind, rk2):
    template = {
        label: {
            "filename": label + ".vtk",
            "deformable_object_type": "SurfaceMesh",
            "attachment_type": kind,
            "kernel_type": "torch",
            "kernel_width": width,
            "noise_std": noise,
        }
        for label, width, noise in case["objects"]
    }
    subjects = ["a", "b"]
    dataset = create_dataset(
        template, dimension=3, subject_ids=subjects,
        dataset_filenames=[
            [{key: name + key + ".vtk" for key in template}] for name in subjects
        ],
    )
    model = DeterministicAtlas(
        template,
        number_of_subjects=len(subjects),
        dimension=3,
        gpu_mode=GpuMode.NONE,
        tensor_scalar_type=torch.DoubleTensor,
        tensor_integer_type=torch.LongTensor,
        number_of_processes=1,
        deformation_kernel_type="torch",
        deformation_kernel_width=1.0,
        number_of_time_points=case["atlas_grid"],
        use_rk2_for_shoot=rk2,
        use_rk2_for_flow=rk2,
        initial_control_points="control.txt",
        freeze_control_points=False,
        use_sobolev_gradient=False,
    )
    model.set_momenta(np.array(case["momenta"]))

    def measure():
        fit, energy, gradient = model.compute_log_likelihood(dataset, {}, {}, with_grad=True)
        assert fit.dtype == energy.dtype == np.float64
        assert all(g.dtype == np.float64 for g in gradient.values())
        return {
            "terms": [float(fit), float(energy)],
            "gradient": {key: value.tolist() for key, value in gradient.items()},
        }

    return [measure(), measure()]


if __name__ == "__main__":
    torch.set_num_threads(1)
    default.gpu_mode = GpuMode.NONE
    default.update_dtype("float64")
    runpy.run_path(sys.argv[1])
    case = json.load(sys.stdin)
    result = {"deformetrica": version("deformetrica")}
    for solver in ("euler", "rk2"):
        use_rk2 = solver == "rk2"
        result[solver] = {
            label: [endpoint(initial, count, use_rk2) for count in case["grids"]]
            for label, initial in case["trajectories"].items()
        }
        for kind in ("current", "varifold"):
            result[solver][kind] = atlas(case, kind, use_rk2)
    json.dump(result, sys.stdout, allow_nan=False)
