"""Cancellation at stage boundaries and stale retries. No native jobs."""

import json

import pytest
from test_adaptive_check_reconciliation import failed_comparison as failed_comparison
from test_pilot_adaptive_run import action as action

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study


def _ledger(snapshot):
    return policy.load_ledger(adaptive.marker(snapshot.attachment_comparison)["ledger"])


def _cancel_after_completion(runner, monkeypatch):
    dispatch = runner.run_current_stage

    def finish_and_cancel(**kwargs):
        snapshot = dispatch(**kwargs)
        assert snapshot.candidates[0].status == "completed"
        # A terminal event can reach the desktop before run_current_stage returns.
        runner.request_cancel()
        return snapshot

    monkeypatch.setattr(runner, "run_current_stage", finish_and_cancel)


def test_cancel_after_completed_fit_does_not_prepare_a_successor(action, monkeypatch):
    first = action.prepare_iterative(action.arguments)
    runner = action.Runner(first.study_directory)
    _cancel_after_completion(runner, monkeypatch)
    result = adaptive.run(runner)
    assert result is first and len(action.args_seen) == 1
    assert action.launches == [100]
    state = _ledger(result)
    assert state.spent == 100 and not state.held
    assert not (first.study_directory / "fit-search-latest.json").exists()
    view = adaptive.presentation(result)
    assert view["closed"] and "cancellation" in view["reason"]
    assert view["recommendation"] == state.best_feasible["reference"]
    assert not result.visual_reviews


@pytest.mark.parametrize("used", [7, 40])
def test_cancel_after_resumed_checks_reconciles_verified_fit_once(
    action, failed_comparison, monkeypatch, used,
):
    failed, ledger, runner, qualification = failed_comparison
    receipt = native.stage_receipt
    if used < 40:
        monkeypatch.setattr(native, "stage_receipt", lambda *args: dict(
            receipt(*args), stop="tolerance", iterations=used,
        ))
    _cancel_after_completion(runner, monkeypatch)
    assert adaptive.run(runner) is failed
    state = policy.load_ledger(ledger)
    assert state.spent == 100 + used and not state.held
    assert state.stages[-1]["status"] == "completed"
    view = adaptive.presentation(failed)
    assert view["closed"] and not view["resume_checks"]
    assert view["recommendation"] == state.best_feasible["reference"]
    assert "cancellation" in view["reason"]
    assert adaptive.run(action.Runner(failed.study_directory)) is failed
    assert _ledger(failed).head == state.head
    assert len(qualification) == 1 and action.launches == [100, 40]
    assert len(action.args_seen) == 2 and not failed.visual_reviews


def test_cancel_from_progress_does_not_dispatch_or_reuse_reservation(action):
    first = action.prepare_iterative(action.arguments)
    runner = action.Runner(first.study_directory)

    def cancel(event):
        if event["event"] == "bounded_adaptive_progress":
            runner.request_cancel()

    assert adaptive.run(runner, event_callback=cancel) is first
    state = _ledger(first)
    assert state.held == 100 and state.spent == 0
    assert "cancellation" in adaptive.presentation(first)["reason"]
    assert adaptive.run(action.Runner(first.study_directory)) is first
    assert _ledger(first).head == state.head and not action.launches


def test_prepared_successor_already_makes_parent_historical(action, monkeypatch):
    first = action.prepare_iterative(action.arguments)
    runner = action.Runner(first.study_directory)
    prepare = adaptive._next_child

    def cancel_after_preparation(*args):
        child = prepare(*args)
        runner.request_cancel()
        return child

    monkeypatch.setattr(adaptive, "_next_child", cancel_after_preparation)
    child = adaptive.run(runner)
    state = _ledger(child)
    assert state.stages[-1]["plan"] == adaptive.marker(first.attachment_comparison)["plan"]
    pointer = first.study_directory / "fit-search-latest.json"
    assert json.loads(pointer.read_bytes())["directory"] == str(child.study_directory)
    old_events = study._load_events(first.study_directory)
    with pytest.raises(ValueError, match="historical"):
        adaptive.run(action.Runner(first.study_directory))
    view = adaptive.presentation(first)
    assert view["closed"] and "historical" in view["reason"]
    assert _ledger(child).head == state.head and action.launches == [100]
    assert len(action.args_seen) == 2
    assert study._load_events(first.study_directory) == old_events


def test_existing_successor_blocks_even_direct_authorization(action):
    first = action.prepare_iterative(action.arguments)
    (first.study_directory / "fit-search-latest.json").write_text("{}")
    manifest = json.loads((first.study_directory / "study.json").read_bytes())
    with pytest.raises(ValueError, match="historical"):
        adaptive.authorize_launch(first.study_directory, manifest, "guided-varifold")
    assert not _ledger(first).stages and not action.launches
