"""Real immutable singleton preparation; no optimizer or private input."""

import copy

import pytest
import yaml
from test_reference_stage_retention import _second_stage

from diffeoforge import reference_stage_screening as screening
from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.runs import _validate_manifest_schema, prepare_run, verify_prepared_run


@pytest.fixture
def cold_screen(tmp_path, monkeypatch):
    _, _, _, second = _second_stage(tmp_path, monkeypatch)
    queued = screening.start_screening(second, (second.plan.selected_pilot_subjects[0].filename,))
    child = screening._create_probe(queued, queued.early_screening)
    # The older study fixture always inserts synthetic learned fields. Exercise
    # the legitimate cold-grid path separately without editing its bound source.
    config = load_config(child.candidates[0].config_path)
    inputs = validate_input_paths(config, child.candidates[0].config_path)
    config["input"].update(directory=str(inputs.input_directory), template=str(inputs.template))
    for key in ("initial_control_points", "initial_momenta", "initial_momenta_subjects"):
        config["model"]["deformation"].pop(key, None)
    return config, inputs


def _prepare_screen(tmp_path, config, inputs, extra_files=()):
    source = tmp_path / "cold-screen.yaml"
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    run = prepare_run(source, output_directory=tmp_path / "prepared")
    manifest = verify_prepared_run(run)
    assert manifest["input_count"]["subjects"] == 1
    expected = [
        "config/source-config.yaml",
        "config/effective-config.yaml",
        f"input/template/{inputs.template.name}",
        f"input/subjects/{inputs.subjects[0].name}",
        "engine/model.xml",
        "engine/data_set.xml",
        "engine/optimization_parameters.xml",
        *extra_files,
    ]
    assert sorted(item["path"] for item in manifest["protected_artifacts"]) == sorted(expected)
    assert manifest["effective_config"]["optimization"]["freeze_template"] is True
    assert manifest["effective_config"]["optimization"]["freeze_control_points"] is True
    return manifest


def test_cold_singleton_screen_protects_default_adapters(tmp_path, cold_screen):
    config, inputs = cold_screen
    extra_files = ["engine/sitecustomize.py"]
    if config["runtime"]["launcher"]["type"] == "wsl":
        extra_files.append("engine/backend_control.py")
    manifest = _prepare_screen(tmp_path, config, inputs, extra_files)
    assert manifest["effective_config"]["output"]["checkpoint_mode"] == "compact_final_export"


@pytest.mark.parametrize("production", [False, True])
def test_native_full_screen_protects_numerical_adapter(tmp_path, cold_screen, production):
    config, inputs = cold_screen
    # Historical full output has no run-local arithmetic. New full output still needs it.
    if not production:
        config["runtime"].pop("production_profile")
        config["runtime"]["precision"] = "float32"
    config["runtime"].update(
        device="cpu", launcher={"type": "native", "executable": "deformetrica"}
    )
    config["optimization"]["method"] = "gradient_ascent"
    config["output"]["checkpoint_mode"] = "native_full_outputs"
    config["output"].pop("process_control", None)
    files = ("engine/sitecustomize.py",) if production else ()
    manifest = _prepare_screen(tmp_path, config, inputs, files)
    if production:
        from diffeoforge.reference_production import PROFILE

        assert manifest["effective_config"]["runtime"]["production_profile"] == PROFILE
        return
    missing = copy.deepcopy(manifest)
    missing["protected_artifacts"].pop()
    with pytest.raises(ConfigurationError, match="too short"):
        _validate_manifest_schema(missing)
    ordinary = copy.deepcopy(manifest)
    ordinary["input_count"]["subjects"] = 2
    ordinary["inputs"].append(copy.deepcopy(ordinary["inputs"][-1]))
    with pytest.raises(ConfigurationError, match="too short"):
        _validate_manifest_schema(ordinary)
    for key in ("freeze_template", "freeze_control_points"):
        unsafe = copy.deepcopy(manifest)
        unsafe["effective_config"]["optimization"][key] = False
        with pytest.raises(ConfigurationError):
            _validate_manifest_schema(unsafe)
    unsafe = copy.deepcopy(manifest)
    unsafe["effective_config"]["project"]["parameter_provenance"]["recommendation"][
        "calibration_plan"
    ]["execution_scope"] = "joint_pilot"
    with pytest.raises(ConfigurationError):
        _validate_manifest_schema(unsafe)
