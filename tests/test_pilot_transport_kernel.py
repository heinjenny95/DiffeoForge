"""Exercise the emitted Heun transport with no native engine, Torch or GPU."""

import ast
import sys
from dataclasses import dataclass, replace
from types import SimpleNamespace
from unittest.mock import Mock, call, sentinel

import pytest

from diffeoforge.pilot_transport import PROFILE, rk2_source


@dataclass(frozen=True)
class _Tensor:
    """Uniform rows let us check predictions and sums without allocating a large mesh."""

    shape: tuple
    value: float
    dtype: str = "float64"
    location: str = "cpu"
    packed: bool = False

    @property
    def device(self):
        return SimpleNamespace(type=self.location)

    @property
    def ndim(self):
        return len(self.shape)

    def __len__(self):
        return self.shape[0]

    def contiguous(self):
        return replace(self, packed=True)

    def __add__(self, other):
        return replace(self, value=self.value + other.value)

    def __rmul__(self, factor):
        return replace(self, value=factor * self.value)


@pytest.fixture
def engine(monkeypatch):
    torch = SimpleNamespace(float64="float64")
    mode = SimpleNamespace(KERNEL=object())
    native = Mock()
    reduce = Mock()

    class Kernel:
        gpu_mode = mode.KERNEL
        cuda_type = "float64"
        convolve = native
        gaussian_convolve = (None, reduce)
        gamma = SimpleNamespace(to=Mock(return_value=sentinel.gamma))

    modules = {
        "torch": torch,
        "deformetrica.core": SimpleNamespace(GpuMode=mode),
        "deformetrica.support.kernels.keops_kernel": SimpleNamespace(KeopsKernel=Kernel),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    config = {"project": {"parameter_provenance": {"pilot_transport": PROFILE}}}
    source = rk2_source(config)
    ast.parse(source, feature_version=(3, 8))
    namespace = {"torch": torch}
    exec(compile(source, "<pilot-heun>", "exec"), namespace)
    return SimpleNamespace(
        flow=namespace["heun_flow"],
        dispatch=namespace["_df_transport"],
        kernel=Kernel(),
        reduce=reduce,
        native=native,
    )


@pytest.mark.parametrize(("vertices", "controls"), [(4096, 32), (9235, 175), (32768, 512)])
def test_only_heun_velocities_use_2d_with_stored_endpoints(engine, vertices, controls):
    x = _Tensor((vertices, 3), 1)
    q = [_Tensor((controls, 3), i) for i in range(3)]
    p = [_Tensor((controls, 3), i + 10) for i in range(3)]
    e = SimpleNamespace(
        kernel=engine.kernel,
        dense_mode=False,
        shoot_is_modified=False,
        flow_is_modified=True,
        use_rk2_for_shoot=True,
        number_of_time_points=3,
        initial_template_points={"landmark_points": x},
        control_points_t=q,
        momenta_t=p,
    )
    engine.reduce.side_effect = [replace(x, value=v) for v in (2, 6, 8, 12)]
    engine.flow(e)

    # dt = 1/2. The second interval starts from the corrected first endpoint.
    assert engine.reduce.call_args_list == [
        call(
            sentinel.gamma,
            replace(x, value=v, packed=True),
            q[i].contiguous(),
            p[i].contiguous(),
            backend="GPU_2D",
            device_id=-1,
        )
        for v, i in [(1, 0), (2, 1), (3, 1), (7, 2)]
    ]
    assert engine.kernel.gamma.to.call_args_list == [call(x.device, dtype=x.dtype)] * 4
    assert [t.value for t in e.template_points_t["landmark_points"]] == [1, 3, 8]
    assert not e.flow_is_modified
    engine.native.assert_not_called()
    assert type(e.kernel).convolve is engine.native
    assert e.kernel.convolve is engine.native


@pytest.mark.parametrize(
    ("vertices", "controls"), [(4095, 32), (32769, 32), (4096, 31), (4096, 513)]
)
def test_size_fallback(engine, vertices, controls):
    args = (_Tensor((vertices, 3), 0), _Tensor((controls, 3), 1), _Tensor((controls, 3), 2))
    _assert_native(engine, engine.kernel, args)


@pytest.mark.parametrize("index", range(3))
@pytest.mark.parametrize(
    "change",
    [
        {"dtype": "float32"},
        {"location": "cuda"},
        {"shape": (4096,)},
        {"shape": (4096, 4)},
    ],
)
def test_tensor_fallback(engine, index, change):
    args = [_Tensor((4096, 3), 0), _Tensor((32, 3), 1), _Tensor((32, 3), 2)]
    args[index] = replace(args[index], **change)
    _assert_native(engine, engine.kernel, args)


@pytest.mark.parametrize("reason", ["subclass", "mode", "precision", "different_rows", "width"])
def test_kernel_and_control_fallback(engine, reason):
    class OtherKernel(type(engine.kernel)):
        pass

    kernel = OtherKernel() if reason == "subclass" else engine.kernel
    if reason == "mode":
        kernel.gpu_mode = object()
    if reason == "precision":
        kernel.cuda_type = "float32"
    rows = 33 if reason == "different_rows" else 32
    width = 4 if reason == "width" else 3
    args = (_Tensor((4096, 3), 0), _Tensor((32, width), 1), _Tensor((rows, width), 2))
    _assert_native(engine, kernel, args)


def _assert_native(engine, kernel, args):
    assert engine.dispatch(kernel)(*args) is engine.native.return_value
    engine.native.assert_called_once_with(*args)
    engine.reduce.assert_not_called()
    kernel.gamma.to.assert_not_called()


def test_qualified_reduction_failure_is_not_retried_on_another_backend(engine):
    engine.reduce.side_effect = RuntimeError("CUDA reduction failed")
    with pytest.raises(RuntimeError, match="CUDA reduction failed"):
        engine.dispatch(engine.kernel)(
            _Tensor((4096, 3), 0), _Tensor((32, 3), 1), _Tensor((32, 3), 2)
        )
    engine.reduce.assert_called_once()
    engine.native.assert_not_called()
