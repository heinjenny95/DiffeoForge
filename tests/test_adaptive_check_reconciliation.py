"""Reconcile a held adaptive stage without ever launching its optimizer again."""

from pathlib import Path

import pytest
from test_pilot_adaptive_run import action as action

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_qualification_resume as resume


@pytest.fixture
def failed_comparison(action, monkeypatch):
    first = adaptive.prepare(action.arguments)
    runner = action.Runner(first.study_directory)
    launch = runner.run_current_stage
    qualification = []
    seal = dict(version=resume.VERSION, optimizer_restart=False, anatomical_approval=False)
    monkeypatch.setattr(resume, "binding", lambda *_: dict(seal))

    def dispatch(*, event_callback, candidate_ids):
        snapshot = action.states[runner.study_directory]
        candidate, = snapshot.candidates
        assert candidate_ids == {candidate.candidate_id}
        mark = adaptive.marker(snapshot.attachment_comparison)
        if mark["plan"]["purpose"] != "baseline_probe":
            assert not getattr(runner, "_recovered_checks_only", False)
            assert not getattr(runner, "_adaptive_checks_resume", None)
            return launch(event_callback=event_callback, candidate_ids=candidate_ids)
        checks = bool(getattr(runner, "_recovered_checks_only", False))
        snapshot.current_stage.stage_id = "one"
        common = dict(
            stage_id="one", candidate_id=candidate.candidate_id, attempt=candidate.attempts + 1,
            run_directory="runs/native",
        )
        if checks:
            assert candidate.attempts and candidate.status == "failed"
            qualification.append(runner._adaptive_checks_resume)
            common.update(phase="qualification", completed_native_fit=dict(seal))
            study._append_event(snapshot.study_directory, "candidate_started", dict(
                common, qualification_only=True, iteration_offset=0,
                adaptive_checks_resume=qualification[-1],
            ))
            candidate.attempts += 1
            candidate.status = "failed" if runner.repeat_failure else "completed"
        else:
            assert candidate.attempts == 0
            study._append_event(snapshot.study_directory, "candidate_started", dict(
                common, qualification_only=False, iteration_offset=0,
            ))
            launch(event_callback=event_callback, candidate_ids=candidate_ids)
            candidate.status = "failed"
            candidate.run_directory = snapshot.study_directory / common["run_directory"]
            common.update(phase="qualification", completed_native_fit=dict(seal))
        study._append_event(snapshot.study_directory, "candidate_" + candidate.status, common)
        return snapshot

    runner.repeat_failure = False
    monkeypatch.setattr(runner, "run_current_stage", dispatch)
    failed = adaptive.run(runner)
    ledger = Path(adaptive.marker(failed.attachment_comparison)["ledger"])
    assert action.launches == [100, 40]
    return failed, ledger, runner, qualification


@pytest.mark.parametrize("repeat_failure", [False, True])
def test_checks_reconcile_once_then_continue_with_both_remaining_probes(
    action, failed_comparison, repeat_failure,
):
    failed, ledger, runner, qualification = failed_comparison
    prior = policy.load_ledger(ledger)
    assert prior.spent == 100 and prior.held == 40
    view = adaptive.presentation(failed)
    assert view["closed"] and view["resume_checks"] and not view["checks_only"]
    old = study._load_events(failed.study_directory)
    if repeat_failure:
        runner.repeat_failure = True
        failed = adaptive.run(runner)
        assert adaptive.presentation(failed)["resume_checks"]
        assert policy.load_ledger(ledger).head == prior.head
        assert action.launches == [100, 40]
        runner.repeat_failure = False
    result = adaptive.run(runner)
    assert len(qualification) == 1 + int(repeat_failure)
    assert qualification[0] == old[-1]["event_hash"]
    assert study._load_events(failed.study_directory)[:len(old)] == old
    assert not adaptive.finished_reference(failed)
    assert "historical" in adaptive.presentation(failed)["reason"]
    assert [a["strategy"]["adaptive_fit"]["plan"]["purpose"]
            for a in action.args_seen[:4]] == ["warm", "baseline_probe", "cp_probe", "motion_probe"]
    assert action.launches == [100, 40, 40, 40, 100, 100, 100, 80]
    final = policy.load_ledger(ledger)
    assert final.held == 0 and final.spent == 600 and final.deadline == prior.deadline
    assert adaptive.finished_reference(result) == final.best_feasible["reference"]
    assert not result.visual_reviews


def test_expired_review_can_only_finish_checks(action, failed_comparison, monkeypatch):
    failed, ledger, runner, qualification = failed_comparison
    prior = policy.load_ledger(ledger)
    monkeypatch.setattr(policy.time, "time", lambda: prior.deadline + 1)
    view = adaptive.presentation(failed)
    assert view["checks_only"] and view["resume_checks"]
    result = adaptive.run(runner)
    final = policy.load_ledger(ledger)
    assert final.deadline == prior.deadline and final.held == 0 and final.spent == 140
    assert action.launches == [100, 40] and len(qualification) == 1
    assert result is failed and not adaptive.presentation(result)["resume_checks"]
    assert "No further fitting" in adaptive.presentation(result)["reason"]
    assert adaptive.run(runner) is result and len(qualification) == 1


@pytest.mark.parametrize("blocked", ["pointer", "cancelled", "seal", "other_child"])
def test_blocked_recovery_never_relaunches(action, failed_comparison, monkeypatch, blocked):
    failed, ledger, runner, qualification = failed_comparison
    prior = policy.load_ledger(ledger)
    if blocked == "pointer":
        (failed.study_directory / "fit-search-latest.json").write_text("{}")
    elif blocked == "cancelled":
        runner.request_cancel()
    elif blocked == "seal":
        monkeypatch.setattr(resume, "binding", lambda *_: {"wrong": True})
    else:
        monkeypatch.setattr(adaptive, "_child_binding", lambda *_: {"wrong": True})
    if blocked != "cancelled":
        assert not adaptive.presentation(failed)["resume_checks"]
    assert adaptive.run(runner) is failed
    assert not qualification and action.launches == [100, 40]
    assert policy.load_ledger(ledger).head == prior.head
