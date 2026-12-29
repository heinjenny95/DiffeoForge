"""Synthetic, warmed production forward/backward benchmark in native Python 3.8.

Run with a private KeOps cache. No package installation, project or dataset needed.
"""
import argparse
import json
import resource
import runpy
import statistics
import time
from pathlib import Path

import numpy as np
import torch
from probe_reference_varifold import grid


def compare(cpu, quick=False):
    root = Path(__file__).resolve().parents[1] / "src/diffeoforge"
    source = runpy.run_path(str(root / "reference_production_native.py"))["SOURCE"]
    code = runpy.run_path(str(root / "reference_rk2.py"))
    env = {"PROFILE": "surface-f64-v1"}
    exec(source + code["SOURCE"] + "\ninstall()\n" + code["DOUBLE_EXPORT"], env)
    from deformetrica.core import GpuMode
    from deformetrica.support.kernels import factory
    from pykeops.common.get_options import get_tag_backend
    from pykeops.torch.generic.generic_red import GenredAutograd

    torch.set_num_threads(1)
    calls = []
    original = GenredAutograd.forward

    def observe(ctx, formula, aliases, backend, dtype, device_id, ranges, flags, *xs):
        tags = get_tag_backend(backend, xs)
        if tags not in ((1, 0, 0), (1, 1, 0)) or dtype != "float64" or ranges:
            raise RuntimeError("Expected dense CUDA binary64 reduction")
        result = original(ctx, formula, aliases, backend, dtype, device_id, ranges, flags, *xs)
        calls.append((sum(x.numel() * x.element_size() for x in xs),
                      result.numel() * result.element_size()))
        return result

    if not cpu:
        GenredAutograd.forward = staticmethod(observe)
        exec(runpy.run_path(str(root / "reference_production_keops.py"))["DENSE"], env)
    dense = env["source_product"]
    surface = env["SurfaceMesh"]
    kernel = factory("torch" if cpu else "keops", kernel_width=0.37,
                     gpu_mode=GpuMode.NONE if cpu else GpuMode.KERNEL, cuda_type="float64")
    sizes = [(12, 16, 1), (32, 96, 2)] if cpu else [
        (12, 16, 1), (32, 96, 2), (64, 96, 2), (64, 384, 2), (64, 96, 4), (128, 384, 2)
    ]
    for n, controls, subjects in sizes[:1] if quick else sizes:
        x, f = grid(n, 0)
        source = surface(x, f)
        targets = [surface(*grid(n + 1, (i + 1) * 0.01)) for i in range(subjects)]
        base = torch.from_numpy(x).requires_grad_(True)
        q = torch.from_numpy(x[np.linspace(0, len(x)-1, controls, dtype=int)]).requires_grad_(True)
        p = (0.001 * torch.sin(q.detach())).requires_grad_(True)
        for kind in ("current", "varifold"):
            distance = env["metric"](kind)
            reference = None
            for variant in (["uncached", "cached"] if cpu else ["uncached", "cached", "dense"]):
                env["source_product"] = dense if variant == "dense" else env["product"]
                times = []
                for i in range(3 if quick else 6):
                    calls.clear()
                    start = time.perf_counter()
                    loss = 0.
                    for target in targets:
                        if variant == "uncached":
                            target._df_target = None
                        points = base + kernel.convolve(base, q, p)
                        loss = loss + distance(points, source, target, kernel)
                    grad = torch.autograd.grad(loss, (base, q, p))
                    if i:
                        times.append(time.perf_counter() - start)
                    actual = (loss.detach().numpy(), *(v.detach().numpy() for v in grad))
                    if reference is None:
                        reference = actual
                    errors = [float(np.max(np.abs(a-b)) / max(1., np.max(np.abs(b))))
                              for a, b in zip(actual, reference)]  # noqa: B905 (Python 3.8)
                    if not (errors[0] <= 1e-10 and all(v <= 1e-8 for v in errors[1:])):
                        raise RuntimeError("Production accuracy bound exceeded")
                print(json.dumps(dict(kind=kind, faces=len(f), controls=controls, cohort=subjects,
                    mode=variant, median_ms=1e3*statistics.median(times), errors=errors,
                    gpu_calls=len(calls), host_bytes_in=sum(v[0] for v in calls),
                    host_bytes_out=sum(v[1] for v in calls),
                    rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    timestamp=time.time())), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    compare(args.cpu, args.quick)
