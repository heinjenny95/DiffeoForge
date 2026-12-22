"""Reopening a refined Float64 fit keeps its declared frame and review gates."""

import copy

import pytest
from test_adaptive_first_review import _desktop
from test_adaptive_presentation import files
from test_guided_adaptive_search import model
from test_pilot_adaptive_run import action as action
from test_regional_mark_scope import context

from diffeoforge import guided_search, regional_material_frame, regional_pilot
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge.reference_surface_gather import DOUBLE_GATHER


@pytest.mark.parametrize("request_name", ["goal:detail", "goal:density", "goal:weight"])
def test_plain_adjustment_does_not_offer_incompatible_float64_field(monkeypatch, request_name):
    snapshot, data, ref = model(monkeypatch)
    parent = data["references"][ref["directory"]]
    parent.attachment_comparison["guided"] = dict(strategy=dict(
        adaptive_fit=dict(contract=dict(probe_profile=policy.WIDTH_PROBES))))
    proposal = guided_search.propose(snapshot, "fit", request_name, data)
    assert not proposal["available"]
    assert "higher-precision" in proposal["blocked_reason"]


def test_paused_search_names_the_numerical_seed_and_keeps_its_budget(action, monkeypatch):
    action.base.attachment_comparison["guided"] = dict(screen_trials_spent=4)
    action.arguments["spent"] = 4
    receipt = native.stage_receipt
    monkeypatch.setattr(native, "stage_receipt", lambda *a, **k: dict(
        receipt(*a, **k), accepted=False, quality_warnings=["spatial_resolution_sufficient"]))
    first = action.prepare_iterative(action.arguments)
    adaptive.run(_desktop(action, first))
    first.visual_reviews[first.candidates[0].candidate_id] = False
    before = files(first.study_directory.parent)
    paused = adaptive.paused_search_reason(first, action.marks)
    assert "Continue adaptive search" in paused and "Test 4" in paused
    assert "500 iterations remaining" in paused
    changed = copy.deepcopy(action.marks)
    changed[0]["radius"] *= 2
    assert not adaptive.paused_search_reason(first, changed)
    first.visual_reviews[first.candidates[0].candidate_id] = True
    assert not adaptive.paused_search_reason(first, action.marks)
    assert files(first.study_directory.parent) == before
    assert action.launches == [100]


@pytest.mark.parametrize("case", ["changed", "paused", "unmeasured", "matched"])
def test_refined_guarded_proposal_has_no_plain_trial_fallback(monkeypatch, case):
    snapshot, data, _ = context(monkeypatch)
    selected = data["references"][data["anchor"]["directory"]]
    contract = dict(probe_profile=policy.WIDTH_PROBES)
    if case == "matched":
        contract["global_limits"] = {"p95": 1.0, "p99": 2.0}
    selected.attachment_comparison = dict(guided=dict(
        strategy=dict(adaptive_fit=dict(contract=contract))))
    monkeypatch.setattr(native, "eligible_seed", lambda *_: True)
    monkeypatch.setattr(regional_material_frame, "warm_start_requires_residual", lambda *_: True)
    monkeypatch.setattr(adaptive, "paused_search_reason",
                        lambda *_: "Continue adaptive search" if case == "paused" else "")
    measured = case != "unmeasured"
    data["response_baseline"] = dict(baseline=[dict(
        region=data["regions"][0], reverse_selected_faces=5 if measured else 0,
        repeats=[dict(original_to_fit_p95=1.0, fit_to_original_p95=0.5 if measured else None,
                      reverse_count=5 if measured else 0)])])
    proposal = regional_pilot.proposal(snapshot, "x", data, symptom="detail")
    assert proposal["available"] is proposal["bounded_fit_available"] is (case == "changed")
    if case == "changed":
        assert proposal["initialization"] == "residual"
        assert proposal["regional_recipe"]["residual"]
        assert "40 iterations" in proposal["bounded_fit_note"]
    elif case == "paused":
        assert proposal["resume_adaptive"]
    elif case == "unmeasured":
        assert "no surface samples" in proposal["blocked_reason"]
    else:
        assert "original individual fit" in proposal["blocked_reason"]


def test_explicit_refined_successor_preserves_guarded_seed_and_zero_residual(action, monkeypatch):
    first = action.prepare_iterative(action.arguments)
    adaptive.run(_desktop(action, first))
    # A new area explicitly selects the saved warm fit. Keep the existing ledger intact.
    field = action.field(first, first.candidates[0].candidate_id)
    field["config"].update(runtime=dict(precision="float64"),
                           project=dict(parameter_provenance=dict(surface_gather=DOUBLE_GATHER)))
    args = copy.deepcopy(action.arguments)
    args.update(previous=first, source=action.base)
    args["feedback"].update(field["reference"])
    args["strategy"].update(baseline=field["reference"])
    monkeypatch.setattr(regional_material_frame, "warm_start_requires_residual", lambda *_: True)
    monkeypatch.setattr(native, "inspect_start", lambda *_: field)
    with pytest.raises(ValueError, match="Continue adaptive search"):
        action.prepare_iterative(args)
    assert not adaptive._has_successor(first.study_directory)
    args["feedback"]["regions"][0]["radius"] *= 2
    # Isolated fixture receipt expects the new marks and checks their full identity.
    action.marks[0]["radius"] *= 2
    field["config"]["runtime"]["precision"] = "float32"
    with pytest.raises(ValueError, match="Reopen pilot guidance"):
        action.prepare_iterative(args)
    assert not adaptive._has_successor(first.study_directory)
    field["config"]["runtime"]["precision"] = "float64"
    original = adaptive.marker(first.attachment_comparison)
    before = policy.load_ledger(original["ledger"])
    child = action.prepare_iterative(args)
    mark = adaptive.marker(child.attachment_comparison)
    assert mark["contract"]["residual_start"] is True
    assert mark["plan"]["initialization"] == "zero_residual"
    assert mark["plan"]["iterations"] == 40
    assert mark["plan"]["seed"]["field_sha256"] == field["field_sha256"]
    assert mark["basis_source"]["basis_sha256"] == field["basis_sha256"]
    assert mark["ledger"] != original["ledger"]
    assert policy.load_ledger(original["ledger"]).head == before.head
    assert action.launches == [100]
