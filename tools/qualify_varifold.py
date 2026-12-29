"""Isolated atlas validation only. Run once in a fresh 4.3.0 process per arm.

No association with a project, production dispatch, restart or adaptive fits.
The control arms keep the native arithmetic, including its limitations.
"""

import runpy
from importlib.metadata import version
from pathlib import Path

PROFILES = {
    "baseline": "varifold-native-v1",
    "precision": "varifold-double-v1",
    "rk2": "varifold-endpoint-v1",
    "combined": "varifold-double-endpoint-v1",
}
SOURCE = Path(__file__).resolve().parents[1] / "src/diffeoforge"


def _validated_faces(centers, normals):
    import torch

    if any(
        t.device.type != "cpu" or t.dtype != torch.float64 or not torch.isfinite(t).all()
        for t in (centers, normals)
    ):
        raise ValueError("Expected finite Float64 host geometry")
    area = torch.norm(normals, dim=1)
    if not len(area) or not torch.isfinite(area).all() or (area <= 0).any():
        raise ValueError("Varifold requires positive finite triangle areas")
    return centers, normals / area[:, None], area


def _product(kernel, src, dst):
    import torch

    x, u, a = src
    y, v, b = dst
    field = kernel.convolve((x, u), (y, v), b[:, None], mode="varifold")
    return torch.dot(a, field.reshape(-1))


def _varifold(points, source, target, kernel):
    import torch

    if points.dtype != torch.float64 or points.device.type != "cpu":
        raise TypeError("Expected Float64 host coordinates")
    src = _validated_faces(*source.get_centers_and_normals(points))
    dst = _validated_faces(*target.get_centers_and_normals())
    if any(t.requires_grad for t in dst):
        raise ValueError("Expected a fixed target")
    # Keep only the most recent target self product. Compare all inputs by
    # value, even if the native surface has been modified in place.
    saved = getattr(target, "_validation_self", None)
    if (
        saved is None
        or saved[0] is not kernel
        or saved[1] != kernel.kernel_width
        or not all(torch.equal(t, saved[2][i]) for i, t in enumerate(dst))
    ):
        saved = (
            kernel,
            kernel.kernel_width,
            tuple(t.clone() for t in dst),
            _product(kernel, dst, dst),
        )
        target._validation_self = saved
    distance = _product(kernel, src, src) + saved[3] - 2 * _product(kernel, src, dst)
    if not torch.isfinite(distance):
        raise ArithmeticError("Non-finite Varifold residual")
    return distance


def _load(module, key="SOURCE"):
    source = runpy.run_path(str(SOURCE / (module + ".py")))[key]
    scope = {}
    exec(compile(source, module + ".py", "exec"), scope)
    return scope


def configure(arm, backend):
    """Apply a process-local arithmetic profile before creating any surfaces."""
    if arm not in PROFILES or backend not in ("cpu", "gpu"):
        raise ValueError("Unknown validation configuration")
    if version("deformetrica") != "4.3.0" or version("torch").split("+")[0] != "1.6.0":
        raise RuntimeError("Unexpected validation engine")
    from deformetrica.core import GpuMode, default
    from deformetrica.core.model_tools.attachments.multi_object_attachment import (
        MultiObjectAttachment,
    )

    double = arm in ("precision", "combined")
    if (
        default.dtype != ("float64" if double else "float32")
        or default.gpu_mode != (GpuMode.KERNEL if backend == "gpu" else GpuMode.NONE)
        or hasattr(MultiObjectAttachment, "_validation_profile")
    ):
        raise RuntimeError("Expected a fresh process with matching precision and device")
    if backend == "gpu" and version("pykeops") != "1.4.1":
        raise RuntimeError("Unexpected KeOps version")
    MultiObjectAttachment._validation_profile = PROFILES[arm]
    if double:
        # Reuse the pinned geometry, variance, regularity and gradient guards.
        _load("reference_current_precision")["install"]()
        MultiObjectAttachment.varifold_distance = staticmethod(_varifold)
        _load("reference_rk2", "DOUBLE_EXPORT")
    if arm in ("rk2", "combined"):
        _load("reference_rk2")["install"](require_rk2=True)
    return PROFILES[arm]


def probe(arm, backend, case):
    import numpy as np
    import torch
    from deformetrica.core import GpuMode, default
    from deformetrica.core.model_tools.attachments.multi_object_attachment import (
        MultiObjectAttachment,
    )
    from deformetrica.core.models.deterministic_atlas import DeterministicAtlas
    from deformetrica.core.observations.deformable_objects.landmarks.surface_mesh import (
        SurfaceMesh,
    )
    from deformetrica.in_out.dataset_functions import create_dataset
    from deformetrica.support.kernels import factory

    torch.set_num_threads(1)
    mode = GpuMode.KERNEL if backend == "gpu" else GpuMode.NONE
    kind = "keops" if backend == "gpu" else "torch"
    dtype = "float64" if arm in ("precision", "combined") else "float32"
    default.update_dtype(dtype)
    default.gpu_mode = mode
    profile = configure(arm, backend)
    calls = []
    if backend == "gpu":
        from pykeops.common.get_options import get_tag_backend
        from pykeops.torch import Genred

        native = Genred.__call__

        def checked(op, *args, **kwargs):
            tag = get_tag_backend(kwargs.get("backend", "auto"), args)
            if (
                tag not in ((1, 0, 0), (1, 1, 0))
                or op.dtype != dtype
                or any(t.dtype != getattr(torch, dtype) for t in args)
            ):
                raise RuntimeError("Unexpected precision or backend")
            calls.append(tag)
            return native(op, *args, **kwargs)

        Genred.__call__ = checked

    template = {
        "mesh": dict(
            filename="template.vtk",
            deformable_object_type="SurfaceMesh",
            attachment_type="varifold",
            kernel_type=kind,
            kernel_width=case["attachment_width"],
            noise_std=case["noise_std"],
        )
    }
    subjects = ["first", "second"]
    dataset = create_dataset(
        template,
        dimension=3,
        subject_ids=subjects,
        dataset_filenames=[[{"mesh": name + ".vtk"}] for name in subjects],
    )
    atlas = DeterministicAtlas(
        template,
        number_of_subjects=2,
        dimension=3,
        gpu_mode=mode,
        tensor_scalar_type=default.tensor_scalar_type,
        tensor_integer_type=default.tensor_integer_type,
        number_of_processes=1,
        deformation_kernel_type=kind,
        deformation_kernel_width=case["width"],
        number_of_time_points=case["grid"],
        use_rk2_for_shoot=True,
        use_rk2_for_flow=True,
        initial_control_points="control.txt",
        freeze_control_points=False,
        use_sobolev_gradient=False,
    )
    atlas.sobolev_kernel = None
    atlas.set_momenta(np.array(case["momenta"]))
    a, r, gradient = atlas.compute_log_likelihood(dataset, {}, {}, with_grad=True)
    again = atlas.compute_log_likelihood(dataset, {}, {}, with_grad=False)
    if backend == "gpu" and not calls:
        raise RuntimeError("Expected KeOps CUDA reductions")
    atlas.use_sobolev_gradient = True
    atlas.sobolev_kernel = factory(kind, kernel_width=case["width"])
    _, _, smooth = atlas.compute_log_likelihood(dataset, {}, {}, with_grad=True)

    def evaluate(x, faces, target, width):
        points = torch.tensor(x, dtype=getattr(torch, dtype), requires_grad=True)
        dist = MultiObjectAttachment.varifold_distance(
            points,
            SurfaceMesh(x, faces),
            target,
            factory(kind, kernel_width=width),
        )
        (grad,) = torch.autograd.grad(dist, points)
        return dist.item(), grad[:, 2].sum().item()

    x = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    faces = np.array([[0, 1, 2]])
    triangle = [
        evaluate(x, faces, SurfaceMesh(x + [0, 0, 1e-4], winding), 1.0)
        for winding in (faces, faces[:, ::-1].copy())
    ]
    x = np.vstack([x, [0.19, 0.02, 0.93]]) + [0.08, 0.03, 0.07]
    faces = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2]])
    y = (x + [0.02, -0.01, 0.018]) * [1.05, 1.0, 0.98]
    target = SurfaceMesh(y, faces)
    cache = [evaluate(x, faces, target, w) for w in (0.41, 1.19, 1.19)]
    target.points[2, 0] += 0.051
    cache.append(evaluate(x, faces, target, 1.19))
    if arm in ("precision", "combined"):
        invalid = x.copy()
        invalid[0] = invalid[1]
        try:
            evaluate(invalid, faces, target, 1.19)
        except ValueError as exc:
            if "areas" not in str(exc):
                raise
        else:
            raise RuntimeError("Zero-area face was accepted")
    try:
        configure(arm, backend)
    except RuntimeError as exc:
        if "fresh process" not in str(exc):
            raise
    else:
        raise RuntimeError("Validation profiles cannot be stacked")
    return dict(
        profile=profile,
        cuda_calls=len(calls),
        terms=[float(a), float(r)],
        repeated=[float(t) for t in again],
        triangle=triangle,
        cache=cache,
        gradient={k: v.tolist() for k, v in gradient.items()},
        smooth=smooth["landmark_points"].tolist(),
    )


if __name__ == "__main__":
    import json
    import sys

    print(json.dumps(probe(sys.argv[1], sys.argv[2], json.load(sys.stdin)), allow_nan=False))
