"""Evaluate the synthetic joint atlas from test_reference_current_gradients on CPU."""

import json
import runpy
import sys
from importlib.metadata import version

import numpy as np
import torch
from deformetrica.core import GpuMode, default
from deformetrica.core.models.deterministic_atlas import DeterministicAtlas
from deformetrica.in_out.dataset_functions import create_dataset


def regularity_gradient(exponential, state):
    q = torch.tensor(state["control_points"], requires_grad=True)
    p = torch.tensor(state["momenta"], requires_grad=True)
    exponential.set_initial_control_points(q)
    regularity = 0
    for momentum in p:
        exponential.set_initial_momenta(momentum)
        regularity = regularity - exponential.get_norm_squared()
    dq, dp = torch.autograd.grad(regularity, (q, p))
    assert dq.dtype == dp.dtype == torch.float64
    return {"control_points": dq.tolist(), "momenta": dp.tolist()}


def evaluate(case, rk2):
    template = {
        "mesh": {
            "filename": "template.vtk",
            "deformable_object_type": "SurfaceMesh",
            "attachment_type": "current",
            "kernel_type": "torch",
            "kernel_width": case["current_width"],
            "noise_std": case["noise_std"],
        }
    }
    subjects = case["subjects"]
    dataset = create_dataset(
        template,
        dimension=3,
        subject_ids=subjects,
        dataset_filenames=[[{"mesh": name + ".vtk"}] for name in subjects],
    )
    atlas = DeterministicAtlas(
        template,
        number_of_subjects=len(subjects),
        dimension=3,
        gpu_mode=GpuMode.NONE,
        tensor_scalar_type=torch.DoubleTensor,
        tensor_integer_type=torch.LongTensor,
        number_of_processes=1,
        deformation_kernel_type="torch",
        deformation_kernel_width=case["deformation_width"],
        number_of_time_points=case["grid"],
        use_rk2_for_shoot=rk2,
        use_rk2_for_flow=rk2,
        initial_control_points="control.txt",
        freeze_control_points=False,
        use_sobolev_gradient=False,
    )
    atlas.set_momenta(np.array(case["momenta"]))
    initial = atlas.get_fixed_effects()
    attachment, regularity, gradient = atlas.compute_log_likelihood(dataset, {}, {}, with_grad=True)
    assert attachment.dtype == regularity.dtype == np.float64
    assert all(value.dtype == np.float64 for value in gradient.values())

    def terms(state):
        atlas.set_fixed_effects(state)
        values = atlas.compute_log_likelihood(dataset, {}, {}, with_grad=False)
        assert all(value.dtype == np.float64 for value in values)
        return [float(value) for value in values]

    assert terms(initial) == [float(attachment), float(regularity)]
    trials = {}
    for key, direction in case["directions"].items():
        trials[key] = [
            terms({**initial, key: initial[key] + step * np.array(direction)})
            for step in case["steps"]
        ]
    return {
        "terms": [float(attachment), float(regularity)],
        "gradient": {key: value.tolist() for key, value in gradient.items()},
        "regularity_gradient": regularity_gradient(atlas.exponential, initial),
        "trials": trials,
    }


if __name__ == "__main__":
    torch.set_num_threads(1)
    default.gpu_mode = GpuMode.NONE
    default.update_dtype("float64")
    runpy.run_path(sys.argv[1])["install"]()
    data = json.load(sys.stdin)
    results = {"deformetrica": version("deformetrica")}
    for solver in ("euler", "rk2"):
        results[solver] = evaluate(data, solver == "rk2")
    # Install the flow correction only after recording both historical controls.
    runpy.run_path(sys.argv[2])["install"]()
    results["corrected_rk2"] = evaluate(data, rk2=True)
    json.dump(results, sys.stdout, allow_nan=False)
