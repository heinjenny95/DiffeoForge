"""Fused binary64 varifold reductions for newly sealed adaptive CUDA tests."""

import hashlib
import json
from pathlib import Path

PROFILE = "fused-varifold-f64-v1"
RECEIPT = "fused-varifold-runtime.json"
ATTACHMENT = "4a9b6f945ddb30993435bbb59d943bd4db0b4856165a526c3b0b16527c487351"
KERNEL = "8c9e4638392ccbf1d739b74f10d2165a8808fa1cf0cf14a22111b16f953e8004"
REDUCTION = "85648e329dc238b18f343dea40c17ee2e5775c576def0933930154c32f8cf724"


def verify_receipt(run, config):
    """Check the worker's installed reduction binding before accepting its field."""
    from diffeoforge.reference_surface_gather import validate_execution_profile

    if not validate_execution_profile(config):
        return
    root = Path(run)
    receipt = root / "output" / RECEIPT
    module = root / "engine" / "fused_varifold.py"
    policy = dict(profile=PROFILE, sha256=hashlib.sha256(SOURCE).hexdigest())
    expected = dict(policy, attachment_sha256=ATTACHMENT, kernel_sha256=KERNEL,
                    genred_sha256=REDUCTION)
    guard = root / "engine" / "guard-policy.json"
    for path, limit in ((receipt, 4096), (module, len(SOURCE)), (guard, 1_048_576)):
        if (path.is_symlink() or not path.is_file() or path.stat().st_size > limit
                or path.resolve().parent.parent != root.resolve()):
            raise ValueError("Missing or invalid adaptive CUDA execution evidence")
    if (module.read_bytes() != SOURCE or json.loads(receipt.read_bytes()) != expected
            or json.loads(guard.read_bytes()).get("fused_varifold") != policy):
        raise ValueError("Adaptive CUDA execution evidence changed")


SOURCE = br'''"""Run-local pair reductions for one guarded CUDA L-BFGS process."""
import hashlib
import inspect
import json
from pathlib import Path

PROFILE = 'fused-varifold-f64-v1'
ATTACHMENT = '4a9b6f945ddb30993435bbb59d943bd4db0b4856165a526c3b0b16527c487351'
KERNEL = '8c9e4638392ccbf1d739b74f10d2165a8808fa1cf0cf14a22111b16f953e8004'
REDUCTION = '85648e329dc238b18f343dea40c17ee2e5775c576def0933930154c32f8cf724'

# Column zero matches the native expression, including the multiplication order.
# The other two triples contain its spatial and directional first moments.
FORMULA = ('Concat(Exp(-(WeightedSqDist(G,X,Y)))*Square((Nx|Ny))*P,'
           'Concat((Exp(-(WeightedSqDist(G,X,Y)))*Square((Nx|Ny))*P)*(X-Y),'
           '(Exp(-(WeightedSqDist(G,X,Y)))*(Nx|Ny)*P)*Ny))')
ALIASES = ['G=Pm(1)', 'X=Vi(3)', 'Y=Vj(3)', 'Nx=Vi(3)', 'Ny=Vj(3)', 'P=Vj(1)']


def skew(m, n):
    # Bound the largest pair of forward/backward scratch dimensions. KeOps
    # 1.4.1 on the qualified device uses 192 rows per block. Budget for 128.
    return (m >= 16384 and 0 < n <= 2048 and
            24 * max(m * ((n + 127) // 128), n * ((m + 127) // 128)) <= 64 * 1024**2)


def first_order(torch, reduce):
    class Product(torch.autograd.Function):
        @staticmethod
        def forward(ctx, x, a, u, y, b, v, g, symmetric):
            # Self terms count both occurrences of each triangle. Cross terms
            # have an immutable target and differentiate only their first side.
            rows = reduce(g, x.contiguous(), y.contiguous(), u.contiguous(),
                          v.contiguous(), b.view(-1, 1).contiguous(), device_id=-1)
            ctx.save_for_backward(rows, a, g)
            ctx.factor = 2 if symmetric else 1
            return torch.dot(a, rows[:, 0].contiguous())

        @staticmethod
        @torch.autograd.function.once_differentiable
        def backward(ctx, upstream):
            rows, a, g = ctx.saved_tensors
            scale = upstream * ctx.factor
            weights = (2 * scale * a).unsqueeze(1)
            dx = -g * weights * rows[:, 1:4]
            da = scale * rows[:, 0]
            du = weights * rows[:, 4:7]
            return dx, da, du, None, None, None, None, None

    return Product.apply


def patch():
    import torch
    import pykeops
    from pykeops.torch import Genred
    from deformetrica.core import GpuMode
    from deformetrica.core.model_tools.attachments.multi_object_attachment import (
        MultiObjectAttachment as Attachment,
    )
    from deformetrica.support.kernels.keops_kernel import KeopsKernel

    original = Attachment.varifold_distance
    convolution = KeopsKernel.convolve
    for func, expected in ((original, ATTACHMENT), (convolution, KERNEL), (Genred, REDUCTION)):
        source = inspect.getsourcefile(func)
        if source is None or hashlib.sha256(Path(source).read_bytes()).hexdigest() != expected:
            raise RuntimeError('Unexpected native Float64 reduction implementation')
    if not (pykeops.__version__ == '1.4.1' and pykeops.gpu_available and torch.cuda.is_available()):
        raise RuntimeError('Adaptive CUDA reductions require the verified PyKeOps GPU runtime')
    reduce = Genred(FORMULA, ALIASES, reduction_op='Sum', axis=1, cuda_type='float64')
    product = first_order(torch, reduce)
    geometry = Attachment._MultiObjectAttachment__get_source_and_target_centers_and_normals

    def distance(points, source, target, kernel):
        if (type(kernel) is not KeopsKernel or kernel.gpu_mode is not GpuMode.KERNEL
                or points.device.type != 'cpu' or points.dtype != torch.float64
                or points.ndim != 2 or points.shape[1] != 3):
            return original(points, source, target, kernel)
        x, nx, y, ny = geometry(points, source, target, device='cpu')
        if y.requires_grad or ny.requires_grad:
            return original(points, source, target, kernel)
        a, b = torch.norm(nx, 2, 1), torch.norm(ny, 2, 1)
        u, v = nx / a.unsqueeze(1), ny / b.unsqueeze(1)
        g = kernel.gamma.to(x.device, dtype=x.dtype)
        if target.norm is None:
            values = kernel.convolve((y, v), (y, v), b.view(-1, 1), mode='varifold')
            target.norm = torch.dot(b, values.view(-1))
        return (product(x, a, u, x, a, u, g, True) + target.norm
                - 2 * product(x, a, u, y, b, v, g, False))

    def convolve(self, x, y, p, mode='gaussian'):
        if (mode == 'gaussian' and self.gpu_mode is GpuMode.KERNEL
                and x.ndim == y.ndim == p.ndim == 2 and x.shape[1] == y.shape[1] == 3
                and y.shape == p.shape and skew(len(x), len(y))
                and x.dtype == y.dtype == p.dtype == torch.float64
                and x.device.type == y.device.type == p.device.type == 'cpu'):
            # Preserve the native Gaussian expression and its autodiff. Split
            # long reverse reductions over point blocks as well as controls.
            g = self.gamma.to(x.device, dtype=x.dtype)
            return self.gaussian_convolve[1](g, x.contiguous(), y.contiguous(),
                                             p.contiguous(), backend='GPU_2D', device_id=-1)
        return convolution(self, x, y, p, mode=mode)

    Attachment.varifold_distance = staticmethod(distance)
    KeopsKernel.convolve = convolve


def install(context):
    config = context.manifest['effective_config']
    provenance = config['project']['parameter_provenance']
    path = Path(__file__).resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    row = context.protected.get('engine/fused_varifold.py')
    policy = dict(profile=PROFILE, sha256=digest)
    if (provenance.get('execution_profile') != PROFILE
            or context.policy.get('fused_varifold') != policy
            or row is None or row['sha256'] != digest or row['bytes'] != path.stat().st_size
            or path != context.engine / 'fused_varifold.py'
            or config['runtime']['precision'] != 'float64'
            or config['runtime']['device'] != 'cuda'
            or config['runtime']['kernel_backend'] != 'keops'
            or config['model']['attachment']['type'] != 'varifold'):
        raise ValueError('Adaptive Float64 reduction declaration/code binding differs')
    context.verify_content()
    patch()
    with (context.root / 'output/fused-varifold-runtime.json').open('x') as stream:
        json.dump(dict(policy, attachment_sha256=ATTACHMENT, kernel_sha256=KERNEL,
                       genred_sha256=REDUCTION), stream)
'''
