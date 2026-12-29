"""Build the dense binary64 first-order reduction used in the production process."""

from diffeoforge.reference_varifold import CURRENT_SOURCE, SOURCE


def _between(data, start, end):
    return data[data.index(start):data.index(end, data.index(start))].decode()


# Reuse the qualified analytical VJP and kernel expressions. Never include the
# adaptive sparse tile schedule. All source-target pairs participate.
DENSE = (
    _between(SOURCE, b"FORMULA = ", b"def patch():")
    + _between(CURRENT_SOURCE, b"CURRENT_FORMULA = ", b"def tiles(")
    + _between(CURRENT_SOURCE, b"def current_product(", b"# Large adaptive")
    + r"""
def current_rows(torch, reduce, g, x, nx, y, ny, symmetric):
    return reduce(g, x.contiguous(), y.contiguous(), nx.contiguous(), ny.contiguous(),
                  device_id=-1)


def install_dense():
    from deformetrica.core import GpuMode
    from deformetrica.support.kernels.keops_kernel import KeopsKernel
    import pykeops
    from pykeops.torch import Genred

    if not (pykeops.__version__ == "1.4.1" and pykeops.gpu_available and torch.cuda.is_available()):
        raise RuntimeError("The production KeOps path requires the qualified CUDA runtime")
    def reduction(formula, aliases):
        return Genred(formula, aliases, reduction_op="Sum", axis=1, cuda_type="float64")

    varifold = first_order(torch, reduction(FORMULA, ALIASES))
    current = current_product(torch, reduction(CURRENT_FORMULA, CURRENT_ALIASES))
    def dense(left, right, kernel):
        x, u, a = left
        y, v, b = right
        if type(kernel) is not KeopsKernel or kernel.gpu_mode is not GpuMode.KERNEL:
            raise RuntimeError("Expected KeOps CUDA with host tensors")
        if not x.requires_grad and not u.requires_grad:
            return product(left, right, kernel)
        if left is not right and (y.requires_grad or v.requires_grad):
            raise RuntimeError("Target must be fixed")
        if a is None:
            return current(x, u, y, v, kernel.gamma, left is right)
        return varifold(x, a, u, y, b, v, kernel.gamma, left is right)

    return dense


source_product = install_dense()
MultiObjectAttachment._df_dense = PROFILE
"""
)
