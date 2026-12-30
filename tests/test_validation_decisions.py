"""The order of reported finalists is never scientific evidence."""

import json
from dataclasses import replace

import pytest
from test_reference_validation import _calibrated_project
from test_scientific_provenance import _metrics, _SyntheticController

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_study as lab
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_holdout_study import assess_reference_holdout
from diffeoforge.reference_validation import (
    ReferenceValidationError,
    ValidationRunEvidence,
    assess_reference_validation,
    build_reference_validation_plan,
)


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    source = _calibrated_project(tmp_path_factory.mktemp("decisions"))
    return build_reference_validation_plan(source, resample_count=18, resample_fraction=0.625)


def _votes(plan, outcomes):
    cohorts = plan.cohorts[:len(outcomes)]
    votes = {c.cohort_id: choice for c, choice in zip(cohorts, outcomes, strict=True)}
    specs = tuple(run for run in plan.run_specs if run.cohort_id in votes)
    design = replace(plan, cohorts=cohorts, resample_count=len(cohorts) - 1, run_specs=specs)
    evidence = []
    for spec in specs:
        choice = votes[spec.cohort_id]
        win = choice is None or spec.finalist_id == plan.finalists[choice].finalist_id
        evidence.append(ValidationRunEvidence(
            spec.run_id, spec.finalist_id, spec.cohort_id, True, True, 0,
            0.1 if win else 0.5, 0.1, 1.0,
        ))
    return design, evidence


def _holdout(plan, training_status, prior, votes, *, first_change=None, manifest_change=None):
    subjects = tuple(f"test-{n}.vtk" for n in range(len(votes)))
    manifest = {
        "finalists": [item.as_manifest() for item in plan.finalists],
        "heldout_subjects": subjects,
        "practical_error_margin": 0.005,
        "practical_error_margin_basis": "measured feature",
        "parent": {
            "training_preferred_finalist_id": prior,
            "training_status": training_status,
        },
        "runs": [],
    }
    evidence = []
    for i, item in enumerate(plan.finalists):
        key = item.finalist_id
        manifest["runs"].append({"run_id": key, "finalist_id": key})
        evidence.append(ValidationRunEvidence(
            key, key, "fixed-template-holdout", True, True, 0, 0.1, 0.1, 1.0,
            subject_residual_p95=tuple(
                (name, 0.1 if choice in (None, i) else 0.5)
                for name, choice in zip(subjects, votes, strict=True)
            ),
        ))
    if first_change:
        evidence[0] = replace(evidence[0], **first_change)
    if manifest_change:
        manifest.update(manifest_change)
    return assess_reference_holdout(manifest, tuple(evidence))


@pytest.mark.parametrize("change", [
    {"subject_residual_p95": (("test-0.vtk", .5), ("test-0.vtk", 0.), ("test-1.vtk", 0.))},
    {"subject_residual_p95": (("test-0.vtk", -1.), ("test-1.vtk", -1.))},
    {"cohort_id": "training-confirmation"},
    {"converged": "False"},
    {"invalid_face_count": False},
    {"distortion_p95": float("nan")},
    {"subject_residual_p95": ((True, .1), ("test-1.vtk", .1))},
    {"subject_residual_p95": (("  ", .1), ("test-1.vtk", .1))},
])
def test_direct_holdout_rejects_malformed_evidence_before_a_vote(plan, change):
    with pytest.raises(ReferenceValidationError):
        _holdout(plan, "robust_within_search_space", plan.finalists[0].finalist_id,
                 [1, 1], first_change=change)


@pytest.mark.parametrize("change", [
    {"practical_error_margin": value}
    for value in (True, False, "0.05", -1, float("inf"), float("nan"))
] + [
    {"heldout_subjects": names}
    for names in ([], "", "xy", [False], [None], ["  "], ["a", "a"])
] + [{"subjects": [{"filename": "other.vtk"}]}])
def test_holdout_requires_a_valid_margin_and_frozen_subjects(plan, change):
    with pytest.raises(holdout.ReferenceHoldoutStudyError):
        _holdout(plan, "ambiguous", None, [1, 1], manifest_change=change)


def test_holdout_cannot_confirm_without_a_comparison(plan):
    with pytest.raises(holdout.ReferenceHoldoutStudyError, match="two finalists"):
        _holdout(replace(plan, finalists=plan.finalists[:1]), "ambiguous", None, [0, 0])
    result = _holdout(
        plan, "ambiguous", None, [0, 0],
        first_change={"subject_residual_p95": (("test-0.vtk", .1), ("other.vtk", .1))},
    )
    assert result.status == "failed_validity_gate"
    assert result.preferred_finalist_id is None


def test_direct_training_rejects_text_as_a_convergence_flag(plan):
    design, evidence = _votes(plan, [0, 0, 0])
    evidence[0] = replace(evidence[0], converged="False")
    with pytest.raises(ReferenceValidationError, match="boolean"):
        assess_reference_validation(design, evidence)


@pytest.mark.parametrize(("votes", "status"), [
    ([0, 1, 1, 0], "ambiguous"),
    ([0, 1, 2], "ambiguous"),
    ([0, 1, 0, 1, 0], "sensitive"),
    ([0] * 15 + [1] * 4, "sensitive"),
    ([0, 0, 0, 0, 1], "robust_within_search_space"),
])
def test_training_only_recommends_a_robust_winner(plan, votes, status):
    design, evidence = _votes(plan, votes)
    result = assess_reference_validation(design, evidence)
    assert result.status == status
    expected = plan.finalists[0].finalist_id if status == "robust_within_search_space" else None
    assert result.recommended_finalist_id == expected
    assert result.winner_support == pytest.approx(votes.count(0) / len(votes))
    held = _holdout(plan, result.status, result.recommended_finalist_id, [0, 0])
    assert held.status == ("confirmed_on_holdout" if expected else "heldout_preference_identified")


@pytest.mark.parametrize("defect", ["missing", "invalid"])
def test_failed_training_cannot_confirm_a_heldout_preference(plan, defect):
    design, evidence = _votes(plan, [0] * 5)
    if defect == "missing":
        evidence.pop()
    else:
        evidence[-1] = replace(evidence[-1], converged=False)
    result = assess_reference_validation(design, evidence)
    assert result.status == ("incomplete" if defect == "missing" else "failed_validity_gate")
    assert result.recommended_finalist_id is None
    held = _holdout(plan, result.status, plan.finalists[0].finalist_id, [0, 0])
    assert held.status == "failed_validity_gate"
    assert held.preferred_finalist_id is None
    assert held.agrees_with_training_preference is None


@pytest.mark.parametrize("training_status", ["ambiguous", "sensitive"])
def test_a_stale_winner_id_cannot_turn_uncertainty_into_confirmation(plan, training_status):
    result = _holdout(plan, training_status, plan.finalists[0].finalist_id, [0, 0])
    assert result.status == "heldout_preference_identified"
    assert result.training_preferred_finalist_id is None
    assert result.agrees_with_training_preference is None


@pytest.mark.parametrize(("votes", "status"), [
    ([0, 1, 0, 1], "ambiguous_on_holdout"),
    ([0, 0, 0, 1, 1], "sensitive_on_holdout"),
    ([0, 0, 0, 0, 1], "confirmed_on_holdout"),
    ([1, 1, 1, 1, 0], "training_preference_not_confirmed"),
])
def test_holdout_requires_a_robust_preference_for_agreement(plan, votes, status):
    prior = plan.finalists[0].finalist_id
    result = _holdout(plan, "robust_within_search_space", prior, votes)
    assert result.status == status
    if status in {"ambiguous_on_holdout", "sensitive_on_holdout"}:
        assert result.preferred_finalist_id is None
        assert result.agrees_with_training_preference is None
    else:
        assert result.preferred_finalist_id == plan.finalists[votes[0]].finalist_id
        assert result.agrees_with_training_preference is (votes[0] == 0)


def test_scientific_ties_cannot_be_broken_by_names_order_or_runtime(plan):
    tied = tuple(replace(f, parameter_values=plan.finalists[0].parameter_values)
                 for f in plan.finalists)
    for finalists in (tied, tied[::-1]):
        design, evidence = _votes(replace(plan, finalists=finalists), [None, None, None, 0])
        evidence = [replace(e, runtime_seconds=float(i + 1)) for i, e in enumerate(evidence)]
        result = assess_reference_validation(design, evidence)
        assert result.status == "ambiguous"
        assert result.winner_support == 0.25
        assert result.recommended_finalist_id is None
        assert sum(item.group_win_count for item in result.finalists) == 1
        held = _holdout(design, "ambiguous", None, [None, None, None, 0])
        assert held.status == "ambiguous_on_holdout"
        assert held.subject_support == 0.25
        assert sum(item.subject_win_count for item in held.finalists) == 1


def test_no_votes_means_zero_support_even_with_a_robust_prior(plan):
    tied = tuple(replace(f, parameter_values=plan.finalists[0].parameter_values)
                 for f in plan.finalists)
    design, evidence = _votes(replace(plan, finalists=tied), [None, None])
    training = assess_reference_validation(design, evidence)
    assert training.status == "ambiguous"
    assert training.winner_support == 0.0
    result = _holdout(design, "robust_within_search_space", tied[0].finalist_id, [None, None])
    assert result.status == "ambiguous_on_holdout"
    assert result.subject_support == 0.0
    assert result.preferred_finalist_id is None
    assert result.agrees_with_training_preference is None


def test_repeated_frozen_cohorts_cannot_supply_votes(plan):
    design, evidence = _votes(plan, [0, 0, 0])
    assert assess_reference_validation(design, evidence).winner_support == 1.0
    full, first, second = design.cohorts
    repeated = replace(second, subject_filenames=first.subject_filenames[::-1])
    runs = tuple(
        replace(run, subject_filenames=repeated.subject_filenames)
        if run.cohort_id == second.cohort_id else run
        for run in design.run_specs
    )
    old = replace(design, cohorts=(full, first, repeated), run_specs=runs)
    result = assess_reference_validation(old, evidence)
    assert result.status == "failed_validity_gate"
    assert result.winner_support is None
    assert result.recommended_finalist_id is None
    assert "Repeated" in " ".join(result.warnings)


def test_surface_metrics_cannot_mix_across_finalists_or_resamples(plan):
    design, evidence = _votes(plan, [0, 0, 0])
    mixed = (replace(evidence[0], metric_version="0.2"), *evidence[1:])
    with pytest.raises(ReferenceValidationError, match="surface metric"):
        assess_reference_validation(design, mixed)
    with pytest.raises(ReferenceValidationError, match="surface metric"):
        _holdout(plan, "robust_within_search_space", plan.finalists[0].finalist_id,
                 [1, 1], first_change={"metric_version": "0.2"})


def test_training_tie_is_not_confirmed_by_holdout_in_saved_reports(tmp_path, monkeypatch):
    root = tmp_path / "study"
    study = lab.create_reference_validation_study(
        _calibrated_project(tmp_path), root, resample_count=3,
    )
    first, second, *_ = sorted(f.finalist_id for f in study.plan.finalists)

    def collect(run_directory, **kwargs):
        ev = _metrics(run_directory, **kwargs)
        winner = second if ev.cohort_id in {"resample-02", "resample-03"} else first
        value = 0.01 if ev.finalist_id == winner else 0.25
        return replace(
            ev, external_residual_p95=value, distortion_p95=value,
            subject_residual_p95=tuple((name, value) for name, _ in ev.subject_residual_p95),
        )

    for module in (lab, holdout):
        monkeypatch.setattr(module, "collect_reference_validation_run_evidence", collect)
    parent = lab.ReferenceValidationStudyRunner(
        root, controller_factory=_SyntheticController,
    ).run_all()
    report = json.loads(parent.report_json_path.read_bytes())
    assert report["metric_version"] == parent.metric_version == "0.3"
    assert report["surface_metric"]["specimen"]["version"] == "atlas-point-to-surface-v2"
    assert "atlas-point-to-surface-v2" in parent.report_html_path.read_text(encoding="utf-8")
    assert report["status"] == "ambiguous"
    assert report["recommended_finalist"] is None
    assert report["assessment"]["winner_support"] == 0.5
    assert report["design"]["distinct_resample_count"] == 3
    assert "No unique robust finalist" in parent.report_html_path.read_text(encoding="utf-8")
    destination = holdout.create_reference_holdout_study(root).study_directory
    child_manifest = json.loads((destination / holdout.HOLDOUT_MANIFEST).read_bytes())
    assert child_manifest["surface_metric"] == report["surface_metric"]
    assert child_manifest["metric_version"] == parent.metric_version
    child = holdout.ReferenceHoldoutStudyRunner(
        destination, controller_factory=_SyntheticController,
    ).run_all()
    result = json.loads(child.report_json_path.read_bytes())
    assert result["status"] == "heldout_preference_identified"
    assert result["assessment"]["preferred_finalist_id"] == first
    assert result["assessment"]["agrees_with_training_preference"] is None
    assert "heldout_preference_identified" in child.report_html_path.read_text(encoding="utf-8")
    assert holdout.load_reference_holdout_study(destination) == child

    # A legacy HTML file can predate the final event. Its old paragraph
    # boundary is part of the digest checked when resuming publication.
    for module, data, ending in (
        (lab, report, "atlas runs."),
        (holdout, result, "were not re-estimated."),
    ):
        assert "atlas-point-to-surface-v2" in module._report_html(data)
        old = {k: v for k, v in data.items() if k not in ("metric_version", "surface_metric")}
        assert f"{ending}</p>\n<p>Practical error margin:" in module._report_html(old)

    path = destination / holdout.HOLDOUT_MANIFEST
    manifest = json.loads(path.read_bytes())
    manifest["parent"].update(
        training_status="robust_within_search_space", training_preferred_finalist_id=first,
    )
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (destination / holdout.HOLDOUT_DIGEST).write_text(sha256_file(path), encoding="utf-8")
    with pytest.raises(holdout.ReferenceHoldoutStudyError, match="preference differs"):
        holdout.load_reference_holdout_study(destination)
