from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_reference_validation import _calibrated_project

import diffeoforge.reference_width_refinement as refinement
from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.mesh import sha256_file
from diffeoforge.mesh_check_progress import observe_mesh_checks
from diffeoforge.reference_atlas_handoff import ZERO_METHOD, learned_seed
from diffeoforge.reference_calibration_study import (
    STUDY_MANIFEST,
    ReferenceCalibrationStudyError,
    _append_event,
    _final_configuration,
    _verify_manifest,
    load_reference_calibration_study,
)
from diffeoforge.reference_sensitivity_assessment import (
    SENSITIVITY_ASSESSMENT_JSON,
    ReferenceSensitivityAssessmentArtifact,
    _search_boundary,
)
from diffeoforge.reference_validation_study import (
    create_reference_validation_study,
    load_reference_validation_study,
)


def _boundary(tmp_path, monkeypatch, *, relative=True, learned=True, external=False):
    base = tmp_path / "München pilot"
    base.mkdir()
    original = _calibrated_project(base, learned_seed=bool(learned))
    config = load_config(original)
    if external:
        controls = base / "external.txt"
        controls.write_text("0 1 2\n3 4 5\n")
        config["model"]["deformation"]["initial_control_points"] = str(controls)
    if learned == "zero":
        handoff = learned_seed(config)
        handoff["method"] = ZERO_METHOD
        handoff.pop("initial_momenta_sha256")
        for key in ("initial_momenta", "initial_momenta_subjects"):
            config["model"]["deformation"].pop(key)
    source = original.parent / "Übernahme" / "nested" / "atlas.yaml"
    source.parent.mkdir(parents=True)
    if relative:
        for section, keys in (
            (config["input"], ("directory", "template")),
            (config["model"]["deformation"], ("initial_control_points", "initial_momenta")),
        ):
            for key in keys:
                if key in section:
                    section[key] = Path(os.path.relpath(section[key], source.parent)).as_posix()
    source.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    lab = tmp_path / "Validation Lab"
    create_reference_validation_study(source, lab, resample_count=1)

    # Keep real study/plan and frozen input checks. Only the numerical winner
    # and sensitivity assessment stand in for fitting and measuring the meshes.
    def completed(directory):
        study = load_reference_validation_study(directory)
        winner = SimpleNamespace(recommended_finalist_id="more-local")
        return replace(study, status="completed", assessment=winner)

    report = {
        "source": {"validation_study_directory": str(lab)},
        "search_boundary": _search_boundary(completed(lab)),
    }
    sensitivity = tmp_path / "sensitivity"
    sensitivity.mkdir()
    (sensitivity / SENSITIVITY_ASSESSMENT_JSON).write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setattr(refinement, "load_reference_validation_study", completed)
    monkeypatch.setattr(
        refinement, "verify_reference_sensitivity_assessment",
        lambda directory: ReferenceSensitivityAssessmentArtifact(directory, report),
    )
    return source, lab, sensitivity


@pytest.mark.parametrize("damage", ["changed", "deleted"])
def test_refinement_reuses_original_external_grid_only_in_archived_seed(
    tmp_path, monkeypatch, damage,
):
    source, lab, sensitivity = _boundary(
        tmp_path, monkeypatch, learned=False, external=True, relative=False,
    )
    controls = validate_input_paths(load_config(source), source).initial_control_points
    expected = sha256_file(controls)
    if damage == "changed":
        controls.write_text("1 2 3\n4 5 6\n")
    else:
        controls.unlink()
    bundle = tmp_path / "pilot"
    study = refinement.create_reference_width_refinement_study(lab, sensitivity, bundle)
    saved = bundle / "seed/atlas-width-refinement.yaml"
    frozen = validate_input_paths(load_config(saved), saved)
    assert sha256_file(frozen.initial_control_points) == expected
    assert len(study.candidates) == 7
    for candidate in study.candidates:
        config = load_config(candidate.config_path)
        assert validate_input_paths(config, candidate.config_path).initial_control_points is None


@pytest.mark.parametrize(
    ("relative", "learned"), [(True, True), (False, True), (True, False), (True, "zero")],
)
def test_refinement_preserves_seed_and_regenerates_pilot_grids_after_move(
    tmp_path, monkeypatch, relative, learned,
):
    source, lab, sensitivity = _boundary(tmp_path, monkeypatch, relative=relative, learned=learned)
    original = load_config(source)
    inputs = validate_input_paths(original, source)
    files = [source, inputs.template, *inputs.subjects]
    files.extend(path for path in (inputs.initial_control_points, inputs.initial_momenta) if path)
    before = {path: sha256_file(path) for path in files}
    destination = tmp_path / "Neue Prüfung"
    created = refinement.create_reference_width_refinement_study(
        lab, sensitivity, destination, pilot_max_iterations=7,
    )
    assert {path: sha256_file(path) for path in files} == before
    moved = destination.rename(tmp_path / "Verschoben ä")
    (tmp_path / "München pilot").rename(tmp_path / "archived")
    lab.rename(tmp_path / "unavailable")

    receipt = json.loads((moved / refinement.WIDTH_REFINEMENT_MANIFEST).read_bytes())
    execution = receipt["execution"]
    assert receipt["source"]["config_sha256"] == before[source]
    seed_path = moved / execution["seed_config"]
    assert sha256_file(seed_path) == execution["seed_config_sha256"]
    seed = load_config(seed_path)
    frozen = validate_input_paths(seed, seed_path)
    assert learned_seed(seed) == learned_seed(original)
    assert frozen.input_directory.is_relative_to(moved)
    assert frozen.subject_count == inputs.subject_count
    for role in ("template", "initial_control_points", "initial_momenta"):
        copied = getattr(frozen, role)
        assert bool(copied) == bool(getattr(inputs, role))
        if copied:
            assert copied.is_relative_to(moved)
            assert sha256_file(copied) == before[getattr(inputs, role)]

    study = load_reference_calibration_study(moved / "study")
    assert study.study_id == created.study_id
    assert len(study.candidates) == 7
    for candidate in study.candidates:
        config = load_config(candidate.config_path)
        checked = validate_input_paths(config, candidate.config_path)
        assert checked.subject_count == study.plan.pilot_subject_count
        assert sha256_file(checked.template) == study.plan.template_sha256
        assert not learned_seed(config)
        assert checked.initial_control_points is None and checked.initial_momenta is None
        assert config["optimization"]["max_iterations"] == 7
    root = study.study_directory
    progress = []
    with observe_mesh_checks(progress.append):
        manifest = _verify_manifest(root)
    count = len(manifest["inputs"]["subjects"]) + 1
    assert [(p.completed, p.total, p.checking) for p in progress] == [
        item for index in range(count)
        for item in ((index, count, True), (index + 1, count, False))
    ]
    archived = root / manifest["source_config"]["copy"]
    validate_input_paths(load_config(archived), archived)
    saved = json.loads((root / STUDY_MANIFEST).read_bytes())
    assert not Path(saved["inputs"]["full_cohort"]["directory"]).is_absolute()
    # A full progress bar only accounts for the template and pilot meshes.
    # The separately copied seed must still pass its own integrity check.
    original_seed = seed_path.read_bytes()
    seed_path.write_bytes(original_seed + b"\n")
    try:
        with pytest.raises(ReferenceCalibrationStudyError, match="Portable pilot input changed"):
            _verify_manifest(root)
    finally:
        seed_path.write_bytes(original_seed)
    extra = frozen.input_directory / "subject-extra.vtk"
    extra.write_bytes(frozen.subjects[0].read_bytes())
    with pytest.raises(ConfigurationError, match="inventory changed"):
        load_reference_calibration_study(root)
    extra.unlink()
    # Exercise the actual final config writer with synthetic selections.
    selected_ids = {}
    values = {}
    for stage in study.plan.stages:
        candidate = stage.candidates[0]
        selected_ids[stage.stage_id] = candidate.candidate_id
        values.update(candidate.values)
        _append_event(root, "candidate_completed", {
            "stage_id": stage.stage_id,
            "candidate_id": candidate.candidate_id,
            "metrics": {"final_iteration": 3, "runtime_seconds": 1.0, "maximum_iterations": 7},
        })
    final = _final_configuration(
        root, manifest, values, selected_ids, dict.fromkeys(selected_ids, "researcher_manual"),
        "a" * 64,
    )
    selected = load_config(final)
    assert not Path(selected["input"]["directory"]).is_absolute()
    assert validate_input_paths(selected, final).subject_count == inputs.subject_count
    frozen.template.write_bytes(frozen.template.read_bytes() + b"\n")
    with pytest.raises(ConfigurationError, match="Portable pilot input"):
        load_reference_calibration_study(root)


@pytest.mark.parametrize(
    "role", ["source", "template", "initial_control_points", "initial_momenta"],
)
@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_refinement_refuses_lost_or_changed_seed(tmp_path, monkeypatch, role, damage):
    source, lab, sensitivity = _boundary(tmp_path, monkeypatch, relative=False)
    inputs = validate_input_paths(load_config(source), source)
    path = source if role == "source" else getattr(inputs, role)
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    destination = tmp_path / "refinement"
    with pytest.raises((ConfigurationError, refinement.ReferenceWidthRefinementError)):
        refinement.create_reference_width_refinement_study(lab, sensitivity, destination)
    assert not destination.exists()


@pytest.mark.parametrize("damage", ["candidate", "seed"])
def test_refinement_validates_all_files_before_publication(tmp_path, monkeypatch, damage):
    _, lab, sensitivity = _boundary(tmp_path, monkeypatch)
    destination = tmp_path / "refinement"
    prepare = refinement.create_reference_calibration_study

    def damage_after_preparation(source, study, **kwargs):
        assert not destination.exists()
        snapshot = prepare(source, study, **kwargs)
        if damage == "candidate":
            path = snapshot.candidates[-1].config_path
            config = load_config(path)
            config["input"]["directory"] = "missing"
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
        else:
            path = study.parent / "seed" / "initial" / "initial_momenta.txt"
            path.write_bytes(path.read_bytes() + b"\n")
        return snapshot

    monkeypatch.setattr(refinement, "create_reference_calibration_study", damage_after_preparation)
    with pytest.raises(ConfigurationError):
        refinement.create_reference_width_refinement_study(lab, sensitivity, destination)
    assert not destination.exists()
    assert not list(tmp_path.glob(".width-*"))
