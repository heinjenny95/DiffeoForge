"""Exercise adaptive history through real ledgers with synthetic optimizer receipts."""

from copy import deepcopy
from dataclasses import replace

import pytest
from test_iterative_search_policy import _binding, _initial, _run
from test_pilot_adaptive_fit import baseline, contract, create, h

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge.pilot_search_history import follow_history


def _action(folder, *, separate=True, profile=policy.HISTORY_PROBES):
    folder.mkdir(exist_ok=True)
    return create(folder, probe_profile=profile, wall_seconds=None, separate_weights=separate)


def _second_round(folder, *, separate=True):
    path, state = _action(folder, separate=separate)
    state = _initial(path, state)
    for result in [(6, 4, 3), (6.5, 4, 3), (6, 4, 3), (6, 4, 3)]:
        state = _run(path, state, result)
    assert state.stages[-1]["plan"]["purpose"] == "baseline_probe"
    assert state.stages[-1]["plan"]["round_index"] == 2
    return path, state


@pytest.mark.parametrize("new_profile", policy.HISTORY_PROFILES)
def test_reverses_detrimental_weight_but_preserves_the_original_profile(tmp_path, new_profile):
    plans = []
    for profile in (policy.RESPONSE_PROBES, new_profile):
        path, state = _action(tmp_path / profile, profile=profile)
        state = _run(path, _initial(path, state), (6, 4, 6))
        plan = policy.next_decision(state)
        assert plan == policy.next_decision(policy.load_ledger(path, now=state.now))
        assert not plan["anatomical_approval"]
        assert plan["seed"] == state.stages[1]["plan"]["seed"]
        plans.append(plan)
    legacy, new = plans
    assert legacy["purpose"] == "radius_probe" and legacy["width_factor"] == .75
    assert new["purpose"] == "refine_probe" and new["width_factor"] == .5
    assert new["red_weights"] == dict(A=1., B=1., C=.5)
    assert "worsened C" in new["reason"]


def test_weight_reversal_leaves_room_for_first_width_on_dense_basis(tmp_path):
    c = contract(probe_profile=policy.HISTORY_PROBES, wall_seconds=None, separate_weights=False)
    path = tmp_path / "action"
    seed = dict(baseline(c), control_count=1950)
    state = policy.create_ledger(path, c, baseline=seed, now=100.)
    for errors in [(8.4, 7.7, 4.5), (7.9, 7.6, 4.1), (8.1, 7.7, 4.3)]:
        state = _run(path, state, errors)
    assert [s["plan"]["purpose"] for s in state.stages] == [
        "warm", "baseline_probe", "weight_probe"]
    plan = policy.next_decision(state)
    assert plan["purpose"] == "radius_probe" and plan["width_factor"] < 1.
    assert plan["red_weights"] == dict(A=1., B=1., C=1.)
    assert plan["seed"] == state.stages[1]["plan"]["seed"]
    assert policy.next_decision(policy.load_ledger(path, now=state.now)) == plan
    after = _run(path, state, (7.2, 7.55, 3.8))
    assert after.best_feasible == after.stages[-1]["receipt"]


def test_no_reverse_on_tradeoff_or_unequal_effort(tmp_path):
    for i, (values, params) in enumerate((
        ((5, 4, 6), {}), ((6, 4, 6), dict(iterations=12)), ((6, 4, 6), dict(green=.2)),
    )):
        path, state = _action(tmp_path / str(i))
        state = _run(path, _initial(path, state), values, **params)
        assert "opposite direction" not in policy.next_decision(state)["reason"]


def test_redirects_a_known_loss_after_recentring_and_rechecks_protection(tmp_path):
    path, state = _second_round(tmp_path)
    plan = policy.next_decision(state)
    assert "round 1" in plan["reason"]
    assert plan["purpose"] == "weight_probe"
    assert plan["red_weights"] == dict(A=.5, B=1., C=2.)
    assert plan["initialization"] == "zero_residual"
    assert plan["seed"] == state.stages[-1]["plan"]["seed"] == state.best_feasible
    assert plan["seed"] != state.stages[1]["plan"]["seed"]
    assert plan["width_factor"] == 1 and plan["basis_arm"] == "baseline_probe"
    assert policy.next_decision(policy.load_ledger(path, now=state.now)) == plan
    after = _run(path, state, (1, 1, 1), green=.5)
    assert after.best_feasible == state.best_feasible
    assert after.spent == state.spent + 40 and after.held == 0
    assert not policy.next_decision(after)["anatomical_approval"]


def test_joint_weight_with_opposing_directions_cannot_steer_the_next_round(tmp_path):
    _, state = _second_round(tmp_path, separate=False)
    plan = policy.next_decision(state)
    assert "opposite change" not in plan["reason"]
    assert len(set(plan["red_weights"].values())) == 1


def test_retests_movement_width_on_the_new_anchor(tmp_path):
    path, state = _action(tmp_path)
    for values in [(9, 7, 5), (8, 6, 5), (6, 4, 3), (7, 4, 3)] + [(6, 4, 3)] * 3 + [(5, 3, 2)]:
        state = _run(path, state, values)
    plan = policy.next_decision(state)
    assert "round 1" in plan["reason"] and "movement width" in plan["reason"]
    assert plan["round_index"] == 2 and plan["width_factor"] == 1.25
    assert plan["seed"]["movement_width"] == 1.
    assert plan["red_weights"] == plan["seed"]["red_weights"]
    again = _run(path, state, (.9, .8, .7))
    assert again.best_feasible["movement_width"] == 1.25
    assert policy.next_decision(again)["kind"] == "stop"


@pytest.mark.parametrize("change", ["basis", "width", "extra_weight", "count", "cap",
                                     "failed", "different_seed", "conflict", "unsafe_next"])
def test_noncomparable_or_conflicting_history_cannot_drive_a_retest(tmp_path, change):
    _, state = _second_round(tmp_path)
    center = state.stages[-1]
    row = state.stages[5]
    proposed = (row["receipt"]["basis_sha256"], row["receipt"]["movement_width"],
                tuple(sorted(row["receipt"]["red_weights"].items())))
    assert follow_history(state, center, ["A"], proposed)
    if change == "basis":
        row["receipt"]["basis_sha256"] = h("other grid")
    elif change == "width":
        row["receipt"]["movement_width"] = .9
    elif change == "extra_weight":
        row["receipt"]["red_weights"]["B"] = 2.
    elif change == "count":
        row["receipt"]["iterations"] -= 1
    elif change == "cap":
        row["plan"]["iterations"] += 1
    elif change == "failed":
        row["receipt"]["quality_warnings"] = ["shape_preserved"]
    elif change == "different_seed":
        row["plan"]["seed"]["field_sha256"] = h("different start")
    else:
        extra = deepcopy(state.stages[4])
        extra["receipt"]["red_weights"]["A"] = .5
        extra["receipt"]["red_errors"]["A"] = 7.
        if change == "unsafe_next":
            extra["receipt"]["green_errors"]["G"] = .2
        state = replace(state, stages=(*state.stages[:-1], extra, center))
    assert not follow_history(state, center, ["A"], proposed)


def test_retry_cannot_replace_number_with_bool_and_replay_stays_detached(tmp_path):
    path, state = _action(tmp_path)
    plan = policy.next_decision(state)
    bound = _binding(state, plan)
    request = dict(request_id="first", expected_head=state.head, now=state.now)
    original = policy.reserve_stage(path, plan, bound, **request)
    assert original == policy.reserve_stage(path, plan, bound, **request)
    bound["red_weights"]["C"] = True
    with pytest.raises(policy.StaleLedger):
        policy.reserve_stage(path, plan, bound, **request)
    replayed = policy.load_ledger(path, now=state.now)
    replayed.stages[0]["plan"]["seed"]["red_errors"]["C"] = 0.
    replayed.best_feasible["red_errors"]["C"] = 1.
    assert replayed.baseline["red_errors"]["C"] == 6.
    assert policy.load_ledger(path, now=state.now).stages[0] == original
