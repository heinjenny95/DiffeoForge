"""A fresh GPU screening pair opts in once. Old adapters and later fits stay distinct."""

import ast
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_guided_pilot import approve, run_batch
from test_reference_calibration_study import _project

from diffeoforge import pilot_preview_configuration as preview
from diffeoforge import pilot_transport as transport
from diffeoforge import reference_attachment_comparison as methods
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge import reference_production as prod
from diffeoforge import reference_rk2
from diffeoforge.backends.deformetrica_reference import render_engine_file_bytes
from diffeoforge.config import ConfigurationError, load_config
from diffeoforge.pilot_common_projection import basis_configuration
from diffeoforge.pilot_preview_configuration import mark_atlas
from diffeoforge.reference_finite_accepted_guard import clear_runtime_markers
from diffeoforge.reference_optimizer_state import optimizer_model_signature
from diffeoforge.reference_pilot_continuation import _configuration


def gpu_project(tmp_path):
    path = _project(tmp_path)
    config = load_config(path)
    config["runtime"].update(
        device="cuda",
        precision="float64",
        production_profile=prod.PROFILE,
        kernel_backend="keops",
        processes=1,
        launcher=dict(type="wsl", distribution="Example", executable="/bin/deformetrica"),
    )
    config["project"]["parameter_provenance"]["attachment_selection"] = dict(
        version=methods.VERSION,
        mode="auto",
        state="pending",
        workflow=guided.ADAPTIVE_VERSION,
    )
    config["model"]["deformation"]["use_rk2"] = True
    study._write_yaml(path, config, overwrite=True)
    return path


def test_sealed_pair_and_successors(tmp_path, monkeypatch):
    path = gpu_project(tmp_path)
    parent = study.create_reference_calibration_study(path, tmp_path / "pilot")
    pair = methods.prepare(parent.study_directory)
    assert not transport.selected(load_config(path))
    assert len(pair.candidates) == 2
    for candidate in pair.candidates:
        config = load_config(candidate.config_path)
        assert transport.profile(config) == transport.PROFILE
        evidence = SimpleNamespace(manifest={"effective_config": config})
        resumed = _configuration(candidate, evidence)
        assert transport.selected(resumed)
        assert prod.implementation(config) == prod.implementation(resumed)
        basis = basis_configuration(pair, {"candidate_id": candidate.candidate_id})
        assert not transport.selected(basis)
        for clear in (clear_runtime_markers, mark_atlas):
            successor = deepcopy(config)
            clear(successor)
            assert not transport.selected(successor)

    completed = run_batch(pair, monkeypatch)
    reviewed = approve(approve(completed, "guided-current"), "guided-varifold")
    next_pair = guided.next_action(reviewed.study_directory, "adaptive_tie")
    assert all(transport.profile(load_config(c.config_path)) == transport.SINGLE_PROFILE
               for c in next_pair.candidates)
    reopened = study.load_reference_calibration_study(pair.study_directory)
    assert all(transport.selected(load_config(c.config_path)) for c in reopened.candidates)


@pytest.fixture
def screen(tmp_path):
    config = load_config(gpu_project(tmp_path))
    config["project"]["parameter_provenance"]["attachment_selection"].update(
        state="selected",
        selected_method="current",
    )
    config["optimization"].update(
        method="gradient_ascent",
        freeze_template=True,
        freeze_control_points=True,
    )
    manifest = dict(
        inputs=dict(subjects=[{}]),
        attachment_comparison=dict(
            guided=dict(phase="screen", history=[], screen_trials_spent=2),
            methods={"guided-current": "current", "guided-varifold": "varifold"},
        ),
    )
    transport.mark(config, manifest)
    assert transport.selected(config)
    return config, manifest


def test_adapter_identity_and_shooting(screen, tmp_path):
    config, _ = screen
    original = deepcopy(config)
    original["project"]["parameter_provenance"].pop("pilot_transport")
    assert transport.rk2_source(original) == reference_rk2.SOURCE
    assert prod.shooting_source(original) == prod.adapter_source({"runtime": config["runtime"]})
    assert prod.implementation(config) != prod.implementation(original)
    labels = ("a.vtk",)
    assert optimizer_model_signature(config, labels) != optimizer_model_signature(original, labels)
    rendered = render_engine_file_bytes(config, Path("t.vtk"), [Path(labels[0])])
    script = rendered["sitecustomize.py"]
    ast.parse(script, feature_version=(3, 8))
    assert repr(prod.native_source(config)).encode() in script
    assert repr(prod.native_source(config)) in prod.shooting_source(config)
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine/sitecustomize.py").write_bytes(script)
    prod.verify_source(tmp_path, config, exact=True)
    with pytest.raises(ConfigurationError, match="incompatible"):
        prod.verify_source(tmp_path, original, exact=True)
    with pytest.raises(ConfigurationError, match="single specimen"):
        render_engine_file_bytes(config, Path("t.vtk"), [Path("a.vtk"), Path("b.vtk")])


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("runtime", "device", "cpu"),
        ("runtime", "processes", 2),
        ("runtime", "precision", "float32"),
        ("runtime", "kernel_backend", "torch"),
        ("optimization", "method", "lbfgs"),
        ("optimization", "freeze_template", False),
        ("optimization", "freeze_control_points", False),
        ("project", "atlas_stop", {}),
        ("deformation", "use_rk2", False),
        ("deformation", "initial_momenta", "start.txt"),
        ("parameter_provenance", "regional_fit", {}),
        ("parameter_provenance", "pilot_review", {}),
    ],
)
def test_other_profiles_never_inherit_screening_schedule(screen, section, key, value):
    config, manifest = screen
    target = {"deformation": config["model"], "parameter_provenance": config["project"]}
    target.get(section, config)[section][key] = value
    with pytest.raises(ConfigurationError, match="pilot transport"):
        prod.validate(config)
    transport.mark(config, manifest)
    assert not transport.selected(config)


def test_no_binding_from_preview_or_non_screening_stages(screen):
    config, manifest = screen
    guided_info = manifest["attachment_comparison"]["guided"]
    config["project"]["parameter_provenance"].pop("pilot_live_preview", None)
    transport.mark(config, manifest)
    assert transport.selected(config)
    guided_info.update(phase="joint")
    transport.mark(config, manifest)
    assert not transport.selected(config)
    guided_info.update(phase="screen")
    manifest["inputs"]["subjects"].append({})
    transport.mark(config, manifest)
    assert not transport.selected(config)


@pytest.mark.parametrize("warm", [False, True])
def test_joint_transport_requires_ordered_pilot_labels(screen, warm):
    config, manifest = screen
    prov = config["project"]["parameter_provenance"]
    plan = prov["recommendation"]["calibration_plan"]
    subjects = plan["selected_pilot_subjects"]
    labels = sorted((s["filename"] for s in subjects), key=Path)
    assert len(labels) >= 2
    manifest["inputs"]["subjects"] = list(reversed(subjects))
    manifest["attachment_comparison"]["guided"].update(phase="joint", target=None)
    config["optimization"].update(freeze_template=False, freeze_control_points=False)
    deform = config["model"]["deformation"]
    if warm:
        deform.update(initial_control_points="controls.txt", initial_momenta="momenta.txt",
                      initial_momenta_subjects=labels)
    preview.mark(config, manifest)
    transport.mark(config, manifest)
    assert transport.profile(config) == transport.JOINT_PROFILE
    assert prov["pilot_live_preview"] == preview.GRID_ATLAS_DECLARATION
    paths = [Path(name) for name in labels]
    rendered = render_engine_file_bytes(
        config, Path("t.vtk"), paths, Path("controls.txt"), Path("momenta.txt") if warm else None
    )
    assert repr(prod.native_source(config)).encode() in rendered["sitecustomize.py"]
    assert repr(prod.native_source(config)) in prod.shooting_source(config)
    with pytest.raises(ConfigurationError, match="Staged momenta"):
        render_engine_file_bytes(
            config, Path("t.vtk"), paths, Path("controls.txt"),
            None if warm else Path("unexpected.txt")
        )
    for changed in (paths[:1], paths[::-1], paths + [Path("extra.vtk")]):
        with pytest.raises(ConfigurationError, match="declared pilot subjects"):
            render_engine_file_bytes(config, Path("t.vtk"), changed)
    if warm:
        deform["initial_momenta_subjects"] = labels[::-1]
        with pytest.raises(ConfigurationError, match="pilot transport"):
            prod.validate(config)
    manifest["inputs"]["subjects"] = subjects[:-1]
    transport.mark(config, manifest)
    assert not transport.selected(config)


def test_regular_projection_and_warm_successors(screen):
    config, manifest = screen
    target = "specimen.vtk"
    manifest["inputs"]["subjects"] = [dict(filename=target)]
    guided_info = manifest["attachment_comparison"]["guided"]
    guided_info.update(phase="validate", goal="next_form", target=target)
    transport.mark(config, manifest)
    assert transport.profile(config) == transport.SINGLE_PROFILE
    source = transport.rk2_source(config)
    transport.mark_single(config, target)
    assert transport.profile(config) == transport.SINGLE_PROFILE
    prov = config["project"]["parameter_provenance"]
    prov["recommendation"]["calibration_plan"]["execution_scope"] = "single_specimen_probe"
    deform = config["model"]["deformation"]
    deform.update(initial_control_points="controls.txt", initial_momenta="momenta.txt",
                  initial_momenta_subjects=[target])
    for phase, goal in (("validate", "form_model_check"), ("refine", "common_continue")):
        guided_info.update(phase=phase, goal=goal)
        transport.mark(config, manifest)
        assert transport.profile(config) == transport.SINGLE_PROFILE
        assert transport.rk2_source(config) == source
        rendered = render_engine_file_bytes(
            config, Path("t.vtk"), [Path(target)], Path("controls.txt"), Path("momenta.txt")
        )
        assert repr(prod.native_source(config)).encode() in rendered["sitecustomize.py"]
    with pytest.raises(ConfigurationError, match="different subjects"):
        render_engine_file_bytes(config, Path("t.vtk"), [Path("another.vtk")])
    transport.mark_single(config, "another.vtk")
    assert not transport.selected(config)
    for field in ("regional_fit", "finite_accepted_guard", "surface_gather"):
        prov[field] = {}
        transport.mark(config, manifest)
        assert not transport.selected(config)
        del prov[field]
