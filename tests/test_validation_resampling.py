"""Validate distinct training cohorts for preference stability."""

from dataclasses import replace
from itertools import combinations

import pytest
from test_reference_validation import _calibrated_project

from diffeoforge import reference_validation as validation
from diffeoforge.reference_validation_study import create_reference_validation_study


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    return _calibrated_project(tmp_path_factory.mktemp("resampling"))


@pytest.fixture(scope="module")
def plan(project):
    return validation.build_reference_validation_plan(project, resample_fraction=0.95)


def test_rounded_up_resamples_still_change_the_training_cohort(project, plan):
    assert len(plan.training_subjects) == 8
    validation.require_distinct_validation_cohorts(plan)
    assert plan == validation.build_reference_validation_plan(project, resample_fraction=0.95)
    samples = [frozenset(c.subject_filenames) for c in plan.cohorts[1:]]
    assert len(samples) == len(set(samples)) == 5
    assert all(len(s) == 7 and s < set(plan.training_subjects) for s in samples)
    for cohort in plan.cohorts:
        runs = [r for r in plan.run_specs if r.cohort_id == cohort.cohort_id]
        assert {r.finalist_id for r in runs} == {f.finalist_id for f in plan.finalists}
        assert all(r.subject_filenames == cohort.subject_filenames for r in runs)


def test_resampling_collisions_fill_all_available_subsets_deterministically():
    # This seed originally drew 0234 three times among the five picks.
    names = tuple("01234")
    cohorts = validation._resample_cohorts(names, count=5, fraction=0.8, seed="fixed")
    assert cohorts == validation._resample_cohorts(
        names[::-1], count=5, fraction=0.8, seed="fixed"
    )
    picks = [c.subject_filenames for c in cohorts]
    assert picks[:2] == [tuple("0134"), tuple("0234")]
    assert set(picks) == set(combinations(names, 4))


def test_impossible_resampling_count_fails_before_staging(project, tmp_path):
    root = tmp_path / "study"
    with pytest.raises(validation.ReferenceValidationError, match="8 distinct"):
        create_reference_validation_study(project, root, resample_fraction=0.95, resample_count=9)
    assert not root.exists()


def test_distinct_ordinary_draws_keep_their_original_seeded_membership():
    draws = validation._resample_cohorts(tuple("01234567"), count=5, fraction=0.8, seed="fixed")
    assert ["".join(c.subject_filenames) for c in draws] == [
        "013456", "023457", "023456", "012347", "023467",
    ]


def test_resampling_more_subsets_than_subjects_is_possible():
    names = tuple("012345")
    draws = validation._resample_cohorts(names, count=20, fraction=0.5, seed="all")
    assert {c.subject_filenames for c in draws} == set(combinations(names, 3))


@pytest.mark.parametrize("defect", ["repeated", "full", "foreign", "smaller", "within", "phase"])
def test_frozen_resamples_must_be_distinct_proper_subsets(plan, defect):
    full, first, second, *others = plan.cohorts
    names = second.subject_filenames
    if defect == "repeated":
        names = first.subject_filenames[::-1]
    elif defect == "full":
        names = full.subject_filenames
    elif defect == "foreign":
        names = (*names[:-1], plan.heldout_subjects[0])
    elif defect == "smaller":
        names = names[:-1]
    elif defect == "within":
        names = (*names[:-1], names[0])
    else:
        second = replace(second, phase="training_confirmation")
    cohorts = (full, first, replace(second, subject_filenames=names), *others)
    with pytest.raises(validation.ReferenceValidationError, match="Repeated|proper subset"):
        validation.require_distinct_validation_cohorts(replace(plan, cohorts=cohorts))


def test_heldout_data_and_partial_training_cannot_replace_the_full_cohort(plan):
    full, *resamples = plan.cohorts
    partial = replace(full, subject_filenames=full.subject_filenames[:-1])
    with pytest.raises(validation.ReferenceValidationError, match="every training subject"):
        validation.require_distinct_validation_cohorts(replace(plan, cohorts=(partial, *resamples)))
    with pytest.raises(validation.ReferenceValidationError, match="partition"):
        mixed = (*plan.training_subjects[:-1], plan.heldout_subjects[0])
        validation.require_distinct_validation_cohorts(replace(plan, training_subjects=mixed))


def test_every_finalist_is_bound_to_matching_membership_regardless_of_order(plan):
    run, *remaining = plan.run_specs
    reordered = replace(run, subject_filenames=run.subject_filenames[::-1])
    validation.require_distinct_validation_cohorts(
        replace(plan, run_specs=(reordered, *remaining))
    )
    different = replace(run, subject_filenames=run.subject_filenames[:-1])
    for modified in ((different, *remaining), tuple(remaining), (run, run, *remaining)):
        with pytest.raises(validation.ReferenceValidationError):
            validation.require_distinct_validation_cohorts(replace(plan, run_specs=modified))
