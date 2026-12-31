"""Exercise the emitted CUDA dispatch on CPU without loading a native engine."""

import ast
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from diffeoforge import reference_gradient_search as solver
from diffeoforge import reference_production as prod
from diffeoforge.reference_joint_batch import SOURCE


def _config(device, profile):
    return {
        "runtime": {"device": device, "production_profile": prod.PROFILE},
        "project": {"atlas_stop": {"version": 3}},
        "optimization": {"line_search_profile": profile} if profile else {},
    }


@pytest.mark.parametrize("profile", [solver.CURVATURE_SEARCH, solver.RANGES_SEARCH])
def test_only_joint_production_cuda_profiles_emit_batch_code(profile):
    config = _config("cuda", profile)
    native = prod.native_source(config)
    ast.parse(native, feature_version=(3, 8))
    assert native.endswith(SOURCE)
    assert repr(native) in prod.adapter_source(config)
    assert SOURCE not in prod.shooting_source(config)
    assert not prod.native_source({"runtime": {"device": "cuda"}})
    assert SOURCE not in prod.native_source(_config("cpu", profile))
    for previous in (None, solver.BOUNDED_SEARCH, solver.SCREENED_SEARCH):
        assert prod.native_source(_config("cuda", previous)) == native.removesuffix(SOURCE)


def test_ranges_change_the_numerical_contract_but_keep_the_screened_solver():
    batched = _config("cuda", solver.RANGES_SEARCH)
    legacy = _config("cuda", solver.SCREENED_SEARCH)
    assert solver.solver_source(batched) == solver.solver_source(legacy)
    assert prod.implementation(batched) != prod.implementation(legacy)


@pytest.mark.parametrize("device", ["cpu", "cuda"])
@pytest.mark.parametrize("explicit", [None, solver.BOUNDED_SEARCH, solver.SCREENED_SEARCH,
                                      solver.CURVATURE_SEARCH])
def test_new_joint_defaults_preserve_every_declared_profile(device, explicit):
    cfg = _config(device, explicit)
    cfg["optimization"]["method"] = "gradient_ascent"
    solver.bind_joint_search(cfg)
    default = solver.RANGES_SEARCH if device == "cuda" else solver.SCREENED_SEARCH
    assert cfg["optimization"]["line_search_profile"] == (explicit or default)


class _Tensor(np.ndarray):
    """Just the Tensor methods used to dispatch and flatten the batched inputs."""

    device = SimpleNamespace(type="cpu")

    def numel(self):
        return np.asarray(self).size

    def size(self, axis):
        return self.shape[axis]

    def contiguous(self):
        return np.ascontiguousarray(self).view(_Tensor)

    def view(self, rows, columns):
        return self.reshape(rows, columns)

    def view_as(self, other):
        return self.reshape(other.shape)


def _stack(arrays, dim=0):
    return np.asarray(np.stack(arrays, axis=dim)).view(_Tensor)


@pytest.fixture
def engine(monkeypatch):
    mode = SimpleNamespace(KERNEL=object())
    reductions = []
    preview = Mock(return_value=(2.0, -0.5))
    serial = Mock(spec=[], return_value="serial")

    def reduce(gamma, x, q, *weights, ranges, device_id):
        # A sum instead of KeOps: consume the emitted block descriptors and
        # make any cross-subject contribution visible to the preview test.
        assert device_id == -1
        reductions.append(ranges)
        rows, ends, columns = ranges[:3]
        result = np.empty_like(x)
        for (start, stop), end in zip(rows, ends, strict=True):
            left, right = columns[end - 1]
            result[start:stop] = np.asarray(weights[-1])[left:right].sum(axis=0)
        return result

    class Kernel:
        gpu_mode = mode.KERNEL
        cuda_type = "float64"
        gamma = np.array([0.5]).view(_Tensor)
        gaussian_convolve = gaussian_convolve_gradient_x = (None, reduce)

    class Attachment:
        _df_dense = prod.PROFILE

    class Exponential:
        dense_mode = False
        use_rk2_for_shoot = use_rk2_for_flow = True
        number_of_time_points = 2
        kernel = shoot_kernel = Kernel()

        def flow(self):
            pass

        flow.__module__ = "_df_production"

        def set_initial_template_points(self, points):
            self.x = points["landmark_points"]

        def set_initial_control_points(self, q):
            self.q = q

        def set_initial_momenta(self, p):
            self.p = p

        def update(self):
            force = self.shoot_kernel.convolve_gradient(self.p, self.q)
            velocity = self.kernel.convolve(self.x, self.q, self.p)
            self.control_points_t = [self.q, self.q + force]
            self.momenta_t = [self.p, self.p - force]
            self.template_points_t = {"landmark_points": [self.x, self.x + velocity]}

    class Atlas:
        gpu_mode = mode.KERNEL
        number_of_processes = 1
        template = objects_noise_variance = sobolev_kernel = None
        freeze_template = freeze_control_points = freeze_momenta = use_sobolev_gradient = False
        multi_object_attachment = Attachment()
        exponential = Exponential()
        _compute_attachment_and_regularity = serial

        @staticmethod
        def _deform_and_compute_attachment_and_regularity(e, points, q, p, *args, device):
            assert device == "cpu"
            e.initial_template_points, e.initial_control_points, e.initial_momenta = points, q, p
            e.update()
            assert not e.shoot_is_modified and not e.flow_is_modified
            return preview(
                args[-2],
                e.template_points_t["landmark_points"][-1],
                e.control_points_t[-1],
                e.momenta_t[-1],
            )

        @staticmethod
        def _compute_gradients(a, r, *args):
            return a, r, args[-1]

    modules = {
        "torch": dict(
            int32=np.int32,
            float64=np.float64,
            arange=np.arange,
            zeros=np.zeros,
            stack=_stack,
            is_tensor=lambda value: isinstance(value, _Tensor),
        ),
        "pykeops": dict(__version__="1.4.1", gpu_available=True),
        "deformetrica.core": dict(GpuMode=mode),
        "deformetrica.core.models.deterministic_atlas": dict(DeterministicAtlas=Atlas),
        "deformetrica.core.model_tools.deformations.exponential": dict(Exponential=Exponential),
        "deformetrica.core.model_tools.attachments.multi_object_attachment": dict(
            MultiObjectAttachment=Attachment
        ),
        "deformetrica.support.kernels.keops_kernel": dict(KeopsKernel=Kernel),
    }
    for name, members in modules.items():
        monkeypatch.setitem(sys.modules, name, SimpleNamespace(**members))
    exec(SOURCE, {"__name__": "_df_production"})
    model = Atlas()
    model.exponential.cometric_matrices = {}
    dataset = SimpleNamespace(deformable_objects=[["b"], ["a"], ["c"]])
    x = np.arange(15.0).reshape(5, 3).view(_Tensor)
    q = np.arange(6.0).reshape(2, 3).view(_Tensor)
    p = np.arange(18.0).reshape(3, 2, 3).view(_Tensor)

    def run(n=None):
        data, momenta = dataset, p
        if n is not None:
            data = SimpleNamespace(deformable_objects=[[str(i)] for i in range(n)])
            momenta = np.arange(n * 6.0).reshape(n, 2, 3).view(_Tensor)
        return model._compute_attachment_and_regularity(
            data, {}, {"landmark_points": x}, q, momenta, with_grad=True
        )

    return SimpleNamespace(
        run=run,
        model=model,
        e=model.exponential,
        serial=serial,
        preview=preview,
        reductions=reductions,
        x=x,
        q=q,
        p=p,
    )


def test_separate_dense_ranges_in_both_directions(engine):
    assert engine.run() == (6.0, -1.5, True)
    assert not engine.serial.called
    for ranges, m in zip(engine.reductions, [2, 5], strict=True):
        assert all(v.dtype == np.int32 and v.flags.c_contiguous for v in ranges)
        i, ends_i, j, reverse_j, ends_j, reverse_i = ranges
        for ends in (ends_i, ends_j):
            np.testing.assert_array_equal(ends, [1, 2, 3])
            # KeOps 1.4.1 copies twice the logical slice length.
            assert ends.base.nbytes >= 2 * ends.nbytes
        for bounds, width in ((i, m), (reverse_i, m), (j, 2), (reverse_j, 2)):
            assert bounds.tolist() == [[0, width], [width, 2 * width], [2 * width, 3 * width]]


def test_native_preview_gets_each_subject_in_dataset_order(engine):
    engine.run()
    assert engine.preview.call_count == 3
    for i, subject in enumerate(("b", "a", "c")):
        name, points, q, p = engine.preview.call_args_list[i].args
        assert name == subject
        total = np.asarray(engine.p[i]).sum(axis=0)
        np.testing.assert_array_equal(np.asarray(points), np.asarray(engine.x) + total)
        np.testing.assert_array_equal(np.asarray(q), np.asarray(engine.q) - total)
        np.testing.assert_array_equal(np.asarray(p), np.asarray(engine.p[i]) + total)
    assert "update" not in vars(engine.e)


def test_error_restores_integrator_and_never_retries_partial_work(engine):
    engine.preview.side_effect = [(2.0, -0.5), RuntimeError("attachment failed")]
    with pytest.raises(RuntimeError, match="attachment failed"):
        engine.run()
    assert engine.preview.call_count == 2
    assert "update" not in vars(engine.e)
    assert not engine.serial.called
    engine.preview.side_effect = None
    assert engine.run() == (6.0, -1.5, True)


@pytest.mark.parametrize("n", [1, 2, 32, 33])
def test_specimen_count_limits(engine, n):
    result = engine.run(n)
    if n in (1, 33):
        assert result == "serial" and not engine.preview.called
    else:
        assert result == (2 * n, -0.5 * n, True)
        assert engine.preview.call_count == n


@pytest.mark.parametrize(
    "reason", ["dense", "memory", "custom", "processes", "version", "rk2", "no_gpu", "precision"]
)
def test_unsupported_runs_keep_native_path(engine, reason):
    e = engine.e
    if reason == "dense":
        e.dense_mode = True
    elif reason == "memory":
        e.number_of_time_points = 1_000_000
    elif reason == "custom":
        e.update = Mock()
    elif reason == "processes":
        engine.model.number_of_processes = 2
    elif reason == "no_gpu":
        sys.modules["pykeops"].gpu_available = False
    elif reason == "precision":
        e.kernel.gamma = e.kernel.gamma.astype(np.float32)
    elif reason == "version":
        sys.modules["pykeops"].__version__ = "other"
    else:
        e.use_rk2_for_flow = False
    original = e.update
    assert engine.run() == "serial"
    assert engine.serial.call_count == 1
    assert e.update == original
    assert not engine.preview.called and not engine.reductions
