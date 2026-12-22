"""Independent writers use synthetic pilot results and never launch a backend."""

import multiprocessing
import os
import time
from unittest.mock import Mock

import pytest
from test_reference_calibration_study import _review_ready_stage

from diffeoforge import atomic_io
from diffeoforge import reference_calibration_study as study

_SPAWN = multiprocessing.get_context("spawn")
_TIMEOUT = 90


@pytest.mark.skipif(os.name != "nt", reason="Windows reader blocks journal replacement")
def test_windows_reader_can_outlast_short_retry_during_append(tmp_path, monkeypatch):
    root = tmp_path
    study._append_event(root, "study_created", {})
    path = root / study.STUDY_EVENTS
    previous = path.read_bytes()
    delays = []
    with path.open("rb") as reader:
        def wait_until_released(seconds):
            delays.append(seconds)
            assert path.read_bytes() == previous
            if sum(delays) >= 0.2:
                reader.close()

        monkeypatch.setattr(atomic_io.time, "sleep", wait_until_released)
        study._append_event(root, "synthetic_observation", {"observer": "first"})
        assert reader.closed
    assert [r["event"] for r in study._load_events(root)] == [
        "study_created", "synthetic_observation"
    ]
    assert path.read_bytes().startswith(previous)
    assert not list(root.glob(".events.jsonl.*.tmp"))


def _decision(snapshot, index=0, *, approved=True, preview=True):
    names = tuple(s.filename for s in snapshot.plan.selected_pilot_subjects)
    return dict(
        candidate_id=snapshot.candidates[index].candidate_id,
        approved=approved, reviewed_subjects=names,
        subject_decisions={name: "pass" if approved else "fail" for name in names},
        display_scopes={name: "preview" for name in names} if preview else None,
    )


@pytest.mark.parametrize("preview", [False, True])
def test_review_replay_and_conflicting_stale_decision(tmp_path, monkeypatch, preview):
    _, snapshot = _review_ready_stage(tmp_path, monkeypatch)
    root = snapshot.study_directory
    review = _decision(snapshot, preview=preview)
    identifier = review["candidate_id"]
    save = study.record_reference_calibration_candidate_review
    changed = save(root, **review)
    observed = root / ("visual-reviews.json" if preview else study.STUDY_EVENTS)
    before = observed.read_bytes()
    assert save(root, **review).visual_reviews[identifier]
    assert observed.read_bytes() == before

    revision = snapshot.visual_review_revisions[identifier]
    assert changed.visual_review_revisions[identifier] != revision
    assert save(root, expected_revision=revision, **review) == changed
    feedback = Mock()
    contrary = _decision(snapshot, approved=False, preview=preview)
    with pytest.raises(study.CandidateReviewConflict, match="Reload"):
        save(root, **contrary, expected_revision=revision, before_publish=feedback)
    feedback.assert_not_called()
    assert observed.read_bytes() == before
    revised = save(root, **contrary, expected_revision=changed.visual_review_revisions[identifier])
    assert revised.visual_reviews[identifier] is False
    assert revised.visual_review_revisions[identifier] != (
        changed.visual_review_revisions[identifier]
    )
    if preview:
        records = study._read_review_journal(root)
    else:
        records = [e for e in study._load_events(root) if e["event"] == "candidate_visual_review"]
    assert [r["approved"] for r in records] == [True, False]


def test_preview_and_original_reviews_share_a_candidate_revision(tmp_path, monkeypatch):
    _, snapshot = _review_ready_stage(tmp_path, monkeypatch)
    root = snapshot.study_directory
    save = study.record_reference_calibration_candidate_review
    identifier = snapshot.candidates[0].candidate_id
    original = _decision(snapshot, approved=False, preview=False)
    initial = save(root, **_decision(snapshot))
    with pytest.raises(study.CandidateReviewConflict):
        save(root, **original, expected_revision=snapshot.visual_review_revisions[identifier])
    current = save(root, **original, expected_revision=initial.visual_review_revisions[identifier])
    assert current.visual_reviews[identifier] is False
    assert set(current.visual_display_scopes[identifier].values()) == {"original"}
    assert study.load_reference_calibration_study(root) == current


def test_related_feedback_cannot_roll_back_a_nested_review(tmp_path, monkeypatch):
    _, snapshot = _review_ready_stage(tmp_path, monkeypatch)
    root = snapshot.study_directory
    save = study.record_reference_calibration_candidate_review
    first = _decision(snapshot)
    other = _decision(snapshot, 1, approved=False)

    def related():
        study._append_event(root, "synthetic_feedback", {"opinion": "better"})
        save(root, **other)

    written = save(root, **first, before_publish=related)
    assert written.visual_reviews == {first["candidate_id"]: True, other["candidate_id"]: False}
    assert len(study._read_review_journal(root)) == 2
    assert study._load_events(root)[-1]["opinion"] == "better"
    with pytest.raises(study.CandidateReviewConflict):
        save(root, **first, anatomical_notes="outer",
             before_publish=lambda: save(root, **first, anatomical_notes="nested"))
    assert study.load_reference_calibration_study(root).visual_review_notes[
        first["candidate_id"]
    ] == "nested"


def test_new_rejection_during_assessment_blocks_stale_stage_choice(tmp_path, monkeypatch):
    _, snapshot = _review_ready_stage(tmp_path, monkeypatch)
    root = snapshot.study_directory
    study.record_reference_calibration_candidate_review(root, **_decision(snapshot))
    assess = study.assess_reference_calibration_snapshot

    def concurrent(*args, **kwargs):
        result = assess(*args, **kwargs)
        study.record_reference_calibration_candidate_review(
            root, **_decision(snapshot, approved=False)
        )
        return result

    monkeypatch.setattr(study, "assess_reference_calibration_snapshot", concurrent)
    with pytest.raises(study.CandidateReviewConflict):
        study.record_reference_calibration_stage_review(
            root, visual_approvals={}, selected_candidate_id=snapshot.candidates[0].candidate_id,
        )
    assert not any(e["event"] == "stage_selected" for e in study._load_events(root))


def _write_concurrently(root, decision, barrier):
    # Widen the read/replace window. Both processes must re-read after locking.
    replace = atomic_io.replace_atomically

    def slow_replace(source, dest):
        time.sleep(0.08)
        replace(source, dest)

    atomic_io.replace_atomically = slow_replace
    barrier.wait(timeout=_TIMEOUT)
    try:
        study.record_reference_calibration_candidate_review(root, **decision)
    except study.CandidateReviewConflict as error:
        raise SystemExit(12) from error
    for count in range(3):
        study._append_event(root, "synthetic_observation", {
            "observer": decision["candidate_id"], "counter": count,
        })


def _exit_before_replace(root, decision):
    def exit_after_flush(source, dest):
        assert source.is_file() and dest.is_file()
        os._exit(51)

    atomic_io.replace_atomically = exit_after_flush
    study.record_reference_calibration_candidate_review(root, **decision)


def _run_writers(processes, expected):
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(_TIMEOUT)
            assert not process.is_alive()
        assert sorted(process.exitcode for process in processes) == expected
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(_TIMEOUT)


@pytest.mark.parametrize("same_candidate", [False, True])
def test_concurrent_reviews_and_events_keep_every_record(tmp_path, monkeypatch, same_candidate):
    _, snapshot = _review_ready_stage(tmp_path, monkeypatch)
    root = snapshot.study_directory
    before = (root / study.STUDY_EVENTS).read_bytes()
    reviews = [_decision(snapshot), _decision(snapshot, 0 if same_candidate else 1, approved=False)]
    for review in reviews:
        review["expected_revision"] = snapshot.visual_review_revisions[review["candidate_id"]]
    barrier = _SPAWN.Barrier(len(reviews))
    _run_writers([_SPAWN.Process(target=_write_concurrently, args=(root, decision, barrier))
                  for decision in reviews], expected=[0, 12] if same_candidate else [0, 0])
    assert (root / study.STUDY_EVENTS).read_bytes().startswith(before)
    actual = study.load_reference_calibration_study(root)
    if same_candidate:
        reviews = [r for r in reviews if r["approved"] == actual.visual_reviews[r["candidate_id"]]]
        assert len(reviews) == 1
    assert actual.visual_reviews == {r["candidate_id"]: r["approved"] for r in reviews}
    assert len(study._read_review_journal(root)) == len(reviews)
    assert sorted((e["observer"], e["counter"]) for e in study._load_events(root)
                  if e["event"] == "synthetic_observation") == sorted(
        (r["candidate_id"], count) for r in reviews for count in range(3)
    )


@pytest.mark.parametrize("preview", [False, True])
def test_killed_writer_leaves_prior_chain_and_releases_lock(tmp_path, monkeypatch, preview):
    _, snapshot = _review_ready_stage(tmp_path, monkeypatch)
    root = snapshot.study_directory
    saved = study.record_reference_calibration_candidate_review(
        root, **_decision(snapshot, preview=preview),
    )
    path = root / ("visual-reviews.json" if preview else study.STUDY_EVENTS)
    before = path.read_bytes()
    revised = _decision(snapshot, approved=False, preview=preview)
    _run_writers([_SPAWN.Process(target=_exit_before_replace, args=(root, revised))], [51])
    assert path.read_bytes() == before
    assert study.load_reference_calibration_study(root) == saved
    current = study.record_reference_calibration_candidate_review(root, **revised)
    assert current.visual_reviews[revised["candidate_id"]] is False
