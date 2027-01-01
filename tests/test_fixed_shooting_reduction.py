"""Replaying a pilot must keep the actual reduction sealed by preparation."""

import json

import pytest
import yaml
from test_production_surface_profile import fresh

from diffeoforge import reference_surface_blocks as blocks
from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_fixed_shooting import _verified_shooting_config
from diffeoforge.runs import prepare_run


def test_replay_unbound_candidate_uses_the_sealed_run(tmp_path):
    path, config = fresh(tmp_path)
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    run = prepare_run(path, run_id="pilot")
    seed = {"source_manifest_sha256": sha256_file(run / "manifest.json")}
    bound = _verified_shooting_config(config, run, seed)
    assert bound["runtime"]["surface_reduction"] == blocks.PROFILE
    assert "surface_reduction" not in config["runtime"]
    with pytest.raises(ConfigurationError, match="source manifest changed"):
        _verified_shooting_config(config, run, {"source_manifest_sha256": "0" * 64})
    bound["runtime"]["surface_reduction"] = blocks.PREVIOUS
    with pytest.raises(ConfigurationError, match="incompatible"):
        _verified_shooting_config(bound, run, seed)
    (run / "engine/sitecustomize.py").write_text("", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="incompatible"):
        _verified_shooting_config(config, run, seed)


@pytest.mark.parametrize("name", ["model.xml", "optimization_parameters.xml", "sitecustomize.py"])
@pytest.mark.parametrize("change", ["append", "same-length", "missing-row", "duplicate-row"])
def test_replay_checks_every_engine_byte_and_binding(tmp_path, name, change):
    path, config = fresh(tmp_path)
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    run = prepare_run(path, run_id="pilot")
    manifest = run / "manifest.json"
    target = run / "engine" / name
    if change in {"missing-row", "duplicate-row"}:
        content = json.loads(manifest.read_bytes())
        rows = content["protected_artifacts"]
        row = next(r for r in rows if r["path"] == f"engine/{name}")
        if change == "missing-row":
            rows.remove(row)
        else:
            rows.append(row)
        manifest.write_text(json.dumps(content), encoding="utf-8")
    else:
        data = target.read_bytes()
        target.write_bytes(data + b"\n" if change == "append" else data[:-1] + b"!")
    seed = {"source_manifest_sha256": sha256_file(manifest)}
    with pytest.raises(ConfigurationError, match=name):
        _verified_shooting_config(config, run, seed)


@pytest.mark.parametrize("profile", [None, blocks.PREVIOUS])
def test_replay_keeps_historical_arithmetic(tmp_path, profile):
    path, config = fresh(tmp_path)
    if profile is None:
        config = load_config(path)
    else:
        config["runtime"]["surface_reduction"] = profile
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        del config["runtime"]["surface_reduction"]
    run = prepare_run(path, run_id="pilot")
    seed = {"source_manifest_sha256": sha256_file(run / "manifest.json")}
    bound = _verified_shooting_config(config, run, seed)
    assert bound["runtime"].get("surface_reduction") == profile
