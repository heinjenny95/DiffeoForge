"""Prime the managed KeOps cache with small synthetic 3D reductions at setup."""

import os
import signal
import subprocess
import sys
from pathlib import Path

CPU = Path("/opt/diffeoforge/reference")
GPU = Path("/home/df/df-gpu-r4")

# Keep these exact spellings in sync with reference_production_keops.DENSE.
# The desktop package is not installed yet. KeOps keys the cache by expression.
FORMULA = ('Concat(Exp(-(WeightedSqDist(G,X,Y)))*Square((Nx|Ny))*P,'
           'Concat((Exp(-(WeightedSqDist(G,X,Y)))*Square((Nx|Ny))*P)*(X-Y),'
           '(Exp(-(WeightedSqDist(G,X,Y)))*(Nx|Ny)*P)*Ny))')
ALIASES = ['G=Pm(1)', 'X=Vi(3)', 'Y=Vj(3)', 'Nx=Vi(3)', 'Ny=Vj(3)', 'P=Vj(1)']
CURRENT_FORMULA = ('Concat(Exp(-G*SqDist(X,Y))*Ny,'
                   '(Exp(-G*SqDist(X,Y))*(Nx|Ny))*(X-Y))')
CURRENT_ALIASES = ['G=Pm(1)', 'X=Vi(3)', 'Y=Vj(3)', 'Nx=Vi(3)', 'Ny=Vj(3)']


def prime(gpu):
    import pykeops.torch
    import torch
    from deformetrica.core import GpuMode, default
    from deformetrica.support.kernels.keops_kernel import KeopsKernel
    from pykeops.torch import Genred

    if bool(pykeops.gpu_available) != gpu or (gpu and not torch.cuda.is_available()):
        raise RuntimeError("Unexpected KeOps device")
    default.tensor_scalar_type = torch.DoubleTensor
    default.dtype = "float64"
    mode = GpuMode.KERNEL if gpu else GpuMode.NONE
    kernel = KeopsKernel(gpu_mode=mode, kernel_width=1.0)
    device = "GPU" if gpu else "CPU"

    def progress(step, label):
        print(f"DF_PROGRESS=Preparing {device} kernels ({step}/4) - {label}", flush=True)

    def tensor(values):
        return torch.tensor(values, dtype=torch.float64, requires_grad=True)

    def check(value, reference, inputs=()):
        def compare(a, b):
            if a.dtype != torch.float64 or a.shape != b.shape or not torch.allclose(
                a.cpu(), b, rtol=1e-9, atol=1e-10
            ):
                raise RuntimeError("Kernel check failed")

        compare(value, reference)
        if inputs:
            # KeOps 1.4.1 requires contiguous incoming gradients.
            seed = torch.arange(1, value.numel() + 1, dtype=value.dtype).view_as(value)
            actual = torch.autograd.grad(value, inputs, grad_outputs=seed)
            expected = torch.autograd.grad(reference, inputs, grad_outputs=seed, retain_graph=True)
            for index in range(len(inputs)):
                compare(actual[index], expected[index])

    # Independent operands exercise both source and target derivatives.
    x = tensor([[0., 0., 0.], [1., 0., .5]])
    y = tensor([[.2, .5, 0.], [-.3, .7, .8], [1., .5, -.4]])
    nx = tensor([[1., 0., 0.], [0., .6, .8]])
    ny = tensor([[.8, .6, 0.], [0., 0., 1.], [0., -1., 0.]])
    p = tensor([[.3], [.2], [.9]])
    delta = x[:, None, :] - y[None, :, :]
    gaussian = (-delta.square().sum(-1)).exp()
    dot = nx @ ny.t()

    progress(1, "deformation and Current")
    check(kernel.convolve(x, y, ny), gaussian @ ny, (x, y, ny))
    progress(2, "deformation gradients")
    force = -2 * ((gaussian * dot)[:, :, None] * delta).sum(1)
    check(kernel.convolve_gradient(nx, x, y, ny), force, (x, y, nx, ny))
    progress(3, "Varifold")
    weights = gaussian * dot.square() * p.t()
    check(kernel.convolve((x, nx), (y, ny), p, mode="varifold"),
          weights.sum(1, keepdim=True), () if gpu else (x, y, nx, ny, p))
    progress(4, "surface gradients and verification")
    if gpu:
        # Production CUDA uses fused first moments instead of native
        # Varifold autodiff. Model tensors stay on the host.
        def reduce(formula, aliases, *args):
            op = Genred(formula, aliases, reduction_op="Sum", axis=1, cuda_type="float64")
            return op(kernel.gamma, x, y, nx, ny, *args, device_id=-1)

        with torch.no_grad():
            check(reduce(CURRENT_FORMULA, CURRENT_ALIASES),
                  torch.cat((gaussian @ ny, -.5 * force), dim=1))
            check(reduce(FORMULA, ALIASES, p),
                  torch.cat((weights.sum(1, keepdim=True),
                             (weights[:, :, None] * delta).sum(1),
                             (gaussian * dot * p.t()) @ ny), dim=1))
            torch.cuda.synchronize()


def prepare(gpu):
    # Set device selection before the child interpreter imports Torch or KeOps.
    env = dict(os.environ, OMP_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="0" if gpu else "-1")
    if gpu:
        env.pop("USE_CUDA", None)
        env.update(CC="/usr/bin/gcc-12", CXX="/usr/bin/g++-12", CUDAHOSTCXX="/usr/bin/g++-12")
    else:
        env["USE_CUDA"] = "0"
    python = (GPU if gpu else CPU) / "bin/python"
    args = [str(python), "-I", "-B", __file__, "gpu" if gpu else "cpu", "--worker"]
    # Limit only this optional preparation and its compiler descendants.
    with subprocess.Popen(args, env=env, start_new_session=True) as worker:
        try:
            return worker.wait(timeout=1200) == 0
        except subprocess.TimeoutExpired:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            return False


if __name__ == "__main__":
    if sys.argv[1:] not in (["cpu"], ["gpu"], ["cpu", "--worker"], ["gpu", "--worker"]):
        sys.exit(2)
    gpu = sys.argv[1] == "gpu"
    child = len(sys.argv) == 3
    if os.getuid() != 1000 or Path.home() != GPU.parent or Path(sys.prefix) != (
        GPU if child and gpu else CPU
    ):
        sys.exit(2)
    if child:
        prime(gpu)
    elif prepare(gpu):
        print("DF_KERNELS=ready", flush=True)
    else:
        sys.exit(1)
