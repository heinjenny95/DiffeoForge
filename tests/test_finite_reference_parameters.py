"""Non-finite configuration values must be rejected before creating engine evidence."""

import json
from pathlib import Path

import pytest
import yaml
from test_runs import write_run_config

from diffeoforge import cli, runs
from diffeoforge.backends import deformetrica_reference as backend
from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.desktop.project_setup import load_existing_reference_project
from diffeoforge.initialization import _CONFIG_MARKER
from diffeoforge.strict_json import load_strict_json_object


@pytest.mark.parametrize("field", [
    "model.attachment.kernel_width", "model.deformation.kernel_width",
    "model.deformation.initial_control_point_spacing", "model.deformation.timepoints",
    "model.noise_std", "model.dimension",
    "optimization.convergence_tolerance", "optimization.initial_step_size",
    "optimization.sobolev_kernel_width_ratio", "optimization.max_iterations",
    "optimization.downsampling_factor", "optimization.max_line_search_iterations",
    "optimization.save_every_n_iterations", "optimization.print_every_n_iterations",
    "runtime.threads", "runtime.processes", "runtime.random_seed",
])
def test_invalid_parameter_never_reaches_engine(tmp_path, field):
    config = load_config(write_run_config(tmp_path))
    parts = field.split(".")
    section = config
    for part in parts[:-1]:
        section = section[part]
    invalid = [float("inf"), float("-inf"), float("nan"), 10**400, True, -1]
    if field != "runtime.random_seed":
        invalid.append(0)
    for bad in invalid:
        section[parts[-1]] = bad
        with pytest.raises(ConfigurationError) as caught:
            validate_schema(config)
        assert field in str(caught.value)
        with pytest.raises(ConfigurationError) as caught:
            backend.render_engine_file_bytes(config, Path("t.vtk"), [Path("a.vtk"), Path("b.vtk")])
        assert field in str(caught.value)


@pytest.mark.parametrize("literal", [".nan", ".inf", "-.inf", "1.0e+999"])
def test_invalid_yaml_fails_cli_desktop_and_preparation_before_creating_run(
    tmp_path, capsys, literal,
):
    path = write_run_config(tmp_path)
    text = path.read_text(encoding="utf-8").replace("0.0001", literal)
    path.write_text(_CONFIG_MARKER + "\n" + text, encoding="utf-8")
    field = "optimization.convergence_tolerance"
    assert cli.main(["validate", str(path), "--schema-only"]) == 2
    assert field in capsys.readouterr().err
    for read in (load_config, load_existing_reference_project, runs.prepare_run):
        with pytest.raises(ConfigurationError) as caught:
            read(path)
        assert field in str(caught.value)
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("tolerance", [0.0001, 1e-8])
def test_valid_tolerance_passes_both_xml_paths_unmodified(tmp_path, tolerance):
    path = write_run_config(tmp_path)
    config = load_config(path)
    config["optimization"]["convergence_tolerance"] = tolerance
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    reviewed = load_config(path)
    rendered = backend.render_engine_file_bytes(reviewed, Path("t.vtk"), [Path("a.vtk")])
    resume = backend.generate_resume_optimization_file(reviewed, tmp_path / "resume.xml")
    expected = f"<convergence-tolerance>{tolerance}</convergence-tolerance>".encode()
    assert expected in rendered["optimization_parameters.xml"]
    assert expected in resume.read_bytes()


def test_programmatic_change_cannot_publish_invalid_resume_xml(tmp_path):
    config = load_config(write_run_config(tmp_path))
    config["optimization"]["initial_step_size"] = float("nan")
    target = tmp_path / "resume.xml"
    with pytest.raises(ConfigurationError, match=r"optimization\.initial_step_size"):
        backend.generate_resume_optimization_file(config, target)
    assert not target.exists()


def test_nested_overflow_reports_parameter_path_and_rejects_recursive_yaml(tmp_path):
    config = load_config(write_run_config(tmp_path))
    steps = [{"values": [0.01, float("inf")]}]
    config["project"]["parameter_provenance"] = {"steps": steps}
    with pytest.raises(ConfigurationError, match=r"project\.parameter_provenance\.steps\[0\]"
                                                r"\.values\[1\]"):
        validate_schema(config)
    steps.append(steps)
    steps[0]["values"].pop()
    with pytest.raises(ConfigurationError, match="recursive"):
        validate_schema(config)


def test_run_json_rejects_nonfinite_results_without_partial_files(tmp_path):
    path = tmp_path / "result.json"
    writers = (runs._write_json_exclusive, runs._write_json_atomic_exclusive, runs._append_event)
    for write in writers:
        with pytest.raises(ValueError):
            write(path, {"event": "test", "measurements": [1.0, float("nan")]})
        assert not list(tmp_path.iterdir())
    runs._append_event(path, {"event": "started"})
    with pytest.raises(ValueError):
        runs._append_event(path, {"event": "bad", "x": float("inf")})
    assert json.loads(path.read_text(encoding="utf-8"))["event"] == "started"


def test_exponent_overflow_in_saved_evidence_is_not_a_valid_float(tmp_path):
    path = tmp_path / "result.json"
    path.write_bytes(b'{"scores":[1.0e999]}')
    with pytest.raises(ConfigurationError, match="scores"):
        load_strict_json_object(path.read_bytes(), path, label="result")
    with pytest.raises(ConfigurationError, match="scores"):
        runs._read_json_object(path, "result")
