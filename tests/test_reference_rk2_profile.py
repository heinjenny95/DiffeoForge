"""Bind fresh CPU RK2 trials to the right integrator, including their input fields."""

import ast
import hashlib
import json
from types import SimpleNamespace

import pytest
import yaml
from test_reference_current_precision import corrected
from test_reference_numerical_profile import experiment, reseal

from diffeoforge import reference_numerical_profile as profile
from diffeoforge import reference_pca_deformations as pca
from diffeoforge import regional_evaluation, runs
from diffeoforge.backends.deformetrica_reference import (
    build_shooting_command,
    generate_resume_optimization_file,
    validate_reference_config,
)
from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_final_export_recovery import prepare_final_export
from diffeoforge.reference_fixed_shooting import shoot
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.reference_rk2 import DOUBLE_EXPORT, SOURCE


def trial(tmp_path, double):
    path = (corrected if double else experiment)(tmp_path)
    config = load_config(path)
    config["runtime"]["numerical_profile"]["version"] = (
        "current-cpu-f64-rk2-v1" if double else "current-cpu-rk2-v1"
    )
    config["model"]["deformation"]["timepoints"] = 2
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def test_prior_float64_observer_is_unchanged(tmp_path):
    observer = profile.observer(load_config(corrected(tmp_path)))
    assert hashlib.sha256(observer.encode()).hexdigest() == (
        "d8b21eb1ff0fad81688022e2e211e675ad555db06f2ed4c7eac2971e01f8201a"
    )


@pytest.mark.parametrize("double", [False, True])
def test_preparation_binds_integrator_and_precision_independently(tmp_path, double):
    path = trial(tmp_path, double)
    plan = plan_reference_preparation(path, run_id="corrected")
    run = runs.prepare_run_against_plan(path, plan)
    manifest = runs.verify_prepared_run(run)
    contract = json.loads((run / profile.CONTRACT).read_bytes())
    assert contract["timepoints"] == 2
    assert contract["solver"] == "rk2"
    assert contract["transport"] == "heun_stored_endpoints"
    assert contract["rk2_adapter_sha256"] == hashlib.sha256(SOURCE.encode()).hexdigest()
    assert (
        contract["precision"]
        == contract["target_geometry_precision"]
        == ("float64" if double else "float32")
    )
    assert ("current_adapter_sha256" in contract) == double
    assert ("surface_export_sha256" in contract) == double
    if double:
        export_digest = hashlib.sha256(DOUBLE_EXPORT.encode()).hexdigest()
        assert contract["surface_export_sha256"] == export_digest
    hook = (run / "engine/sitecustomize.py").read_text(encoding="utf-8")
    ast.parse(hook, feature_version=(3, 8))
    assert repr(SOURCE) in hook and "_df_rk2['install'](require_rk2=True)" in hook
    assert ("_df_current['install']()" in hook) == double
    assert (repr(DOUBLE_EXPORT) in hook) == double
    assert b"<use-rk2>On</use-rk2>" in (run / "engine/optimization_parameters.xml").read_bytes()
    config = manifest["effective_config"]
    start = dict(
        version=profile.FLOAT64_VERSION if double else profile.VERSION,
        contract_sha256=sha256_file(run / profile.CONTRACT),
        initial_log_likelihood=-1.125,
    )
    (run / profile.START).write_bytes(json.dumps(start, sort_keys=True).encode())
    assert not profile.verify_start(run, config)
    start["version"] = config["runtime"]["numerical_profile"]["version"]
    (run / profile.START).write_bytes(json.dumps(start, sort_keys=True).encode())
    assert profile.verify_start(run, config)


@pytest.mark.parametrize("double", [False, True])
@pytest.mark.parametrize("change", ["euler", "one_point", "precision"])
def test_profile_rejects_mixed_settings(tmp_path, double, change):
    path = trial(tmp_path, double)
    config = load_config(path)
    if change == "precision":
        config["runtime"]["precision"] = "float32" if double else "float64"
    elif change == "euler":
        config["model"]["deformation"]["use_rk2"] = False
    else:
        config["model"]["deformation"]["timepoints"] = 1
    for validate in (validate_schema, validate_reference_config):
        with pytest.raises(ConfigurationError):
            validate(config)


def test_combined_profile_rejects_float32_template(tmp_path):
    path = trial(tmp_path, True)
    mesh = tmp_path / "meshes/template.vtk"
    mesh.write_bytes(mesh.read_bytes().replace(b"POINTS 4 double", b"POINTS 4 float"))
    with pytest.raises(ConfigurationError, match="VTK POINTS double"):
        runs.prepare_run(path, run_id="rounded")


@pytest.mark.parametrize("double", [False, True])
def test_no_fallback_to_historical_integrator_on_resume_or_shooting(tmp_path, double):
    run = runs.prepare_run(trial(tmp_path, double), run_id="corrected")
    config = runs.verify_prepared_run(run)["effective_config"]
    with pytest.raises(ConfigurationError, match="fresh"):
        runs.prepare_resume_run(run, run_id="retry")
    with pytest.raises(ConfigurationError, match="fresh"):
        prepare_final_export(run, run_id="export")
    with pytest.raises(ConfigurationError, match="fresh"):
        generate_resume_optimization_file(config, tmp_path / "resume.xml")
    with pytest.raises(ConfigurationError, match="fresh"):
        build_shooting_command(config, run, verified_grid=True)
    if not double:
        del config["runtime"]["numerical_profile"]
        with pytest.raises(ConfigurationError, match="fresh"):
            build_shooting_command(config, run)
    assert not (tmp_path / "resume.xml").exists()
    assert not (run.parent / "export").exists()
    assert not (run.parent / "retry").exists()


@pytest.mark.parametrize("marker", [profile.CONTRACT, profile.START])
def test_source_proof_blocks_shooting_under_a_different_config(tmp_path, monkeypatch, marker):
    source = tmp_path / "source"
    proof = source / marker
    proof.parent.mkdir(parents=True)
    proof.write_bytes(b"{}")
    seed = {"source_run_directory": str(source)}
    destination = tmp_path / "replay"
    config = {"runtime": {}}
    with pytest.raises(ConfigurationError, match="fresh"):
        shoot(config, tmp_path, seed, destination, 10)
    with pytest.raises(ConfigurationError, match="fresh"):
        regional_evaluation._shoot(
            config,
            None,
            seed,
            destination,
            10,
            None,
            point_cloud=False,
            cache={},
            cancelled=lambda: False,
            event_callback=None,
        )
    monkeypatch.setattr(
        pca,
        "verify_reference_pca_deformation_design",
        lambda *args, **kw: {
            "design_version": "0.2",
            "source": {"run_directory": str(source)},
        },
    )
    report = SimpleNamespace(manifest={"effective_config": config})
    monkeypatch.setattr(
        pca, "load_reference_momenta", lambda run: SimpleNamespace(run_report=report)
    )
    with pytest.raises(ConfigurationError, match="fresh"):
        pca.execute_reference_pca_deformation_design(tmp_path, destination)
    assert not destination.exists()


def test_experiment_in_prefix_cannot_reuse_a_cached_endpoint(tmp_path, monkeypatch):
    source = tmp_path / "source"
    marker = source / profile.CONTRACT
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"{}")
    destination = tmp_path / "cached"
    seed = {"source_run_directory": str(tmp_path / "ordinary")}
    prefix = {"source_run": str(source)}
    monkeypatch.setattr(regional_evaluation, "field_inputs", lambda run, cache: None)
    with pytest.raises(ConfigurationError, match="fresh"):
        regional_evaluation._shoot(
            {},
            None,
            seed,
            destination,
            10,
            prefix,
            point_cloud=False,
            cache={},
            cancelled=lambda: False,
            event_callback=None,
        )
    assert not destination.exists()


def test_resealed_hook_cannot_remove_rk2_adapter(tmp_path):
    run = runs.prepare_run(trial(tmp_path, True), run_id="corrected")
    manifest = runs.verify_prepared_run(run)
    hook = run / "engine/sitecustomize.py"
    hook.write_bytes(hook.read_bytes().replace(b"_df_rk2['install'](require_rk2=True)", b"pass"))
    artifacts = manifest["protected_artifacts"]
    for path in (hook, run / profile.CONTRACT):
        if path != hook:
            path.write_bytes(profile.contract(manifest["effective_config"], artifacts))
        row = next(item for item in artifacts if item["path"] == path.relative_to(run).as_posix())
        row.update(sha256=sha256_file(path), bytes=path.stat().st_size)
    reseal(run, manifest)
    with pytest.raises(ConfigurationError, match="engine differs"):
        runs.verify_prepared_run(run)
