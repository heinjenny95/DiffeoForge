"""Bounded full-surface arithmetic and identity at run preparation."""

import ast
import os
import subprocess
from copy import deepcopy
from types import SimpleNamespace

import pytest
import yaml
from test_production_surface_profile import fresh

from diffeoforge import reference_production as prod
from diffeoforge import reference_surface_blocks as blocks
from diffeoforge.config import ConfigurationError, validate_schema
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.runs import prepare_run, verify_prepared_run
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs


def test_new_large_run_binds_one_version_in_plan_and_adapter(tmp_path, monkeypatch):
    path, config = fresh(tmp_path)
    path.write_text(yaml.safe_dump(config))
    old = prod.implementation(config)
    monkeypatch.setattr(blocks, "TORCH_TILE", 2)
    monkeypatch.setattr(blocks, "KEOPS_TILE", 2)
    plan = plan_reference_preparation(path, run_id="planned")
    run = prepare_run(path, run_id="planned")
    manifest = verify_prepared_run(run)
    actual = manifest["effective_config"]
    assert actual["runtime"]["surface_reduction"] == blocks.PROFILE
    assert "surface_reduction" not in yaml.safe_load(path.read_text())["runtime"]
    assert old != prod.implementation(actual)
    assert old == prod.implementation(config)
    row = next(r for r in manifest["protected_artifacts"] if r["path"] == "engine/sitecustomize.py")
    assert row["sha256"] in str(plan)
    prod.verify_source(run, actual, exact=True)
    # Validation Lab compares the prepared adapter with a frozen config
    # that predates the binding. Never mutate the cached plan or trust a
    # matching filename when the adapter was changed.
    frozen = deepcopy(actual)
    del frozen["runtime"]["surface_reduction"]
    assert blocks.reconcile_prepared_surface(run, frozen, actual) == actual
    assert "surface_reduction" not in frozen["runtime"]
    changed = deepcopy(actual)
    changed["runtime"]["surface_reduction"] = blocks.PREVIOUS
    with pytest.raises(ConfigurationError, match="incompatible production"):
        blocks.reconcile_prepared_surface(run, frozen, changed)
    assert blocks.reconcile_prepared_surface(run, changed, actual) == changed
    assert blocks.reconcile_prepared_surface(run, frozen, frozen) == frozen


@pytest.mark.parametrize("backend", ["torch", "keops"])
def test_profile_preserves_old_adapter_and_binds_an_outlier(tmp_path, backend):
    _, config = fresh(tmp_path)
    config["runtime"].update(kernel_backend=backend)
    if backend == "keops":
        config["runtime"]["device"] = "cuda"
    original = deepcopy(config)
    small = SimpleNamespace(cells=blocks.tile_size(config))
    large = SimpleNamespace(cells=small.cells + 1)
    blocks.bind_surface_blocks(config, small, [small])
    assert config["runtime"]["surface_reduction"] == blocks.PROFILE
    assert not blocks.native_source(original)
    legacy = deepcopy(original)
    legacy["runtime"]["surface_reduction"] = blocks.PREVIOUS
    saved = prod.native_source(legacy)
    blocks.bind_surface_blocks(legacy, large, [small])
    assert prod.native_source(legacy) == saved
    assert "_df_ordered_norm" not in saved
    for template, subjects in [(small, [small, large]), (large, [small])]:
        test = deepcopy(config)
        blocks.bind_surface_blocks(test, template, subjects)
        assert blocks.PROFILE in prod.native_source(test)
        ast.parse(prod.native_source(test), feature_version=(3, 8))
        assert prod.implementation(test) != prod.implementation(original)
    test["runtime"].pop("production_profile")
    with pytest.raises(ConfigurationError):
        validate_schema(test)
    with pytest.raises(ConfigurationError):
        prod.validate(test)


_CHECK = r"""
from deformetrica.support.kernels import factory
torch.set_num_threads(1)
kernel = factory("torch", kernel_width=0.37)
def mesh(n, seed):
    p = np.random.default_rng(seed).standard_normal((n*3,3)) / 3.
    return SurfaceMesh(p, np.arange(3*n).reshape(n,3))
# Small tiles force off-diagonal self terms, unit tails on either side,
# independent left/right counts and multiple fixed geometry batches.
_DF_TILE = 4
_DF_FACE_BATCH = 5
for kind in ("varifold", "current"):
    for n, m in [(9,13),(4,9),(13,3),(1,5)]:
        src, tgt = mesh(n, n), mesh(m, m + 3)
        p = torch.tensor(src.points, requires_grad=True)
        lhs = _df_single_description(src, p, kind)
        rhs = _df_single_description(tgt, None, kind)
        def brute(l, r):
            x,u,a = l
            y,v,b = r
            k = torch.exp(-((x[:,None]-y[None,:])**2).sum(-1)/.37**2)
            dot = u @ v.t()
            if a is not None:
                dot = dot.pow(2)*a[:,None]*b[None,:]
            return (k*dot).sum()
        ref = brute(lhs,lhs) + brute(rhs,rhs) - 2*brute(lhs,rhs)
        expected, = torch.autograd.grad(ref, p)
        fn = getattr(MultiObjectAttachment, kind + "_distance")
        value = fn(p,src,tgt,kernel)
        got, = torch.autograd.grad(value,p)
        np.testing.assert_allclose(float(value),float(ref),rtol=1.e-12,atol=1.e-13)
        np.testing.assert_allclose(got.numpy(),expected.numpy(),rtol=1.e-11,atol=1.e-13)
        cached = tgt._df_target
        with torch.no_grad():
            np.testing.assert_allclose(fn(p,src,tgt,kernel).item(),ref.item(),atol=1.e-13)
            assert cached is tgt._df_target
            tgt.points[0,0] += .2
            fn(p,src,tgt,kernel)
            assert cached is not tgt._df_target
        exact = fn(p,src,mesh(n,n),kernel)
        assert exact.item()==0.
        assert torch.autograd.grad(exact,p)[0].abs().max() < 1.e-12

# Dyadic coordinates keep the input exactly representable even far from
# zero. A common translation must not change the surface discrepancy.
def triangle_soup(offset, reverse=False):
    a = np.array([[0.,0.,0.],[.75,0.,0.],[0.,.75,0.]])
    xyz = np.vstack([a + [0.,0.,j/16.] for j in range(9)]) + offset
    faces = np.arange(27).reshape(9,3)
    return SurfaceMesh(xyz, faces[::-1].copy() if reverse else faces)
for kind in ("varifold", "current"):
    fn = getattr(MultiObjectAttachment, kind + "_distance")
    answer = []
    for offset in (0., 2.**24):
        src, tgt = triangle_soup(offset), triangle_soup(offset, True)
        p = torch.tensor(src.points, requires_grad=True)
        assert float(fn(p,src,tgt,kernel)) == 0.
        value = fn(p + 1./64.,src,tgt,kernel)
        gradient, = torch.autograd.grad(value,p)
        answer.append(np.r_[float(value), gradient.numpy().ravel()])
    assert answer[0][0] > 0.
    np.testing.assert_allclose(answer[0],answer[1],rtol=1.e-11,atol=1.e-13)
try:
    bad = mesh(9,8)
    bad.points[0] = bad.points[1]
    describe(bad,None,"varifold")
    raise AssertionError("Collapsed target escaped validation")
except ValueError as exc:
    assert "Collapsed" in str(exc)
"""


_ROW_CHECK = r"""
# Exercise the exact analytical backward functions with CPU reference rows.
# This tests block assembly and symmetry without requiring a CUDA device.
def rows(g, x, y, nx, ny, b=None, device_id=None):
    assert max(len(x), len(y)) <= _DF_TILE
    d = x[:, None] - y[None, :]
    k = torch.exp(-g * d.square().sum(-1))
    dot = nx @ ny.t()
    if b is None:
        return torch.cat((k @ ny, ((k * dot)[:, :, None] * d).sum(1)), 1)
    w = k * dot * b.t()
    v = w * dot
    return torch.cat((v.sum(1, keepdim=True), (v[:, :, None] * d).sum(1), w @ ny), 1)

varifold_rows = first_order(torch, rows)
current_rows_fn = current_product(torch, rows)
def _df_single_source(left, right, kernel):
    x,u,a = left
    y,v,b = right
    g = x.new_tensor([1./kernel.kernel_width**2])
    if a is None:
        return current_rows_fn(x,u,y,v,g,left is right)
    return varifold_rows(x,a,u,y,b,v,g,left is right)
"""


@pytest.mark.parametrize("analytical_rows", [False, True])
def test_native_tiled_full_values_and_gradients(tmp_path, analytical_rows):
    python = os.environ.get("DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON")
    if not python:
        pytest.skip("Set DIFFEOFORGE_NUMERICAL_REFERENCE_PYTHON for the pinned reference")
    path = tmp_path / "blocks.py"
    source = prod.native_source({"runtime": {
        "production_profile": prod.PROFILE, "surface_reduction": blocks.PROFILE,
        "device": "cpu", "kernel_backend": "torch",
    }})
    if analytical_rows:
        from diffeoforge.reference_production_keops import DENSE

        source += DENSE.split("def install_dense():")[0] + _ROW_CHECK
    path.write_text(source + _CHECK, encoding="utf-8")
    subprocess.run([python, "-B", str(path)], cwd=tmp_path, check=True, timeout=120,
                   **hidden_windows_process_kwargs())
