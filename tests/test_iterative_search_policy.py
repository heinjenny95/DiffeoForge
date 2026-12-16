"""Exercise the actual adaptive journal with deterministic synthetic measurements."""

from copy import deepcopy

import pytest
from test_pilot_adaptive_fit import binding, create, finish

from diffeoforge import pilot_adaptive_fit as policy


def _action(folder, separate=True, **kwargs):
    return create(folder, probe_profile=policy.ITERATIVE_PROBES, wall_seconds=None,
                  separate_weights=separate, **kwargs)


def _binding(state, plan):
    b = binding(state, plan)
    b.update(red_weight=1., red_weights=plan["red_weights"])
    if plan["purpose"] in policy.EXTRA_PROBES:
        arm = next(s["binding"] for s in state.stages
                   if s["plan"]["round_index"] == plan["round_index"]
                   and s["plan"]["purpose"] == plan["basis_arm"])
        b.update(basis_sha256=arm["basis_sha256"], parent_basis_sha256=arm["basis_sha256"],
                 control_count=arm["control_count"],
                 movement_width=plan["seed"]["movement_width"] * plan["width_factor"])
    return b


def _run(path, state, errors=None, **options):
    plan = policy.next_decision(state)
    assert plan["kind"] == "stage"
    slot = policy.reserve_stage(
        path, plan, _binding(state, plan), request_id="start-" + plan["stage_id"],
        expected_head=state.head, now=state.now)
    keys = sorted(state.contract["red_tolerances"])
    red = dict(zip(keys, errors, strict=True)) if errors else None
    return finish(path, policy.load_ledger(path, now=state.now), slot, red=red,
                  native_accepted=True, **options)


def _initial(path, state):
    for errors in [(9, 7, 5), (8, 6, 5), (7, 5, 5), (6, 4, 5)]:
        state = _run(path, state, errors)
    return state


def test_bracket_overshoot_then_weight_only_the_stalled_mark(tmp_path):
    path, state = _action(tmp_path)
    state = _initial(path, state)
    plan = policy.next_decision(state)
    assert plan["width_factor"] == .25 and plan["basis_arm"] == "cp_probe"
    state = _run(path, state, (7, 6, 5))
    assert policy.next_decision(state)["width_factor"] == .375
    state = _run(path, state, (5, 4, 5))
    plan = policy.next_decision(state)
    assert plan["purpose"] == "weight_probe"
    assert plan["red_weights"] == dict(A=1, B=1, C=2)
    assert plan["width_factor"] == .375
    assert state.stages[0]["receipt"] == plan["seed"]
    # A dramatic change at the expense of protected material must be discarded.
    state = _run(path, state, (1.1, 1.1, 1.1), green=.5)
    plan = policy.next_decision(state)
    assert plan["red_weights"] == dict(A=1, B=1, C=.5)
    assert "discarded" in plan["reason"]
    assert state.best_feasible == state.stages[-2]["receipt"]


@pytest.mark.parametrize("rejected", [True, False])
def test_new_round_uses_retained_basis_and_weights_after_stall_or_failed_qc(tmp_path, rejected):
    path, state = _action(tmp_path)
    state = _initial(path, state)
    state = _run(path, state, (5, 4, 5))
    state = _run(path, state, (3, 3, 3))
    assert policy.next_decision(state)["red_weights"] == dict(A=2, B=1, C=2)
    state = _run(path, state, (3.2, 3, 3))
    retained = deepcopy(state.best_feasible)
    assert retained["red_weights"] == dict(A=1, B=1, C=2)
    assert policy.next_decision(state)["purpose"] == "continue"
    if rejected:
        state = _run(path, state, (1, 1, 1), accepted=False,
                     quality_warnings=["explicit_fixed_preserved"])
    else:
        state = _run(path, state, (3, 3, 3))
    assert state.best_feasible == retained
    plan = policy.next_decision(policy.load_ledger(path, now=10**8))
    assert plan["purpose"] == "baseline_probe" and plan["round_index"] == 2
    assert plan["seed"] == retained and plan["red_weights"] == retained["red_weights"]
    state = _run(path, state, (2.9, 2.9, 3))
    plan = policy.next_decision(state)
    assert plan["purpose"] == "radius_probe" and plan["basis_arm"] == "baseline_probe"
    assert plan["width_factor"] > 1  # already at the lower absolute bound
    state = _run(path, state, (2, 2, 3))
    assert policy.next_decision(state)["red_weights"] == dict(A=1, B=1, C=4)
    state = _run(path, state, (1, 1, .9))
    stop = policy.next_decision(state)
    assert stop["kind"] == "stop" and "targets" in stop["reason"]
    assert not stop["anatomical_approval"]
    assert state.spent == 520 and state.remaining == 80 and not state.held


def test_no_repeat_on_flat_response_and_no_false_plateau_on_tradeoff(tmp_path):
    path, state = _action(tmp_path)
    for _ in range(20):
        if policy.next_decision(state)["kind"] == "stop":
            break
        state = _run(path, state)
    unique = set()
    for trial in state.stages[1:]:
        b = trial["binding"]
        key = b["basis_sha256"], b["movement_width"], tuple(sorted(b["red_weights"].items()))
        assert key not in unique
        unique.add(key)
    assert len(unique) > 6 and state.remaining > 0
    assert policy.next_decision(state)["reason"] == policy.STAGNATION
    assert state.best_feasible == state.baseline
    altered = deepcopy(state)
    altered.stages[-1]["receipt"]["red_errors"]["A"] = 20.
    assert not policy.stagnation_evidence(altered)


def test_combined_attachment_only_changes_all_terms_together_and_respects_budget(tmp_path):
    path, state = _action(tmp_path, separate=False)
    state = _initial(path, state)
    state = _run(path, state, (6, 4, 4))
    assert set(policy.next_decision(state)["red_weights"].values()) == {2}
    state = _run(path, state, (4, 3, 3))
    assert set(policy.next_decision(state)["red_weights"].values()) == {4}
    state = _run(path, state, (3, 3, 3))
    while state.remaining:
        plan = policy.next_decision(state)
        assert plan["purpose"] == "continue"
        assert set(plan["red_weights"].values()) == {4}
        state = _run(path, state, [v*.9 for v in state.best_feasible["red_errors"].values()])
    assert state.spent == 600 and policy.next_decision(state)["reason"] == policy.BUDGET_EXHAUSTED
    assert state.stages[-1]["plan"]["iterations"] == 20
    assert policy.extension_progress(state)


@pytest.mark.parametrize("bad", [{"A": True, "B": 1, "C": 1}, {"A": 1}, {"A": 1, "B": 1, "C": 2},
                                 {"A": 1, "B": 1, "C": 8}])
def test_cannot_substitute_weights_at_seal_or_completion(tmp_path, bad):
    path, state = _action(tmp_path)
    plan = policy.next_decision(state)
    b = _binding(state, plan)
    def reserve(plan, b):
        return policy.reserve_stage(path, plan, b, request_id="reserve-one",
                                    expected_head=state.head, now=state.now)
    with pytest.raises(ValueError):
        reserve(dict(plan, red_weights=bad), b)
    with pytest.raises(ValueError):
        reserve(plan, dict(b, red_weights=bad))
    assert policy.load_ledger(path, now=state.now).head == state.head
    slot = reserve(plan, b)
    active = policy.load_ledger(path, now=state.now)
    slot["binding"]["red_weights"] = bad
    with pytest.raises(ValueError):
        finish(path, active, slot, native_accepted=True)
    assert policy.load_ledger(path, now=state.now).held == 100


def test_try_weight_and_density_together_after_neither_alone_helps(tmp_path):
    path, state = _action(tmp_path)
    for _ in range(5):
        state = _run(path, state)
    a = state.stages[-1]["plan"]
    b = policy.next_decision(state)
    assert a["purpose"] == "weight_probe" and a["basis_arm"] == "baseline_probe"
    assert b["basis_arm"] == "cp_probe" and b["red_weights"] == a["red_weights"]
    assert a["seed"] == b["seed"] == state.baseline
    state = _run(path, state, (4, 3, 2))
    assert policy.next_decision(state)["purpose"] == "continue"
    assert state.best_feasible == state.stages[-1]["receipt"]


def test_recenter_when_progress_is_uneven_but_keep_the_original_budget(tmp_path):
    path, state = _action(tmp_path)
    state = _initial(path, state)
    state = _run(path, state, (5, 3, 5))
    winner = state.best_feasible
    for _ in range(2):
        state = _run(path, state, (4, 3, 5.2))
    new = policy.next_decision(state)
    assert new["purpose"] == "baseline_probe" and new["round_index"] == 2
    assert new["seed"] == winner and state.remaining == 260
    assert state.stages[-1]["receipt"] != winner


def test_legacy_and_combined_marks_cannot_claim_independent_weights(tmp_path):
    with pytest.raises(ValueError, match="Independent"):
        create(tmp_path, probe_profile=policy.SEARCH_PROBES, separate_weights=True)
    _, state = _action(tmp_path, separate=False)
    with pytest.raises(ValueError, match="Invalid red weights"):
        policy.validate_weights(dict(A=2, B=1, C=2), state.contract)


def test_targets_on_the_last_allowed_step_require_review_without_extension(tmp_path):
    path, state = _action(tmp_path, total_iterations=100)
    state = _run(path, state, (1, .9, .8))
    end = policy.next_decision(state)
    assert state.remaining == 0 and "targets" in end["reason"]
    assert end["requires_review"] and not end["anatomical_approval"]
    assert not policy.extension_progress(state)
