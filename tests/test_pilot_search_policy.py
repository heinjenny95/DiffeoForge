"""Controlled adaptive search, optional elapsed time and durable recovery."""

import pytest
from test_pilot_adaptive_fit import binding, contract, create, finish, receipt
from test_pilot_adaptive_run import action as action

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import reference_guided_pilot as guided


def _binding(state, plan):
    b = binding(state, plan)
    b["red_weight"] = plan["red_weight"]
    if plan["purpose"] in policy.EXTRA_PROBES:
        arm = next(s["binding"] for s in state.stages if s["plan"]["purpose"] == plan["basis_arm"])
        b.update(basis_sha256=arm["basis_sha256"], parent_basis_sha256=arm["basis_sha256"],
                 control_count=arm["control_count"],
                 movement_width=plan["seed"]["movement_width"] * plan["width_factor"])
    return b


def _reserve(path, state, **edits):
    plan = policy.next_decision(state)
    assert plan["kind"] == "stage"
    return policy.reserve_stage(
        path, plan, _binding(state, plan) | edits, request_id="start-" + plan["stage_id"],
        expected_head=state.head, now=state.now)


def _step(path, state, red=None, **options):
    stage = _reserve(path, state)
    return finish(path, policy.load_ledger(path, now=state.now), stage, red=red,
                  native_accepted=True, **options)


def _start(tmp_path):
    return create(tmp_path, probe_profile=policy.SEARCH_PROBES, wall_seconds=None)


@pytest.mark.parametrize("timed", [False, True])
def test_search_runner_keeps_winning_weight_and_width_through_extension(action, timed):
    seconds = 10800 if timed else None
    original = action.prepare_search(action.arguments, wall_seconds=seconds)
    action.errors[:] = [9., 8., 7., 6., 5., 4.5, 4., 3.5, 3., 2.5]
    events = []
    result = runner.run(action.Runner(original.study_directory), events.append)
    mark = runner.marker(result.attachment_comparison)
    state = policy.load_ledger(mark["ledger"])
    assert state.contract["wall_seconds"] == seconds
    assert (state.deadline is None) == (not timed)
    assert action.launches == [100] + [40] * 6 + [100, 100, 60]
    assert state.spent == 600 and not state.remaining and not state.held
    assert len({s["plan"]["seed"]["field_sha256"] for s in state.stages[1:7]}) == 1
    assert [s["binding"]["control_count"] for s in state.stages] == [2, 2] + [3] * 8
    assert [s["binding"]["movement_width"] for s in state.stages] == [1, 1, 1, .5] + [.25] * 6
    assert [s["binding"]["red_weight"] for s in state.stages] == [1] * 5 + [2] + [4] * 4
    assert len({s["binding"]["evaluation_sha256"] for s in state.stages}) == 1
    finished = [e for e in events if e["event"] == "adaptive_fit_finished"]
    assert finished and all(not e["anatomical_approval"] for e in finished)
    view = runner.presentation(result)
    assert view["extension"] and view["search"] and view["red_weight"] == 4.0
    assert view["wall_seconds"] == seconds and not result.visual_reviews
    extra = guided.next_action(result.study_directory, "adaptive_extend_bounded", "guided-varifold",
                               goal=view["extension"])
    assert sum(action.launches) == 600
    extra_mark = runner.marker(extra.attachment_comparison)
    assert extra_mark["plan"]["red_weight"] == 4
    assert extra_mark["contract"]["wall_seconds"] == seconds
    runner.run(action.Runner(extra.study_directory))
    assert action.launches[-1] == 300 and sum(action.launches) == 900


def test_search_only_calls_timer_when_requested_and_preserves_cancellation(action, monkeypatch):
    first = action.prepare_search(action.arguments)
    backend = action.Runner(first.study_directory)
    monkeypatch.setattr(runner.threading, "Timer", lambda *_: pytest.fail("No wall limit"))
    backend._cancel_requested = True
    result = runner.run(backend)
    assert not action.launches and not result.visual_reviews
    assert "cancel" in runner.presentation(result)["reason"].lower()


def test_deadline_is_optional_only_for_new_search(tmp_path):
    root, state = _start(tmp_path)
    assert state.deadline is None
    state = policy.load_ledger(root, now=1e7)
    assert policy.next_decision(state)["kind"] == "stage"
    _reserve(root, state)
    assert policy.next_decision(policy.load_ledger(root, now=2e7))["kind"] == "wait"
    for profile in (None, policy.WIDE_PROBES, policy.STABLE_PROBES):
        with pytest.raises(ValueError):
            contract(probe_profile=profile, wall_seconds=None)


def test_timed_search_expires_even_while_reserved(tmp_path):
    root, state = create(tmp_path, probe_profile=policy.SEARCH_PROBES, wall_seconds=60)
    _reserve(root, state)
    assert policy.next_decision(policy.load_ledger(root, now=160))["kind"] == "cancel"


@pytest.mark.parametrize("seconds", [0, -1, 3, 60.5, True, 604860])
def test_invalid_time_rejected_before_preparation(action, seconds):
    with pytest.raises(ValueError, match="minutes"):
        action.prepare_search(action.arguments, wall_seconds=seconds)
    assert not action.args_seen


def test_six_small_changes_required_before_reporting_plateau(tmp_path):
    root, state = _start(tmp_path)
    for _ in range(7):
        assert not policy.stagnation_evidence(state)
        state = _step(root, state)
    assert len(policy.stagnation_evidence(state)) == 6
    assert policy.next_decision(state)["reason"] == policy.STAGNATION
    assert state.spent == 340


def test_prepared_successor_can_reopen_before_reservation(action, monkeypatch):
    class ClosedBetweenStages(Exception):
        pass

    pending = []
    real = runner._next_child

    def close_after_preparation(*args):
        pending.append(real(*args))
        raise ClosedBetweenStages

    first = action.prepare_search(action.arguments)
    with monkeypatch.context() as patch:
        patch.setattr(runner, "_next_child", close_after_preparation)
        with pytest.raises(ClosedBetweenStages):
            runner.run(action.Runner(first.study_directory))
    view = runner.presentation(pending[0])
    assert view["purpose"] == "baseline_probe" and not view["closed"] and not view["held"]
    assert view["deadline_unix"] is None and not view["checks_only"]
    action.errors[:] = [9.99, .01]
    runner.run(action.Runner(pending[0].study_directory))
    assert action.launches == [100, 40]


def test_journal_preserves_space_for_a_terminal_record(tmp_path, monkeypatch):
    root, state = _start(tmp_path)
    monkeypatch.setattr(policy, "_MAX_EVENTS", 3)
    state = _step(root, state)
    assert policy.next_decision(state)["kind"] == "stop"
    assert policy.load_ledger(root, now=state.now).head == state.head


def test_guarded_geometry_ranking_and_weight_backoff(tmp_path):
    root, state = _start(tmp_path)
    state = _step(root, state, dict(A=9., B=8., C=6.))
    state = _step(root, state, dict(A=8., B=7., C=4.))
    state = _step(root, state, dict(A=7., B=6., C=5.))
    # Strong apparent gains, but a green area moved too far.
    state = _step(root, state, dict(A=2., B=2., C=2.), green=0.11)
    assert state.best_feasible == state.stages[2]["receipt"]
    plan = policy.next_decision(state)
    assert plan["basis_arm"] == "cp_probe" and plan["width_factor"] == .75
    state = _step(root, state, dict(A=8., B=6., C=3.))
    assert policy.next_decision(state)["red_weight"] == 2.
    # This loses C relative to the starting field. It cannot replace a good fit.
    state = _step(root, state, dict(A=3., B=2., C=6.01))
    plan = policy.next_decision(state)
    assert plan["red_weight"] == .5 and plan["width_factor"] == 1.
    assert plan["basis_arm"] == "cp_probe"
    state = _step(root, state, dict(A=3., B=3., C=3.), accepted=False,
                  quality_warnings=["no_new_intersection_flags"])
    continuation = policy.next_decision(state)
    assert continuation["purpose"] == "continue" and continuation["red_weight"] == 1.
    assert continuation["seed"] == state.stages[2]["receipt"]


def test_declared_grid_weight_and_actual_receipt_cannot_drift(tmp_path):
    root, state = _start(tmp_path)
    for _ in range(5):
        state = _step(root, state)
    for edit in (dict(movement_width=.321), dict(red_weight=4.), dict(control_count=101)):
        with pytest.raises(ValueError):
            _reserve(root, state, **edit)
    stage = _reserve(root, state)
    now = policy.load_ledger(root, now=state.now)
    wrong = receipt(stage, native_accepted=True) | {"red_weight": 1.0}
    with pytest.raises(ValueError, match="red weight"):
        policy.complete_stage(root, stage["stage_id"], wrong, request_id="bad",
                              expected_head=now.head, now=now.now)
    assert policy.load_ledger(root, now=now.now).held == 40
