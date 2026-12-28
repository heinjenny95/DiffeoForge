"""Compose real frozen studies from synthetic backend outputs only."""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_reference_pca import _completed_reference_run
from test_reference_validation import _calibrated_project

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_template_robustness as robustness
from diffeoforge import reference_validation_study as validation
from diffeoforge import scientific_report
from diffeoforge.cli import main
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_pca import write_reference_pca_bundle
from diffeoforge.reference_pca_stability import write_reference_pca_stability
from diffeoforge.reference_sensitivity_assessment import write_reference_sensitivity_assessment
from diffeoforge.reference_validation import ValidationRunEvidence
from diffeoforge.scientific_report import (
    SCIENTIFIC_REPORT_MANIFEST,
    SCIENTIFIC_REPORT_SIDECAR,
    ScientificReportError,
    collect_scientific_atlas_report,
    verify_scientific_atlas_report,
    write_scientific_atlas_report,
)

EXAMPLES = Path(__file__).parents[1] / "examples"


class _SyntheticController:
    def __init__(self, request):
        self.request = request

    def run(self, **kwargs):
        request = self.request
        _completed_reference_run(
            request.destination.parent, config_path=request.config_path, run_id=request.run_id
        )
        return SimpleNamespace(completed=True)


def _metrics(directory, *, run_id, finalist_id, cohort_id, expected_subjects=None):
    inputs = json.loads((directory / "manifest.json").read_text("utf-8"))["inputs"]
    names = [Path(i["staged_path"]).name for i in inputs if i["role"] == "subject"]
    if expected_subjects is not None:
        assert set(names) == set(expected_subjects)
    value = 0.01 if finalist_id == "pilot-selected" else 0.25
    return ValidationRunEvidence(
        run_id, finalist_id, cohort_id, True, True, 0, value, value, 2.0,
        atlas_path=str(next((directory / "output").glob("*__Template_surface.vtk"))),
        subject_residual_p95=tuple((name, value) for name in names),
    )


def _atlas(root, config):
    run = _completed_reference_run(root, config_path=config)
    return run, write_reference_pca_bundle(run)


@pytest.fixture(scope="module")
def template_series(tmp_path_factory):
    root = tmp_path_factory.mktemp("template-series")
    config = root / "minimal-atlas.yaml"
    shutil.copyfile(EXAMPLES / config.name, config)
    shutil.copytree(EXAMPLES / "synthetic" / "meshes", root / "synthetic" / "meshes")
    own, first = _atlas(root / "own", config)
    study = root / "study"
    robustness.create_reference_template_robustness_study(config, study, start_count=2)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(robustness, "collect_reference_validation_run_evidence", _metrics)
        snapshot = robustness.ReferenceTemplateRobustnessRunner(
            study, controller_factory=_SyntheticController
        ).run_all()
    assert snapshot.assessment["status"] == "stable_across_tested_start_templates"
    alternate = snapshot.runs[1].run_directory
    write_reference_pca_bundle(alternate)
    # Same names, source YAML, settings and run ID. Only the actual mesh differs.
    meshes = root / "other" / "synthetic" / "meshes"
    shutil.copytree(root / "synthetic" / "meshes", meshes)
    config = shutil.copyfile(config, root / "other" / config.name)
    shutil.copyfile(meshes / "subject-02.vtk", meshes / "subject-01.vtk")
    foreign, second = _atlas(root / "other", config)
    _, third = _atlas(root / "third", config)
    stability = write_reference_pca_stability(first, second, root / "pair")
    return SimpleNamespace(
        own=own, foreign=foreign, alternate=alternate, study=study, stability=stability,
        foreign_pair=write_reference_pca_stability(second, third, root / "other-pair"),
    )


@pytest.mark.parametrize("role", ["own", "alternate"])
def test_different_starting_templates_of_same_series_are_allowed(template_series, role):
    s = template_series
    report = collect_scientific_atlas_report(
        getattr(s, role), template_robustness=s.study
    )
    assert next(c.status for c in report.claims if c.claim_id == "template_robustness") == (
        "supported"
    )


def test_foreign_geometry_cannot_supply_template_claim(template_series, tmp_path):
    s = template_series
    with pytest.raises(ScientificReportError, match="subject|cohort"):
        collect_scientific_atlas_report(s.foreign, template_robustness=s.study)
    output = tmp_path / "report"
    assert main([
        "scientific-report", str(s.foreign), "--template-robustness", str(s.study),
        "--output", str(output),
    ]) == 2
    assert not output.exists()


@pytest.mark.parametrize("side", ["own", "foreign"])
def test_either_member_of_verified_pca_pair_is_allowed(template_series, side):
    s = template_series
    report = collect_scientific_atlas_report(getattr(s, side), pca_stability=s.stability)
    assert report.pca_stability["score_linear_cka"] == pytest.approx(1.0)


def test_pca_pair_without_selected_bundle_is_refused(template_series):
    s = template_series
    with pytest.raises(ScientificReportError, match="PCA bundle"):
        collect_scientific_atlas_report(s.own, pca_stability=s.foreign_pair)


def test_changed_model_cannot_use_same_template_study(template_series, tmp_path):
    source = template_series.own / "config" / "source-config.yaml"
    config = yaml.safe_load(source.read_text("utf-8"))
    for key in ("directory", "template"):
        config["input"][key] = str(template_series.study.parent / config["input"][key])
    config["model"]["deformation"]["kernel_width"] *= 2
    candidate = tmp_path / "atlas.yaml"
    candidate.write_text(yaml.safe_dump(config), encoding="utf-8")
    other, _ = _atlas(tmp_path, candidate)
    with pytest.raises(ScientificReportError, match="configuration|model"):
        collect_scientific_atlas_report(other, template_robustness=template_series.study)


def test_resealed_report_cannot_substitute_unrelated_verified_pair(template_series, tmp_path):
    s = template_series
    report = collect_scientific_atlas_report(s.own, pca_stability=s.stability)
    root = write_scientific_atlas_report(report, tmp_path / "report").directory
    path = root / SCIENTIFIC_REPORT_MANIFEST
    manifest = json.loads(path.read_text("utf-8"))
    source = manifest["source"]
    source["pca_stability"] = str(s.foreign_pair)
    record = next(e for e in source["evidence"] if e["role"] == "pca_stability")
    replacement = s.foreign_pair / Path(record["path"]).name
    record.update(path=str(replacement), sha256=sha256_file(replacement))
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (root / SCIENTIFIC_REPORT_SIDECAR).write_text(sha256_file(path), encoding="ascii")
    with pytest.raises(ScientificReportError, match="PCA bundle|evidence"):
        verify_scientific_atlas_report(root)


@pytest.fixture(scope="module")
def validation_series(tmp_path_factory):
    root = tmp_path_factory.mktemp("validation-series")
    config = _calibrated_project(root)
    own, _ = _atlas(root / "own", config)
    study = root / "study"
    validation.create_reference_validation_study(config, study, resample_count=1)
    with pytest.MonkeyPatch.context() as patch:
        for module in (validation, holdout):
            patch.setattr(module, "collect_reference_validation_run_evidence", _metrics)
        parent = validation.ReferenceValidationStudyRunner(
            study, controller_factory=_SyntheticController
        ).run_all()
        assert parent.status == "completed"
        heldout = holdout.create_reference_holdout_study(study).study_directory
        child = holdout.ReferenceHoldoutStudyRunner(
            heldout, controller_factory=_SyntheticController
        ).run_all()
        assert child.assessment.status == "confirmed_on_holdout"
    details = write_reference_sensitivity_assessment(study, root / "details")
    training = next(r for r in parent.runs if r.cohort_id == "training-confirmation")
    write_reference_pca_bundle(training.run_directory)
    inputs = yaml.safe_load(config.read_text("utf-8"))["input"]
    meshes = config.parent / inputs["directory"]
    shutil.copyfile(meshes / "subject-01.vtk", meshes / "subject-00.vtk")
    foreign, _ = _atlas(root / "foreign", config)
    return SimpleNamespace(
        own=own, foreign=foreign, validation_study=study, holdout_study=heldout,
        sensitivity_assessment=details.artifact_directory, training=training.run_directory,
    )


@pytest.mark.parametrize("role", ["validation_study", "sensitivity_assessment", "holdout_study"])
def test_foreign_study_rejected_even_without_other_evidence(validation_series, role):
    s = validation_series
    with pytest.raises(ScientificReportError, match="cohort|subject"):
        collect_scientific_atlas_report(s.foreign, **{role: getattr(s, role)})


def test_bound_holdout_subset_and_sensitivity_can_be_combined(validation_series, tmp_path):
    s = validation_series
    report = collect_scientific_atlas_report(
        s.own, sensitivity_assessment=s.sensitivity_assessment, holdout_study=s.holdout_study
    )
    assert report.holdout["subject_count"] < len(report.subjects)
    assert report.sensitivity["study_id"] == report.holdout["parent_study_id"]
    assert next(c.status for c in report.claims if c.claim_id == "heldout_generalization") == (
        "supported"
    )
    root = write_scientific_atlas_report(report, tmp_path / "report").directory
    assert verify_scientific_atlas_report(root).directory == root


def test_training_confirmation_can_use_its_reserved_holdout_alone(validation_series):
    s = validation_series
    report = collect_scientific_atlas_report(s.training, holdout_study=s.holdout_study)
    assert report.holdout["status"] == "confirmed_on_holdout"
    assert report.sensitivity is None


def test_holdout_requires_parent_even_when_sensitivity_omitted(validation_series, monkeypatch):
    s = validation_series
    child = holdout.load_reference_holdout_study(s.holdout_study)
    monkeypatch.setattr(
        scientific_report, "load_reference_holdout_study",
        lambda _: replace(child, parent_study_id="foreign"),
    )
    with pytest.raises(ScientificReportError, match="parent"):
        collect_scientific_atlas_report(s.own, holdout_study=s.holdout_study)


def test_missing_calibration_identity_cannot_support_sensitivity(
    template_series, validation_series,
):
    with pytest.raises(ScientificReportError, match="provenance|pilot|cohort"):
        collect_scientific_atlas_report(
            template_series.own, validation_study=validation_series.validation_study,
        )
