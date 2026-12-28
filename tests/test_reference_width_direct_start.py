"""A direct joint handoff is evidence for its original parameters only."""

import json
import os
from pathlib import Path

import pytest
import test_reference_validation as validation
import yaml
from test_reference_pca import _completed_reference_run
from test_reference_width_refinement import _completed_boundary

import diffeoforge.reference_width_refinement as refinement
from diffeoforge.config import ConfigurationError, load_config, validate_input_paths
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_atlas_handoff import (
    choose_direct_joint_start,
    configure_preserved_pilot,
    learned_seed,
)
from diffeoforge.reference_calibration_study import (
    STUDY_MANIFEST,
    ReferenceCalibrationStudyError,
    load_reference_calibration_study,
)
from diffeoforge.reference_pca import load_reference_momenta
from diffeoforge.runs import prepare_run, verify_prepared_run


def _bind_joint_pilot(final, study):
    # Use a synthetic completed native inventory with nonzero pilot momenta.
    # Exercise the real approval, source, field and row verifiers at every step.
    run = _completed_reference_run(
        study.study_directory / "Felder München", config_path=study.candidates[0].config_path,
    )
    fields = load_reference_momenta(run)
    template = run / "output" / "DeterministicAtlas__EstimatedParameters__Template_surface.vtk"
    seed = {
        "files": {
            role: {"copy": path.relative_to(run).as_posix(), "sha256": sha256_file(path)}
            for role, path in (
                ("template", template), ("control_points", fields.control_points_path),
                ("momenta", fields.momenta_path),
            )
        },
        "source_run_directory": str(run),
        "source_manifest_sha256": fields.source_hashes["manifest.json"],
        "subject_labels": list(fields.subject_labels),
    }

    def relative(path):
        return Path(os.path.relpath(path, final.parent)).as_posix()

    config = load_config(final)
    config["input"].update(
        directory=relative(config["input"]["directory"]), template=relative(template),
    )
    config["model"]["deformation"]["initial_control_points"] = relative(fields.control_points_path)
    configure_preserved_pilot(config, root=run, seed=seed, config_directory=final.parent)
    final.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")


@pytest.fixture
def direct_boundary(tmp_path, monkeypatch):
    base = tmp_path / "München pilot"
    base.mkdir()
    monkeypatch.setattr(validation, "_add_learned_seed", _bind_joint_pilot)
    final = validation._calibrated_project(base, learned_seed=True)
    linked = final.with_name("Übernahme alt.yaml")
    linked.write_bytes(final.read_bytes())
    source = choose_direct_joint_start(linked, enabled=True)
    return linked, *_completed_boundary(tmp_path, monkeypatch, source)


def test_direct_handoff_is_archived_without_reusing_approval(tmp_path, direct_boundary):
    linked, source, lab, sensitivity = direct_boundary
    config = load_config(source)
    inputs = validate_input_paths(config, source)
    assert learned_seed(config)["direct_joint_start"]["source_config_filename"] == linked.name
    assert not Path(config["input"]["template"]).is_absolute()
    assert "Felder München" in config["input"]["template"]
    history = {
        f"seed/history/{source.name}": source,
        f"seed/history/{linked.name}": linked,
        "seed/initial/template.vtk": inputs.template,
        "seed/initial/initial_control_points.txt": inputs.initial_control_points,
        "seed/initial/initial_momenta.txt": inputs.initial_momenta,
    }
    original = {key: sha256_file(path) for key, path in history.items()}
    destination = tmp_path / "Prüfung neu"
    study = refinement.create_reference_width_refinement_study(lab, sensitivity, destination)
    assert {key: sha256_file(path) for key, path in history.items()} == original
    moved = destination.rename(tmp_path / "Verschoben ä")
    (tmp_path / "München pilot").rename(tmp_path / "archived")
    lab.rename(tmp_path / "lab archived")
    reopened = load_reference_calibration_study(moved / "study")
    assert reopened.study_id == study.study_id
    assert not reopened.selected_candidate_ids and not reopened.visual_reviews
    assert len(reopened.candidates) == 7
    manifest = json.loads((moved / "study" / STUDY_MANIFEST).read_bytes())
    execution = json.loads((moved / refinement.WIDTH_REFINEMENT_MANIFEST).read_bytes())["execution"]
    for relative, digest in original.items():
        assert execution["files"][relative] == manifest["portable_inputs"][relative] == digest
        assert sha256_file(moved / relative) == digest

    pilot = load_config(moved / execution["pilot_config"])
    for section, key in (
        ("attachment", "kernel_width"), ("deformation", "kernel_width"),
        ("deformation", "initial_control_point_spacing"),
    ):
        assert pilot["model"][section][key] < config["model"][section][key]
    for path in (
        moved / execution["seed_config"], moved / execution["pilot_config"],
        moved / "study" / manifest["source_config"]["copy"],
        *(item.config_path for item in reopened.candidates),
    ):
        fresh = load_config(path)
        provenance = fresh["project"]["parameter_provenance"]["recommendation"]
        assert "calibration_result" not in provenance
        checked = validate_input_paths(fresh, path)
        assert checked.initial_control_points is None and checked.initial_momenta is None
        assert checked.template != moved / "seed/initial/template.vtk"
        assert sha256_file(checked.template) == reopened.plan.template_sha256
    run = prepare_run(reopened.candidates[0].config_path, run_id="fresh")
    prepared = verify_prepared_run(run)["effective_config"]
    assert "calibration_result" not in prepared["project"]["parameter_provenance"]["recommendation"]
    for yaml_path in (source, linked):
        saved = moved / "seed/history" / yaml_path.name
        content = saved.read_bytes()
        saved.write_bytes(content + b"\n")
        with pytest.raises(ReferenceCalibrationStudyError, match="Portable pilot input changed"):
            load_reference_calibration_study(moved / "study")
        saved.write_bytes(content)


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_direct_refuses_lost_or_changed_link(tmp_path, direct_boundary, damage):
    linked, _, lab, sensitivity = direct_boundary
    if damage == "missing":
        linked.unlink()
    else:
        linked.write_bytes(linked.read_bytes() + b"\n")
    destination = tmp_path / "width"
    with pytest.raises(ConfigurationError, match="Direct joint"):
        refinement.create_reference_width_refinement_study(lab, sensitivity, destination)
    assert not destination.exists()
    assert not list(tmp_path.glob(".width-*"))


def test_direct_rechecks_staged_link_before_publication(tmp_path, direct_boundary, monkeypatch):
    linked, _, lab, sensitivity = direct_boundary
    destination = tmp_path / "width"
    prepare = refinement.create_reference_calibration_study

    def damage_staged_link(source, study, **kwargs):
        snapshot = prepare(source, study, **kwargs)
        (study.parent / "seed/history" / linked.name).unlink()
        return snapshot

    monkeypatch.setattr(refinement, "create_reference_calibration_study", damage_staged_link)
    with pytest.raises(ReferenceCalibrationStudyError, match="Portable pilot input changed"):
        refinement.create_reference_width_refinement_study(lab, sensitivity, destination)
    assert not destination.exists()
    assert not list(tmp_path.glob(".width-*"))
