"""Synthetic starting fields for controlled template-robustness comparisons."""

import json
import pickle
import shutil
from pathlib import Path

import pytest
import yaml
from test_reference_validation import _calibrated_project
from test_runs import abandon_prepared_run
from test_scientific_provenance import _SyntheticController

from diffeoforge import reference_template_robustness as study
from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.mesh import read_vtk_polydata, sha256_file
from diffeoforge.reference_atlas_handoff import (
    COLD_INDIVIDUAL_METHOD,
    initialization,
    learned_seed,
)
from diffeoforge.runs import prepare_run, recover_run

CONFIG = Path(__file__).parents[1] / "examples" / "minimal-atlas.yaml"


def test_learned_template_gets_independent_valid_starts_and_complete_report(tmp_path: Path):
    source = _calibrated_project(tmp_path, learned_seed=True)
    original = load_config(source)
    inputs = validate_input_paths(original, source)
    protected = {path: path.read_bytes() for path in (
        source, inputs.template, inputs.initial_control_points, inputs.initial_momenta,
        inputs.cohort_template, *inputs.subjects,
    )}
    root = tmp_path / "study"
    snapshot = study.create_reference_template_robustness_study(source, root, start_count=3)
    manifest = json.loads((root / study.TEMPLATE_ROBUSTNESS_MANIFEST).read_bytes())
    assert (root / manifest["source_config"]["copy"]).read_bytes() == protected[source]
    assert manifest["arms"][0]["template_sha256"] == sha256_file(inputs.template)
    vertices = set()
    provenance = original["project"]["parameter_provenance"]["recommendation"]
    for arm, run in zip(manifest["arms"], snapshot.runs, strict=True):
        config = load_config(run.config_path)
        resolved = validate_input_paths(config, run.config_path)
        assert resolved.template == root / arm["template_copy"]
        assert sha256_file(resolved.template) == arm["template_sha256"]
        vertices.add(read_vtk_polydata(resolved.template).vertices)
        assert [p.name for p in resolved.subjects] == [p.name for p in inputs.subjects]
        assert initialization(config) is learned_seed(config) is None
        assert resolved.initial_control_points is resolved.initial_momenta is None
        assert "initial_momenta_subjects" not in config["model"]["deformation"]
        assert config["model"]["deformation"]["initial_control_point_spacing"] == (
            original["model"]["deformation"]["initial_control_point_spacing"]
        )
        recommendation = config["project"]["parameter_provenance"]["recommendation"]
        assert recommendation["calibration_plan"] == provenance["calibration_plan"]
        assert recommendation["calibration_result"] == {
            key: value for key, value in provenance["calibration_result"].items()
            if key != "full_cohort_initialization"
        }
    assert len(vertices) == 3
    result = study.ReferenceTemplateRobustnessRunner(
        root, controller_factory=_SyntheticController,
    ).run_all()
    assert result.status == "completed", [run.error for run in result.runs]
    assert len(result.assessment["pairwise_comparisons"]) == 3
    report = json.loads(result.report_json_path.read_bytes())
    assert report["design"]["initialization"] == {
        "control_points": "uniform_grid_per_template", "momenta": "zero",
    }
    assert study.load_reference_template_robustness_study(root) == result
    assert all(path.read_bytes() == data for path, data in protected.items())


def _source_with_field(tmp_path, kind):
    source = tmp_path / "atlas.yaml"
    shutil.copytree(CONFIG.parent / "synthetic" / "meshes", tmp_path / "synthetic" / "meshes")
    config = load_config(CONFIG)
    inputs = validate_input_paths(config, source)
    controls = tmp_path / "controls.txt"
    controls.write_text("0 0 0\n", encoding="utf-8")
    deformation = config["model"]["deformation"]
    deformation["initial_control_points"] = controls.name
    names = [p.name for p in inputs.subjects]
    if kind == "cold":
        config["project"]["cold_individual_initialization"] = {
            "method": COLD_INDIVIDUAL_METHOD,
            "template_sha256": sha256_file(inputs.template),
            "control_points_sha256": sha256_file(controls),
            "subject_labels": names,
            "subject_sha256": {p.name: sha256_file(p) for p in inputs.subjects},
            "individual_max_iterations": config["optimization"]["max_iterations"],
            "completed_initialization_indices": [],
        }
    elif kind == "momenta":
        (tmp_path / "momenta.txt").write_text(
            f"{len(names)} 1 3\n" + "0.5 0 0\n" * len(names), encoding="utf-8",
        )
        deformation.update(initial_momenta="momenta.txt", initial_momenta_subjects=names)
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    return source


@pytest.mark.parametrize("kind", ["cold", "controls", "momenta"])
def test_relative_starting_files_stay_with_source_only(tmp_path, kind):
    source = _source_with_field(tmp_path, kind)
    frozen = source.read_bytes()
    root = tmp_path / "study"
    snapshot = study.create_reference_template_robustness_study(
        source, root, start_count=2, maximum_iterations=10,
    )
    assert (root / "source" / "atlas.yaml").read_bytes() == frozen == source.read_bytes()
    for run in snapshot.runs:
        config = load_config(run.config_path)
        inputs = validate_input_paths(config, run.config_path)
        assert inputs.initial_control_points is inputs.initial_momenta is None
        assert initialization(config) is None
        assert config["optimization"]["max_iterations"] == 10
    # Moving the original starting files after the freeze cannot change the comparison.
    (tmp_path / "controls.txt").rename(tmp_path / "moved.txt")
    assert study.load_reference_template_robustness_study(root) == snapshot


@pytest.mark.parametrize("problem", ["missing", "malformed", "incompatible"])
def test_invalid_source_field_is_rejected_before_removing_initialization(tmp_path, problem):
    source = _source_with_field(tmp_path, "momenta" if problem == "incompatible" else "controls")
    controls = tmp_path / "controls.txt"
    if problem == "missing":
        controls.unlink()
    elif problem == "malformed":
        controls.write_text("0 nan 1\n", encoding="utf-8")
    else:
        controls.write_text("0 0 0\n1 1 1\n", encoding="utf-8")
    root = tmp_path / "study"
    with pytest.raises(ConfigurationError, match="control|momenta"):
        study.create_reference_template_robustness_study(source, root)
    assert not root.exists()


def test_same_topology_does_not_hide_source_template_drift_during_freeze(tmp_path, monkeypatch):
    source = _source_with_field(tmp_path, "cold")
    root = tmp_path / "study"
    verify = study._validate_starting_topologies

    def replace_start(paths):
        shutil.copyfile(paths[1], paths[0])
        return verify(paths)

    monkeypatch.setattr(study, "_validate_starting_topologies", replace_start)
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="template changed"):
        study.create_reference_template_robustness_study(source, root)
    assert not root.exists()


def _legacy_checks(patch):
    # Reproduce the old schema-only check and design with a real, unmodified hash chain.
    write = study._write_json

    def save(path, manifest, *, overwrite):
        manifest["design"].pop("initialization")
        write(path, manifest, overwrite=overwrite)

    patch.setattr(study, "_write_json", save)
    patch.setattr(study, "_validate_arm_configurations", lambda *args: None)


@pytest.mark.parametrize("problem", ["stale field", "another template", "wrong cohort"])
@pytest.mark.parametrize("resume", [False, True])
def test_invalid_last_arm_blocks_preparation_and_legacy_retry(
    tmp_path, monkeypatch, problem, resume,
):
    root = tmp_path / "study"
    build = study._arm_configuration

    def invalid_last(*args, **kwargs):
        config = build(*args, **kwargs)
        if kwargs["arm_id"] == "diverse-start-02":
            if problem == "stale field":
                config["model"]["deformation"]["initial_control_points"] = "./missing.txt"
            elif problem == "another template":
                config["input"]["template"] = "../../starting-templates/baseline.vtk"
            else:
                config["input"]["subject_pattern"] = "subject-0[12].vtk"
        return config

    monkeypatch.setattr(study, "_arm_configuration", invalid_last)
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="diverse-start-02"):
        study.create_reference_template_robustness_study(CONFIG, root)
    assert not root.exists()

    with monkeypatch.context() as legacy:
        _legacy_checks(legacy)
        study.create_reference_template_robustness_study(CONFIG, root)
        if resume:
            runner = study.ReferenceTemplateRobustnessRunner(
                root, controller_factory=_SyntheticController,
            )

            def pause(event):
                if event["event"] == "run_completed":
                    runner.request_cancel()

            assert runner.run_all(event_callback=pause).completed_run_count == 1
    before = {path: sha256_file(path) for path in root.rglob("*") if path.is_file()}
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="diverse-start-02"):
        study.load_reference_template_robustness_study(root)
    runner = study.ReferenceTemplateRobustnessRunner(
        root, controller_factory=lambda _: pytest.fail("No controller should be created"),
    )
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="diverse-start-02"):
        runner.run_all()
    assert all(sha256_file(path) == digest for path, digest in before.items())
    assert not (root / study.TEMPLATE_ROBUSTNESS_REPORT_JSON).exists()


def test_archived_external_grid_report_remains_verifiable_without_source(tmp_path, monkeypatch):
    source = _source_with_field(tmp_path, "controls")
    controls = tmp_path / "controls.txt"
    original = load_config(source)
    original["model"]["deformation"]["initial_control_points"] = str(controls)
    source.write_text(yaml.safe_dump(original), encoding="utf-8")
    build = study._arm_configuration

    def legacy_arm(*args, **kwargs):
        config = build(*args, **kwargs)
        config["model"]["deformation"]["initial_control_points"] = str(controls)
        return config

    root = tmp_path / "study"
    with monkeypatch.context() as legacy:
        _legacy_checks(legacy)
        legacy.setattr(study, "_arm_configuration", legacy_arm)
        study.create_reference_template_robustness_study(source, root, start_count=2)
        completed = study.ReferenceTemplateRobustnessRunner(
            root, controller_factory=_SyntheticController,
        ).run_all()
    assert completed.status == "completed"
    controls.rename(tmp_path / "moved.txt")
    before = {path: sha256_file(path) for path in root.rglob("*") if path.is_file()}
    assert study.load_reference_template_robustness_study(root) == completed
    assert all(sha256_file(path) == digest for path, digest in before.items())


def test_last_template_drift_in_start_callback_stops_first_dispatch(tmp_path):
    root = tmp_path / "study"
    study.create_reference_template_robustness_study(CONFIG, root, start_count=2)
    target = root / "starting-templates" / "diverse-start-01.vtk"

    def drift(event):
        if event["event"] == "run_started":
            target.unlink()  # Break the hard link before replacing the template.
            shutil.copyfile(target.with_name("baseline.vtk"), target)

    class Forbidden(_SyntheticController):
        def run(self, **kwargs):
            pytest.fail("No controller should run with stale template bytes")

    runner = study.ReferenceTemplateRobustnessRunner(root, controller_factory=Forbidden)
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="copy changed"):
        runner.run_all(event_callback=drift)
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="copy changed"):
        study.load_reference_template_robustness_study(root)
    assert study._load_events(root)[-1]["event"] == "run_failed"


def test_template_substitution_after_preflight_cannot_supply_new_evidence(tmp_path):
    root = tmp_path / "study"
    study.create_reference_template_robustness_study(CONFIG, root, start_count=2)
    templates = root / "starting-templates"

    class SwapTemplate(_SyntheticController):
        def run(self, **kwargs):
            target = templates / "baseline.vtk"
            backup = target.rename(templates / "saved")
            try:
                shutil.copyfile(templates / "diverse-start-01.vtk", target)
                return super().run(**kwargs)
            finally:
                backup.replace(target)

    runner = study.ReferenceTemplateRobustnessRunner(root, controller_factory=SwapTemplate)
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="Staged starting template"):
        runner.run_all()
    loaded = study.load_reference_template_robustness_study(root)
    assert loaded.completed_run_count == loaded.runs[1].attempts == 0
    assert loaded.status == "ready_to_retry"


def test_wrong_template_in_later_checkpoint_blocks_all_dispatch(tmp_path):
    root = tmp_path / "study"
    snapshot = study.create_reference_template_robustness_study(CONFIG, root, start_count=2)
    arm = snapshot.runs[-1]
    request = study._launch_request(root, study._verify_manifest(root), arm)
    fields = {
        "arm_id": arm.arm_id, "attempt": 1,
        "run_directory": request.destination.relative_to(root).as_posix(),
    }
    study._append_event(root, "run_started", fields)
    target = root / "starting-templates" / "diverse-start-01.vtk"
    backup = target.rename(target.with_name("saved"))
    try:
        shutil.copyfile(target.with_name("baseline.vtk"), target)
        run = prepare_run(arm.config_path, run_id=request.run_id)
    finally:
        backup.replace(target)
    abandon_prepared_run(run, checkpoint=pickle.dumps({"current_iteration": 3}))
    recover_run(run, reason="synthetic interruption", confirm_process_stopped=True)
    study._append_event(root, "run_interrupted", fields)
    before = study._load_events(root)
    runner = study.ReferenceTemplateRobustnessRunner(
        root, controller_factory=lambda _: pytest.fail("No controller should be created"),
    )
    with pytest.raises(study.ReferenceTemplateRobustnessError, match="Staged starting template"):
        runner.run_all()
    assert study._load_events(root) == before
