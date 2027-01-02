from __future__ import annotations

from pathlib import Path

import pytest

from diffeoforge.cli import main
from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.initialization import (
    EXPLORATORY_RATIOS,
    detect_template,
    initialize_project,
)
from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_CONVERGENCE,
    GRADIENT_CONVERGENCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    atlas_iteration_limit,
    independent_policy,
)

REPOSITORY_ROOT = Path(__file__).parents[1]
MESH_DIRECTORY = REPOSITORY_ROOT / "examples" / "synthetic" / "meshes"


@pytest.mark.parametrize("extension", (".vtk", ".ply", ".obj", ".stl"))
def test_template_detection_accepts_each_supported_source_extension(
    tmp_path: Path,
    extension: str,
) -> None:
    expected = tmp_path / f"template{extension}"
    expected.write_bytes(b"identity-only fixture")

    assert detect_template(tmp_path) == expected.resolve()


def test_template_detection_rejects_ambiguous_supported_formats(tmp_path: Path) -> None:
    (tmp_path / "template.obj").write_bytes(b"obj")
    (tmp_path / "Template.ply").write_bytes(b"ply")

    with pytest.raises(ConfigurationError, match="More than one supported"):
        detect_template(tmp_path)


def test_init_creates_valid_transparent_geometry_scaled_config(tmp_path: Path) -> None:
    config_path = tmp_path / "atlas.yaml"

    result = initialize_project(
        MESH_DIRECTORY,
        units="millimeter",
        config_path=config_path,
    )

    loaded = load_config(config_path)
    inputs = validate_input_paths(loaded, config_path)
    diagonal = result.preflight.template.bounding_box_diagonal
    assert inputs.subject_count == 5
    assert loaded["project"]["atlas_stop"] == independent_policy(MORPHOSPACE_STABILITY)
    assert result.config == result.preflight.config == loaded
    assert inputs.template.name == "template.vtk"
    assert loaded["runtime"]["launcher"]["type"] == "container"
    assert loaded["model"]["attachment"]["kernel_width"] == pytest.approx(
        diagonal * EXPLORATORY_RATIOS["attachment_kernel_width"], rel=1e-7
    )
    assert set(result.derived_parameters) == set(EXPLORATORY_RATIOS)
    text = config_path.read_text(encoding="utf-8")
    assert "not scientifically validated defaults" in text
    assert "attachment_kernel_width" in text


def test_explicit_model_parameters_are_not_labelled_as_derived(tmp_path: Path) -> None:
    result = initialize_project(
        MESH_DIRECTORY,
        units="unitless",
        config_path=tmp_path / "explicit.yaml",
        attachment_kernel_width=0.45,
        deformation_kernel_width=0.6,
        initial_control_point_spacing=0.6,
        noise_std=0.1,
    )

    assert result.derived_parameters == ()
    assert result.config["model"]["attachment"]["kernel_width"] == 0.45
    assert "exploratory starting values" not in result.config_path.read_text(encoding="utf-8")


def test_advanced_scale_ratios_and_optimizer_values_are_persisted(tmp_path: Path) -> None:
    ratios = {
        "attachment_kernel_width": 0.04,
        "deformation_kernel_width": 0.08,
        "initial_control_point_spacing": 0.07,
        "noise_std": 0.01,
    }
    result = initialize_project(
        MESH_DIRECTORY,
        units="millimeter",
        config_path=tmp_path / "advanced.yaml",
        parameter_profile="advanced",
        parameter_ratios=ratios,
        max_iterations=321,
        initial_step_size=0.0025,
        convergence_tolerance=0.000002,
    )

    config = load_config(result.config_path)
    diagonal = result.preflight.template.bounding_box_diagonal
    assert config["project"]["parameter_provenance"] == {
        "profile": "advanced",
        "scale_reference": "template_bounding_box_diagonal",
        "ratios": ratios,
        "sources": {
            "attachment_kernel_width": "template_diagonal_ratio",
            "deformation_kernel_width": "template_diagonal_ratio",
            "initial_control_point_spacing": "template_diagonal_ratio",
            "noise_std": "template_diagonal_ratio",
        },
    }
    assert config["model"]["attachment"]["kernel_width"] == pytest.approx(
        diagonal * ratios["attachment_kernel_width"], rel=1e-7
    )
    assert config["model"]["deformation"]["kernel_width"] == pytest.approx(
        diagonal * ratios["deformation_kernel_width"], rel=1e-7
    )
    assert config["optimization"]["max_iterations"] == 321
    assert config["optimization"]["initial_step_size"] == 0.0025
    assert config["optimization"]["convergence_tolerance"] == 0.000002
    assert "0.04 x template diagonal" in result.config_path.read_text(encoding="utf-8")


def test_init_refuses_to_overwrite_configuration(tmp_path: Path) -> None:
    config_path = tmp_path / "atlas.yaml"
    config_path.write_text("owned by user\n", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="will not be overwritten"):
        initialize_project(MESH_DIRECTORY, units="unitless", config_path=config_path)

    assert config_path.read_text(encoding="utf-8") == "owned by user\n"

    with pytest.raises(ConfigurationError, match="not recognized"):
        initialize_project(
            MESH_DIRECTORY,
            units="unitless",
            config_path=config_path,
            overwrite=True,
        )
    assert config_path.read_text(encoding="utf-8") == "owned by user\n"


def test_init_cli_creates_config_and_html_report(capsys, tmp_path: Path) -> None:
    config_path = tmp_path / "atlas.yaml"

    return_code = main(
        [
            "init",
            str(MESH_DIRECTORY),
            "--units",
            "unitless",
            "--config",
            str(config_path),
        ]
    )

    captured = capsys.readouterr()
    assert return_code == 0
    assert config_path.is_file()
    assert load_config(config_path)["project"]["atlas_stop"] == independent_policy(
        MORPHOSPACE_STABILITY
    )
    assert config_path.with_suffix(".preflight.html").is_file()
    assert "Subject meshes: 5" in captured.out
    assert "exploratory geometry-scaled values" in captured.out
    assert "Preflight report:" in captured.out


def test_optional_joint_cap_in_cli_and_generated_api_config(tmp_path):
    cli = tmp_path / "limited.yaml"
    args = ["init", str(MESH_DIRECTORY), "--units", "unitless", "--no-report"]
    assert main([*args, "--config", str(cli), "--iteration-limit", "321"]) == 0
    expected = independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=False)
    config = load_config(cli)
    assert config["project"]["atlas_stop"] == expected
    assert atlas_iteration_limit(config) == 321
    automatic = initialize_project(
        MESH_DIRECTORY, units="unitless", config_path=tmp_path / "open.yaml", max_iterations=321,
    )
    assert automatic.config["optimization"]["max_iterations"] == 321
    assert atlas_iteration_limit(automatic.config) is None
    invalid = tmp_path / "invalid.yaml"
    assert main([*args, "--config", str(invalid), "--iteration-limit", "0"]) == 2
    assert not invalid.exists()


@pytest.mark.parametrize("mode", [DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE])
def test_cli_joint_convergence_can_remove_cap_for_init_and_resume(tmp_path, monkeypatch, mode):
    from diffeoforge import cli

    args = ["init", str(MESH_DIRECTORY), "--units", "unitless", "--no-report"]
    options = ["--joint-stop", mode, "--joint-tolerance", "1e-4"]
    for label, budget in (("default", []), ("open", ["--unlimited"]),
                          ("capped", ["--iteration-limit", "500"])):
        path = tmp_path / f"{label}.yaml"
        assert main([*args, "--config", str(path), *options, *budget]) == 0
        cfg = load_config(path)
        assert cfg["project"]["atlas_stop"] == independent_policy(
            mode, tolerance=1e-4, unlimited_iterations=label == "open",
        )
        if label == "default":
            assert atlas_iteration_limit(cfg) == cfg["optimization"]["max_iterations"] > 0
        else:
            assert atlas_iteration_limit(cfg) == (None if label == "open" else 500)

    calls = []

    def observe(source, **options):
        calls.append(options)
        raise ConfigurationError("Stop after parsing the requested continuation")

    monkeypatch.setattr(cli, "prepare_resume_run", observe)
    resume = ["resume", str(tmp_path)]
    assert main([*resume, "--joint-stop", ITERATION_TARGET, "--unlimited"]) == 2
    assert main([*resume, "--unlimited"]) == 2
    assert main([*resume, *options]) == 2
    assert not calls
    assert main([*resume, *options, "--unlimited"]) == 2
    assert calls == [{
        "run_id": None, "iteration_limit": None,
        "joint_policy": independent_policy(mode, tolerance=1e-4, unlimited_iterations=True),
    }]


def test_init_rejects_mismatched_caps_and_rules_before_writing(tmp_path):
    path = tmp_path / "invalid.yaml"
    args = ["init", str(MESH_DIRECTORY), "--units", "unitless", "--config", str(path)]
    for flags in (["--joint-stop", ITERATION_TARGET, "--unlimited"],
                  ["--joint-stop", MORPHOSPACE_STABILITY, "--joint-tolerance", "1e-4"],
                  ["--joint-tolerance", "1e-4"]):
        assert main([*args, *flags]) == 2
        assert not path.exists()
    with pytest.raises(ConfigurationError, match="unbounded policy"):
        initialize_project(
            MESH_DIRECTORY, units="unitless", config_path=path, joint_iteration_limit=500,
            joint_policy=independent_policy(DEFORMETRICA_CONVERGENCE, unlimited_iterations=True),
        )
    assert not path.exists()
