from __future__ import annotations

import hashlib
import json
import pickle
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import diffeoforge.runs as runs
from diffeoforge.backends import CommandSpec, build_command
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_stop import (
    MORPHOSPACE_STABILITY,
    atlas_iteration_limit,
    stop_policy,
)
from diffeoforge.runs import (
    REFERENCE_ACTIVITY_INTERVAL_SECONDS,
    execute_run,
    inspect_abandoned_run,
    inspect_resume_source,
    iteration_extension_limit,
    parse_convergence,
    prepare_resume_run,
    prepare_run,
    recover_run,
    run_status,
    verify_prepared_run,
)


@pytest.mark.parametrize("event", ["transient", "persistent", "collision", "other"])
def test_windows_directory_publication_preserves_exclusivity(tmp_path, monkeypatch, event):
    source, target = tmp_path / "prepared", tmp_path / "run"
    source.mkdir()
    (source / "manifest").write_bytes(b"prepared")
    attempts, delays = [], []

    def rename(current, destination):
        assert (current, destination) == (source, target)
        attempts.append(current)
        if target.exists():
            raise FileExistsError("someone published first")
        if event == "transient" and len(attempts) > 1:
            return source.rename(target)
        error = PermissionError("access denied")
        error.winerror = 1314 if event == "other" else 5
        raise error

    def sleep(delay):
        delays.append(delay)
        if event == "collision":
            target.mkdir()
            (target / "manifest").write_bytes(b"existing")

    monkeypatch.setattr(runs, "os", SimpleNamespace(name="nt", rename=rename))
    monkeypatch.setattr(runs, "time", SimpleNamespace(sleep=sleep))
    if event == "transient":
        runs.publish_directory_exclusive(source, target)
        assert len(attempts) == 2 and not source.exists()
        assert (target / "manifest").read_bytes() == b"prepared"
    else:
        expected = ConfigurationError if event == "collision" else PermissionError
        with pytest.raises(expected):
            runs.publish_directory_exclusive(source, target)
        assert (source / "manifest").read_bytes() == b"prepared"
        if event == "collision":
            assert (target / "manifest").read_bytes() == b"existing"
            assert len(attempts) == 2
        else:
            assert not target.exists()
            assert len(attempts) == (4 if event == "persistent" else 1)
    assert len(delays) == len(attempts) - 1
    assert sum(delays) < 0.1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows preparation metadata")
def test_windows_preparation_environment_does_not_query_wmi(monkeypatch):
    def unexpected_platform_probe():
        pytest.fail("Windows preparation metadata must not call platform.platform()")

    monkeypatch.setattr(runs.platform, "platform", unexpected_platform_probe)
    version = ".".join(map(str, sys.getwindowsversion().platform_version))
    assert runs.preparation_environment()["platform"] == (
        f"Windows-{version} ({runs.sysconfig.get_platform()})"
    )


def write_tetrahedron(path: Path) -> Path:
    path.write_text(
        """# vtk DataFile Version 3.0
tetrahedron
ASCII
DATASET POLYDATA
POINTS 4 float
0 0 0
1 0 0
0 1 0
0 0 1
POLYGONS 4 16
3 0 2 1
3 0 1 3
3 1 2 3
3 2 0 3
""",
        encoding="ascii",
    )
    return path


def write_run_config(tmp_path: Path) -> Path:
    mesh_directory = tmp_path / "meshes"
    mesh_directory.mkdir()
    write_tetrahedron(mesh_directory / "template.vtk")
    write_tetrahedron(mesh_directory / "subject-a.vtk")
    write_tetrahedron(mesh_directory / "subject-b.vtk")
    config = {
        "schema_version": "0.1",
        "project": {"name": "immutable-test"},
        "input": {
            "directory": "./meshes",
            "subject_pattern": "subject-*.vtk",
            "template": "./meshes/template.vtk",
            "units": "unitless",
        },
        "model": {
            "type": "deterministic_atlas",
            "dimension": 3,
            "object_id": "surface",
            "attachment": {"type": "current", "kernel_width": 0.1},
            "deformation": {
                "kernel_width": 0.1,
                "timepoints": 5,
                "initial_control_point_spacing": 0.1,
                "use_rk2": False,
            },
            "noise_std": 0.05,
        },
        "optimization": {
            "method": "gradient_ascent",
            "max_iterations": 2,
            "initial_step_size": 0.01,
            "convergence_tolerance": 0.0001,
            "downsampling_factor": 1,
            "max_line_search_iterations": 10,
            "save_every_n_iterations": 100,
            "print_every_n_iterations": 1,
            "scale_initial_step_size": True,
            "use_sobolev_gradient": True,
            "sobolev_kernel_width_ratio": 1.0,
            "freeze_template": False,
            "freeze_control_points": False,
        },
        "runtime": {
            "backend": "deformetrica_reference",
            "device": "cpu",
            "threads": 2,
            "processes": 1,
            "precision": "float32",
            "random_seed": 20260715,
            "kernel_backend": "keops",
            "verbosity": "INFO",
            "launcher": {"type": "native", "executable": "deformetrica"},
        },
        "output": {"directory": "./runs", "retain_flow_meshes": True},
    }
    config_path = tmp_path / "atlas.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return config_path


def test_preparation_reuses_exact_preflight_inventory_with_fresh_hashes(tmp_path, monkeypatch):
    from diffeoforge.report import collect_preflight

    config = write_run_config(tmp_path)
    preflight = collect_preflight(config, cache_project=tmp_path)
    baseline = prepare_run(config, run_id="baseline")

    def forbid(*_args):
        raise AssertionError("Preparation must not parse the checked geometry again")

    monkeypatch.setattr(runs, "inspect_inputs", forbid)
    reused = prepare_run(config, run_id="reused", preflight=preflight)
    first, second = verify_prepared_run(baseline), verify_prepared_run(reused)
    assert first["inputs"] == second["inputs"]
    assert [a for a in first["protected_artifacts"] if a["path"].startswith("input/")] == [
        a for a in second["protected_artifacts"] if a["path"].startswith("input/")
    ]
    for key in ("model", "optimization", "runtime"):
        assert first["effective_config"][key] == second["effective_config"][key]


@pytest.mark.parametrize("change", ["mesh", "config", "cohort"])
def test_preparation_rejects_stale_preflight_before_creating_a_run(tmp_path, change):
    from diffeoforge.report import collect_preflight

    config = write_run_config(tmp_path)
    preflight = collect_preflight(config)
    if change == "mesh":
        path = tmp_path / "meshes/subject-a.vtk"
        path.write_text(path.read_text().replace("1 0 0", "2 0 0"))
    elif change == "config":
        value = yaml.safe_load(config.read_text())
        value["model"]["noise_std"] *= 2
        config.write_text(yaml.safe_dump(value))
    else:
        write_tetrahedron(tmp_path / "meshes/subject-c.vtk")
    with pytest.raises(ConfigurationError, match="preflight"):
        prepare_run(config, run_id="stale", preflight=preflight)
    assert not (tmp_path / "runs").exists()


def abandon_prepared_run(run_directory: Path, *, checkpoint: bytes | None = None) -> None:
    # Windows pilot setup can choose WSL. Model the supervisor's shutdown
    # before the synthetic driver disappears, independently of live WSL jobs.
    manifest = json.loads((run_directory / "manifest.json").read_bytes())
    command = build_command(manifest["effective_config"], run_directory).as_manifest()
    launch = {}
    if "engine/backend_control.py" in command["argv"]:
        token = "c" * 64
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        launch["backend_token_sha256"] = digest
        (run_directory / "logs/backend-control-token").write_text(token, encoding="ascii")
        (run_directory / "logs/backend-control.json").write_text(json.dumps({
            "state": "completed", "session_empty": True,
            "token_sha256": digest, "boot_id": "synthetic", "identity": {"start_ticks": 1},
        }), encoding="utf-8")
    with (run_directory / "events.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(
                {
                    "timestamp": "2026-07-15T10:00:00Z",
                    "event": "started",
                    **launch,
                    "command": command if launch else {
                        "argv": ["deformetrica", "estimate"],
                        "working_directory": str(run_directory),
                        "environment": {"MKL_CBWR": "COMPATIBLE"},
                    },
                    "backend_environment": {
                        "probe_status": "verified",
                        "packages": {"deformetrica": "4.3.0"},
                    },
                }
            )
            + "\n"
        )
    (run_directory / "logs" / "deformetrica.log").write_text(
        "Log-likelihood = -10 ; attachment = -8 ; regularity = -2\n",
        encoding="utf-8",
    )
    if checkpoint is not None:
        (run_directory / "output" / "deformetrica-state.p").write_bytes(checkpoint)


@pytest.mark.parametrize("mode", [None, "AUTO"])
def test_old_prepared_cpu_run_is_readable_but_not_silently_reinterpreted(tmp_path, mode):
    run = prepare_run(write_run_config(tmp_path), run_id="old-prepared")
    path = run / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["backend"]["contract_version"] = "0.2"
    environment = manifest["command_preview"]["environment"]
    if mode is None:
        environment.pop("MKL_CBWR")
    else:
        environment["MKL_CBWR"] = mode
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (run / "manifest.sha256").write_text(sha256_file(path), encoding="ascii")
    assert verify_prepared_run(run)["backend"]["contract_version"] == "0.2"
    before = {p.relative_to(run): p.read_bytes() for p in run.rglob("*") if p.is_file()}
    with pytest.raises(ConfigurationError, match="legacy CPU launch policy changed"):
        execute_run(run)
    assert before == {p.relative_to(run): p.read_bytes() for p in run.rglob("*") if p.is_file()}
    assert run_status(run)["status"] == "prepared"


def test_old_cpu_checkpoint_cannot_cross_launch_policy(tmp_path):
    run = prepare_run(write_run_config(tmp_path), run_id="old-checkpoint")
    abandon_prepared_run(run, checkpoint=b"opaque-test-checkpoint")
    recover_run(run, reason="test interruption", confirm_process_stopped=True)
    path = run / "result.json"
    result = json.loads(path.read_text())
    result["command"]["environment"].pop("MKL_CBWR")
    path.write_text(json.dumps(result), encoding="utf-8")
    before = {p.relative_to(run): p.read_bytes() for p in run.rglob("*") if p.is_file()}
    with pytest.raises(ConfigurationError, match="Checkpoint source execution"):
        prepare_resume_run(run, run_id="successor")
    assert not (run.parent / "successor").exists()
    assert before == {p.relative_to(run): p.read_bytes() for p in run.rglob("*") if p.is_file()}


def _run_tree(root: Path) -> dict[Path, bytes | None]:
    return {
        path.relative_to(root): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


@pytest.mark.parametrize("evidence", ["runtime-probe", "native-path"])
@pytest.mark.parametrize("resume", [False, True], ids=["fresh", "successor"])
def test_execute_run_rejects_mkl_debug_cpu_type_before_launch(
    tmp_path, monkeypatch, evidence, resume,
):
    monkeypatch.delenv("MKL_DEBUG_CPU_TYPE", raising=False)
    run = prepare_run(write_run_config(tmp_path), run_id="source")
    if resume:
        abandon_prepared_run(run, checkpoint=b"opaque-test-checkpoint")
        recover_run(run, reason="power loss", confirm_process_stopped=True)
        run = prepare_resume_run(run, run_id="successor")

    def unexpected_launch(*args, **kwargs):
        pytest.fail("The backend must not launch with MKL_DEBUG_CPU_TYPE")

    monkeypatch.setattr(runs.subprocess, "Popen", unexpected_launch)
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda config: None)
    if evidence == "runtime-probe":
        monkeypatch.setattr(runs, "_probe_backend_environment", lambda config: {
            "probe_status": "verified",
            "packages": {"deformetrica": "4.3.0"},
            "probe_numerical_environment": {"MKL_CBWR": "COMPATIBLE", "MKL_DEBUG_CPU_TYPE": "5"},
        })
    else:
        # The PATH-resolved native launcher has no adjacent Python for a probe.
        monkeypatch.setenv("MKL_DEBUG_CPU_TYPE", "5")

    before = _run_tree(run.parent)
    with pytest.raises(ConfigurationError, match="MKL_DEBUG_CPU_TYPE"):
        execute_run(run)
    assert _run_tree(run.parent) == before
    assert run_status(run)["status"] == "prepared"
    assert not any((run / "output").iterdir())


@pytest.mark.parametrize("evidence", ["runtime-probe", "command", "started-only"])
def test_recovered_cpu_checkpoint_with_mkl_debug_cpu_type_remains_readable(
    tmp_path, monkeypatch, evidence,
):
    monkeypatch.delenv("MKL_DEBUG_CPU_TYPE", raising=False)
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    abandon_prepared_run(source, checkpoint=b"opaque-test-checkpoint")
    events = source / "events.jsonl"
    lines = events.read_text(encoding="utf-8").splitlines()
    started = json.loads(lines[-1])
    numerical = {"MKL_CBWR": "COMPATIBLE", "MKL_DEBUG_CPU_TYPE": None}
    started["backend_environment"]["probe_numerical_environment"] = numerical
    environment = started["command"]["environment"] if evidence == "command" else numerical
    environment["MKL_DEBUG_CPU_TYPE"] = "5"
    lines[-1] = json.dumps(started)
    events.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    result = recover_run(source, reason="power loss", confirm_process_stopped=True)
    assert result["backend_environment"] == started["backend_environment"]
    assert result["command"] == started["command"]
    if evidence == "started-only":
        # A partial result cannot hide the original launch receipt.
        del result["backend_environment"]["probe_numerical_environment"]
        (source / "result.json").write_text(json.dumps(result), encoding="utf-8")
    before = _run_tree(source.parent)
    with pytest.raises(ConfigurationError, match="MKL_DEBUG_CPU_TYPE"):
        prepare_resume_run(source, run_id="successor")
    assert _run_tree(source.parent) == before
    status = run_status(source)
    assert status["status"] == "interrupted"
    assert status["result"] == result


def test_cpu_migration_guard_does_not_apply_to_gpu():
    runs._require_current_cpu_command({"runtime": {"device": "cuda"}}, {}, context="GPU")


def test_native_path_retry_records_only_allowlisted_launch_settings(tmp_path, monkeypatch):
    import os

    run = prepare_run(write_run_config(tmp_path), run_id="retry")
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda _: None)
    monkeypatch.setenv("PRIVATE_CPU_TEST", "must-not-be-recorded")
    monkeypatch.setenv("MKL_NUM_THREADS", "1")
    monkeypatch.setenv("MKL_ENABLE_INSTRUCTIONS", "AVX2")
    monkeypatch.setenv("MKL_DEBUG_CPU_TYPE", "1")
    with pytest.raises(ConfigurationError, match="MKL_DEBUG_CPU_TYPE"):
        execute_run(run)
    assert os.environ["MKL_DEBUG_CPU_TYPE"] == "1"
    monkeypatch.setenv("MKL_DEBUG_CPU_TYPE", "")
    monkeypatch.setattr(runs, "build_command", lambda config, path: CommandSpec(
        argv=(sys.executable, "-c", "import os; print(os.environ['MKL_CBWR'])"),
        working_directory=str(path), environment=runs.reference_process_environment(config),
    ))
    assert execute_run(run) == 0
    result = json.loads((run / "result.json").read_bytes())
    receipt = result["backend_environment"]
    assert receipt["probe_status"] == "not_available"
    assert "probe_numerical_environment" not in receipt
    assert receipt["launch_numerical_environment"] == {
        "MKL_NUM_THREADS": "1", "MKL_ENABLE_INSTRUCTIONS": "AVX2",
        "MKL_CBWR": "COMPATIBLE", "OMP_NUM_THREADS": "2", "MKL_DEBUG_CPU_TYPE": "",
    }
    events = [json.loads(row) for row in (run / "events.jsonl").read_bytes().splitlines()]
    assert [row["event"] for row in events].count("started") == 1
    assert events[1]["backend_environment"] == receipt
    assert "must-not-be-recorded" not in str((result, events))


def test_old_prepared_successor_checks_attached_cpu_receipt(tmp_path, monkeypatch):
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    abandon_prepared_run(source, checkpoint=b"opaque-test-checkpoint")
    recover_run(source, reason="power loss", confirm_process_stopped=True)
    result_file = source / "result.json"
    result = json.loads(result_file.read_bytes())
    result["backend_environment"]["probe_numerical_environment"] = {"MKL_DEBUG_CPU_TYPE": "5"}
    result_file.write_text(json.dumps(result), encoding="utf-8")
    # Simulate the older software which accepted this receipt during preparation.
    with monkeypatch.context() as old:
        old.setattr(runs, "_check_cpu_checkpoint_environment", lambda _: None)
        successor = prepare_resume_run(source, run_id="previously-prepared")
    before = _run_tree(source.parent)
    with pytest.raises(ConfigurationError, match="MKL_DEBUG_CPU_TYPE"):
        execute_run(successor)
    assert _run_tree(source.parent) == before


def test_cpu_execution_applies_and_records_mode_without_changing_host(tmp_path, monkeypatch):
    import os

    run = prepare_run(write_run_config(tmp_path), run_id="cpu-policy")
    original = runs.build_command(verify_prepared_run(run)["effective_config"], run)
    monkeypatch.setenv("MKL_CBWR", "AUTO")
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda config: {"probe_status": "test"})
    monkeypatch.setattr(runs, "build_command", lambda config, path: CommandSpec(
        argv=(sys.executable, "-c", "import os; print('mode=' + os.environ['MKL_CBWR'])"),
        working_directory=str(path), environment={
            k: v for k, v in original.environment.items() if k != "PYTHONPATH"
        },
    ))
    assert execute_run(run) == 0
    assert "mode=COMPATIBLE" in (run / "logs/deformetrica.log").read_text()
    result = json.loads((run / "result.json").read_text())
    started = [json.loads(line) for line in (run / "events.jsonl").read_text().splitlines()][1]
    assert result["command"] == started["command"]
    assert result["command"]["environment"]["MKL_CBWR"] == "COMPATIBLE"
    assert os.environ["MKL_CBWR"] == "AUTO"


def test_prepare_creates_verifiable_immutable_run(tmp_path: Path) -> None:
    config_path = write_run_config(tmp_path)

    run_directory = prepare_run(config_path, run_id="fixed-run")
    manifest = verify_prepared_run(run_directory)

    assert run_directory == tmp_path / "runs" / "fixed-run"
    assert manifest["input_count"] == {"templates": 1, "subjects": 2}
    assert manifest["backend"]["contract_version"] == "0.5"
    assert manifest["command_preview"]["environment"]["MKL_CBWR"] == "COMPATIBLE"
    assert (run_directory / "engine" / "model.xml").is_file()
    assert (run_directory / "engine" / "data_set.xml").is_file()
    assert (run_directory / "engine" / "optimization_parameters.xml").is_file()
    assert not any((run_directory / "output").iterdir())
    model_xml = (run_directory / "engine" / "model.xml").read_text(encoding="utf-8")
    optimization_xml = (
        run_directory / "engine" / "optimization_parameters.xml"
    ).read_text(encoding="utf-8")
    assert "<initial-cp-spacing>0.1</initial-cp-spacing>" in model_xml
    assert "<dtype>float32</dtype>" in model_xml
    assert "<convergence-tolerance>0.0001</convergence-tolerance>" in optimization_xml
    assert "<max-line-search-iterations>10</max-line-search-iterations>" in optimization_xml
    assert "<state-file>" not in optimization_xml
    assert manifest["backend"]["engine_constants"] == {
        "line_search_expand": 1.5,
        "line_search_shrink": 0.5,
        "state_file": "output/deformetrica-state.p",
    }
    expected_manifest_hash = (run_directory / "manifest.sha256").read_text().split()[0]
    assert sha256_file(run_directory / "manifest.json") == expected_manifest_hash
    assert run_status(run_directory)["status"] == "prepared"


def test_prepare_binds_explicit_initial_control_points(tmp_path: Path) -> None:
    config_path = write_run_config(tmp_path)
    control_points = tmp_path / "trained-control-points.txt"
    control_points.write_text("0 0 0\n1 1 1\n", encoding="ascii")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["model"]["deformation"]["initial_control_points"] = (
        "./trained-control-points.txt"
    )
    config["optimization"]["freeze_template"] = True
    config["optimization"]["freeze_control_points"] = True
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    run_directory = prepare_run(config_path, run_id="fixed-trained-model")
    manifest = verify_prepared_run(run_directory)

    staged = run_directory / "input" / "control-points" / control_points.name
    assert staged.read_bytes() == control_points.read_bytes()
    assert any(
        item["path"] == f"input/control-points/{control_points.name}"
        and item["sha256"] == sha256_file(control_points)
        for item in manifest["protected_artifacts"]
    )
    model_xml = (run_directory / "engine" / "model.xml").read_text(encoding="utf-8")
    assert (
        "<initial-control-points>../input/control-points/"
        "trained-control-points.txt</initial-control-points>"
    ) in model_xml
    optimization_xml = (
        run_directory / "engine" / "optimization_parameters.xml"
    ).read_text(encoding="utf-8")
    assert "<freeze-template>On</freeze-template>" in optimization_xml
    assert "<freeze-control-points>On</freeze-control-points>" in optimization_xml


def test_prepare_preserves_parameter_provenance_in_effective_config(tmp_path: Path) -> None:
    config_path = write_run_config(tmp_path)
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    provenance = {
        "profile": "advanced",
        "scale_reference": "template_bounding_box_diagonal",
        "ratios": {
            "attachment_kernel_width": 0.1,
            "deformation_kernel_width": 0.1,
            "initial_control_point_spacing": 0.1,
            "noise_std": 0.05,
        },
        "sources": {
            "attachment_kernel_width": "template_diagonal_ratio",
            "deformation_kernel_width": "template_diagonal_ratio",
            "initial_control_point_spacing": "template_diagonal_ratio",
            "noise_std": "template_diagonal_ratio",
        },
    }
    config["project"]["parameter_provenance"] = provenance
    config_path.write_text(
        yaml.safe_dump(config, sort_keys=False),
        encoding="utf-8",
    )

    run_directory = prepare_run(config_path, run_id="parameter-provenance")
    manifest = verify_prepared_run(run_directory)

    assert manifest["project"] == {"name": "immutable-test"}
    assert manifest["effective_config"]["project"]["parameter_provenance"] == provenance


def test_convergence_parser_preserves_backend_iteration_numbers(tmp_path: Path) -> None:
    log_path = tmp_path / "deformetrica.log"
    csv_path = tmp_path / "convergence.csv"
    log_path.write_text(
        "------------------------------------- Iteration: 6 "
        "-------------------------------------\n"
        ">> Log-likelihood = -8.181E+00 [ attachment = -8.128E+00 ; "
        "regularity = -5.328E-02 ]\n"
        "------------------------------------- Iteration: 7 "
        "-------------------------------------\n"
        ">> Log-likelihood = -6.831E+00 [ attachment = -6.770E+00 ; "
        "regularity = -6.049E-02 ]\n",
        encoding="utf-8",
    )

    assert parse_convergence(log_path, csv_path) == 2
    assert csv_path.read_text(encoding="utf-8").splitlines() == [
        "iteration,log_likelihood,attachment,regularity",
        "6,-8.181,-8.128,-0.05328",
        "7,-6.831,-6.77,-0.06049",
    ]


def test_convergence_parser_collapses_exact_native_log_duplicates(tmp_path: Path) -> None:
    log_path = tmp_path / "deformetrica.log"
    csv_path = tmp_path / "convergence.csv"
    log_path.write_text(
        "------------------------------------- Iteration: 6 "
        "-------------------------------------\n"
        ">> Log-likelihood = -8.181E+00 [ attachment = -8.128E+00 ; "
        "regularity = -5.328E-02 ]\n"
        "2026-07-24 15:00:00 - estimator - INFO - "
        "------------------------------------- Iteration: 6 "
        "-------------------------------------\n"
        "2026-07-24 15:00:01 - estimator - INFO - "
        ">> Log-likelihood = -8.181E+00 [ attachment = -8.128E+00 ; "
        "regularity = -5.328E-02 ]\n"
        "------------------------------------- Iteration: 7 "
        "-------------------------------------\n"
        ">> Log-likelihood = -6.831E+00 [ attachment = -6.770E+00 ; "
        "regularity = -6.049E-02 ]\n",
        encoding="utf-8",
    )

    assert parse_convergence(log_path, csv_path) == 2
    assert csv_path.read_text(encoding="utf-8").splitlines() == [
        "iteration,log_likelihood,attachment,regularity",
        "6,-8.181,-8.128,-0.05328",
        "7,-6.831,-6.77,-0.06049",
    ]


def test_reference_activity_interval_is_thirty_seconds() -> None:
    assert REFERENCE_ACTIVITY_INTERVAL_SECONDS == 180.0
    assert runs.REFERENCE_RESOURCE_INTERVAL_SECONDS == 30.0


def test_prepare_refuses_to_overwrite_existing_run(tmp_path: Path) -> None:
    config_path = write_run_config(tmp_path)
    prepare_run(config_path, run_id="fixed-run")

    with pytest.raises(ConfigurationError, match="already exists"):
        prepare_run(config_path, run_id="fixed-run")


def test_tampered_staged_input_is_detected_before_execution(tmp_path: Path) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="fixed-run")
    manifest = json.loads((run_directory / "manifest.json").read_text(encoding="utf-8"))
    subject = next(item for item in manifest["inputs"] if item["role"] == "subject")
    staged = run_directory.joinpath(*Path(subject["staged_path"]).parts)
    staged.write_bytes(staged.read_bytes() + b"tampered")

    with pytest.raises(ConfigurationError, match="checksum mismatch"):
        verify_prepared_run(run_directory)


def test_manifest_schema_is_checked_even_with_updated_checksum(tmp_path: Path) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="fixed-run")
    manifest_path = run_directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["backend"]["engine_constants"]
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (run_directory / "manifest.sha256").write_text(
        f"{sha256_file(manifest_path)}  manifest.json\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match="manifest schema validation failed"):
        run_status(run_directory)


def test_manifest_optional_constant_is_backward_compatible(tmp_path: Path) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="fixed-run")
    manifest_path = run_directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["backend"]["engine_constants"]["state_file"]
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (run_directory / "manifest.sha256").write_text(
        f"{sha256_file(manifest_path)}  manifest.json\n",
        encoding="utf-8",
    )

    assert run_status(run_directory)["status"] == "prepared"


def test_recover_requires_confirmation_and_records_partial_evidence(tmp_path: Path) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    abandon_prepared_run(run_directory, checkpoint=b"opaque-checkpoint-bytes")

    with pytest.raises(ConfigurationError, match="confirm-process-stopped"):
        recover_run(run_directory, reason="test interruption")

    result = recover_run(
        run_directory,
        reason="test interruption",
        confirm_process_stopped=True,
    )

    assert result["status"] == "interrupted"
    assert result["return_code"] is None
    assert result["duration_seconds"] is None
    assert result["convergence_rows"] == 1
    assert result["checkpoint"]["available"] is True
    assert result["checkpoint"]["bytes"] == len(b"opaque-checkpoint-bytes")
    assert run_status(run_directory)["status"] == "interrupted"
    inventory = json.loads(
        (run_directory / "output-inventory.json").read_text(encoding="utf-8")
    )
    assert inventory["files"][0]["path"] == "deformetrica-state.p"


def test_inspect_abandoned_run_is_read_only_and_hashes_checkpoint(tmp_path: Path) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    checkpoint = b"opaque-checkpoint-bytes"
    abandon_prepared_run(run_directory, checkpoint=checkpoint)
    before = {
        path.relative_to(run_directory): path.read_bytes()
        for path in run_directory.rglob("*")
        if path.is_file()
    }

    evidence = inspect_abandoned_run(run_directory)

    assert evidence.run_directory == run_directory
    assert evidence.started_event["event"] == "started"
    assert evidence.checkpoint_path == run_directory / "output" / "deformetrica-state.p"
    assert evidence.checkpoint_bytes == len(checkpoint)
    assert evidence.checkpoint_sha256 == sha256_file(evidence.checkpoint_path)
    assert {
        path.relative_to(run_directory): path.read_bytes()
        for path in run_directory.rglob("*")
        if path.is_file()
    } == before


def test_inspect_abandoned_run_rejects_tampered_protected_input(tmp_path: Path) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    abandon_prepared_run(run_directory, checkpoint=b"checkpoint")
    manifest = json.loads((run_directory / "manifest.json").read_text(encoding="utf-8"))
    protected = run_directory.joinpath(*Path(manifest["inputs"][0]["staged_path"]).parts)
    protected.write_bytes(protected.read_bytes() + b"tampered")

    with pytest.raises(ConfigurationError, match="Protected artifact checksum mismatch"):
        inspect_abandoned_run(run_directory)


def test_inspect_abandoned_run_rejects_partial_terminal_artifact(tmp_path: Path) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    abandon_prepared_run(run_directory, checkpoint=b"checkpoint")
    (run_directory / "output-inventory.json").write_text("{}\n", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="unsupported structure"):
        inspect_abandoned_run(run_directory)


def test_recover_reuses_verified_inventory_after_interrupted_finalization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    abandon_prepared_run(run_directory, checkpoint=b"checkpoint")
    original_write = runs._write_json_atomic_exclusive

    def stop_before_result(path: Path, value: object) -> None:
        if path.name == "result.json":
            raise OSError("simulated power loss before result publication")
        original_write(path, value)

    monkeypatch.setattr(runs, "_write_json_atomic_exclusive", stop_before_result)
    with pytest.raises(OSError, match="simulated power loss"):
        recover_run(
            run_directory,
            reason="power loss",
            confirm_process_stopped=True,
        )
    assert (run_directory / "logs" / "convergence.csv").is_file()
    assert (run_directory / "output-inventory.json").is_file()
    assert not (run_directory / "result.json").exists()

    monkeypatch.setattr(runs, "_write_json_atomic_exclusive", original_write)
    result = recover_run(
        run_directory,
        reason="power loss retry",
        confirm_process_stopped=True,
    )

    assert result["status"] == "interrupted"
    assert result["checkpoint"]["available"] is True
    assert run_status(run_directory)["status"] == "interrupted"


def test_recover_reconciles_verified_result_after_interrupted_event_append(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    abandon_prepared_run(run_directory, checkpoint=b"checkpoint")
    original_append = runs._append_event

    def stop_before_terminal_event(path: Path, event) -> None:
        if event.get("event") == "interrupted":
            raise OSError("simulated power loss before terminal event")
        original_append(path, event)

    monkeypatch.setattr(runs, "_append_event", stop_before_terminal_event)
    with pytest.raises(OSError, match="simulated power loss"):
        recover_run(
            run_directory,
            reason="power loss",
            confirm_process_stopped=True,
        )
    retained_result = (run_directory / "result.json").read_bytes()
    assert run_status(run_directory)["status"] == "started"

    monkeypatch.setattr(runs, "_append_event", original_append)
    result = recover_run(
        run_directory,
        reason="reconcile verified terminal result",
        confirm_process_stopped=True,
    )

    assert result["status"] == "interrupted"
    assert (run_directory / "result.json").read_bytes() == retained_result
    snapshot = run_status(run_directory)
    assert snapshot["status"] == "interrupted"
    assert snapshot["event_count"] == 3


def test_inspect_abandoned_rejects_tampered_orphan_terminal_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    abandon_prepared_run(run_directory, checkpoint=b"checkpoint")
    original_append = runs._append_event
    monkeypatch.setattr(
        runs,
        "_append_event",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("stop")),
    )
    with pytest.raises(OSError, match="stop"):
        recover_run(
            run_directory,
            reason="power loss",
            confirm_process_stopped=True,
        )
    monkeypatch.setattr(runs, "_append_event", original_append)
    result_path = run_directory / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["checkpoint"]["sha256"] = "0" * 64
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="Partial terminal result does not match"):
        inspect_abandoned_run(run_directory)


def test_recover_reconciles_completed_result_after_terminal_event_power_loss(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="completed-orphan")
    monkeypatch.setattr("diffeoforge.runs.ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(
        "diffeoforge.runs._probe_backend_environment",
        lambda config: {"probe_status": "verified"},
    )
    monkeypatch.setattr(
        "diffeoforge.runs.build_command",
        lambda config, run_path: CommandSpec(
            argv=(sys.executable, "-c", "print('completed')"),
            working_directory=str(run_path),
            environment={},
        ),
    )
    original_append = runs._append_event

    def stop_before_completed_event(path: Path, event) -> None:
        if event.get("event") == "completed":
            raise OSError("simulated power loss before completed event")
        original_append(path, event)

    monkeypatch.setattr(runs, "_append_event", stop_before_completed_event)
    with pytest.raises(OSError, match="simulated power loss"):
        execute_run(run_directory)
    assert run_status(run_directory)["status"] == "started"

    monkeypatch.setattr(runs, "_append_event", original_append)
    result = recover_run(
        run_directory,
        reason="reconcile complete terminal result",
        confirm_process_stopped=True,
    )

    assert result["status"] == "completed"
    assert result["return_code"] == 0
    assert run_status(run_directory)["status"] == "completed"


def test_prepare_resume_creates_immutable_successor(tmp_path: Path) -> None:
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    checkpoint = b"opaque-checkpoint-bytes"
    abandon_prepared_run(source, checkpoint=checkpoint)
    recover_run(source, reason="power loss", confirm_process_stopped=True)
    before = {
        path.relative_to(source): path.read_bytes()
        for path in source.rglob("*")
        if path.is_file()
    }

    evidence = inspect_resume_source(source)

    assert evidence.source_run == source
    assert evidence.terminal_status == "interrupted"
    assert evidence.checkpoint_bytes == len(checkpoint)
    assert evidence.checkpoint_path.read_bytes() == checkpoint
    assert {
        path.relative_to(source): path.read_bytes()
        for path in source.rglob("*")
        if path.is_file()
    } == before

    successor = prepare_resume_run(source, run_id="successor")
    manifest = verify_prepared_run(successor)

    assert successor == source.parent / "successor"
    assert not any((successor / "output").iterdir())
    assert (successor / "resume" / "source-checkpoint.p").read_bytes() == checkpoint
    provenance = json.loads(
        (successor / "resume" / "resume.json").read_text(encoding="utf-8")
    )
    assert provenance["source_run"] == {
        "run_id": "source",
        "path": str(source),
        "terminal_status": "interrupted",
    }
    assert provenance["semantics"] == {
        "backend_id": "deformetrica_reference",
        "backend_version": "4.3.0",
        "restored": ["current_parameters", "current_iteration"],
        "reinitialized": [
            "objective_baseline",
            "gradient",
            "line_search_step_sizes",
        ],
        "trajectory_continuity": "not_guaranteed",
    }
    optimization_xml = (
        successor / "engine" / "optimization_parameters.xml"
    ).read_text(encoding="utf-8")
    assert "<state-file>../output/deformetrica-state.p</state-file>" in optimization_xml
    protected = {record["path"] for record in manifest["protected_artifacts"]}
    assert "resume/resume.json" in protected
    assert "resume/source-checkpoint.p" in protected


def test_prepare_resume_rejects_checkpoint_changed_after_inventory(tmp_path: Path) -> None:
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    abandon_prepared_run(source, checkpoint=b"original")
    recover_run(source, reason="power loss", confirm_process_stopped=True)
    (source / "output" / "deformetrica-state.p").write_bytes(b"tampered")

    with pytest.raises(ConfigurationError, match="differs from its inventory"):
        prepare_resume_run(source, run_id="successor")


def test_interrupted_unbounded_atlas_can_resume_past_its_stored_budget(tmp_path):
    config_path = write_run_config(tmp_path)
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    policy = stop_policy(MORPHOSPACE_STABILITY, unlimited_iterations=True)
    config["project"]["atlas_stop"] = policy
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    source = prepare_run(config_path, run_id="unbounded")
    checkpoint = pickle.dumps({"current_iteration": 425})
    abandon_prepared_run(source, checkpoint=checkpoint)
    recover_run(source, reason="power loss", confirm_process_stopped=True)

    successor = prepare_resume_run(source, run_id="resume-unbounded")
    restored = verify_prepared_run(successor)["effective_config"]

    assert restored["project"]["atlas_stop"] == policy
    assert atlas_iteration_limit(restored) is None
    assert restored["optimization"]["max_iterations"] == 2
    assert (successor / "resume/source-checkpoint.p").read_bytes() == checkpoint
    assert inspect_resume_source(source).checkpoint_path.read_bytes() == checkpoint
    assert (successor / "engine/sitecustomize.py").is_file()


def test_prepare_resume_explains_missing_checkpoint(tmp_path: Path) -> None:
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    abandon_prepared_run(source)
    recover_run(source, reason="stopped before first save", confirm_process_stopped=True)

    with pytest.raises(ConfigurationError, match="stopped before its first save"):
        prepare_resume_run(source, run_id="successor")


def test_prepare_resume_requires_frozen_source_backend_evidence(tmp_path: Path) -> None:
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    abandon_prepared_run(source, checkpoint=b"checkpoint")
    recover_run(source, reason="power loss", confirm_process_stopped=True)
    result_path = source / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["backend_environment"]["packages"]["deformetrica"] = "5.0.0"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="source evidence from Deformetrica 4.3.0"):
        prepare_resume_run(source, run_id="successor")


def test_prepare_resume_rejects_completed_lifecycle(tmp_path: Path) -> None:
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    abandon_prepared_run(source, checkpoint=b"checkpoint")
    recover_run(source, reason="power loss", confirm_process_stopped=True)
    with (source / "events.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(
                {
                    "timestamp": "2026-07-15T10:01:00Z",
                    "event": "completed",
                    "return_code": 0,
                }
            )
            + "\n"
        )

    with pytest.raises(ConfigurationError, match="failed or interrupted"):
        prepare_resume_run(source, run_id="successor")


def test_keyboard_interrupt_becomes_terminal_interrupted_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="interruptible")

    class InterruptingOutput:
        def __iter__(self) -> InterruptingOutput:
            return self

        def __next__(self) -> str:
            raise KeyboardInterrupt

    class FakeProcess:
        def __init__(self) -> None:
            self.stdout = InterruptingOutput()
            self.terminated = False

        def poll(self) -> int | None:
            return 143 if self.terminated else None

        def terminate(self) -> None:
            self.terminated = True

        def wait(self, timeout: int | None = None) -> int:
            return 143

        def kill(self) -> None:
            self.terminated = True

    monkeypatch.setattr("diffeoforge.runs.ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(
        "diffeoforge.runs._probe_backend_environment",
        lambda config: {"probe_status": "verified"},
    )
    fake_process = FakeProcess()
    monkeypatch.setattr(
        "diffeoforge.runs.subprocess.Popen",
        lambda *args, **kwargs: fake_process,
    )

    assert execute_run(run_directory) == 130
    snapshot = run_status(run_directory)
    assert snapshot["status"] == "interrupted"
    assert snapshot["result"]["checkpoint"]["available"] is False
    assert snapshot["result"]["return_code"] == 130
    assert fake_process.terminated is True


@pytest.mark.parametrize(
    ("launcher_type", "expected_cwd"),
    (("native", "C:/long/run"), ("wsl", None), ("container", None)),
)
def test_backend_process_cwd_is_omitted_when_command_selects_its_own_directory(
    launcher_type: str,
    expected_cwd: str | None,
) -> None:
    config = {"runtime": {"launcher": {"type": launcher_type}}}

    assert runs._backend_process_working_directory(config, "C:/long/run") == expected_cwd


def test_child_reported_keyboard_interrupt_is_terminal_interruption(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="child-interrupt")

    class CompletedOutput:
        def __iter__(self):
            return iter(("Traceback (most recent call last):\n", "KeyboardInterrupt\n"))

    class FakeProcess:
        stdout = CompletedOutput()

        def poll(self) -> int:
            return 2

        def wait(self, timeout: int | None = None) -> int:
            return 2

    monkeypatch.setattr("diffeoforge.runs.ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(
        "diffeoforge.runs._probe_backend_environment",
        lambda config: {"probe_status": "verified"},
    )
    monkeypatch.setattr(
        "diffeoforge.runs.subprocess.Popen",
        lambda *args, **kwargs: FakeProcess(),
    )

    assert execute_run(run_directory) == 2
    snapshot = run_status(run_directory)
    assert snapshot["status"] == "interrupted"
    assert snapshot["result"]["return_code"] == 2
    assert snapshot["result"]["execution_error"] == (
        "Backend process reported KeyboardInterrupt"
    )


@pytest.mark.parametrize("activity_interval, expect_activity", [(0.05, True), (180.0, False)])
def test_execute_run_tails_native_deformetrica_log_and_reports_activity(
    tmp_path: Path,
    activity_interval: float,
    expect_activity: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="native-log")
    script = (
        "from pathlib import Path; import time; "
        "p=Path('output')/'test_info.log'; "
        "h=p.open('w', encoding='utf-8'); "
        "h.write('------------------------------------- Iteration: 0 "
        "-------------------------------------\\n'); h.flush(); time.sleep(0.08); "
        "h.write('>> Log-likelihood = -8.0 [ attachment = -7.0 ; "
        "regularity = -1.0 ]\\n'); h.flush(); time.sleep(0.20); h.close()"
    )
    monkeypatch.setattr("diffeoforge.runs.ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(
        "diffeoforge.runs._probe_backend_environment",
        lambda config: {"probe_status": "verified"},
    )
    monkeypatch.setattr(
        "diffeoforge.runs.build_command",
        lambda config, run_path: CommandSpec(
            argv=(sys.executable, "-c", script),
            working_directory=str(run_path),
            environment={},
        ),
    )
    monkeypatch.setattr(
        "diffeoforge.runs.REFERENCE_ACTIVITY_INTERVAL_SECONDS",
        activity_interval,
    )
    monkeypatch.setattr(runs, "REFERENCE_RESOURCE_INTERVAL_SECONDS", 0.05)
    observed_lines: list[str] = []
    activities: list[tuple[float, str | None, str | None]] = []
    resources: list[dict[str, object]] = []

    assert (
        execute_run(
            run_directory,
            line_callback=observed_lines.append,
            activity_callback=lambda elapsed, latest, source: activities.append(
                (elapsed, latest, source)
            ),
            resource_callback=lambda value: resources.append(dict(value)),
        )
        == 0
    )

    assert any("Iteration: 0" in line for line in observed_lines)
    assert any("Log-likelihood = -8.0" in line for line in observed_lines)
    assert bool(activities) is expect_activity
    if expect_activity:
        assert activities[-1][2] == "output/test_info.log"
    assert resources
    assert resources[-1]["requested_device"] == "cpu"
    assert resources[-1]["gpu"]["status"] == "not_requested"
    assert parse_convergence(
        run_directory / "logs" / "deformetrica.log",
        run_directory / "logs" / "test-convergence.csv",
    ) == 1


def test_execute_run_polls_cancellation_when_backend_emits_no_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_directory = prepare_run(write_run_config(tmp_path), run_id="silent-cancel")
    monkeypatch.setattr("diffeoforge.runs.ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(
        "diffeoforge.runs._probe_backend_environment",
        lambda config: {"probe_status": "verified"},
    )
    monkeypatch.setattr(
        "diffeoforge.runs.build_command",
        lambda config, run_path: CommandSpec(
            argv=(sys.executable, "-c", "import time; time.sleep(30)"),
            working_directory=str(run_path),
            environment={},
        ),
    )
    cancel_checks = 0

    def cancel_requested() -> bool:
        nonlocal cancel_checks
        cancel_checks += 1
        return cancel_checks >= 3

    started = time.monotonic()
    assert execute_run(run_directory, cancel_requested=cancel_requested) == 130

    assert time.monotonic() - started < 5
    assert cancel_checks >= 3
    assert run_status(run_directory)["status"] == "interrupted"


def test_resume_execution_uses_copy_and_preserves_protected_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = prepare_run(write_run_config(tmp_path), run_id="source")
    checkpoint = b"protected-opaque-checkpoint"
    abandon_prepared_run(source, checkpoint=checkpoint)
    recover_run(source, reason="power loss", confirm_process_stopped=True)
    successor = prepare_resume_run(source, run_id="successor")

    class InterruptingOutput:
        def __iter__(self) -> InterruptingOutput:
            return self

        def __next__(self) -> str:
            raise KeyboardInterrupt

    class FakeProcess:
        stdout = InterruptingOutput()
        stopped = False

        def poll(self) -> int | None:
            return 143 if self.stopped else None

        def terminate(self) -> None:
            self.stopped = True

        def wait(self, timeout: int | None = None) -> int:
            return 143

        def kill(self) -> None:
            self.stopped = True

    monkeypatch.setattr("diffeoforge.runs.ensure_launcher_available", lambda config: None)
    monkeypatch.setattr(
        "diffeoforge.runs._probe_backend_environment",
        lambda config: {"probe_status": "verified"},
    )
    monkeypatch.setattr(
        "diffeoforge.runs.subprocess.Popen",
        lambda *args, **kwargs: FakeProcess(),
    )

    assert execute_run(successor) == 130
    assert (successor / "output" / "deformetrica-state.p").read_bytes() == checkpoint
    assert (successor / "resume" / "source-checkpoint.p").read_bytes() == checkpoint
    assert run_status(successor)["result"]["resume"]["source_run"]["run_id"] == "source"


def _finish_at_cap(tmp_path, monkeypatch, *, stop="", limit=300):
    config_path = write_run_config(tmp_path)
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["optimization"]["max_iterations"] = limit
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    source = prepare_run(config_path, run_id="capped")
    _execute_cap_fixture(source, monkeypatch, stop=stop)
    return source


def _execute_cap_fixture(run, monkeypatch, *, stop="", output_files=None,
                         checkpoint=b"opaque-native-state", last_logged_iteration=None):
    maximum = verify_prepared_run(run)["effective_config"]["optimization"]["max_iterations"]
    logged = maximum if last_logged_iteration is None else last_logged_iteration
    program = (
        "from pathlib import Path; "
        + "".join(
            f"p=Path({str(run / path)!r}); p.parent.mkdir(parents=True, exist_ok=True); "
            f"p.write_bytes({content!r}); "
            for path, content in (output_files or {}).items()
        )
        +
        f"Path({str(run / 'output/deformetrica-state.p')!r})"
        f".write_bytes({checkpoint!r}); "
        f"print('------ Iteration: {logged} ------'); "
        "print('Log-likelihood = -10 ; attachment = -8 ; regularity = -2'); "
        f"print({stop!r})"
    )
    monkeypatch.setattr(runs, "ensure_launcher_available", lambda _config: None)
    monkeypatch.setattr(runs, "_probe_backend_environment", lambda _config: {
        "probe_status": "verified", "packages": {"deformetrica": "4.3.0"},
        "probe_numerical_environment": {"MKL_DEBUG_CPU_TYPE": None},
    })
    monkeypatch.setattr(runs, "build_command", lambda _config, directory: CommandSpec(
        argv=(sys.executable, "-c", program), working_directory=str(directory),
        environment={"MKL_CBWR": "COMPATIBLE"},
    ))
    assert execute_run(run) == 0


def test_capped_cpu_checkpoint_rejects_recorded_mkl_debug_cpu_type(tmp_path, monkeypatch):
    monkeypatch.delenv("MKL_DEBUG_CPU_TYPE", raising=False)
    source = _finish_at_cap(tmp_path, monkeypatch)
    path = source / "result.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    result["backend_environment"]["probe_numerical_environment"] = {
        "MKL_CBWR": "COMPATIBLE", "MKL_DEBUG_CPU_TYPE": "5",
    }
    path.write_text(json.dumps(result), encoding="utf-8")
    before = _run_tree(source.parent)
    with pytest.raises(ConfigurationError, match="MKL_DEBUG_CPU_TYPE"):
        prepare_resume_run(source, run_id="successor", additional_iterations=300)
    assert _run_tree(source.parent) == before
    assert run_status(source)["result"] == result


def test_capped_extension_preserves_source_and_chains_effective_budget(tmp_path, monkeypatch):
    source = _finish_at_cap(tmp_path, monkeypatch)
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    assert iteration_extension_limit(source) == 300
    successor = prepare_resume_run(source, run_id="plus300", additional_iterations=300)
    manifest = verify_prepared_run(successor)
    assert manifest["effective_config"]["optimization"]["max_iterations"] == 600
    assert "<max-iterations>600</max-iterations>" in (
        successor / "engine/optimization_parameters.xml"
    ).read_text(encoding="utf-8")
    provenance = json.loads((successor / "resume/resume.json").read_text(encoding="utf-8"))
    assert provenance["iteration_extension"] == {
        "source_maximum_iterations": 300, "additional_iterations": 300,
        "maximum_iterations": 600,
        "source_log_sha256": sha256_file(source / "logs/deformetrica.log"),
    }
    assert provenance["source_run"]["terminal_status"] == "completed"
    assert (successor / "resume/source-checkpoint.p").read_bytes() == b"opaque-native-state"
    assert not list((successor / "output").iterdir())
    assert {
        p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()
    } == before
    _execute_cap_fixture(successor, monkeypatch)
    assert iteration_extension_limit(successor) == 600
    second = prepare_resume_run(successor, run_id="plus600", additional_iterations=300)
    assert verify_prepared_run(second)["effective_config"]["optimization"]["max_iterations"] == 900
    # Original source config remains at 300; the protected effective successor budget wins.
    assert yaml.safe_load((second / "config/source-config.yaml").read_text())["optimization"][
        "max_iterations"
    ] == 300


def test_unbounded_atlas_log_at_stored_budget_is_not_eligible_for_cap_extension(
    tmp_path, monkeypatch,
):
    config_path = write_run_config(tmp_path)
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["project"]["atlas_stop"] = stop_policy(
        MORPHOSPACE_STABILITY, unlimited_iterations=True,
    )
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    source = prepare_run(config_path, run_id="unbounded")
    _execute_cap_fixture(source, monkeypatch)

    maximum, _, evidence = runs.completed_gradient_ascent_history(source)
    assert maximum is None and evidence.signal == "unknown"
    with pytest.raises(ConfigurationError, match="only after the iteration limit"):
        prepare_resume_run(source, run_id="unbounded-plus300", additional_iterations=300)
    assert not (source.parent / "unbounded-plus300").exists()


@pytest.mark.parametrize("stop", [
    "Tolerance threshold met.", "Number of line search loops exceeded.",
])
def test_extension_rejects_other_terminal_signals_even_at_cap(tmp_path, monkeypatch, stop):
    source = _finish_at_cap(tmp_path, monkeypatch, stop=stop)
    with pytest.raises(ConfigurationError, match="only after the iteration limit"):
        prepare_resume_run(source, run_id="extra", additional_iterations=300)
    assert not (source.parent / "extra").exists()


def test_capped_checkpoint_only_successor_records_explicit_output_policy(tmp_path, monkeypatch):
    source = _finish_at_cap(tmp_path, monkeypatch)
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    successor = prepare_resume_run(
        source, run_id="convergence-export", additional_iterations=300,
        checkpoint_mode="compact_convergence_export",
    )
    manifest = verify_prepared_run(successor)
    assert manifest["effective_config"]["output"]["checkpoint_mode"] == "compact_convergence_export"
    assert "_df_export_on_convergence = True" in (successor / "engine/sitecustomize.py").read_text()
    provenance = json.loads((successor / "resume/resume.json").read_text())
    assert provenance["output_schedule_change"] == {
        "source_mode": "compact_final_export", "successor_mode": "compact_convergence_export",
    }
    _execute_cap_fixture(successor, monkeypatch)
    following = prepare_resume_run(successor, run_id="next-cap", additional_iterations=300)
    assert verify_prepared_run(following)["effective_config"]["output"]["checkpoint_mode"] == (
        "compact_convergence_export"
    )
    retained = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    assert retained == before


def test_extension_rechecks_checkpoint_and_log_and_requires_explicit_budget(tmp_path, monkeypatch):
    source = _finish_at_cap(tmp_path, monkeypatch)
    with pytest.raises(ConfigurationError, match="failed or interrupted"):
        prepare_resume_run(source, run_id="implicit")
    (source / "output/deformetrica-state.p").write_bytes(b"tampered")
    with pytest.raises(ConfigurationError, match="differs from its inventory"):
        prepare_resume_run(source, run_id="tampered", additional_iterations=300)
    (source / "logs/convergence.csv").write_text(
        "iteration,log_likelihood,attachment,regularity\n300,-99,-8,-2\n", encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="differs from the retained"):
        iteration_extension_limit(source)


def test_resume_preserves_protected_objective_reference_across_following_caps(
    tmp_path, monkeypatch,
):
    source = _finish_at_cap(tmp_path, monkeypatch)
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    context = dict(version=1, initial_log_likelihood=-100.0, origin_iteration=0,
                   origin_checkpoint_sha256="a" * 64, convergence_tolerance=1e-6)
    # Use the fixture's original tolerance; this change must never tune it.
    config = json.loads((source / "manifest.json").read_text())["effective_config"]
    context["convergence_tolerance"] = config["optimization"]["convergence_tolerance"]
    successor = prepare_resume_run(
        source, run_id="preserve-reference", additional_iterations=300,
        checkpoint_mode="compact_convergence_export", convergence_reference=context,
    )
    provenance = json.loads((successor / "resume/resume.json").read_text())
    assert provenance["convergence_reference"] == context
    assert provenance["semantics"]["restored"][-1] == "objective_baseline"
    assert provenance["semantics"]["reinitialized"] == ["gradient", "line_search_step_sizes"]
    assert (successor / "resume/source-checkpoint.p").read_bytes() == b"opaque-native-state"
    _execute_cap_fixture(successor, monkeypatch)
    following = prepare_resume_run(successor, run_id="carry-reference", additional_iterations=300)
    following_provenance = json.loads((following / "resume/resume.json").read_text())
    assert following_provenance["convergence_reference"] == context
    assert "True)" in (following / "engine/sitecustomize.py").read_text()
    with pytest.raises(ConfigurationError, match="Cannot replace"):
        prepare_resume_run(successor, additional_iterations=300,
                           convergence_reference={**context, "initial_log_likelihood": -101.0})
    with pytest.raises(ConfigurationError, match="convergence-only"):
        prepare_resume_run(successor, additional_iterations=300,
                           checkpoint_mode="compact_final_export")
    retained = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    assert before == retained


@pytest.mark.parametrize("budget", [True, 300.0, 1, 600])
def test_extension_rejects_undeclared_budgets(tmp_path, budget):
    with pytest.raises(ConfigurationError, match="0 or 300"):
        inspect_resume_source(tmp_path, additional_iterations=budget)


def test_precision_resume_promotes_model_and_preserves_source_and_future_precision(
    tmp_path, monkeypatch,
):
    from xml.etree import ElementTree as ET

    source = prepare_run(write_run_config(tmp_path), run_id="single-precision")
    abandon_prepared_run(source, checkpoint=b"preserved-float32-checkpoint")
    recover_run(source, reason="explicit precision transition", confirm_process_stopped=True)
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    config = json.loads((source / "manifest.json").read_text())["effective_config"]
    context = dict(version=1, initial_log_likelihood=-44224.03125001, origin_iteration=0,
                   origin_checkpoint_sha256="a" * 64,
                   convergence_tolerance=config["optimization"]["convergence_tolerance"])
    successor = prepare_resume_run(
        source, run_id="double-precision", precision="float64",
        checkpoint_mode="compact_convergence_export", convergence_reference=context,
    )
    manifest = verify_prepared_run(successor)
    promoted = manifest["effective_config"]
    assert promoted["runtime"] == {**config["runtime"], "precision": "float64"}
    assert promoted["optimization"] == config["optimization"]
    assert promoted["model"] == config["model"]
    old_xml = ET.parse(source / "engine/model.xml")
    new_xml = ET.parse(successor / "engine/model.xml")
    assert new_xml.find("dtype").text == "float64"
    old_xml.find("dtype").text = "float64"
    assert ET.tostring(new_xml.getroot()) == ET.tostring(old_xml.getroot())
    assert (successor / "resume/source-checkpoint.p").read_bytes() == (
        b"preserved-float32-checkpoint"
    )
    provenance = json.loads((successor / "resume/resume.json").read_text())
    assert provenance["precision_transition"]["model_arithmetic"] == "native_float64"
    assert provenance["convergence_reference"] == context
    _execute_cap_fixture(successor, monkeypatch)
    following = prepare_resume_run(successor, run_id="double-next-cap", additional_iterations=300)
    assert verify_prepared_run(following)["effective_config"]["runtime"]["precision"] == "float64"
    assert ET.parse(following / "engine/model.xml").find("dtype").text == "float64"
    following_provenance = json.loads((following / "resume/resume.json").read_text())
    assert following_provenance["convergence_reference"] == context
    assert before == {
        p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()
    }
    with pytest.raises(ConfigurationError, match="float32 source"):
        prepare_resume_run(successor, additional_iterations=300, precision="float64",
                           convergence_reference=context)


def test_precision_resume_requires_fresh_reference_and_rejects_downgrade(tmp_path, monkeypatch):
    source = _finish_at_cap(tmp_path, monkeypatch)
    with pytest.raises(ConfigurationError, match="freshly evaluated float64"):
        prepare_resume_run(source, additional_iterations=300, precision="float64")
    with pytest.raises(ConfigurationError, match="promote to float64"):
        prepare_resume_run(source, additional_iterations=300, precision="float32")
    config = json.loads((source / "manifest.json").read_text())["effective_config"]
    context = dict(version=1, initial_log_likelihood=-100.0, origin_iteration=0,
                   origin_checkpoint_sha256="a" * 64,
                   convergence_tolerance=config["optimization"]["convergence_tolerance"])
    inherited = prepare_resume_run(source, run_id="existing-reference", additional_iterations=300,
                                  checkpoint_mode="compact_convergence_export",
                                  convergence_reference=context)
    _execute_cap_fixture(inherited, monkeypatch)
    with pytest.raises(ConfigurationError, match="inherited objective reference"):
        prepare_resume_run(inherited, additional_iterations=300, precision="float64",
                           convergence_reference=context)
