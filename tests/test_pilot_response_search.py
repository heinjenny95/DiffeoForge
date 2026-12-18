"""Exercise v5 through the persistent policy, independent of the deployed engine."""

from copy import deepcopy

import pytest
from test_guided_suitable_dialog import panel as panel
from test_iterative_search_policy import _initial, _run
from test_pilot_adaptive_fit import create

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge.pilot_adaptive_native import _red_errors
from diffeoforge.pilot_area_diagnosis import report
from diffeoforge.pilot_response_search import coordinate


def action(path, separate=True):
    return create(path, probe_profile=policy.RESPONSE_PROBES, wall_seconds=None,
                  separate_weights=separate)


def test_two_different_local_wins_lead_to_an_untried_combination(tmp_path):
    path, state = action(tmp_path)
    for result in [(9, 7, 6), (7, 6, 6), (8, 5, 6), (8, 5, 5)]:
        state = _run(path, state, result)
    plan = policy.next_decision(state)
    assert plan["basis_arm"] == "baseline_probe" and plan["width_factor"] == .5
    assert "A and C" in plan["reason"]
    assert plan["seed"] == state.stages[0]["receipt"]
    assert plan["initialization"] == "zero_residual"
    assert policy.next_decision(policy.load_ledger(path, now=state.now)) == plan
    state = _run(path, state, (3, 3, 2))
    assert state.best_feasible == state.stages[-1]["receipt"]
    assert state.spent == 260 and not state.held
    assert all(n["status"] == "Improved" for n in report(state))
    assert "Movement width" in report(state)[2]["text"]


def test_adapts_to_one_plateau_and_preserves_a_protected_mark(tmp_path):
    path, state = action(tmp_path)
    state = _initial(path, state)
    a, b, c = report(state)
    assert a["status"] == b["status"] == "Improved"
    assert c["status"] == "Little change" and "3 checked settings" in c["text"]
    plan = policy.next_decision(state)
    assert plan["red_weights"] == dict(A=1, B=1, C=2)
    assert "on C" in plan["reason"]
    before = state.best_feasible
    state = _run(path, state, (3, 3, 2), green=.5)
    assert state.best_feasible == before
    assert "protected area G" in report(state)[2]["text"]
    retry = policy.next_decision(state)
    assert retry["red_weights"] == dict(A=1, B=1, C=.5)
    assert retry["seed"] == plan["seed"] and "failed checks" in retry["reason"]
    state = _run(path, state, (1, 1, .9))
    assert all(n["status"] == "Target met" for n in report(state))
    stop = policy.next_decision(state)
    assert stop["kind"] == "stop" and not stop["anatomical_approval"]


@pytest.mark.parametrize("separate", [True, False])
def test_flat_search_stops_early_on_distinct_valid_trials(tmp_path, separate):
    path, state = action(tmp_path, separate)
    for _ in range(12):
        if policy.next_decision(state)["kind"] == "stop":
            break
        state = _run(path, state)
    assert policy.next_decision(state)["reason"] == policy.STAGNATION
    comparisons = 7 if separate else 6
    assert state.spent == 100 + 40 * comparisons
    assert len({coordinate(p) for p in state.stages[1:]}) == comparisons
    for key in "ABC":
        assert any(p["plan"]["red_weights"][key] != 1 for p in state.stages)
    if not separate:
        assert all(len(set(s["plan"]["red_weights"].values())) == 1 for s in state.stages)
    for field in ({"native_accepted": False}, {"iterations": 0}, {"outside_error": .5},
                  {"red_errors": dict(A=12, B=8, C=6)}):
        altered = deepcopy(state)
        altered.stages[-1]["receipt"].update(field)
        assert not policy.stagnation_evidence(altered)


def test_measurement_preserves_maxima_by_direction_and_validates_replay(tmp_path):
    rows = [dict(region=i, repeats=[dict(original_to_fit_p95=2., fit_to_original_p95=3.),
                                    dict(original_to_fit_p95=4., fit_to_original_p95=1.)])
            for i in range(3)]
    pair = {}
    red = _red_errors(rows, dict(A=0, B=1, C=2), pair)
    assert red == dict(A=4, B=4, C=4)
    assert pair["A"] == dict(original_to_fit_p95=4., fit_to_original_p95=3.)
    path, state = action(tmp_path)
    stage = _run(path, state, (4, 4, 4)).stages[-1]
    result = dict(stage["receipt"], red_directions=pair)
    assert policy._receipt(result, state.contract, stage=stage)["red_directions"] == pair
    for bad in ({"A": pair["A"]}, dict(pair, C={}), dict(pair, C=dict(
            original_to_fit_p95=5., fit_to_original_p95=4.))):
        with pytest.raises(ValueError):
            policy._receipt(dict(result, red_directions=bad), state.contract, stage=stage)
    del rows[0]["repeats"][1]["fit_to_original_p95"]
    with pytest.raises(ValueError):
        _red_errors(rows, dict(A=0), {})


def test_failed_checks_are_not_plateau_evidence(tmp_path):
    path, state = action(tmp_path)
    state = _run(path, state)
    for _ in range(3):
        state = _run(path, state, (7, 6, 4), accepted=False,
                     quality_warnings=["no_new_intersection_flags"])
    end = policy.next_decision(state)
    assert end["kind"] == "stop" and "safe comparison" in end["reason"]
    assert not policy.stagnation_evidence(state)
    assert all("intersection" in n["text"] for n in report(state))
    assert state.best_feasible == state.baseline


def test_reopened_panel_keeps_reasons_in_disclosure_and_waits_for_review(panel):
    from PySide6.QtWidgets import QLabel
    from test_adaptive_desktop_flow import bounded
    from test_iterative_pilot_ui import _step

    from diffeoforge.desktop.info_disclosure import InfoDisclosure

    panel.candidate.status = "pending"
    panel.candidate.metrics = None
    panel.snapshot.visual_reviews.clear()
    rows = [dict(area="C", status="Little change", text="C · P95 8 → 8")]
    panel.guidance.update(bounded_adaptive=bounded() | _step(area_diagnosis=rows),
                          feedback={}, proposals={})
    panel.render()
    summary = panel.window.findChild(QLabel, "adaptiveAreaSummary")
    detail = panel.window.findChild(QLabel, "adaptiveAreaDetails")
    assert summary.text() == "Retained fit · C · little change" and not detail.isVisible()
    next(w for w in panel.window.findChildren(InfoDisclosure)
         if w.title == "Correction details").toggle_button.click()
    assert detail.isVisible() and "P95" in detail.text()
    assert not panel.invoked and not panel.snapshot.visual_reviews


def test_a_failed_continuation_can_explain_a_later_tradeoff(tmp_path):
    path, state = action(tmp_path)
    for result in [(9, 7, 5), (8, 6, 4), (7, 5, 3), (6, 4, 2.8),
                   (5, 3, 2.6), (4, 2, 2.4), (3, 1.8, 2.2)]:
        state = _run(path, state, result)
    assert policy.next_decision(state)["purpose"] == "continue"
    before = state.best_feasible
    state = _run(path, state, (2, 1.5, 1.8), outside=.5)
    assert state.best_feasible == before
    assert all("a protection check failed" in note["text"] for note in report(state))


def test_v4_can_describe_stalled_mark_without_changing_original_decision(tmp_path):
    path, state = create(tmp_path, probe_profile=policy.ITERATIVE_PROBES, wall_seconds=None,
                         separate_weights=True)
    state = _initial(path, state)
    original = deepcopy(policy.next_decision(state))
    assert original["purpose"] == "radius_probe"
    assert report(state)[-1]["status"] == "Little change"
    assert all("Original to fit" not in row["text"] for row in report(state))
    assert policy.next_decision(state) == original


def test_direction_advice_uses_retained_evidence_and_no_report_while_unresolved(tmp_path):
    from dataclasses import replace

    from diffeoforge.pilot_adaptive_run import _red_baseline

    path, state = action(tmp_path)
    state = _run(path, state, (8, 7, 5))
    feedback = dict(regions=[{}, {"purpose": "fixed"}], baseline=[
        dict(region={}, repeats=[dict(original_to_fit_p95=8, fit_to_original_p95=.5),
                                 dict(original_to_fit_p95=7, fit_to_original_p95=.75)])])
    pairs = {}
    assert _red_baseline(feedback, pairs) == {"R0": 8}
    assert pairs["R0"]["fit_to_original_p95"] == .75
    state.best_feasible["red_directions"] = dict(
        A=pairs["R0"], B=dict(original_to_fit_p95=.25, fit_to_original_p95=7.))
    a, b, c = report(state)
    assert "missed projection" in a["text"] and "extends beyond" in b["text"]
    assert "Original to fit" not in c["text"]
    before = deepcopy(policy.next_decision(state))
    left, right, _ = report(state, joint=True)
    assert "Patch P95" in left["text"] and "part of the mark" in left["text"]
    assert "full surfaces match" in right["text"] and "patch boundary" in right["text"]
    assert "Patch P95" not in a["text"] and "Patch P95" not in b["text"]
    assert policy.next_decision(state) == before
    assert report(replace(state, held=40)) == []
    assert report(replace(state, stages=(*state.stages, {"status": "aborted"}))) == []
