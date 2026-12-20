"""Verify the sealed local optimizer scope independently of GPU availability."""

import ast
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_adaptive_surface_precision import action
from test_reference_finite_accepted_guard import config_fixture, render
from wsl_preview import simulate_wsl_preview

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import reference_surface_gather as surface
from diffeoforge import reference_varifold as fused
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.runs import prepare_run, verify_prepared_run


def _config(tmp_path, *, residual=True):
    config = config_fixture(tmp_path, warm=False)
    config["runtime"].update(device="cuda", kernel_backend="keops",
                             launcher=dict(type="wsl", distribution="Ubuntu",
                                           executable="/bin/deformetrica"))
    config["model"]["attachment"]["type"] = "varifold"
    if residual:
        entry = config["project"]["parameter_provenance"]["regional_fit"]
        path = Path(entry["manifest"])
        plan = json.loads(path.read_bytes())
        manifest = tmp_path / "manifest.json"
        manifest.write_text("{}")
        seed = path.parent / "residual-source.vtk"
        seed.write_bytes((tmp_path / "source.vtk").read_bytes())
        plan["residual"] = dict(
            original_template_sha256=plan["template_sha256"],
            parent_run=str(tmp_path), parent_manifest_sha256=sha256_file(manifest),
            source=dict(copy=seed.name, sha256=sha256_file(seed), bytes=seed.stat().st_size))
        path.write_text(json.dumps(plan))
        entry["sha256"] = sha256_file(path)
    record = action(policy.WIDTH_PROBES)
    record["guided"]["strategy"]["adaptive_fit"]["contract"].update(
        execution_profile=fused.LOCAL_PROFILE, global_limits=dict(p95=.01, p99=.02))
    surface.prepare_candidate(config, record)
    return config


def _module(path="fused_varifold.py"):
    namespace = {"__file__": str(path)}
    tree = ast.parse(fused.LOCAL_SOURCE, feature_version=(3, 8))
    exec(compile(tree, str(path), "exec"), namespace)
    return namespace


def test_v1_byte_identity_and_v2_no_unprotected_start(tmp_path):
    assert hashlib.sha256(fused.source_for(fused.PROFILE)).hexdigest() == (
        "413b1bba44419b64437f0e031e5a0004e9b8326de72de155e4557a9f15b0b03e")
    with pytest.raises(ConfigurationError, match="residual"):
        render(_config(tmp_path, residual=False))


def test_local_hook_runs_only_on_sealed_material_and_keeps_real_export(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    config = _config(tmp_path)
    path = tmp_path / "local.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    simulate_wsl_preview(monkeypatch, tmp_path)
    run = prepare_run(path, run_id="local")
    manifest = verify_prepared_run(run)
    assert manifest["command_preview"]["argv"][0] == "wsl.exe"
    engine = run / "engine"
    asset = engine / "fused_varifold.py"
    assert asset.read_bytes() == fused.LOCAL_SOURCE
    rows = {r["path"]: r for r in manifest["protected_artifacts"]}
    sealed = json.loads((engine / "guard-policy.json").read_bytes())
    context = SimpleNamespace(
        root=run, engine=engine, manifest=manifest, policy=sealed, protected=rows,
        verify_content=lambda: None,
    )
    module = _module(asset)
    terms, weights, _ = module["local_contract"](context)
    assert terms == ["varifold", "varifold", "landmark"]
    calls = []

    class Attachment:
        def __init__(self, types, kernels):
            self.attachment_types = types
            self.kernels = kernels

        def compute_weighted_distance(self, data, src, dst, inverse_weights):
            calls.append((self.kernels, src.object_list, dst.object_list, inverse_weights))
            return data["landmark_points"].square().sum()

        def compute_distances(self, data, src, dst):
            return data["landmark_points"].sum()

    obj = SimpleNamespace(get_number_of_points=lambda: 3)
    src = SimpleNamespace(object_list=[obj, obj, obj])
    dst = SimpleNamespace(object_list=["whole target", "focus", "protected"])
    points = torch.arange(27, dtype=torch.float64).reshape(-1, 3).requires_grad_()
    data = {"landmark_points": points}
    compute = Attachment.compute_distances
    monkeypatch.setitem(
        sys.modules, "deformetrica.core.model_tools.attachments.multi_object_attachment",
        SimpleNamespace(MultiObjectAttachment=Attachment))
    module["patch"] = lambda: None
    (run / "output").mkdir(exist_ok=True)
    module["install"](context)
    with pytest.raises(ValueError):
        fused.verify_receipt(run, config)
    op = Attachment(terms, ["global", "detail", "guard"])
    with pytest.raises(ValueError, match="weights"):
        op.compute_weighted_distance(data, src, dst, weights[::-1])
    assert not calls
    value = op.compute_weighted_distance(data, src, dst, weights)
    assert calls == [(["detail", "guard"], [obj, obj], ["focus", "protected"], weights[1:])]
    value.backward()
    assert torch.count_nonzero(points.grad[:3]).item() == 0
    assert torch.equal(points.grad[3:], 2 * points[3:])
    assert Attachment.compute_distances is compute
    assert op.compute_distances(data, src, dst) == points.sum()
    assert op.compute_weighted_distance(data, src, dst, weights) == value
    fused.verify_receipt(run, config)
    receipt = run / "output" / fused.RECEIPT
    receipt.write_text(json.dumps(dict(json.loads(receipt.read_bytes()), export="partial")))
    with pytest.raises(ValueError):
        fused.verify_receipt(run, config)
    xml = engine / "model.xml"
    xml.write_bytes(xml.read_bytes().replace(b'id="protect"', b'id="swap"'))
    with pytest.raises(ValueError, match="order"):
        module["local_contract"](context)
