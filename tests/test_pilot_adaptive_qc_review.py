"""Repeated hard checks stop only newly opted-in, measured sibling contrasts."""

import pytest
from test_adaptive_first_review import _desktop
from test_iterative_search_policy import _binding, _run
from test_local_residual_search import LIMITS, _contract
from test_pilot_adaptive_fit import baseline, contract, create, receipt
from test_pilot_adaptive_run import action as action
from test_pilot_correction_history import _again

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import pilot_correction_history as history

WARNING = "no_new_intersection_flags"
SUMMARY = "numerical_selection_suitable"


def _start(root, *, review=policy.REPEATED_QC_REVIEW):
    path, state = create(root, probe_profile=policy.WIDTH_PROBES, review_policy=review,
                         separate_weights=True, wall_seconds=None)
    return path, _run(path, state)  # Warm stage does not count towards the contrast.


def test_review_contract_is_explicit_and_versioned():
    old = contract(probe_profile=policy.WIDTH_PROBES)
    assert "review_policy" not in old and policy._contract(old) == old
    with pytest.raises(ValueError, match="review policy"):
        policy._contract(dict(old, review_policy="other"))
    with pytest.raises(ValueError, match="review policy"):
        contract(probe_profile=policy.HISTORY_PROBES, review_policy=policy.REPEATED_QC_REVIEW)


@pytest.mark.parametrize("review", [None, policy.REPEATED_QC_REVIEW])
def test_repeated_warning_returns_to_review_only_for_new_contracts(tmp_path, review):
    path, state = _start(tmp_path, review=review)
    state = _run(path, state)
    for purpose in ("cp_probe", "motion_probe"):
        assert policy.next_decision(state)["purpose"] == purpose
        state = _run(path, state, (4., 3., 2.), accepted=False, quality_warnings=[WARNING])
    assert state.best_feasible == state.baseline and state.spent == 220
    decision = policy.next_decision(state)
    assert policy.next_decision(policy.load_ledger(path, now=state.now)) == decision
    if review is None:
        assert decision["kind"] == "stage"
    else:
        assert decision["kind"] == "stop" and "intersections" in decision["reason"]
        assert decision["requires_review"] and not decision["anatomical_approval"]
        assert decision["reference"] == state.baseline and not policy.stagnation_evidence(state)


@pytest.mark.parametrize("case", ["progress", "distinct", "empty"])
def test_qualified_gains_or_missing_shared_failure_do_not_trigger_gate(tmp_path, case):
    path, state = _start(tmp_path)
    state = _run(path, state, (8., 7., 5.) if case == "progress" else None)
    state = _run(path, state, accepted=False, quality_warnings=[WARNING, SUMMARY])
    other = "spatial_resolution_sufficient" if case == "distinct" else WARNING
    state = _run(path, state, accepted=False, quality_warnings=[other, SUMMARY],
                 iterations=0 if case == "empty" else None)
    assert policy.repeated_qc_reason(state) is None
    if case == "progress":
        assert state.best_feasible == state.stages[1]["receipt"]


@pytest.mark.parametrize("last", ["rejected", "unchanged", "better"])
def test_local_regressions_wait_for_width_and_keep_qualified_gain(tmp_path, last):
    c = _contract(review_policy=policy.REPEATED_QC_REVIEW)
    path = tmp_path / "ledger"
    state = policy.create_ledger(path, c, baseline=dict(baseline(c), global_tails=LIMITS), now=100.)
    for purpose in ("baseline_probe", "cp_probe", "motion_probe"):
        plan = policy.next_decision(state)
        assert plan["purpose"] == purpose
        slot = policy.reserve_stage(
            path, plan, _binding(state, plan), request_id="start-" + purpose,
            expected_head=state.head, now=state.now)
        state = policy.load_ledger(path, now=state.now)
        fail = purpose != "motion_probe" or last == "rejected"
        red = dict(A=4., B=3., C=2.) if fail or last == "better" else None
        result = receipt(slot, red=red, native_accepted=True, accepted=not fail)
        result["global_tails"] = dict(LIMITS)
        if fail:
            result["global_tails"]["p95" if purpose == "cp_probe" else "p99"] += .001
        state = policy.complete_stage(path, slot["stage_id"], result, request_id="end-" + purpose,
                                      expected_head=state.head, now=state.now + 1.)
    assert state.spent == 120 and not state.held
    if last == "better":
        assert state.best_feasible == state.stages[-1]["receipt"]
        assert policy.repeated_qc_reason(state) is None
    else:
        decision = policy.next_decision(state)
        assert decision["kind"] == "stop" and "P95 or P99" in decision["reason"]
        assert state.best_feasible == state.baseline


@pytest.mark.parametrize("changed", [False, True])
def test_first_review_then_qc_stop_and_identical_retry_warning(action, monkeypatch, changed):
    action.errors[:] = [10., 10., 5., 4.]
    original = native.stage_receipt

    def measured(*args):
        result = original(*args)
        if result["red_errors"]["R0"] < 10:
            result.update(accepted=False, quality_warnings=[WARNING, SUMMARY])
        return result

    monkeypatch.setattr(native, "stage_receipt", measured)
    first = action.prepare_iterative(action.arguments)
    paused = runner.run(_desktop(action, first))
    token = runner.presentation(paused)["next_stage"]
    assert action.launches == [100] and token["purpose"] == "baseline_probe"
    last = runner.run(_desktop(action, paused, token))
    view = runner.presentation(last)
    assert view["closed"] and not view["stagnated"] and not view["next_stage"]
    assert "intersections" in view["guidance"]
    assert view["recommendation"] == action.seed and not last.visual_reviews
    assert runner.run(_desktop(action, last)) is last
    assert action.launches == [100, 40, 40, 40]
    if changed:
        action.marks[0]["radius"] = 3.
    assert history.summary(_again(action, last))["projected_repeat"] is not changed
