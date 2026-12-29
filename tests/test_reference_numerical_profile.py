"""Opt-in numerical baseline, preparation, immutable inputs and launch evidence."""

import ast
import json
import subprocess
import sys
from copy import deepcopy

import pytest
import yaml
from test_runs import _run_tree, abandon_prepared_run, write_run_config

from diffeoforge import reference_numerical_profile as baseline
from diffeoforge import runs
from diffeoforge.backends import CommandSpec
from diffeoforge.backends.deformetrica_reference import (
    build_shooting_command,
    generate_resume_optimization_file,
    validate_reference_config,
)
from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.desktop.resumable_results import (
    discover_abandoned_reference_runs,
    inspect_resumable_reference_runs,
    recover_abandoned_reference_run,
)
from diffeoforge.desktop.run_location import (
    RunLookupPurpose,
    describe_run_location,
    explain_missing_run,
)
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_final_export_recovery import prepare_final_export
from diffeoforge.reference_preparation_plan import plan_reference_preparation
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs


def experiment(tmp_path, *, rk2=True, warm=False, version="current-cpu-baseline-v1"):
    path = write_run_config(tmp_path)
    config = load_config(path)
    config["runtime"].update(
        kernel_backend="torch",
        threads=1,
        numerical_profile={"version": version, "initial_log_likelihood": -1.125},
    )
    if version in (baseline.FLOAT64_VERSION, baseline.FLOAT64_RK2_VERSION):
        config["runtime"]["precision"] = "float64"
        for mesh in (tmp_path / "meshes").glob("*.vtk"):
            mesh.write_bytes(mesh.read_bytes().replace(b"POINTS 4 float", b"POINTS 4 double"))
    config["optimization"]["max_iterations"] = 100
    deformation = config["model"]["deformation"]
    deformation.update(timepoints=10, use_rk2=rk2)
    if warm:
        (tmp_path / "cp.txt").write_text("0 0 0\n")
        (tmp_path / "p.txt").write_text("2 1 3\n0 0 0\n0.1 0 0\n")
        deformation.update(
            initial_control_points="cp.txt",
            initial_momenta="p.txt",
            initial_momenta_subjects=["subject-a.vtk", "subject-b.vtk"],
        )
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def reseal(run, manifest):
    path = run / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (run / "manifest.sha256").write_text(sha256_file(path), encoding="ascii")


@pytest.mark.parametrize("rk2", [True, False])
@pytest.mark.parametrize("warm", [True, False])
def test_baseline_plan_matches_protected_assets_without_changing_xml(tmp_path, rk2, warm):
    path = experiment(tmp_path, rk2=rk2, warm=warm)
    plan = plan_reference_preparation(path, run_id="baseline")
    run = runs.prepare_run_against_plan(path, plan)
    manifest = runs.verify_prepared_run(run)
    actual = (run / baseline.CONTRACT).read_bytes()
    item = next(p for p in plan["protected_files"] if p["path"] == baseline.CONTRACT)
    assert item["content_utf8"].encode() == actual
    record = json.loads(actual)
    assert record["profile"] == load_config(path)["runtime"]["numerical_profile"]
    assert record["solver"] == ("rk2" if rk2 else "euler")
    assert record["timepoints"] == 10 and record["seed"] == 20260715
    assert record["optimization"] == manifest["effective_config"]["optimization"]
    assert record["target_geometry_precision"] == record["precision"] == "float32"
    assert record["backend"] == baseline.BACKEND
    assert record["backend"]["sources_sha256"] == (
        "6a1ba4a861148cdad3f7a3ca0b7817dc7c5a64a2a307fcc0973cc7e015637be5"
    )
    inputs = [r for r in record["artifacts"] if r["path"].startswith("input/")]
    expected = [
        "input/template/template.vtk",
        "input/subjects/subject-a.vtk",
        "input/subjects/subject-b.vtk",
    ]
    if warm:
        expected.extend(("input/control-points/cp.txt", "input/momenta/p.txt"))
    assert [r["path"] for r in inputs] == expected
    assert all(sha256_file(run / r["path"]) == r["sha256"] for r in inputs)
    ast.parse((run / "engine/sitecustomize.py").read_text(), feature_version=(3, 8))
    # Removing the explicit opt-in from a new configuration restores legacy output.
    config = load_config(path)
    del config["runtime"]["numerical_profile"]
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    historical = runs.prepare_run(path, run_id="legacy")
    assert not (historical / baseline.CONTRACT).exists()
    assert b"_df_baseline" not in (historical / "engine/sitecustomize.py").read_bytes()
    for xml in (run / "engine").glob("*.xml"):
        assert xml.read_bytes() == (historical / "engine" / xml.name).read_bytes()
    assert runs.verify_prepared_run(run) == manifest


@pytest.mark.parametrize(
    "section,key,bad",
    [
        ("runtime", "precision", "float64"),
        ("runtime", "threads", 2),
        ("runtime", "device", "cuda"),
        ("runtime", "kernel_backend", "keops"),
        ("optimization", "max_iterations", 101),
        ("optimization", "max_line_search_iterations", 11),
        ("optimization", "convergence_tolerance", 0.001),
        ("optimization", "method", "lbfgs"),
        ("optimization", "freeze_template", True),
        ("optimization", "freeze_control_points", True),
        ("output", "checkpoint_mode", "native_full_outputs"),
        ("attachment", "type", "varifold"),
        ("runtime", "numerical_profile", None),
        ("runtime", "numerical_profile", {"version": baseline.VERSION}),
        ("profile", "initial_log_likelihood", True),
        ("profile", "initial_log_likelihood", 1.0),
        ("profile", "initial_log_likelihood", float("nan")),
        ("profile", "version", "current-cpu-baseline-v2"),
        ("profile", "promote", True),
    ],
)
def test_schema_and_direct_adapter_reject_incompatible_profile(tmp_path, section, key, bad):
    config = load_config(experiment(tmp_path))
    parts = dict(
        config,
        attachment=config["model"]["attachment"],
        profile=config["runtime"]["numerical_profile"],
    )
    parts[section][key] = bad
    with pytest.raises(ConfigurationError):
        validate_schema(config)
    with pytest.raises(ConfigurationError):
        validate_reference_config(config)


@pytest.mark.parametrize("change", ["remove", "order", "seed", "start", "cp", "xml", "solver"])
def test_profile_drift_rejected_even_with_new_manifest_checksum(tmp_path, change):
    run = runs.prepare_run(experiment(tmp_path, warm=True), run_id="profile")
    manifest = runs.verify_prepared_run(run)
    runtime = manifest["effective_config"]["runtime"]
    if change == "remove":
        del runtime["numerical_profile"]
    elif change == "order":
        manifest["inputs"][1:] = reversed(manifest["inputs"][1:])
    elif change == "seed":
        runtime["random_seed"] += 1
    elif change == "start":
        runtime["numerical_profile"]["initial_log_likelihood"] -= 1e-8
    elif change == "solver":
        manifest["effective_config"]["model"]["deformation"]["use_rk2"] = False
    else:
        name = "input/control-points/cp.txt" if change == "cp" else "engine/model.xml"
        path = run / name
        path.write_bytes(path.read_bytes() + b"\n")
        item = next(r for r in manifest["protected_artifacts"] if r["path"] == name)
        item.update(bytes=path.stat().st_size, sha256=sha256_file(path))
    reseal(run, manifest)
    before = _run_tree(run)
    with pytest.raises(ConfigurationError, match="Numerical experiment"):
        runs.execute_run(run)
    assert _run_tree(run) == before


def test_cannot_opt_in_on_legacy_run_or_resume_experiment(tmp_path):
    path = experiment(tmp_path)
    trial = runs.prepare_run(path, run_id="profile")
    config = load_config(path)
    before = _run_tree(trial)
    with pytest.raises(ConfigurationError, match="fresh"):
        runs.prepare_resume_run(trial, run_id="resume")
    with pytest.raises(ConfigurationError, match="fresh"):
        generate_resume_optimization_file(config, tmp_path / "resume.xml")
    with pytest.raises(ConfigurationError, match="fresh"):
        build_shooting_command(config, trial)
    assert not (trial.parent / "resume").exists()
    assert not (tmp_path / "resume.xml").exists()
    assert _run_tree(trial) == before
    declaration = config["runtime"].pop("numerical_profile")
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    legacy = runs.prepare_run(path, run_id="historical")
    manifest = runs.verify_prepared_run(legacy)
    manifest["effective_config"]["runtime"]["numerical_profile"] = declaration
    reseal(legacy, manifest)
    with pytest.raises(ConfigurationError, match="contract mismatch"):
        runs.inspect_resume_source(legacy)


def probe():
    return dict(
        probe_status="verified",
        packages=dict(baseline.BACKEND["packages"]),
        numerical_backend=deepcopy(baseline.BACKEND),
    )


def _synthetic_backend(monkeypatch, script):
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda config: probe())
    monkeypatch.setattr(
        runs,
        "build_command",
        lambda config, path: CommandSpec(
            argv=(sys.executable, "-I", "-c", script),
            working_directory=str(path),
            environment={"MKL_CBWR": "COMPATIBLE"},
        ),
    )


@pytest.mark.parametrize(
    "version",
    [
        baseline.VERSION,
        baseline.FLOAT64_VERSION,
        baseline.RK2_VERSION,
        baseline.FLOAT64_RK2_VERSION,
    ],
)
def test_interrupt_after_checkpoint_blocks_resume_and_promotion(tmp_path, monkeypatch, version):
    source = runs.prepare_run(experiment(tmp_path, version=version), run_id="trial")
    start = dict(
        version=version,
        initial_log_likelihood=-1.125,
        contract_sha256=sha256_file(source / baseline.CONTRACT),
    )
    # Exercise process interruption and terminal publication with a tiny synthetic backend.
    script = f"""
from pathlib import Path
import time
Path({baseline.START!r}).write_bytes({json.dumps(start, sort_keys=True).encode()!r})
partial = Path("output/partial")
partial.write_bytes(b"synthetic-checkpoint")
partial.rename("output/deformetrica-state.p")
time.sleep(10)
"""
    _synthetic_backend(monkeypatch, script)
    checkpoint = source / "output/deformetrica-state.p"
    assert runs.execute_run(source, cancel_requested=checkpoint.is_file) == 130
    status = runs.run_status(source)
    assert status["status"] == "interrupted" and status["result"]["checkpoint"]["available"]
    assert checkpoint.read_bytes() == b"synthetic-checkpoint"
    before = _run_tree(source)
    with pytest.raises(ConfigurationError, match="fresh"):
        runs.prepare_resume_run(source, run_id="resume")
    with pytest.raises(ConfigurationError, match="fresh"):
        runs.prepare_resume_run(source, run_id="promote", precision="float64")
    with pytest.raises(ConfigurationError, match="fresh"):
        prepare_final_export(source, run_id="export")
    with pytest.raises(ConfigurationError, match="first execution"):
        runs.execute_run(source)
    assert _run_tree(source) == before
    assert not any((source.parent / name).exists() for name in ("resume", "promote", "export"))


@pytest.mark.parametrize("trial", [False, True])
def test_desktop_recovery_preserves_checkpoint_and_respects_profile(tmp_path, trial):
    if trial:
        config = experiment(tmp_path, version=baseline.FLOAT64_RK2_VERSION)
    else:
        config = write_run_config(tmp_path)
    source = runs.prepare_run(config, run_id="crashed")
    checkpoint = b"synthetic-checkpoint"
    abandon_prepared_run(source, checkpoint=checkpoint)
    (abandoned,) = discover_abandoned_reference_runs(source)
    recovered = recover_abandoned_reference_run(abandoned, reason="synthetic interruption")
    assert recovered.terminal_status == runs.run_status(source)["status"] == "interrupted"
    assert (source / "output/deformetrica-state.p").read_bytes() == checkpoint
    assert recovered.fresh_run_required is trial
    inspected = inspect_resumable_reference_runs(source)
    advice = explain_missing_run(RunLookupPurpose.OPEN_COMPLETED, describe_run_location(source))
    if trial:
        assert recovered.resumable is None and not inspected.runs
        assert "fresh" in inspected.rejected[0].reason
        assert "fresh run" in advice and "Resume interrupted run" not in advice
    else:
        assert "Resume interrupted run" in advice
        assert recovered.resumable is not None and inspected.runs == (recovered.resumable,)
        successor = runs.prepare_resume_run(source, run_id="ordinary-successor")
        assert (successor / "resume/source-checkpoint.p").read_bytes() == checkpoint


def test_switching_valid_profiles_after_crash_blocks_recovery_before_writes(tmp_path):
    source = runs.prepare_run(experiment(tmp_path, version=baseline.RK2_VERSION), run_id="trial")
    manifest = runs.verify_prepared_run(source)
    abandon_prepared_run(source, checkpoint=b"synthetic-checkpoint")
    (abandoned,) = discover_abandoned_reference_runs(source)
    manifest["effective_config"]["runtime"]["numerical_profile"]["version"] = baseline.VERSION
    reseal(source, manifest)
    before = _run_tree(source)
    with pytest.raises(ConfigurationError, match="contract mismatch"):
        recover_abandoned_reference_run(abandoned, reason="synthetic interruption")
    assert _run_tree(source) == before


@pytest.mark.parametrize(
    "marker",
    [
        baseline.START,
        "engine/sitecustomize.py",
        "config/source-config.yaml",
        "config/effective-config.yaml",
    ],
)
@pytest.mark.parametrize("terminal", [False, True])
def test_remaining_experiment_marker_blocks_recovery_and_resume(tmp_path, marker, terminal):
    path = experiment(tmp_path)
    trial = runs.prepare_run(path, run_id="trial")
    config = load_config(path)
    del config["runtime"]["numerical_profile"]
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    source = runs.prepare_run(path, run_id="ordinary")
    manifest = runs.verify_prepared_run(source)
    abandon_prepared_run(source, checkpoint=b"synthetic-checkpoint")
    if terminal:
        runs.recover_run(source, reason="synthetic interruption", confirm_process_stopped=True)
        assert runs.inspect_resume_source(source).terminal_status == "interrupted"
    # Isolate each piece of evidence even when the remaining files look entirely historical.
    proof = source / marker
    if marker == baseline.START:
        proof.write_bytes(b"{}")
    else:
        proof.write_bytes((trial / marker).read_bytes())
        item = next(row for row in manifest["protected_artifacts"] if row["path"] == marker)
        item.update(sha256=sha256_file(proof), bytes=proof.stat().st_size)
        if marker == "config/source-config.yaml":
            manifest["source_config"]["sha256"] = item["sha256"]
        reseal(source, manifest)
    before = _run_tree(source)
    with pytest.raises(ConfigurationError, match="Numerical experiment"):
        if terminal:
            runs.prepare_resume_run(source, run_id="resume")
        else:
            runs.recover_run(source, reason="synthetic interruption", confirm_process_stopped=True)
    with pytest.raises(ConfigurationError, match="fresh"):
        build_shooting_command(config, source)
    assert not (source.parent / "resume").exists()
    assert _run_tree(source) == before


@pytest.mark.parametrize("defect", ["missing", "no_probe", "sources", "package", "torch"])
def test_profile_requires_verified_environment_before_start(tmp_path, monkeypatch, defect):
    trial = runs.prepare_run(experiment(tmp_path), run_id="profile")
    evidence = probe()
    if defect == "missing":
        del evidence["numerical_backend"]
    elif defect == "no_probe":
        evidence["probe_status"] = "not_available"
    elif defect == "sources":
        evidence["numerical_backend"]["sources_sha256"] = "0" * 64
    elif defect == "package":
        evidence["packages"]["numpy"] = "2.0.0"
    else:
        evidence["numerical_backend"]["packages"]["torch"] = "1.6.0"
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda config: evidence)
    before = _run_tree(trial)
    with pytest.raises(ConfigurationError, match="backend unavailable or changed"):
        runs.execute_run(trial)
    assert _run_tree(trial) == before


def test_no_success_without_native_start_record(tmp_path, monkeypatch):
    trial = runs.prepare_run(experiment(tmp_path), run_id="profile")
    _synthetic_backend(monkeypatch, "pass")
    with pytest.raises(ConfigurationError, match="numerical start record"):
        runs.execute_run(trial)
    assert runs.run_status(trial)["status"] == "failed"


def test_stripping_profile_and_asset_does_not_make_a_legacy_run(tmp_path):
    run = runs.prepare_run(experiment(tmp_path), run_id="baseline")
    manifest = runs.verify_prepared_run(run)
    del manifest["effective_config"]["runtime"]["numerical_profile"]
    manifest["protected_artifacts"] = [
        r for r in manifest["protected_artifacts"] if r["path"] != baseline.CONTRACT
    ]
    (run / baseline.CONTRACT).unlink()
    reseal(run, manifest)
    with pytest.raises(ConfigurationError, match="declaration was removed"):
        runs.verify_prepared_run(run)


@pytest.mark.parametrize("metadata", [{}, {"effective_config": {"project": {}}}])
def test_metadata_only_recovery_needs_no_runtime_but_detects_experiment(tmp_path, metadata):
    partial = dict(metadata, protected_artifacts=[])
    config = tmp_path / "config/source-config.yaml"
    config.parent.mkdir()
    config.write_text("# numerical_profile: comment only\nlegacy: true\n", encoding="utf-8")
    runs._verify_protected_artifacts(tmp_path, partial)
    asset = tmp_path / baseline.CONTRACT
    asset.parent.mkdir()
    asset.write_bytes(b"{}")
    with pytest.raises(ConfigurationError, match="contract mismatch"):
        runs._verify_protected_artifacts(tmp_path, partial)


@pytest.mark.parametrize("change", ["start", "binding", "backend"])
def test_completed_experiment_requires_original_start_and_backend(tmp_path, change):
    run = runs.prepare_run(experiment(tmp_path), run_id="baseline")
    manifest = runs.verify_prepared_run(run)
    result = {"status": "completed", "backend_environment": probe()}
    start = dict(
        version=baseline.VERSION,
        initial_log_likelihood=-1.125,
        contract_sha256=sha256_file(run / baseline.CONTRACT),
    )

    def publish():
        (run / "result.json").write_text(json.dumps(result), encoding="utf-8")
        (run / baseline.START).write_bytes(json.dumps(start, sort_keys=True).encode())

    publish()
    runs._verify_protected_artifacts(run, manifest)
    if change == "start":
        start["initial_log_likelihood"] -= 1e-10
    elif change == "binding":
        start["contract_sha256"] = "0" * 64
    else:
        result["backend_environment"]["numerical_backend"]["sources_sha256"] = "a" * 64
    publish()
    with pytest.raises(ConfigurationError, match="backend|start record"):
        runs._verify_protected_artifacts(run, manifest)


@pytest.mark.parametrize("case", ["match", "rounding", "resume", "changed_backend"])
def test_native_observer_checks_first_evaluation_only(tmp_path, monkeypatch, case):
    config = load_config(experiment(tmp_path))
    run = runs.prepare_run(tmp_path / "atlas.yaml", run_id="baseline")
    # Keep the fail-closed startup hook in a separate interpreter. Substitute
    # the tiny estimator and backend identity, exercising the real observer.
    stub = """
import sys, types, pathlib, hashlib, json
class Estimator:
    current_iteration = 0
    def _evaluate_model_fit(self, parameters, with_grad=False):
        return parameters
sys.modules["deformetrica.core.estimators.gradient_ascent"] = types.SimpleNamespace(
    GradientAscent=Estimator)
"""
    backend = {} if case == "changed_backend" else baseline.BACKEND
    monkeypatch.setattr(baseline, "_PROBE", f"def _df_baseline_backend(): return {backend!r}\n")
    script = (
        stub
        + baseline.observer(config)
        + f"""
estimator = Estimator()
estimator.current_iteration = {int(case == "resume")}
first = (-1., {-0.12500001 if case == "rounding" else -0.125}, object())
assert estimator._evaluate_model_fit(first, with_grad=True) is first
second = (-1., -0.1)
assert estimator._evaluate_model_fit(second) is second
"""
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", script],
        cwd=run,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        **hidden_windows_process_kwargs(),
    )
    if case == "match":
        assert result.returncode == 0, result.stderr
        assert baseline.verify_start(run, config)
    else:
        assert result.returncode != 0
        reason = "backend changed" if case == "changed_backend" else "starting objective mismatch"
        assert reason in result.stderr
        assert not (run / baseline.START).exists()
