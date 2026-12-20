"""Offline CUDA check of the generated adaptive reductions on synthetic data.

Run with the reference Python 3.8 environment and CUDA_VISIBLE_DEVICES=0.
Uses cached KeOps kernels by default. Pass --allow-compile to compile missing
kernels in the usual KeOps cache. No project, optimizer, dispatch or output files.
--large adds a 32k-face comparison and a 150k-point Gaussian convolution.
--current additionally checks oriented surfaces, including sparse ranges.
"""

import argparse
import hashlib
import json
import logging
import runpy
import statistics
import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch


def grid(n, offset):
    """Two triangulated wavy sheets with unequal sampling and opposite winding."""
    import numpy as np

    x, y = np.mgrid[-1:1:complex(n + 1), -1:1:complex(n + 1)]
    z = 0.18 * np.sin(3 * x + offset) * np.cos(4 * y) + offset * (1 + x * x)
    points = np.column_stack((x.ravel(), y.ravel(), z.ravel()))
    a = np.arange(x.size).reshape(x.shape)[:-1, :-1].ravel()
    b = a + n + 1
    faces = np.vstack((np.column_stack((a, b, b + 1)), np.column_stack((a, b + 1, a + 1))))
    if offset:
        faces = faces[:, ::-1].copy()
    return points, faces


def run(large, allow_compile=False, current=False):
    import pykeops
    import torch
    from deformetrica.core import GpuMode, default
    from deformetrica.core.model_tools.attachments.multi_object_attachment import (
        MultiObjectAttachment,
    )
    from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import (
        SurfaceMesh,
    )
    from deformetrica.support.kernels.keops_kernel import KeopsKernel
    from pykeops.common.get_options import get_tag_backend
    from pykeops.common.keops_io import LoadKeOps
    from pykeops.torch import Genred

    logging.getLogger("deformetrica").setLevel(logging.WARNING)
    torch.set_num_threads(1)
    default.update_dtype("float64")
    module = Path(__file__).resolve().parents[1] / "src/diffeoforge/reference_varifold.py"
    code = runpy.run_path(str(module))["CURRENT_SOURCE" if current else "SOURCE"]
    hook = {}
    exec(compile(code, "fused_varifold.py", "exec"), hook)
    calls = []
    native_call = Genred.__call__

    def trace(op, *args, **kw):
        backend = get_tag_backend(kw.get("backend", "auto"), args)
        if backend not in ((1, 0, 0), (1, 1, 0)) or op.dtype != "float64":
            raise RuntimeError("Expected Float64 CUDA reduction on host tensors")
        fused = hook["FORMULA"] in op.formula or (
            current and hook["CURRENT_FORMULA"] in op.formula)
        calls.append((fused, backend[1], kw.get("ranges") is not None))
        return native_call(op, *args, **kw)

    def measure(label, evaluate, expected):
        times = []
        previous = None
        for i in range(4):  # Initial setup and target-self cache are outside timings.
            calls.clear()
            torch.cuda.synchronize()
            start = time.perf_counter()
            values = evaluate()
            torch.cuda.synchronize()
            elapsed = time.perf_counter() - start
            warmup = [(False, 0)] if not i and label != "Gaussian" else []
            observed = [(f, backend) for f, backend, _ in calls]
            if label == "tiled" and expected[0][0]:
                # A nearly cancelling component may require a dense retry.
                observed = observed[:len(warmup)] + [(f, b) for f, b, tiled in calls if tiled]
                if not all(f for f, _, _ in calls[len(warmup):]):
                    raise RuntimeError(f"Unexpected Current fallback: {calls}")
            if observed != warmup + expected:
                raise RuntimeError(f"{label} reduction path changed: {calls}")
            if any(v.dtype != torch.float64 or not torch.isfinite(v).all() for v in values):
                raise RuntimeError(f"{label} invalid output or gradient")
            data = [v.detach().numpy().tobytes() for v in values]
            if previous is not None:
                if previous != data:
                    raise RuntimeError(f"{label} is not bitwise repeatable")
                times.append(elapsed)
            previous = data
        return values, statistics.median(times)

    def mesh(n, offset):
        vertices, faces = grid(n, offset)
        surface = SurfaceMesh(vertices, faces)
        points = torch.from_numpy(vertices)
        # Native constructor defaults can capture Float32 at import time.
        surface.centers, surface.normals = surface.get_centers_and_normals(
            points, tensor_scalar_type=torch.DoubleTensor,
        )
        return surface, points

    def surface(fused, n, width, shift, weight, kind="varifold"):
        src, points = mesh(n, 0.0)
        tgt, _ = mesh(n + 1, shift)
        points.requires_grad_(True)
        kernel = KeopsKernel(GpuMode.KERNEL, kernel_width=width, cuda_type="float64")

        def attachment():
            method = (MultiObjectAttachment.varifold_distance if kind == "varifold"
                      else MultiObjectAttachment.current_distance)
            distance = method(points, src, tgt, kernel)
            gradient, = torch.autograd.grad(weight * distance, points)
            return distance.detach(), gradient

        return measure(kind, attachment, [(fused, 0)] * 2)

    def gaussian(fused, m, n):
        x, y, p, upstream = (
            torch.randn(k, 3, dtype=torch.float64, requires_grad=True) for k in (m, n, n, m)
        )
        kernel = KeopsKernel(GpuMode.KERNEL, kernel_width=0.382, cuda_type="float64")

        def flow():
            value = kernel.convolve(x, y, p)
            return (value.detach(), *torch.autograd.grad(value, (x, y, p), upstream))

        return measure("Gaussian", flow, [(False, int(fused))])

    def arm(fused):
        torch.manual_seed(326)
        results = {
            "varifold_98": surface(fused, 7, 0.35, 0.12, 1.0),
            "varifold_1922": surface(fused, 31, 0.09, 0.003, -3.25),
            "gaussian_16384x270": gaussian(fused, 16384, 270),
        }
        if current:
            results["current_98"] = surface(fused, 7, .35, .12, 1., "current")
            results["current_8192"] = surface(fused, 64, .04, .002, -3.25, "tiled")
        if large:
            results["varifold_32768"] = surface(fused, 128, 0.19, 0.05, -2.0)
            results["gaussian_150000x615"] = gaussian(fused, 150000, 615)
            if current and torch.cuda.get_device_properties(0).total_memory >= 8 * 1024**3:
                results["gaussian_450000x1700"] = gaussian(fused, 450000, 1700)
        return results

    cache_guard = nullcontext() if allow_compile else patch.object(
        LoadKeOps, "_safe_compile",
        side_effect=RuntimeError("Missing KeOps kernel. Use --allow-compile to fill the cache."),
    )
    with patch.object(Genred, "__call__", trace), cache_guard:
        native = arm(False)
        hook["patch"]()
        candidate = arm(True)

    report = {}
    for label, (reference, baseline) in native.items():
        actual, elapsed = candidate[label]
        errors = []
        for index, result in enumerate(actual):
            expected = reference[index]
            scale = expected.norm().item()
            if not scale or (expected * result).sum().item() <= 0:
                raise RuntimeError(f"{label} zero or reversed output/gradient {index}")
            errors.append((expected - result).norm().item() / scale)
            same = expected.numpy().tobytes() == result.numpy().tobytes()
            if label.startswith("gaussian") and not same:
                raise RuntimeError(f"{label} non-identical output/gradient {index}")
        if max(errors) > 1e-10:
            raise RuntimeError(f"{label} relative L2 errors {errors}")
        report[label] = dict(native_s=baseline, candidate_s=elapsed, relative_l2=errors)
    return dict(profile=hook["PROFILE"], source_sha256=hashlib.sha256(code).hexdigest(),
                gpu=torch.cuda.get_device_name(0), torch=torch.__version__,
                keops=pykeops.__version__, median_repeats=3, results=report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", action="store_true")
    parser.add_argument("--large", action="store_true")
    parser.add_argument("--allow-compile", action="store_true")
    print(json.dumps(run(**vars(parser.parse_args())), indent=2, allow_nan=False))
