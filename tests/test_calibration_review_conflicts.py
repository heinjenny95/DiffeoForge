"""Exercise stage selection against real, specimen-bound synthetic pilot decisions."""

import pytest
from test_calibration_review_writers import _decision
from test_reference_calibration_study import _review_ready_stage

from diffeoforge import reference_calibration_study as study
from diffeoforge.cli import main


@pytest.fixture
def reviewed(tmp_path, monkeypatch):
    runner, first = _review_ready_stage(tmp_path, monkeypatch)
    saved = study.record_reference_calibration_candidate_review(
        first.study_directory, **_decision(first)
    )
    return runner, saved


def _unchanged(snapshot):
    root = snapshot.study_directory
    assert study.load_reference_calibration_study(root) == snapshot
    assert not (root / "stages" / "02-deformation").exists()
    assert not any(e["event"] == "stage_selected" for e in study._load_events(root))


@pytest.mark.parametrize(
    "arguments",
    [
        ("--reject", "first"),
        ("--approve", "first", "--reject", "first"),
        ("--approve", "other"),
    ],
)
def test_cli_blocks_conflicts_and_unrecorded_approvals(reviewed, arguments, capsys):
    _, snapshot = reviewed
    first, other = (c.candidate_id for c in snapshot.candidates[:2])
    ids = {"first": first, "other": other}
    code = main(
        [
            "reference-calibration-study-review",
            str(snapshot.study_directory),
            "--select",
            first,
            *(ids.get(arg, arg) for arg in arguments),
        ]
    )
    assert code == 2
    assert ids[arguments[-1]] in capsys.readouterr().err
    _unchanged(snapshot)


@pytest.mark.parametrize(
    "action",
    [
        study.record_reference_calibration_stage_review,
        study.record_reference_calibration_provisional_override,
    ],
)
def test_explicit_rejection_blocks_selection_even_with_saved_approval(reviewed, action):
    _, snapshot = reviewed
    identifier = snapshot.candidates[0].candidate_id
    with pytest.raises(study.CandidateReviewConflict, match=identifier):
        action(
            snapshot.study_directory,
            selected_candidate_id=identifier,
            visual_approvals={identifier: False},
        )
    _unchanged(snapshot)


def test_preview_does_not_rank_a_vetoed_candidate_as_approved(reviewed):
    _, snapshot = reviewed
    identifier = snapshot.candidates[0].candidate_id
    assessment = study.assess_reference_calibration_snapshot(
        snapshot,
        visual_approvals={identifier: False},
    )
    assert not assessment.candidates[0].eligible
    assert assessment.balanced_candidate_id != identifier
    _unchanged(snapshot)


@pytest.mark.parametrize("decision", [True, False])
def test_conflicting_decision_about_an_alternative_is_not_silently_discarded(
    reviewed,
    decision,
):
    _, snapshot = reviewed
    root = snapshot.study_directory
    saved = study.record_reference_calibration_candidate_review(
        root, **_decision(snapshot, 1, approved=decision, preview=False)
    )
    first, other = (c.candidate_id for c in saved.candidates[:2])
    with pytest.raises(study.CandidateReviewConflict, match=other):
        study.record_reference_calibration_stage_review(
            root,
            selected_candidate_id=first,
            visual_approvals={other: not decision},
        )
    _unchanged(saved)


def test_non_boolean_cannot_be_masked_by_a_saved_review(reviewed):
    _, snapshot = reviewed
    identifier = snapshot.candidates[0].candidate_id
    with pytest.raises(study.ReferenceCalibrationStudyError, match="true or false"):
        study.record_reference_calibration_stage_review(
            snapshot.study_directory,
            selected_candidate_id=identifier,
            visual_approvals={identifier: 0},
        )
    _unchanged(snapshot)


def test_recorded_approval_cannot_authorize_changed_pilot_geometry(reviewed):
    _, snapshot = reviewed
    root = snapshot.study_directory
    first, other = sorted((root / "inputs" / "subjects").glob("*.vtk"))[:2]
    assert first.read_bytes() != other.read_bytes()
    before = (root / study.STUDY_EVENTS).read_bytes()
    first.unlink()
    first.write_bytes(other.read_bytes())
    with pytest.raises(study.ReferenceCalibrationStudyError, match="input changed"):
        study.record_reference_calibration_stage_review(
            root,
            selected_candidate_id=snapshot.candidates[0].candidate_id,
            visual_approvals=snapshot.visual_reviews,
        )
    assert (root / study.STUDY_EVENTS).read_bytes() == before
    assert not (root / "stages" / "02-deformation").exists()


def test_desktop_worker_reports_the_conflict_without_advancing(reviewed):
    pytest.importorskip("PySide6")
    from diffeoforge.desktop.reference_calibration_dialog import _CalibrationStageWorker

    runner, snapshot = reviewed
    identifier = snapshot.candidates[0].candidate_id
    worker = _CalibrationStageWorker(
        runner,
        stage_selection_id=identifier,
        visual_approvals={identifier: False},
    )
    failures, successes = [], []
    worker.signals.failed.connect(failures.append)
    worker.signals.succeeded.connect(successes.append)
    worker.run()
    assert worker.is_finished and not successes
    assert len(failures) == 1 and identifier in failures[0]
    _unchanged(snapshot)


def test_only_new_per_specimen_review_can_reverse_a_saved_rejection(reviewed):
    _, snapshot = reviewed
    root = snapshot.study_directory
    identifier, other = (c.candidate_id for c in snapshot.candidates[:2])
    save = study.record_reference_calibration_candidate_review
    rejected = save(root, **_decision(snapshot, approved=False))
    args = ["reference-calibration-study-review", str(root), "--select", identifier]
    assert main([*args, "--approve", identifier]) == 2
    _unchanged(rejected)
    partial = _decision(snapshot)
    partial["reviewed_subjects"] = partial["reviewed_subjects"][:-1]
    with pytest.raises(study.ReferenceCalibrationStudyError, match="every pilot subject"):
        save(root, **partial)
    _unchanged(rejected)
    save(root, **_decision(snapshot, preview=False))
    assert main([*args, "--approve", identifier, "--reject", other]) == 0
    assert [e["approved"] for e in study._read_review_journal(root)] == [True, False, True]
    (choice,) = [e for e in study._load_events(root) if e["event"] == "stage_selected"]
    assert choice["visual_approvals"] == {identifier: True, other: False}
    assert choice["visual_review_status"][identifier] == "passed"
    assert choice["visual_review_status"][other] == "failed"
    assert set(choice["visual_review_status"].values()) == {"passed", "failed", "not_performed"}
    assert study.load_reference_calibration_study(root).current_stage.order == 2
