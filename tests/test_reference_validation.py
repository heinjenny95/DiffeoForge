from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import diffeoforge.reference_holdout_study as holdout_study_module
import diffeoforge.reference_validation as validation_module
import diffeoforge.reference_validation_study as validation_study_module
from diffeoforge.cli import main
from diffeoforge.config import load_config, validate_input_paths
from diffeoforge.desktop.project_setup import (
    DesktopEngine,
    ProjectSetupRequest,
    create_project,
)
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.reference_calibration import build_reference_calibration_plan
from diffeoforge.reference_calibration_study import (
    STUDY_EVENTS,
    STUDY_MANIFEST,
    _append_event,
    _final_configuration,
    _load_events,
    create_reference_calibration_study,
)
from diffeoforge.reference_holdout_study import (
    ReferenceHoldoutStudyRunner,
    create_reference_holdout_study,
    load_reference_holdout_study,
)
from diffeoforge.reference_integration_check import overlay_plan
from diffeoforge.reference_recommendation import recommend_reference_parameters
from diffeoforge.reference_validation import (
    ReferenceValidationError,
    ValidationFinalist,
    ValidationRunEvidence,
    assess_reference_validation,
    build_reference_validation_plan,
    extend_reference_validation_plan,
    validation_plan_json,
)
from diffeoforge.reference_validation_study import (
    ReferenceValidationStudyError,
    ReferenceValidationStudyRunner,
    create_reference_validation_study,
    create_reference_validation_width_refinement_extension_study,
    load_reference_validation_study,
)
from diffeoforge.runs import prepare_run, verify_prepared_run

ROOT = Path(__file__).parents[1]
MESH_DIRECTORY = ROOT / "examples" / "synthetic" / "meshes"


def _calibrated_project(
    tmp_path: Path, *, smallest_feature: float | None = 0.1, learned_seed: bool = False,
    subject_names: tuple[str, ...] | None = None,
) -> Path:
    mesh_directory = tmp_path / "meshes"
    mesh_directory.mkdir()
    shutil.copy2(MESH_DIRECTORY / "template.vtk", mesh_directory / "template.vtk")
    sources = sorted(MESH_DIRECTORY.glob("subject-*.vtk"))
    for index in range(10):
        mesh = read_vtk_polydata(sources[index % len(sources)])
        scale = 1.0 + index * 0.01
        write_vtk_polydata(
            mesh_directory / (
                subject_names[index] if subject_names else f"subject-{index:02d}.vtk"
            ),
            [(scale * x, y, z) for x, y, z in mesh.vertices],
            mesh.triangles,
        )
    template = mesh_directory / "template.vtk"
    cohort = (template, *sorted(path for path in mesh_directory.glob("*.vtk") if path != template))
    recommendation = recommend_reference_parameters(
        cohort,
        alignment_basis="declared_gpa",
        surface_detail_intent="balanced",
        deformation_scale_intent="balanced",
    )
    calibration = build_reference_calibration_plan(
        recommendation,
        coordinate_unit="unitless",
        requested_pilot_subject_count=4,
        smallest_relevant_feature=smallest_feature,
    )
    provenance = recommendation.provenance
    provenance["calibration_plan"] = calibration.provenance
    result = create_project(
        ProjectSetupRequest(
            mesh_directory=mesh_directory,
            project_directory=tmp_path / "project",
            units="unitless",
            engine=DesktopEngine.DEFORMETRICA_REFERENCE,
            reference_parameter_profile="data_assisted",
            reference_parameter_ratios=recommendation.parameter_ratios,
            reference_parameter_recommendation=provenance,
        )
    )
    # Use the actual pilot manifest, decisions and final configuration writer.
    # Only the numerical fits and the researcher's choices are synthetic.
    root = result.config_path.parent / "calibration" / "completed"
    study = create_reference_calibration_study(result.config_path, root)
    if learned_seed:
        last = study.plan.stages[-1]
        finer = last.candidates[-1].values["timepoints"] + 10
        _append_event(
            root, "integration_resolution_added",
            {
                "version": "integration-extension-v1",
                "stage_id": last.stage_id,
                "candidate": {
                    "candidate_id": f"timepoints-{len(last.candidates) + 1:02d}",
                    "parameter_values": {"timepoints": finer},
                    "label": "Finer integration check",
                    "rationale": "Synthetic overlay fixture",
                },
            },
        )
    selected = {}
    values = {}
    for stage in study.plan.stages:
        candidate = stage.candidates[len(stage.candidates) // 2]
        selected[stage.stage_id] = candidate.candidate_id
        values.update(candidate.values)
        _append_event(
            root, "candidate_completed",
            {
                "stage_id": stage.stage_id,
                "candidate_id": candidate.candidate_id,
                "metrics": {"final_iteration": 8, "runtime_seconds": 1.0, "maximum_iterations": 10},
            },
        )
        decision = _append_event(
            root, "stage_selected",
            {
                "stage_id": stage.stage_id,
                "candidate_id": candidate.candidate_id,
                "parameter_values": candidate.values,
                "visual_approvals": {candidate.candidate_id: True},
            },
        )
    final = _final_configuration(
        root, json.loads((root / STUDY_MANIFEST).read_bytes()), values, selected,
        dict.fromkeys(selected, "researcher_manual"), decision["event_hash"],
    )
    if learned_seed:
        _add_learned_seed(final, study)
    _append_event(
        root, "study_completed",
        {
            "final_config": "selected/atlas-calibrated.yaml",
            "final_config_sha256": sha256_file(final),
        },
    )
    return final


def test_validation_plan_is_deterministic_hash_bound_and_separates_holdout(
    tmp_path: Path,
) -> None:
    config = _calibrated_project(tmp_path)

    first = build_reference_validation_plan(config, resample_count=3)
    second = build_reference_validation_plan(config, resample_count=3)

    assert first == second
    assert len(first.fingerprint) == 64
    assert first.subject_count == 10
    assert len(first.heldout_subjects) == 2
    assert not set(first.training_subjects) & set(first.heldout_subjects)
    assert len({subject.sha256 for subject in first.subjects}) == first.subject_count
    assert set(first.training_subjects) | set(first.heldout_subjects) == {
        subject.filename for subject in first.subjects
    }
    assert all(
        name not in set(first.heldout_subjects)
        for cohort in first.cohorts
        for name in cohort.subject_filenames
    )
    assert len(first.cohorts) == 4
    assert len(first.run_specs) == len(first.finalists) * len(first.cohorts)
    assert len(first.finalists) >= 2
    assert first.run_specs[0].phase == "training_confirmation"
    assert "planned_not_executed" in validation_plan_json(first)
    assert "Fixed-template registration" in validation_plan_json(first)


@pytest.mark.parametrize("duplicate_pilot", [False, True])
def test_validation_rejects_identical_subjects_before_freezing(
    tmp_path: Path, duplicate_pilot: bool
) -> None:
    config = _calibrated_project(tmp_path)
    plan = build_reference_validation_plan(config)
    inputs = validate_input_paths(load_config(config), config)
    pilot = load_config(config)["project"]["parameter_provenance"]["recommendation"][
        "calibration_plan"
    ]["selected_pilot_subjects"]
    pilot_names = {subject["filename"] for subject in pilot}
    source = next(
        name for name in plan.training_subjects if (name in pilot_names) == duplicate_pilot
    )
    target = plan.heldout_subjects[0]
    shutil.copyfile(inputs.input_directory / source, inputs.input_directory / target)

    with pytest.raises(ReferenceValidationError, match="identical") as error:
        create_reference_validation_study(config, tmp_path / "study")
    assert source in str(error.value) and target in str(error.value)
    assert not (tmp_path / "study").exists()


def test_duplicate_legacy_subjects_cannot_seed_an_extension(tmp_path: Path) -> None:
    plan = build_reference_validation_plan(_calibrated_project(tmp_path))
    first, second, *others = plan.subjects
    duplicate = replace(second, sha256=first.sha256)
    legacy = replace(plan, subjects=(first, duplicate, *others))
    new = replace(plan.finalists[0], finalist_id="new-width")
    with pytest.raises(ReferenceValidationError, match="identical"):
        extend_reference_validation_plan(legacy, new)


def test_legacy_duplicate_cohort_is_readable_but_cannot_resume(tmp_path, monkeypatch):
    final = _calibrated_project(tmp_path)
    config = load_config(final)
    inputs = validate_input_paths(config, final)
    pilot = config["project"]["parameter_provenance"]["recommendation"][
        "calibration_plan"
    ]["selected_pilot_subjects"]
    pilot_names = {subject["filename"] for subject in pilot}
    targets = [p for p in inputs.subjects if p.name not in pilot_names]
    sources = [p for p in inputs.subjects if p.name in pilot_names]
    pairs = list(zip(sources[:2], targets[:2], strict=True))
    for source, target in pairs:
        shutil.copyfile(source, target)
    with pytest.raises(ReferenceValidationError, match="identical") as error:
        build_reference_validation_plan(final)
    assert all(p.name in str(error.value) for pair in pairs for p in pair)

    # Simulate the former planner, which only considered filenames.
    root = tmp_path / "legacy"
    with monkeypatch.context() as legacy:
        legacy.setattr(validation_module, "_require_unique_subject_hashes", lambda _: None)
        original = create_reference_validation_study(final, root, resample_count=1)
    assert load_reference_validation_study(root) == original
    with pytest.raises(ReferenceValidationError, match="identical"):
        ReferenceValidationStudyRunner(root, controller_factory=_CompletedController).run_all()
    assert load_reference_validation_study(root) == original


def test_validation_plan_requires_completed_calibration(tmp_path: Path) -> None:
    config = _calibrated_project(tmp_path)
    loaded = yaml.safe_load(config.read_text(encoding="utf-8"))
    del loaded["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    config.write_text(yaml.safe_dump(loaded, sort_keys=False), encoding="utf-8")

    with pytest.raises(ReferenceValidationError, match="completed"):
        build_reference_validation_plan(config)


@pytest.mark.parametrize(
    ("section", "key"),
    [
        ("attachment", "kernel_width"),
        ("deformation", "kernel_width"),
        ("deformation", "initial_control_point_spacing"),
        ("deformation", "timepoints"),
        (None, "noise_std"),
    ],
)
def test_unseeded_pilot_checks_actual_model_against_saved_decision(
    tmp_path: Path, section: str | None, key: str
) -> None:
    final = _calibrated_project(tmp_path)
    digest = sha256_file(final)
    original = build_reference_validation_plan(final)
    config = load_config(final)
    model = config["model"]
    group = model[section] if section else model
    group[key] += 1
    copy = final.with_name("different-model.yaml")
    copy.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    with pytest.raises(ReferenceValidationError, match="saved decision"):
        create_reference_validation_study(copy, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()
    assert sha256_file(final) == digest
    assert build_reference_validation_plan(final) == original


@pytest.mark.parametrize("damage", ["missing", "changed", "manifest", "selected", "detached"])
def test_unseeded_pilot_requires_verifiable_calibration(tmp_path: Path, damage: str) -> None:
    final = _calibrated_project(tmp_path)
    root = final.parent.parent
    journal = root / STUDY_EVENTS
    if damage == "missing":
        journal.unlink()
    elif damage == "changed":
        journal.write_bytes(journal.read_bytes().replace(b"stage_selected", b"choice_changed"))
    elif damage == "manifest":
        with (root / STUDY_MANIFEST).open("ab") as stream:
            stream.write(b"\n")
    elif damage == "selected":
        config = load_config(final)
        result = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
        result["selected_values"]["noise_std"] *= 2
        final = final.with_name("different-choice.yaml")
        final.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    else:
        final = Path(shutil.copyfile(final, tmp_path / "detached.yaml"))
    # Historical configs remain readable even when a new validation cannot be started.
    assert load_config(final)["model"]
    with pytest.raises(ReferenceValidationError, match="pilot|Pilot"):
        build_reference_validation_plan(final)


def _add_learned_seed(final, study):
    config = load_config(final)
    original = validate_input_paths(config, final)
    root = study.study_directory
    result = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    effective = overlay_plan(study.plan, _load_events(root))
    assert effective.fingerprint != study.plan.fingerprint
    result["plan_fingerprint"] = effective.fingerprint
    seed = root / "seed"
    seed.mkdir()
    template = seed / "learned.vtk"
    template.write_bytes(original.template.read_bytes() + b"\n")
    controls = seed / "controls.txt"
    controls.write_text("0 0 0\n", encoding="utf-8")
    momenta = seed / "momenta.txt"
    momenta.write_text(
        f"{original.subject_count} 1 3\n" + "0 0 0\n" * original.subject_count,
        encoding="utf-8",
    )
    names = [path.name for path in original.subjects]
    pilot_names = [subject.filename for subject in study.plan.selected_pilot_subjects]
    result["full_cohort_initialization"] = {
        "method": "preserved_pilot_momenta_fixed_basis_initialization",
        "source_run_directory": str(seed),
        "source_run_manifest_sha256": "a" * 64,
        "template_sha256": sha256_file(template),
        "control_points_sha256": sha256_file(controls),
        "pilot_momenta_sha256": "b" * 64,
        "initial_momenta_sha256": sha256_file(momenta),
        "subject_labels": names,
        "subject_sha256": {path.name: sha256_file(path) for path in original.subjects},
        "pilot_indices": [names.index(name) for name in pilot_names],
        "pilot_subject_labels": pilot_names,
        "individual_max_iterations": 120,
        "early_review_iteration": 10,
        "completed_initialization_indices": [],
        "early_review_approved": False,
        "limitation": "Synthetic starting-field fixture.",
    }
    config["input"].update(directory=str(original.input_directory), template=str(template))
    config["model"]["deformation"].update(
        initial_control_points=str(controls), initial_momenta=str(momenta),
        initial_momenta_subjects=names,
    )
    final.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def test_validation_resolves_completed_pilot_overlay_and_rebases_each_finalist(
    tmp_path: Path,
) -> None:
    final = _calibrated_project(tmp_path, learned_seed=True)
    original_template = tmp_path / "meshes" / "template.vtk"
    digest = sha256_file(final)
    atlas = load_config(final)
    recommendation = atlas["project"]["parameter_provenance"]["recommendation"]
    lab = create_reference_validation_study(final, tmp_path / "validation", resample_count=1)

    assert lab.plan.calibration_plan_fingerprint == (
        recommendation["calibration_result"]["plan_fingerprint"]
    )
    assert lab.plan.calibration_plan_fingerprint != (
        recommendation["calibration_plan"]["fingerprint"]
    )
    assert lab.plan.template_sha256 == sha256_file(original_template)
    assert lab.plan.subject_count == 10
    assert lab.event_count == 1
    assert sha256_file(final) == digest
    for run in lab.runs:
        config = load_config(run.config_path)
        inputs = validate_input_paths(config, run.config_path)
        assert sha256_file(inputs.template) == lab.plan.template_sha256
        assert inputs.initial_control_points is None and inputs.initial_momenta is None
        assert inputs.subject_count < lab.plan.subject_count


@pytest.mark.parametrize("field", ["plan_fingerprint", "decision_event_hash"])
def test_validation_rejects_unproved_revision_of_the_completed_pilot(
    tmp_path: Path, field: str,
) -> None:
    final = _calibrated_project(tmp_path, learned_seed=True)
    config = yaml.safe_load(final.read_text(encoding="utf-8"))
    result = config["project"]["parameter_provenance"]["recommendation"]["calibration_result"]
    result[field] = "c" * 64
    changed = final.with_name("altered.yaml")
    changed.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    with pytest.raises(ReferenceValidationError, match="do not match the saved decision"):
        create_reference_validation_study(changed, tmp_path / "validation")
    assert not (tmp_path / "validation").exists()


def test_validation_plan_extension_adds_one_run_per_frozen_cohort(
    tmp_path: Path,
) -> None:
    plan = build_reference_validation_plan(
        _calibrated_project(tmp_path), resample_count=2
    )
    values = plan.finalists[0].values
    values["deformation_kernel_width"] *= 1.5
    finalist = ValidationFinalist(
        finalist_id="width-refined",
        label="Width refined",
        parameter_values=tuple(sorted(values.items())),
        relationship_to_pilot="Test refinement.",
    )

    extended = extend_reference_validation_plan(plan, finalist)

    assert extended.fingerprint != plan.fingerprint
    assert extended.finalists[:-1] == plan.finalists
    assert extended.finalists[-1] == finalist
    assert extended.run_specs[: len(plan.run_specs)] == plan.run_specs
    assert len(extended.run_specs) == len(plan.run_specs) + len(plan.cohorts)
    assert {run.finalist_id for run in extended.run_specs[-len(plan.cohorts) :]} == {
        "width-refined"
    }


def _evidence(plan, winner: str) -> tuple[ValidationRunEvidence, ...]:
    values = []
    for spec in plan.run_specs:
        index = next(
            index
            for index, finalist in enumerate(plan.finalists)
            if finalist.finalist_id == spec.finalist_id
        )
        residual = 0.2 + index * 0.04
        distortion = 0.15 + index * 0.03
        if spec.finalist_id == winner:
            residual = 0.1
            distortion = 0.05
        values.append(
            ValidationRunEvidence(
                run_id=spec.run_id,
                finalist_id=spec.finalist_id,
                cohort_id=spec.cohort_id,
                completed=True,
                converged=True,
                invalid_face_count=0,
                external_residual_p95=residual,
                distortion_p95=distortion,
                runtime_seconds=10.0 + index,
            )
        )
    return tuple(values)


def test_validation_assessment_reports_robust_winner_and_remaining_gates(
    tmp_path: Path,
) -> None:
    plan = build_reference_validation_plan(_calibrated_project(tmp_path), resample_count=4)
    winner = plan.finalists[0].finalist_id

    result = assess_reference_validation(plan, _evidence(plan, winner))

    assert result.status == "robust_within_search_space"
    assert result.recommended_finalist_id == winner
    assert result.winner_support == pytest.approx(1.0)
    assert result.practical_error_margin == pytest.approx(0.005)
    assert "heldout" in " ".join(result.next_gates).lower()
    assert result.missing_run_ids == ()


def test_validation_assessment_is_incomplete_when_one_predeclared_run_is_missing(
    tmp_path: Path,
) -> None:
    plan = build_reference_validation_plan(_calibrated_project(tmp_path), resample_count=2)
    evidence = _evidence(plan, plan.finalists[0].finalist_id)[:-1]

    result = assess_reference_validation(plan, evidence)

    assert result.status == "incomplete"
    assert result.confidence == "not assessed"
    assert result.missing_run_ids == (plan.run_specs[-1].run_id,)


def test_validation_assessment_refuses_robustness_if_one_finalist_is_invalid(
    tmp_path: Path,
) -> None:
    plan = build_reference_validation_plan(_calibrated_project(tmp_path), resample_count=1)
    evidence = list(_evidence(plan, plan.finalists[0].finalist_id))
    evidence[-1] = ValidationRunEvidence(
        **{
            **evidence[-1].__dict__,
            "converged": False,
        }
    )

    result = assess_reference_validation(plan, evidence)

    assert result.status == "failed_validity_gate"
    assert "not robust" in result.confidence
    assert result.warnings


def test_numerical_equivalence_fallback_is_explicitly_not_biological(
    tmp_path: Path,
) -> None:
    plan = build_reference_validation_plan(
        _calibrated_project(tmp_path, smallest_feature=None), resample_count=1
    )

    result = assess_reference_validation(plan, _evidence(plan, plan.finalists[0].finalist_id))

    assert "not a biological" in result.practical_error_margin_basis
    assert result.warnings


class _CompletedController:
    def __init__(self, request) -> None:
        self.request = request

    def request_cancel(self) -> bool:
        return True

    def run(self, *, event_callback=None):
        self.request.destination.mkdir(parents=True)
        (self.request.destination / "result.json").write_text(
            '{"status":"completed","return_code":0}', encoding="utf-8",
        )
        return SimpleNamespace(completed=True)


def test_validation_study_freezes_every_run_without_starting_execution(
    tmp_path: Path,
) -> None:
    snapshot = create_reference_validation_study(
        _calibrated_project(tmp_path),
        tmp_path / "validation-study",
        resample_count=2,
        maximum_iterations=44,
    )

    assert snapshot.status == "ready"
    assert snapshot.completed_run_count == 0
    assert len(snapshot.runs) == len(snapshot.plan.run_specs)
    assert {run.status for run in snapshot.runs} == {"pending"}
    for run in snapshot.runs:
        config = yaml.safe_load(run.config_path.read_text(encoding="utf-8"))
        assert config["optimization"]["max_iterations"] == 44
        cohort_files = {
            path.name
            for path in (run.config_path.parent / config["input"]["directory"])
            .resolve()
            .glob("*.vtk")
        }
        assert not cohort_files & set(snapshot.plan.heldout_subjects)


def test_validation_lab_cli_initializes_and_reports_json_status(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    destination = tmp_path / "cli-validation"

    assert (
        main(
            [
                "reference-validation-study-init",
                str(_calibrated_project(tmp_path)),
                "--output",
                str(destination),
                "--resamples",
                "2",
            ]
        )
        == 0
    )
    creation = capsys.readouterr().out
    assert "Validation Lab study created" in creation
    assert "No process was started" in creation

    assert (
        main(
            [
                "reference-validation-study-status",
                str(destination),
                "--json",
            ]
        )
        == 0
    )
    status = capsys.readouterr().out
    assert '"status": "ready"' in status
    assert '"completed_run_count": 0' in status


def test_validation_study_rejects_changed_frozen_configuration(tmp_path: Path) -> None:
    snapshot = create_reference_validation_study(
        _calibrated_project(tmp_path),
        tmp_path / "validation-study",
        resample_count=1,
    )
    snapshot.runs[0].config_path.write_text(
        snapshot.runs[0].config_path.read_text(encoding="utf-8") + "\n# changed\n",
        encoding="utf-8",
    )

    with pytest.raises(ReferenceValidationStudyError, match="changed"):
        load_reference_validation_study(snapshot.study_directory)


def test_validation_runner_resumes_runs_and_publishes_scoped_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = create_reference_validation_study(
        _calibrated_project(tmp_path),
        tmp_path / "validation-study",
        resample_count=2,
    )
    winner = snapshot.plan.finalists[0].finalist_id

    def collect(
        run_directory: Path, *, run_id: str, finalist_id: str, cohort_id: str, expected_subjects
    ):
        winning = finalist_id == winner
        return ValidationRunEvidence(
            run_id=run_id,
            finalist_id=finalist_id,
            cohort_id=cohort_id,
            completed=True,
            converged=True,
            invalid_face_count=0,
            external_residual_p95=0.05 if winning else 0.25,
            distortion_p95=0.04 if winning else 0.15,
            runtime_seconds=10.0,
            atlas_path=str(run_directory / "atlas.vtk"),
            subject_residual_p95=tuple((name, 0.1) for name in expected_subjects),
        )

    monkeypatch.setattr(
        validation_study_module,
        "collect_reference_validation_run_evidence",
        collect,
    )
    events: list[dict[str, object]] = []

    completed = ReferenceValidationStudyRunner(
        snapshot.study_directory,
        controller_factory=_CompletedController,
    ).run_all(event_callback=events.append)

    assert completed.status == "completed"
    assert completed.completed_run_count == len(snapshot.runs)
    assert completed.assessment is not None
    assert completed.assessment.status == "robust_within_search_space"
    assert completed.assessment.recommended_finalist_id == winner
    assert completed.report_json_path is not None
    assert completed.report_html_path is not None
    report = completed.report_json_path.read_text(encoding="utf-8")
    assert "not a universal" in report
    assert "Fixed-template registration" in report
    assert events[-1]["event"] == "validation_completed"
    reloaded = load_reference_validation_study(completed.study_directory)
    assert reloaded == completed


def test_width_refinement_extension_reuses_parent_and_runs_only_new_finalist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parent_snapshot = create_reference_validation_study(
        _calibrated_project(tmp_path),
        tmp_path / "parent-validation",
        resample_count=1,
    )
    parent_winner = parent_snapshot.plan.finalists[0].finalist_id
    collected_run_ids: list[str] = []

    def collect(
        run_directory: Path, *, run_id: str, finalist_id: str, cohort_id: str, expected_subjects
    ):
        collected_run_ids.append(run_id)
        winning = finalist_id in {parent_winner, "width-refined"}
        return ValidationRunEvidence(
            run_id=run_id,
            finalist_id=finalist_id,
            cohort_id=cohort_id,
            completed=True,
            converged=True,
            invalid_face_count=0,
            external_residual_p95=0.05 if winning else 0.25,
            distortion_p95=0.04 if winning else 0.15,
            runtime_seconds=10.0,
            atlas_path=str(run_directory / "atlas.vtk"),
            subject_residual_p95=tuple((name, 0.1) for name in expected_subjects),
        )

    monkeypatch.setattr(
        validation_study_module,
        "collect_reference_validation_run_evidence",
        collect,
    )
    parent = ReferenceValidationStudyRunner(
        parent_snapshot.study_directory,
        controller_factory=_CompletedController,
    ).run_all()
    for run in parent.runs:
        assert run.run_directory is not None
        for name in ("manifest.json", "output-inventory.json"):
            (run.run_directory / name).write_text("{}\n", encoding="utf-8")
    parent_run_count = len(parent.runs)
    collected_run_ids.clear()

    def refinement(parent_study, refinement_directory):
        values = parent_study.plan.finalists[0].values
        values["deformation_kernel_width"] *= 1.5
        return (
            ValidationFinalist(
                finalist_id="width-refined",
                label="Axis-refined width finalist",
                parameter_values=tuple(sorted(values.items())),
                relationship_to_pilot="Synthetic bounded refinement.",
            ),
            {
                "study_directory": str(Path(refinement_directory).resolve()),
                "study_id": "synthetic-refinement",
            },
        )

    monkeypatch.setattr(validation_study_module, "_refinement_finalist", refinement)
    extension = create_reference_validation_width_refinement_extension_study(
        parent.study_directory,
        tmp_path / "refinement",
        tmp_path / "validation-extension",
    )

    assert extension.completed_run_count == parent_run_count
    assert len(extension.runs) == parent_run_count + len(parent.plan.cohorts)
    assert {run.status for run in extension.runs if run.finalist_id == "width-refined"} == {
        "pending"
    }
    assert not collected_run_ids

    completed = ReferenceValidationStudyRunner(
        extension.study_directory,
        controller_factory=_CompletedController,
    ).run_all()

    assert completed.status == "completed"
    assert completed.completed_run_count == len(completed.runs)
    assert set(collected_run_ids) == {
        run.run_id for run in completed.runs if run.finalist_id == "width-refined"
    }


def _completed_parent_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    subject_names: tuple[str, ...] | None = None,
):
    snapshot = create_reference_validation_study(
        _calibrated_project(tmp_path, subject_names=subject_names),
        tmp_path / "validation-study",
        resample_count=1,
    )
    winner = snapshot.plan.finalists[0].finalist_id

    def collect(
        run_directory: Path, *, run_id: str, finalist_id: str, cohort_id: str, expected_subjects
    ):
        winning = finalist_id == winner
        return ValidationRunEvidence(
            run_id=run_id,
            finalist_id=finalist_id,
            cohort_id=cohort_id,
            completed=True,
            converged=True,
            invalid_face_count=0,
            external_residual_p95=0.05 if winning else 0.25,
            distortion_p95=0.04 if winning else 0.15,
            runtime_seconds=10.0,
            atlas_path=str(run_directory / "atlas.vtk"),
            subject_residual_p95=tuple((name, 0.1) for name in expected_subjects),
        )

    monkeypatch.setattr(
        validation_study_module,
        "collect_reference_validation_run_evidence",
        collect,
    )
    completed = ReferenceValidationStudyRunner(
        snapshot.study_directory,
        controller_factory=_CompletedController,
    ).run_all()
    for run in completed.runs:
        if run.cohort_id != "training-confirmation" or run.run_directory is None:
            continue
        (run.run_directory / "output-inventory.json").write_text("{}\n", encoding="utf-8")
        model_directory = run.run_directory / "trained-model"
        model_directory.mkdir()
        shutil.copy2(
            MESH_DIRECTORY / "template.vtk",
            model_directory / "estimated-template.vtk",
        )
        (model_directory / "estimated-control-points.txt").write_text(
            "0 0 0\n1 1 1\n", encoding="ascii"
        )
    return completed


@pytest.mark.parametrize("order", ["native", "posix", "windows"])
def test_holdout_freeze_compares_exact_names_independently_of_discovery_order(
    tmp_path, monkeypatch, order
):
    # Give the two reserved geometries names whose path sort differs by OS.
    names = [f"subject-{i:02d}.vtk" for i in range(10)]
    names[4], names[8] = "Z.vtk", "a.vtk"
    parent = _completed_parent_validation(tmp_path, monkeypatch, subject_names=tuple(names))
    assert set(parent.plan.heldout_subjects) == {"Z.vtk", "a.vtk"}

    def trained(run_directory):
        directory = run_directory / "trained-model"
        mesh = directory / "estimated-template.vtk"
        points = directory / "estimated-control-points.txt"
        return mesh, sha256_file(mesh), points, sha256_file(points), mesh.name, points.name

    def discover(config, path):
        summary = validate_input_paths(config, path)
        if order == "native":
            return summary
        key = str.casefold if order == "windows" else str
        return replace(summary, subjects=tuple(sorted(summary.subjects, key=lambda p: key(p.name))))

    monkeypatch.setattr(holdout_study_module, "_trained_model_artifacts", trained)
    monkeypatch.setattr(holdout_study_module, "validate_input_paths", discover)
    snapshot = create_reference_holdout_study(parent.study_directory)
    assert snapshot.heldout_subjects == parent.plan.heldout_subjects
    prepared = prepare_run(snapshot.runs[0].config_path, run_id="mixed-order")
    manifest = verify_prepared_run(prepared)
    labels = [Path(i["source_path"]).name for i in manifest["inputs"] if i["role"] == "subject"]
    assert labels == [p.name for p in sorted(map(Path, parent.plan.heldout_subjects))]


def test_holdout_study_freezes_trained_models_and_exact_reserved_subjects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parent = _completed_parent_validation(tmp_path, monkeypatch)

    def trained_artifacts(run_directory: Path):
        template = run_directory / "trained-model" / "estimated-template.vtk"
        points = run_directory / "trained-model" / "estimated-control-points.txt"
        return (
            template,
            sha256_file(template),
            points,
            sha256_file(points),
            "estimated-template.vtk",
            "estimated-control-points.txt",
        )

    monkeypatch.setattr(
        holdout_study_module,
        "_trained_model_artifacts",
        trained_artifacts,
    )
    snapshot = create_reference_holdout_study(parent.study_directory)

    assert snapshot.status == "ready"
    assert snapshot.heldout_subjects == parent.plan.heldout_subjects
    assert len(snapshot.runs) == len(parent.plan.finalists)
    manifest = json.loads(
        (snapshot.study_directory / "holdout-study.json").read_text(encoding="utf-8")
    )
    assert manifest["parent"]["study_id"] == parent.study_id
    assert manifest["parent"]["manifest_sha256"] == sha256_file(
        parent.study_directory / "validation-study.json"
    )
    for run in snapshot.runs:
        config = yaml.safe_load(run.config_path.read_text(encoding="utf-8"))
        assert config["optimization"]["freeze_template"] is True
        assert config["optimization"]["freeze_control_points"] is True
        assert "initial_control_points" in config["model"]["deformation"]
        selected = {
            path.name
            for path in (run.config_path.parent / config["input"]["directory"])
            .resolve()
            .glob("*.vtk")
        }
        assert selected == set(parent.plan.heldout_subjects)

    prepared = prepare_run(snapshot.runs[0].config_path, run_id="holdout-test")
    prepared_manifest = verify_prepared_run(prepared)
    model_xml = (prepared / "engine" / "model.xml").read_text(encoding="utf-8")
    assert "<initial-control-points>../input/control-points/" in model_xml
    assert any(
        item["path"].startswith("input/control-points/")
        for item in prepared_manifest["protected_artifacts"]
    )


def test_holdout_runner_reports_paired_subject_support(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from test_study_orphan_recovery import _SyntheticBackend

    parent = _completed_parent_validation(tmp_path, monkeypatch)

    def trained_artifacts(run_directory: Path):
        template = run_directory / "trained-model" / "estimated-template.vtk"
        points = run_directory / "trained-model" / "estimated-control-points.txt"
        return (
            template,
            sha256_file(template),
            points,
            sha256_file(points),
            "estimated-template.vtk",
            "estimated-control-points.txt",
        )

    monkeypatch.setattr(
        holdout_study_module,
        "_trained_model_artifacts",
        trained_artifacts,
    )
    snapshot = create_reference_holdout_study(parent.study_directory)
    winner = parent.plan.finalists[0].finalist_id

    def collect(
        run_directory: Path, *, run_id: str, finalist_id: str, cohort_id: str, expected_subjects
    ):
        winning = finalist_id == winner
        value = 0.01 if winning else 0.25
        return ValidationRunEvidence(
            run_id=run_id,
            finalist_id=finalist_id,
            cohort_id=cohort_id,
            completed=True,
            converged=True,
            invalid_face_count=0,
            external_residual_p95=value,
            distortion_p95=0.02 if winning else 0.2,
            runtime_seconds=5.0,
            atlas_path=str(next((run_directory / "output").glob("*__Template_shape.vtk"))),
            subject_residual_p95=tuple((name, value) for name in expected_subjects),
        )

    monkeypatch.setattr(
        holdout_study_module,
        "collect_reference_validation_run_evidence",
        collect,
    )
    completed = ReferenceHoldoutStudyRunner(
        snapshot.study_directory,
        controller_factory=_SyntheticBackend,
    ).run_all()

    assert completed.status == "completed"
    assert completed.assessment is not None
    assert completed.assessment.status == "confirmed_on_holdout"
    assert completed.assessment.preferred_finalist_id == winner
    assert completed.assessment.subject_support == pytest.approx(1.0)
    assert completed.report_json_path is not None
    report = json.loads(completed.report_json_path.read_text(encoding="utf-8"))
    assert report["design"]["registration_mode"] == ("fixed template and fixed control points")
    assert "not proof of biological" in report["claim_scope"]
    assert load_reference_holdout_study(completed.study_directory) == completed


def test_validation_dialog_shows_first_iteration_activity_and_live_eta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.reference_validation_dialog import (
        ReferenceValidationDialog,
    )

    snapshot = create_reference_validation_study(
        _calibrated_project(tmp_path),
        tmp_path / "validation-dialog-study",
        resample_count=1,
    )
    application = QApplication.instance() or QApplication(
        ["diffeoforge-validation-dialog-test"]
    )
    dialog = ReferenceValidationDialog(snapshot.study_directory)
    deadline = time.monotonic() + 30
    while dialog._worker is not None and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.005)
    assert dialog._snapshot is not None
    dialog._worker = object()
    dialog._active_mode = "training"

    run_id = snapshot.runs[-1].run_id
    dialog._event({"event": "run_started", "run_id": run_id})
    assert dialog.progress.minimum() == 0
    assert dialog.progress.maximum() == len(snapshot.runs) + len(snapshot.plan.finalists)
    assert dialog.progress.value() == 0
    assert "first complete optimizer iteration" in dialog.status_label.text()

    dialog._event(
        {
            "event": "worker_event",
            "run_id": run_id,
            "worker_event": {
                "kind": "activity",
                "payload": {
                    "elapsed_seconds": 90.0,
                    "last_iteration": None,
                    "maximum_iterations": 150,
                },
            },
        }
    )
    assert "This run elapsed 1 min 30 s" in dialog.status_label.text()
    assert f"Run {len(snapshot.runs)} of {len(snapshot.runs)}" in dialog.status_label.text()
    assert dialog.progress.value() == 0

    dialog._event(
        {
            "event": "worker_event",
            "run_id": run_id,
            "worker_event": {
                "kind": "progress",
                "payload": {
                    "iteration": 12,
                    "maximum_iterations": 150,
                    "elapsed_seconds": 180.0,
                    "eta_to_iteration_cap_seconds": 2070.0,
                    "seconds_per_iteration": 15.0,
                    "resource_contention_detected": False,
                },
            },
        }
    )
    assert dialog.progress.maximum() == len(snapshot.runs) + len(snapshot.plan.finalists)
    assert dialog.progress.value() == 0
    assert "iteration 12 of maximum 150" in dialog.status_label.text()
    assert "iteration-cap scenario 34 min 30 s" in dialog.status_label.text()
    assert "not a completion estimate or upper bound" in dialog.status_label.text()

    dialog._worker = None
    from PySide6.QtWidgets import QMessageBox

    preflight_threads = []
    confirmations = []

    def preflight(*args: object, **kwargs: object) -> str:
        preflight_threads.append(threading.get_ident())
        return "Verified preflight; start?"

    def decline(*args: object) -> object:
        confirmations.append(threading.get_ident())
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(dialog, "_preflight_text", preflight)
    monkeypatch.setattr(QMessageBox, "question", decline)
    dialog._run()
    deadline = time.monotonic() + 30
    while dialog._worker is not None and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.005)
    assert preflight_threads and preflight_threads[0] != threading.get_ident()
    assert confirmations == [threading.get_ident()]
    assert dialog._worker is None
    reopened = load_reference_validation_study(snapshot.study_directory)
    assert all(run.attempts == 0 for run in reopened.runs)
    dialog.close()
    application.processEvents()
