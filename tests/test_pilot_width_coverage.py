"""Width coverage before a plateau, using durable ledgers and synthetic receipts."""

from dataclasses import replace

import pytest
from test_iterative_search_policy import _binding, _run
from test_pilot_adaptive_fit import baseline, contract
from test_pilot_adaptive_run import action as action

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge.pilot_response_search import coordinate, missing_flat_width


def _start(tmp_path, *, profile=policy.WIDTH_PROBES, count=100, separate=True, **kwargs):
    c = contract(probe_profile=profile, wall_seconds=None, separate_weights=separate, **kwargs)
    path = tmp_path / "ledger"
    state = policy.create_ledger(path, c, baseline=dict(baseline(c), control_count=count),
                                 now=100.)
    return path, state


def _quiet(path, state, steps):
    for _ in range(steps):
        state = _run(path, state)
    return state


@pytest.mark.parametrize("profile", [policy.HISTORY_PROBES, policy.WIDTH_PROBES])
@pytest.mark.parametrize("count", [100, 1950])
@pytest.mark.parametrize("separate", [False, True])
def test_flat_round_replays_the_recorded_profile(tmp_path, profile, count, separate):
    path, state = _start(tmp_path, profile=profile, count=count, separate=separate)
    while policy.next_decision(state)["kind"] == "stage":
        assert len(state.stages) < 11
        state = _run(path, state)
    stop = policy.next_decision(state)
    assert stop == policy.next_decision(policy.load_ledger(path, now=state.now))
    assert stop["reason"] == policy.STAGNATION and not stop["anatomical_approval"]
    probes = policy.stagnation_evidence(state)
    assert len({coordinate(p) for p in probes}) == len(probes) >= 6
    for key in "ABC":
        assert any(p["plan"]["red_weights"][key] != 1 for p in probes)
    if profile == policy.WIDTH_PROBES:
        arm = "cp_probe" if count < 1900 else "baseline_probe"
        observed = {coordinate(p) for p in probes}
        for width in (1., .5, .25):
            assert (arm, width, (("A", 1.), ("B", 1.), ("C", 1.))) in observed
        # A nested grid plus three individual weight contrasts needs seven slots.
        assert state.spent == (380 if count < 1900 and separate else 340)
    elif count == 100 and not separate:
        assert state.spent == 340 and min(coordinate(p)[1] for p in probes) == .5


def test_new_native_stage_uses_original_seed_and_dense_grid_in_the_same_round(action):
    action.errors[:] = [9.99] * 8
    first = action.prepare_iterative(action.arguments)
    end = runner.run(action.Runner(first.study_directory))
    state = policy.load_ledger(runner.marker(end.attachment_comparison)["ledger"])
    assert state.contract["probe_profile"] == policy.WIDTH_PROBES
    assert action.launches == [100] + [40] * 6
    full, half, quarter = state.stages[2:5]
    assert len({s["binding"]["basis_sha256"] for s in (full, half, quarter)}) == 1
    assert [s["receipt"]["movement_width"] for s in (full, half, quarter)] == [1, .5, .25]
    assert quarter["plan"]["seed"] == half["plan"]["seed"] == full["plan"]["seed"]
    assert quarter["plan"]["initialization"] == "zero_residual"
    assert quarter["plan"]["red_weights"] == full["plan"]["red_weights"]
    assert runner.presentation(end)["stagnated"] and not end.visual_reviews


@pytest.mark.parametrize("bad", [{}, {"green": .5}, {"outside": .5},
                                 {"accepted": False, "quality_warnings": ["temporal_grid_stable"]}])
def test_only_independently_qualified_quarter_can_win(tmp_path, bad):
    path, state = _start(tmp_path)
    state = _quiet(path, state, 4)
    plan = policy.next_decision(state)
    assert plan["width_factor"] == .25 and plan["basis_arm"] == "cp_probe"
    after = _run(path, state, (.4, .3, .2), **bad)
    assert not policy.stagnation_evidence(after)
    decision = policy.next_decision(after)
    assert not decision["anatomical_approval"]
    if bad:
        assert after.best_feasible == state.best_feasible
        if decision["kind"] == "stage":
            assert coordinate({"plan": decision}) != coordinate({"plan": plan})
    else:
        assert after.best_feasible == after.stages[-1]["receipt"]
        assert decision["kind"] == "stop" and "targets" in decision["reason"]


def test_no_shortened_comparison_or_stagnation_when_cap_does_not_fit(tmp_path):
    path, state = _start(tmp_path, total_iterations=259)
    state = _quiet(path, state, 4)
    assert state.remaining == 39 and not policy.stagnation_evidence(state)
    assert "Too few iterations" in policy.next_decision(state)["reason"]


@pytest.mark.parametrize("step", [0., .001, .005, .01, .015])
def test_two_flat_marks_keep_the_original_six_comparison_budget(tmp_path, step):
    c = contract(probe_profile=policy.WIDTH_PROBES, wall_seconds=None, separate_weights=True,
                 red_tolerances=dict(A=1., B=1.))
    path = tmp_path / "ledger"
    seed = dict(baseline(c), red_errors=dict(A=10., B=10.))
    state = policy.create_ledger(path, c, baseline=seed, now=100.)
    for _ in range(7):
        plan = policy.next_decision(state)
        errors = [v * (1 - step) for v in plan["seed"]["red_errors"].values()]
        state = _run(path, state, errors)
    assert policy.next_decision(state)["reason"] == policy.STAGNATION
    assert state.spent == 340 and state.remaining == 260
    assert coordinate(state.stages[4]) == ("cp_probe", .25, (("A", 1.), ("B", 1.)))
    assert {coordinate(t)[2] for t in state.stages[5:]} == {
        (("A", 1.), ("B", 2.)), (("A", 2.), ("B", 1.))}


def test_failed_half_width_does_not_trigger_flat_exploration(tmp_path):
    path, state = _start(tmp_path)
    state = _run(path, _quiet(path, state, 3), green=.5)
    assert missing_flat_width(state, state.stages[1:]) is None
    assert not policy.stagnation_evidence(state)
    assert policy.next_decision(state)["purpose"] == "weight_probe"


def test_reserved_quarter_waits_and_is_charged_once(tmp_path):
    path, state = _start(tmp_path, total_iterations=260)
    state = _quiet(path, state, 4)
    plan = policy.next_decision(state)
    assert plan["width_factor"] == .25
    policy.reserve_stage(path, plan, _binding(state, plan), request_id="quarter",
                         expected_head=state.head, now=state.now)
    held = policy.load_ledger(path, now=state.now)
    assert (held.spent, held.held, held.remaining) == (220, 40, 0)
    assert policy.next_decision(held)["kind"] == "wait"
    expired = replace(held, contract=dict(held.contract, deadline=held.now))
    assert policy.next_decision(expired)["kind"] == "cancel"


def test_recentered_width_stays_within_original_limits(tmp_path):
    path, state = _start(tmp_path)
    state = _quiet(path, state, 4)
    # A .75-wide anchor cannot take a further factor of .25 on the eighth-step grid.
    reference = dict(state.baseline, movement_width=1. / .75)
    shifted = replace(state, baseline=reference)
    assert missing_flat_width(shifted, state.stages[1:]) == ("cp_probe", .375)
    at_floor = replace(state, baseline=dict(state.baseline, movement_width=4.))
    assert missing_flat_width(at_floor, state.stages[1:]) is None
