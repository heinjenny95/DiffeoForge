"""Exercise the actual guarded reduction payload, without a GPU or a fit."""

import ast
import copy
import hashlib
import json
from types import SimpleNamespace

import pytest
import yaml
from test_adaptive_surface_precision import action
from test_reference_finite_accepted_guard import config_fixture, render
from wsl_preview import simulate_wsl_preview

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import reference_surface_gather as surface
from diffeoforge import reference_varifold as fused
from diffeoforge.runs import prepare_run, verify_prepared_run


def _module(path="fused_varifold.py", source=fused.SOURCE):
    namespace = {"__file__": str(path)}
    tree = ast.parse(source, feature_version=(3, 8))
    exec(compile(tree, str(path), "exec"), namespace)
    return namespace


@pytest.mark.parametrize("method,profile,payload", [
    ("current", fused.CURRENT_PROFILE, fused.CURRENT_SOURCE),
    ("varifold", fused.PROFILE, fused.SOURCE),
], ids=["current", "varifold"])
def test_binding_and_legacy_render(tmp_path, monkeypatch, method, profile, payload):
    config = config_fixture(tmp_path)
    config["runtime"].update(device="cuda", kernel_backend="keops",
                             launcher=dict(type="wsl", distribution="Ubuntu",
                                           executable="/bin/deformetrica"))
    config["model"]["attachment"]["type"] = method
    record = action(policy.ITERATIVE_PROBES)
    legacy = copy.deepcopy(config)
    surface.prepare_candidate(legacy, record)
    before = render(legacy)
    assert "fused_varifold.py" not in before
    assert b"fused_varifold" not in before["sitecustomize.py"]
    assert b"fused_varifold" not in before["guard-policy.json"]
    fused.verify_receipt(tmp_path, legacy)
    record["guided"]["strategy"]["adaptive_fit"]["contract"]["execution_profile"] = profile
    surface.prepare_candidate(config, record)
    after = render(config)
    assert set(after) - set(before) == {"fused_varifold.py"}
    for name in set(before) - {"guard-policy.json", "sitecustomize.py"}:
        assert before[name] == after[name]
    adapter = after["sitecustomize.py"]
    assert adapter.index(b"_df_gather_install(") < adapter.index(b"_df_varifold_install(")
    assert adapter.count(b"_df_varifold_install(") == 1

    path = tmp_path / "adaptive.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    simulate_wsl_preview(monkeypatch, tmp_path)
    run = prepare_run(path, run_id="adaptive")
    manifest = verify_prepared_run(run)
    assert manifest["command_preview"]["argv"][0] == "wsl.exe"
    engine = run / "engine"
    asset = engine / "fused_varifold.py"
    assert asset.read_bytes() == payload
    rows = {r["path"]: r for r in manifest["protected_artifacts"]}
    digest = hashlib.sha256(payload).hexdigest()
    assert rows["engine/fused_varifold.py"]["sha256"] == digest
    sealed = json.loads((engine / "guard-policy.json").read_bytes())
    assert sealed["fused_varifold"] == dict(profile=profile, sha256=digest)
    module = _module(asset, payload)
    calls = []
    module["patch"] = lambda: calls.append("installed")
    context = SimpleNamespace(
        root=run, engine=engine, manifest=manifest, policy=sealed, protected=rows,
        verify_content=lambda: calls.append("verified"),
    )
    (run / "output").mkdir(exist_ok=True)
    with pytest.raises(ValueError):
        fused.verify_receipt(run, config)
    sealed["fused_varifold"]["profile"] = "unknown"
    with pytest.raises(ValueError, match="binding"):
        module["install"](context)
    assert not calls
    sealed["fused_varifold"]["profile"] = profile
    module["install"](context)
    assert calls == ["verified", "installed"]
    fused.verify_receipt(run, config)
    receipt = run / "output/fused-varifold-runtime.json"
    valid = receipt.read_bytes()
    receipt.write_text("{}")
    with pytest.raises(ValueError):
        fused.verify_receipt(run, config)
    receipt.write_bytes(valid)
    asset.write_bytes(payload + b"\n")
    with pytest.raises(ValueError):
        fused.verify_receipt(run, config)
    with pytest.raises(ValueError, match="binding"):
        module["install"](context)


def test_gaussian_reverse_scratch_is_bounded():
    skew = _module()["skew"]
    assert skew(150_000, 270) and skew(150_000, 615)
    assert not skew(270, 270) and not skew(270, 150_000)
    assert not skew(300_000, 300_000)
    assert not skew(1_000_000, 1800) and not skew(100_000, 0)


@pytest.mark.parametrize("scale", [0.03, 1.0, 15.0])
@pytest.mark.parametrize("same", [True, False])
def test_first_order_matches_dense_autograd(scale, same):
    torch = pytest.importorskip("torch")
    rng = torch.Generator().manual_seed(627)

    def geometry(n, grad):
        points = torch.randn(n, 3, 3, generator=rng, dtype=torch.float64, requires_grad=grad)
        p, q, r = points.unbind(dim=1)
        centers = (p + q + r) / 3
        normals = torch.cross(q - p, r - p, dim=1) / 2
        area = torch.linalg.vector_norm(normals, dim=1)
        return points, (centers, area, normals / area[:, None])

    points, src = geometry(9, True)
    tgt = src if same else geometry(13, False)[1]
    gamma = torch.tensor([scale], dtype=torch.float64)

    def moments(g, x, y, u, v, b, device_id):
        assert device_id == -1
        delta = x[:, None, :] - y[None, :, :]
        weights = torch.exp(-g * delta.square().sum(2)) * b.T
        cosine = u @ v.T
        terms = weights * cosine.square()
        return torch.cat((terms.sum(1, keepdim=True), (terms[:, :, None] * delta).sum(1),
                          (weights * cosine) @ v), dim=1)

    product = _module()["first_order"](torch, moments)
    actual = product(*src, *tgt, gamma, same)
    x, a, u = src
    y, b, v = tgt
    distances = (x[:, None, :] - y[None, :, :]).square().sum(2)
    expected = (a[:, None] * b * (u @ v.T).square() * torch.exp(-gamma * distances)).sum()
    assert torch.allclose(actual, expected, rtol=2e-14, atol=2e-14)
    dx, = torch.autograd.grad(-3.7 * actual, points, retain_graph=True)
    ref, = torch.autograd.grad(-3.7 * expected, points)
    assert torch.allclose(dx, ref, rtol=2e-12, atol=2e-12)
