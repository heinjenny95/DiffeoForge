"""Local and whole-objective fits cannot trade receipts, guards, or warm starts."""

import pytest
from test_iterative_search_policy import _binding
from test_pilot_adaptive_fit import baseline, contract, receipt

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge.pilot_adaptive_native import global_tails
from diffeoforge.reference_varifold import LOCAL_PROFILE, PROFILE

LIMITS = {"p95": 0.3, "p99": 0.6}


def test_local_profile_requires_ledger_on_standalone_resume(monkeypatch):
    from diffeoforge import reference_surface_gather as surface
    from diffeoforge.config import ConfigurationError

    monkeypatch.setattr(surface, "validate_execution_profile", lambda config: LOCAL_PROFILE)
    record = dict(guided=dict(strategy=dict(regional_continuation=dict(version=1))))
    with pytest.raises(ConfigurationError, match="whole-surface"):
        surface.validate_candidate({}, record)


def _contract(**options):
    return contract(**(dict(probe_profile=policy.WIDTH_PROBES, wall_seconds=None,
                            separate_weights=True, execution_profile=LOCAL_PROFILE,
                            global_limits=LIMITS) | options))


def test_profile_requires_global_limits_and_preserves_old_contract():
    c = _contract()
    assert policy._contract(c) == c
    with pytest.raises(ValueError):
        _contract(execution_profile=PROFILE)
    old = _contract(execution_profile=PROFILE, global_limits=None)
    assert "global_limits" not in old and policy._contract(old) == old
    for wrong in [None, {}, {"p95": .01}, dict(LIMITS, p99=float("nan"))]:
        with pytest.raises(ValueError):
            _contract(global_limits=wrong)


@pytest.mark.parametrize("reason", [None, "p95", "p99"])
def test_match_local_controls_from_initial_field_and_enforce_complete_qc(tmp_path, reason):
    c = _contract()
    folder = tmp_path / "ledger"
    ref = dict(baseline(c), global_tails=LIMITS)
    state = policy.create_ledger(folder, c, baseline=ref, now=100.)
    plan = policy.next_decision(state)
    assert plan["purpose"] == "baseline_probe" and plan["round_index"] == 1
    assert plan["initialization"] == "zero_residual" and plan["iterations"] == 40
    slot = policy.reserve_stage(folder, plan, _binding(state, plan), request_id="first",
                                expected_head=state.head, now=state.now)
    state = policy.load_ledger(folder, now=state.now)
    actual = receipt(slot, red=dict(A=4., B=3., C=2.), native_accepted=True)
    with pytest.raises(ValueError, match="whole-surface"):
        policy.complete_stage(folder, slot["stage_id"], actual, request_id="missing",
                              expected_head=state.head, now=105.)
    actual["global_tails"] = dict(LIMITS)
    if reason:
        actual["global_tails"][reason] += 1.e-6
        with pytest.raises(ValueError, match="Whole-surface"):
            policy.complete_stage(folder, slot["stage_id"], actual, request_id="bad",
                                  expected_head=state.head, now=105.)
        actual.update(accepted=False, global_regression=True)
    after = policy.complete_stage(folder, slot["stage_id"], actual, request_id="good",
                                  expected_head=state.head, now=105.)
    assert after.best_feasible["field_sha256"] == (ref if reason else actual)["field_sha256"]
    assert policy.next_decision(after)["purpose"] == "cp_probe"
    assert after.remaining == 560
    assert policy.load_ledger(folder, now=106.).best_feasible == after.best_feasible


def test_global_guard_reads_both_samples_independently():
    measurements = [{"p95": .3, "p99": .55}, {"p95": .2, "p99": .6}]
    assert global_tails({"repeats": measurements}) == LIMITS
    for incomplete in [[], measurements[:1], [LIMITS, {}], [dict(LIMITS, p99=-1), LIMITS]]:
        with pytest.raises(ValueError):
            global_tails({"repeats": incomplete})
