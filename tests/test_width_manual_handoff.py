"""Exercise the published width bundle and actual manual pilot decisions with synthetic fits."""

from __future__ import annotations

import json
import shutil
from types import SimpleNamespace

import pytest
from test_reference_pca import _completed_reference_run
from test_reference_validation import _calibrated_project
from test_run_ownership import _files

from diffeoforge import reference_calibration_study as calibration
from diffeoforge import reference_validation_study as validation
from diffeoforge.config import load_config, validate_input_paths
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_sensitivity_assessment import write_reference_sensitivity_assessment
from diffeoforge.reference_validation_study import (
    create_reference_validation_width_refinement_extension_study as extend,
)
from diffeoforge.reference_width_refinement import create_reference_width_refinement_study
from diffeoforge.runs import _inventory_outputs

CHOICE = "width-attachment-upper"


class _SyntheticFit:
    def __init__(self, request, *, exact_finalist="more-local"):
        self.request = request
        self.exact_finalist = exact_finalist

    def run(self, *, event_callback=None):
        request = self.request
        run = _completed_reference_run(
            request.destination.parent, config_path=request.config_path, run_id=request.run_id,
        )
        assert run == request.destination
        if request.config_path.parent.name.endswith(f"--{self.exact_finalist}"):
            # Give this parent finalist exact reconstructions in both cohorts.
            # Seal the synthetic outputs before the runner measures any evidence.
            for path in (run / "output").glob("*__Reconstruction__*.vtk"):
                name = path.name.split("__subject_")[1].removesuffix(".vtk")
                shutil.copyfile(run / "input" / "subjects" / name, path)
            result = json.loads((run / "result.json").read_bytes())
            (run / "output-inventory.json").unlink()
            result["outputs"] = _inventory_outputs(run)
            (run / "result.json").write_text(json.dumps(result), encoding="utf-8")
        return SimpleNamespace(completed=True)


def _train(root, *, expected_runs=None):
    launches = []

    def controller(request):
        launches.append(request.config_path)
        return _SyntheticFit(request)

    completed = validation.ReferenceValidationStudyRunner(
        root, controller_factory=controller,
    ).run_all()
    assert completed.status == "completed", [run.error for run in completed.runs]
    if expected_runs is not None:
        assert launches == [run.config_path for run in expected_runs]
    return completed


@pytest.fixture(scope="module")
def boundary(tmp_path_factory):
    base = tmp_path_factory.mktemp("lab")
    source = _calibrated_project(base)
    lab = base / "parent"
    validation.create_reference_validation_study(source, lab, resample_count=1)
    parent = _train(lab)
    assert parent.assessment.recommended_finalist_id == "more-local"
    artifact = write_reference_sensitivity_assessment(lab, base / "sensitivity")
    before = _files(lab)
    yield parent, artifact.artifact_directory
    assert _files(lab) == before


@pytest.fixture(scope="module")
def seven_fits(boundary, tmp_path_factory):
    parent, sensitivity = boundary
    created = create_reference_width_refinement_study(
        parent.study_directory, sensitivity, tmp_path_factory.mktemp("pilot") / "width",
        pilot_max_iterations=7,
    )
    complete = calibration.ReferenceCalibrationStudyRunner(
        created.study_directory, controller_factory=_SyntheticFit,
    ).run_current_stage()
    assert len(complete.candidates) == 7
    assert complete.status == "awaiting_review"
    assert all(c.status == "completed" for c in complete.candidates), [
        c.error for c in complete.candidates
    ]
    # Take the preparation location offline so a reference to its original
    # absolute path cannot silently stand in for the study under test.
    bundle = complete.study_directory.parent
    return bundle.rename(bundle.with_name("saved"))


@pytest.fixture
def pilot(seven_fits, tmp_path):
    # Every test has independent fit files, review journals and stage decisions.
    copy = shutil.copytree(seven_fits, tmp_path / "width")
    return calibration.load_reference_calibration_study(copy / "study")


def _review(pilot, candidate_id, approved=True):
    names = tuple(subject.filename for subject in pilot.plan.selected_pilot_subjects)
    return calibration.record_reference_calibration_candidate_review(
        pilot.study_directory, candidate_id=candidate_id, approved=approved,
        reviewed_subjects=names,
        subject_decisions=dict.fromkeys(names, "pass" if approved else "fail"),
        display_scopes=dict.fromkeys(names, "preview"),
    )


def _select(pilot, candidate_id):
    return calibration.record_reference_calibration_stage_review(
        pilot.study_directory, selected_candidate_id=candidate_id, visual_approvals={},
    )


def test_reviewed_width_survives_stage_advance_and_reuses_original_training(
    boundary, pilot, tmp_path,
):
    parent, _ = boundary
    # Identical synthetic reconstructions tie. Choose a different reviewed
    # width than the numerical leader, which is on the outside boundary.
    _review(pilot, "width-attachment-lower")
    reviewed = _review(pilot, CHOICE)
    names = {subject.filename for subject in pilot.plan.selected_pilot_subjects}
    assert reviewed.subject_decisions[CHOICE] == dict.fromkeys(names, "pass")
    advanced, assessment = _select(pilot, CHOICE)
    assert advanced.current_stage.stage_id == "deformation"
    assert assessment.balanced_candidate_id == "width-attachment-lower"
    assert not assessment.automatic_selection_allowed
    assert assessment.search_range_status == "not_bounded"
    root = tmp_path / "extension"
    extension = extend(parent.study_directory, advanced.study_directory, root)
    assert validation.load_reference_validation_study(root) == extension
    source = json.loads((root / validation.VALIDATION_MANIFEST).read_bytes())[
        "pilot_refinement_source"
    ]
    choice = next(e for e in calibration._load_events(pilot.study_directory)
                  if e["event"] == "stage_selected")
    assert source["stage_id"] == "attachment"
    assert source["selected_candidate_id"] == CHOICE
    assert source["stage_selection_event_hash"] == choice["event_hash"]
    assert source["review_event_hash"] == reviewed.visual_review_revisions[CHOICE]
    center = next(f for f in parent.plan.finalists if f.finalist_id == "more-local")
    expected = center.values | advanced.selected_values
    assert expected != center.values
    assert extension.plan.finalists[-1].values == expected
    assert extension.completed_run_count == len(parent.runs)
    assert extension.plan.cohorts == parent.plan.cohorts
    assert extension.plan.heldout_subjects == parent.plan.heldout_subjects
    inherited = {run.run_id: run for run in extension.runs if run.status == "completed"}
    for original in parent.runs:
        reused = inherited[original.run_id]
        assert reused.evidence == original.evidence
        assert reused.run_directory == original.run_directory
        assert reused.config_path.read_bytes() == original.config_path.read_bytes()
        assert reused.attempts == 0
    new = [run for run in extension.runs if run.status == "pending"]
    assert {run.finalist_id for run in new} == {"width-refined"}
    assert len(new) == len(parent.plan.cohorts)
    baseline = {run.cohort_id: run for run in parent.runs if run.finalist_id == "more-local"}
    for run in new:
        original = baseline[run.cohort_id].config_path
        original_config = load_config(original)
        frozen = validate_input_paths(original_config, original)
        config = load_config(run.config_path)
        assert "calibration_result" not in config["project"]["parameter_provenance"][
            "recommendation"
        ]
        inputs = validate_input_paths(config, run.config_path)
        assert config["model"]["attachment"]["kernel_width"] == expected["attachment_kernel_width"]
        assert config["model"]["deformation"] == original_config["model"]["deformation"]
        assert config["model"]["noise_std"] == original_config["model"]["noise_std"]
        assert config["optimization"] == original_config["optimization"]
        assert sha256_file(inputs.template) == sha256_file(frozen.template)
        assert [(p.name, sha256_file(p)) for p in inputs.subjects] == [
            (p.name, sha256_file(p)) for p in frozen.subjects
        ]
        assert not {path.name for path in inputs.subjects} & set(parent.plan.heldout_subjects)
        assert inputs.initial_control_points is None and inputs.initial_momenta is None
    completed = _train(root, expected_runs=new)
    assert validation.load_reference_validation_study(root) == completed

    # Later width decisions change both the plan overlay and the review journal.
    # They must neither replace nor invalidate the original attachment decision.
    deformation = calibration.ReferenceCalibrationStudyRunner(
        pilot.study_directory, controller_factory=_SyntheticFit,
    ).run_current_stage()
    different = deformation.candidates[0].candidate_id
    _review(deformation, different)
    later, _ = _select(deformation, different)
    assert later.current_stage.stage_id == "noise"
    assert later.selected_values["deformation_kernel_width"] != expected["deformation_kernel_width"]
    assert validation.load_reference_validation_study(root) == completed
    assert _train(root, expected_runs=[]) == completed


def _reject(parent, pilot, destination, reason):
    with pytest.raises(validation.ReferenceValidationStudyError, match=reason):
        extend(parent.study_directory, pilot.study_directory, destination)
    assert not destination.exists()


def test_review_or_a_numerical_recommendation_alone_cannot_authorize_training(
    boundary, pilot, tmp_path,
):
    parent, _ = boundary
    destination = tmp_path / "rejected"
    _reject(parent, pilot, destination, "manual stage choice")
    rejected = _review(pilot, CHOICE, approved=False)
    assert rejected.visual_reviews[CHOICE] is False
    _reject(parent, pilot, destination, "manual stage choice")
    approved = _review(pilot, CHOICE)
    assessment = calibration.assess_reference_calibration_snapshot(approved)
    assert assessment.balanced_candidate_id == CHOICE
    _reject(parent, pilot, destination, "manual stage choice")
    calibration.record_reference_calibration_provisional_override(
        pilot.study_directory, selected_candidate_id=CHOICE, visual_approvals={},
    )
    _reject(parent, pilot, destination, "manual stage choice")


@pytest.mark.parametrize(
    ("candidate", "reason"),
    [("width-attachment-lower", "tested boundary"), ("width-center", "duplicates a parent")],
)
def test_manual_consent_cannot_add_an_unbracketed_or_duplicate_finalist(
    boundary, pilot, tmp_path, candidate, reason,
):
    parent, _ = boundary
    _review(pilot, candidate)
    _select(pilot, candidate)
    _reject(parent, pilot, tmp_path / "disallowed", reason)


def test_width_requires_the_exact_parent_even_for_identical_comparisons(boundary, pilot, tmp_path):
    parent, _ = boundary
    manifest = json.loads((parent.study_directory / validation.VALIDATION_MANIFEST).read_bytes())
    other = tmp_path / "other"
    validation.create_reference_validation_study(
        manifest["source_config"]["original_path"], other, resample_count=1,
    )
    independently_trained = _train(other)
    assert independently_trained.plan == parent.plan
    assert independently_trained.study_id != parent.study_id
    _review(pilot, CHOICE)
    _select(pilot, CHOICE)
    _reject(independently_trained, pilot, tmp_path / "wrong", "another Validation Lab")


@pytest.mark.parametrize("parameter", ["kernel_width", "noise_std", "timepoints"])
def test_bracketing_requires_matching_executed_parameters(boundary, pilot, tmp_path, parameter):
    parent, _ = boundary
    _review(pilot, CHOICE)
    _select(pilot, CHOICE)
    saved = tmp_path / "saved"
    extend(parent.study_directory, pilot.study_directory, saved)
    lower = next(c for c in pilot.candidates if c.candidate_id == "width-attachment-lower")
    path = lower.run_directory / "manifest.json"
    data = json.loads(path.read_bytes())
    model = data["effective_config"]["model"]
    section = {"kernel_width": model["attachment"], "timepoints": model["deformation"]}
    section.get(parameter, model)[parameter] *= 2
    path.write_text(json.dumps(data), encoding="utf-8")
    path.with_suffix(".sha256").write_text(sha256_file(path), encoding="ascii")
    _reject(parent, pilot, tmp_path / "mismatch", "Executed")
    with pytest.raises(validation.ReferenceValidationStudyError, match="Executed"):
        validation.load_reference_validation_study(saved)


def test_manual_selection_still_requires_each_specimen_to_pass(boundary, pilot, tmp_path):
    parent, _ = boundary
    _review(pilot, CHOICE)
    # Keep both the approval flag and a matching review revision in the
    # selection, but remove the actual decision for one of the subjects.
    path = pilot.study_directory / "visual-reviews.json"
    journal = json.loads(path.read_bytes())
    (review,) = journal["records"]
    review["subject_decisions"].popitem()
    del review["event_hash"]
    review["event_hash"] = calibration._canonical_hash(review)
    path.write_text(json.dumps(journal), encoding="utf-8")
    _select(pilot, CHOICE)
    _reject(parent, pilot, tmp_path / "incomplete", "per-specimen QC")
