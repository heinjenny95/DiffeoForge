"""Opt-in bounded native-stage policy and durable effort ledger.

This module neither fits nor verifies native coefficients. Its caller must supply
independently verified accepted-field/ROI receipts and enforce each sealed child
stage's native cap and wall deadline. No receipt creates human inspection,
anatomical approval, a user preference, or a claim of a unique failure cause.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

VERSION = "bounded-adaptive-fit-v1"
WIDE_PROBES = "wide-local-v1"
STABLE_PROBES = "stable-local-v2"
SEARCH_PROBES = "local-search-v3"
ITERATIVE_PROBES = "iterative-local-v4"
RESPONSE_PROBES = "response-local-v5"
HISTORY_PROBES = "history-local-v6"
WIDTH_PROBES = "width-local-v7"
REPEATED_QC_REVIEW = "repeated-qc-v1"
HISTORY_PROFILES = (HISTORY_PROBES, WIDTH_PROBES)
RESPONSE_PROFILES = (RESPONSE_PROBES, *HISTORY_PROFILES)
ITERATIVE_PROFILES = (ITERATIVE_PROBES, *RESPONSE_PROFILES)
EXTRA_PROBES = ("radius_probe", "weight_probe", "refine_probe")
SEARCH_WIDTHS = (0.25, 0.5, 0.75, 1.0, 1.25)
ITERATIVE_WIDTHS = tuple(i / 8 for i in range(2, 11))
SEARCH_WEIGHTS = (0.5, 1.0, 2.0, 4.0)
STAGNATION = "Limited further improvement in the marked areas."
MAX_ITERATIONS = 600
EXTENSION_ITERATIONS = 300
BUDGET_EXHAUSTED = "The cumulative iteration allowance ended, including discarded comparisons."
_MAX_EVENTS = 256
_LIMIT = 2 * 1024 * 1024
_PROBES = ("baseline_probe", "cp_probe", "motion_probe")
HARD_QUALITY_FLAGS = (
    "transition_preserved",
    "outside_preserved",
    "shape_preserved",
    "no_new_intersection_flags",
    "temporal_grid_stable",
    "spatial_resolution_sufficient",
    "explicit_fixed_preserved",
    "numerical_selection_suitable",
)


def wide_probes(contract):
    """Local profiles share the initial wide basis and half-width contrast."""
    return contract.get("probe_profile") in (WIDE_PROBES, STABLE_PROBES) or search_enabled(contract)


def search_enabled(contract):
    return contract.get("probe_profile") in (SEARCH_PROBES, *ITERATIVE_PROFILES)


def iterative_search(contract):
    return contract.get("probe_profile") in ITERATIVE_PROFILES


def validate_weights(weights, contract):
    """Absolute per-mark multipliers. Combined objectives cannot separate their terms."""
    checked = _rois(weights, "red weights", positive=True)
    if (set(checked) != set(contract["red_tolerances"])
            or any(w not in SEARCH_WEIGHTS for w in checked.values())
            or (not contract["separate_weights"] and len(set(checked.values())) != 1)):
        raise ValueError("Invalid red weights for the selected adaptive objective")
    return checked


class StaleLedger(ValueError):
    """Reload the current action; no additional stage was authorized."""


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _hash(value, name):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Invalid adaptive-fit hash: " + name)
    return value


def _number(value, name, *, positive=False):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or value < 0
        or positive
        and value <= 0
    ):
        raise ValueError("Invalid adaptive-fit nonnegative scalar: " + name)
    return float(value)


def _integer(value, name, minimum=0, maximum=MAX_ITERATIONS):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid adaptive-fit bounded integer: " + name)
    return value


def _rois(values, name, *, empty=False, positive=False):
    if (
        not isinstance(values, dict)
        or not empty
        and not values
        or len(values) > 64
        or any(
            not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key)
            for key in values
        )
    ):
        raise ValueError("Invalid adaptive-fit ROI identities: " + name)
    return {
        key: _number(value, name + ":" + key, positive=positive)
        for key, value in sorted(values.items())
    }


def create_contract(
    *,
    action_id,
    seed_sha256,
    objective_sha256,
    marks_sha256,
    evaluation_sha256,
    red_tolerances,
    green_limits,
    outside_limit,
    wall_seconds,
    total_iterations=600,
    now=None,
    warm_iterations=100,
    probe_iterations=40,
    minimum_improvement=0.02,
    extension_of=None,
    residual_start=False,
    probe_profile=None,
    separate_weights=False,
    execution_profile=None,
    global_limits=None,
    review_policy=None,
):
    """Declare a NEW action, not a replacement contract for a prepared/running fit.

    Objective identity binds the reference recipe. Each child also binds its
    basis, movement width and any explicit red objective multipliers.
    Evaluation identity binds the unchanged scalar measurement protocol.
    The sample profile is a bounded experiment, not a fit-quality guarantee.
    """
    if not isinstance(action_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", action_id):
        raise ValueError("An adaptive action needs an explicit stable identity")
    created = _number(time.time() if now is None else now, "created_at")
    wall = (None if wall_seconds is None and probe_profile in (SEARCH_PROBES, *ITERATIVE_PROFILES)
            else _number(wall_seconds, "wall_seconds", positive=True))
    improvement = _number(minimum_improvement, "minimum_improvement")
    if improvement >= 1:
        raise ValueError("The declared improvement fraction must be smaller than one")
    if wall is not None and not math.isfinite(created + wall):
        raise ValueError("The adaptive deadline exceeds the finite clock range")
    contract = dict(
        version=VERSION,
        opt_in=True,
        action_id=action_id,
        seed_sha256=_hash(seed_sha256, "seed"),
        objective_sha256=_hash(objective_sha256, "objective"),
        marks_sha256=_hash(marks_sha256, "marks"),
        evaluation_sha256=_hash(evaluation_sha256, "evaluation"),
        red_tolerances=_rois(red_tolerances, "red", positive=True),
        green_limits=_rois(green_limits, "green", empty=True),
        outside_limit=_number(outside_limit, "outside_limit"),
        total_iterations=_integer(total_iterations, "total_iterations", 1),
        warm_iterations=_integer(warm_iterations, "warm_iterations", 1),
        probe_iterations=_integer(probe_iterations, "probe_iterations", 1),
        minimum_improvement=improvement,
        created_at=created,
        wall_seconds=wall,
        deadline=created + wall if wall is not None else None,
        anatomical_approval=False,
        automatic_user_preference=False,
    )
    if probe_profile is not None:
        supported = (WIDE_PROBES, STABLE_PROBES, SEARCH_PROBES, *ITERATIVE_PROFILES)
        if probe_profile not in supported or (
            extension_of is not None and probe_profile not in (SEARCH_PROBES, *ITERATIVE_PROFILES)
        ):
            raise ValueError("Unsupported adaptive probe profile")
        contract["probe_profile"] = probe_profile
    if review_policy is not None:
        if (review_policy != REPEATED_QC_REVIEW or probe_profile != WIDTH_PROBES
                or extension_of is not None):
            raise ValueError("Unsupported adaptive review policy")
        contract["review_policy"] = review_policy
    if type(separate_weights) is not bool or (separate_weights and not iterative_search(contract)):
        raise ValueError("Independent red weights require an iterative search")
    if iterative_search(contract):
        contract["separate_weights"] = separate_weights
    if execution_profile is not None or global_limits is not None:
        from diffeoforge.reference_varifold import CURRENT_PROFILE, LOCAL_PROFILE, PROFILE

        if (not iterative_search(contract)
                or execution_profile not in (PROFILE, LOCAL_PROFILE, CURRENT_PROFILE)):
            raise ValueError("Unsupported adaptive execution profile")
        contract["execution_profile"] = execution_profile
        if execution_profile == LOCAL_PROFILE:
            if not isinstance(global_limits, dict) or set(global_limits) != {"p95", "p99"}:
                raise ValueError("Local probes require whole-surface P95 and P99 limits")
            contract["global_limits"] = {
                k: _number(global_limits[k], k) for k in ("p95", "p99")}
        elif global_limits is not None:
            raise ValueError("Whole-surface limits belong to the local profile")
    if residual_start:
        if residual_start is not True or extension_of is not None:
            raise ValueError("Only a new adaptive action can start with a fixed prefix")
        contract["residual_start"] = True
    if extension_of is not None:
        if total_iterations != EXTENSION_ITERATIONS or warm_iterations != EXTENSION_ITERATIONS:
            raise ValueError("An adaptive continuation has one allowance of exactly 300 iterations")
        contract["extension_of"] = _hash(extension_of, "exhausted parent ledger head")
    return contract


def _contract(value):
    fields = {
        k: value[k]
        for k in (
            "action_id",
            "seed_sha256",
            "objective_sha256",
            "marks_sha256",
            "evaluation_sha256",
            "red_tolerances",
            "green_limits",
            "outside_limit",
            "wall_seconds",
            "total_iterations",
            "warm_iterations",
            "probe_iterations",
            "minimum_improvement",
        )
    }
    rebuilt = create_contract(**fields, now=value["created_at"],
                              probe_profile=value.get("probe_profile"),
                              separate_weights=value.get("separate_weights", False),
                              execution_profile=value.get("execution_profile"),
                              global_limits=value.get("global_limits"),
                              review_policy=value.get("review_policy"),
                              residual_start=value.get("residual_start", False),
                              extension_of=value.get("extension_of"))
    if value != rebuilt or value["minimum_improvement"] >= 1:
        raise ValueError("The adaptive-fit contract changed or is unsupported")
    return rebuilt


def _receipt(value, contract, *, seed=False, stage=None):
    row = deepcopy(value)
    for key in (
        "field_sha256",
        "native_receipt_sha256",
        "objective_sha256",
        "marks_sha256",
        "evaluation_sha256",
        "basis_sha256",
    ):
        _hash(row.get(key), key)
    for key in ("objective_sha256", "marks_sha256", "evaluation_sha256"):
        if row[key] != contract[key]:
            raise ValueError("The accepted-field receipt changed " + key)
    for key in ("finite", "accepted", "normal_terminal"):
        if type(row.get(key)) is not bool:
            raise ValueError("Missing explicit native scalar receipt: " + key)
    warnings = row.get("quality_warnings", [])
    if (
        not isinstance(warnings, list)
        or any(type(key) is not str or key not in HARD_QUALITY_FLAGS for key in warnings)
        or len(warnings) != len(set(warnings))
    ):
        raise ValueError("Invalid adaptive numerical qualification warnings")
    if "native_accepted" in row and type(row["native_accepted"]) is not bool:
        raise ValueError("Missing explicit native accepted-state evidence")
    if not seed and warnings and row["accepted"]:
        raise ValueError("A warning-bearing child cannot become an automatic numerical seed")
    if not row["normal_terminal"]:
        raise ValueError("Unverified shutdown cannot refund a reserved stage budget")
    if row.get("stop") not in {"seed", "maximum_iterations", "tolerance", "accepted_boundary"}:
        raise ValueError("Unknown accepted native stop; no adaptive restart is authorized")
    cap = 0 if seed else stage["plan"]["iterations"]
    _integer(row.get("iterations"), "iterations", maximum=cap)
    if not seed and row["stop"] == "maximum_iterations" and row["iterations"] != cap:
        raise ValueError("The maximum-iteration receipt does not match its reserved native cap")
    _integer(row.get("evaluations"), "evaluations", maximum=10_000_000)
    _number(row.get("duration_seconds"), "duration_seconds")
    row["red_errors"] = _rois(row.get("red_errors"), "red errors")
    row["green_errors"] = _rois(row.get("green_errors"), "green errors", empty=True)
    if set(row["red_errors"]) != set(contract["red_tolerances"]) or set(row["green_errors"]) != set(
        contract["green_limits"]
    ):
        raise ValueError("Every declared red and green ROI must be measured separately")
    if "red_directions" in row:
        pairs = row["red_directions"]
        if not isinstance(pairs, dict) or set(pairs) != set(row["red_errors"]):
            raise ValueError("Missing per-area directional P95 values")
        for key, pair in pairs.items():
            raw = _rois(pair, "directional P95")
            if (set(raw) != {"original_to_fit_p95", "fit_to_original_p95"}
                    or max(raw.values()) != row["red_errors"][key]):
                raise ValueError("Directional P95 does not match the recorded area error")
    _number(row.get("outside_error"), "outside_error")
    if "global_limits" in contract:
        limits = contract["global_limits"]
        tails = row.get("global_tails")
        if not isinstance(tails, dict) or set(tails) != set(limits):
            raise ValueError("Missing complete whole-surface measurements")
        values = {k: _number(tails[k], k) for k in limits}
        if ((seed and not contract.get("extension_of") and values != limits)
                or (row["accepted"] and any(values[k] > limits[k] for k in limits))):
            raise ValueError("Whole-surface measurements violate the initial field limits")
    _integer(row.get("control_count"), "control_count", 1, 2_000)
    _number(row.get("movement_width"), "movement_width", positive=True)
    if row.get("prefix_sha256") is not None:
        _hash(row["prefix_sha256"], "prefix")
    if iterative_search(contract):
        unit = {key: 1.0 for key in contract["red_tolerances"]}
        weights = validate_weights(row.get("red_weights", unit if seed else None), contract)
        if (_number(row.get("red_weight", 1.0), "red weight") != 1.0
                or (seed and not contract.get("extension_of") and weights != unit)
                or (not seed and weights != stage["binding"]["red_weights"])):
            raise ValueError("The measured fit used different red weights")
    if seed:
        if row["field_sha256"] != contract["seed_sha256"] or row["stop"] != "seed":
            raise ValueError("The numerical baseline is not this action's declared seed")
        if search_enabled(contract):
            weight = _number(row.get("red_weight", 1.0), "seed weight", positive=True)
            if weight not in SEARCH_WEIGHTS or (not contract.get("extension_of") and weight != 1):
                raise ValueError("The adaptive baseline has an unexpected red weight")
    else:
        binding = stage["binding"]
        if search_enabled(contract) and (
            _number(row.get("red_weight"), "red weight", positive=True) != binding["red_weight"]
        ):
            raise ValueError("The measured fit used a different red weight")
        for key in (
            "child_manifest_sha256",
            "basis_sha256",
            "control_count",
            "movement_width",
            "prefix_sha256",
        ):
            if row.get(key) != binding.get(key):
                raise ValueError("The completed receipt differs from its sealed child: " + key)
        row["stage_id"] = stage["stage_id"]
    return row


def _feasible(receipt, contract):
    return (
        receipt["finite"]
        and receipt["accepted"]
        and receipt["normal_terminal"]
        and receipt["outside_error"] <= contract["outside_limit"]
        and all(
            receipt["green_errors"][key] <= limit for key, limit in contract["green_limits"].items()
        )
    )


def _qc_only_warm_failure(receipt, contract):
    """The unsafe result is discarded; contrasts restart from the prior valid seed."""
    warnings = receipt.get("quality_warnings", [])
    return bool(
        warnings
        and receipt["accepted"] is False
        and receipt.get("native_accepted") is True
        and receipt["finite"]
        and receipt["normal_terminal"]
        and not {"outside_preserved", "explicit_fixed_preserved", "shape_preserved"}.intersection(
            warnings
        )
        and receipt["outside_error"] <= contract["outside_limit"]
        and all(
            receipt["green_errors"][key] <= limit for key, limit in contract["green_limits"].items()
        )
    )


def _score(receipt, contract):
    ratios = [
        receipt["red_errors"][key] / limit for key, limit in contract["red_tolerances"].items()
    ]
    return max(ratios), sum(ratios)


def _dominates(after, before):
    a, b = after["red_errors"], before["red_errors"]
    return all(a[key] <= b[key] for key in b) and any(a[key] < b[key] for key in b)


def _qualified_trial(row, contract):
    return (row.get("native_accepted") is True and row["iterations"] > 0
            and not row.get("quality_warnings") and _feasible(row, contract))


def _search_settings(probes, contract):
    """Choose one setting using qualified distances on the common starting field."""
    seed = probes[0]["plan"]["seed"]
    # Keep order for ties. Never recommend a trade-off against the starting field.
    choices = [p for p in probes[:4] if _qualified_trial(p["receipt"], contract)
               and _dominates(p["receipt"], seed)]
    winner = min(choices, key=lambda p: _score(p["receipt"], contract), default=None)
    arm = winner["plan"]["purpose"] if winner else "baseline_probe"
    basis = "baseline_probe" if arm == "baseline_probe" else "cp_probe"
    width = 0.5 if arm == "motion_probe" else 1.0
    if len(probes) == 3:
        # Refine the width on the winning basis. If the original grid won,
        # use the paired dense trials to choose which direction to explore.
        width = 0.25 if arm == "motion_probe" else 0.75
        if arm == "baseline_probe":
            cp, narrow = (p["receipt"] for p in probes[1:3])
            if (_qualified_trial(cp, contract) and _qualified_trial(narrow, contract)
                    and _score(cp, contract) < _score(narrow, contract)):
                width = 1.25
        weight = 1.0
    else:
        if arm == "radius_probe":
            basis, width = winner["plan"]["basis_arm"], winner["plan"]["width_factor"]
        weight = 2.0
        if len(probes) == 5:
            double = probes[-1]["receipt"]
            unweighted = winner["receipt"] if winner else probes[0]["receipt"]
            weight = 4.0 if (
                _qualified_trial(double, contract) and _qualified_trial(unweighted, contract)
                and _dominates(double, seed) and _dominates(double, unweighted)
            ) else 0.5
    return dict(basis_arm=basis, width_factor=width, red_weight=weight)


@dataclass(frozen=True)
class LedgerState:
    contract: dict
    baseline: dict
    head: str
    sequence: int
    stages: tuple
    best_feasible: dict
    spent: int
    held: int
    remaining: int
    now: float

    @property
    def active(self):
        return next((row for row in self.stages if row["status"] == "reserved"), None)

    @property
    def deadline(self):
        return self.contract["deadline"]

    @property
    def expired(self):
        return self.deadline is not None and self.now >= self.deadline


def _retained(contract, stage, best):
    # Compare siblings against their common starting field. Rank by
    # the worst target-relative error, then the sum, never likelihood.
    receipt = stage["receipt"]
    search = search_enabled(contract)
    comparison = search and stage["plan"]["purpose"] in _PROBES + EXTRA_PROBES
    reference = stage["plan"]["seed"] if comparison else best
    if (
        (_qualified_trial(receipt, contract) if search else _feasible(receipt, contract))
        and _dominates(receipt, reference)
        and _score(receipt, contract) < _score(best, contract)
    ):
        return receipt
    return best


def _state(contract, baseline, head, sequence, stages, now):
    best, spent, held = baseline, 0, 0
    for stage in stages:
        if stage["status"] == "reserved":
            held += stage["plan"]["iterations"]
        elif stage["status"] == "aborted":
            spent += stage["plan"]["iterations"]
        else:
            receipt = stage["receipt"]
            spent += receipt["iterations"]
            best = _retained(contract, stage, best)
    remaining = contract["total_iterations"] - spent - held
    if remaining < 0 or sum(row["status"] == "reserved" for row in stages) > 1:
        raise ValueError("The adaptive action exceeded its cumulative reserved budget")
    return LedgerState(
        deepcopy(contract),
        deepcopy(baseline),
        head,
        sequence,
        tuple(deepcopy(stages)),
        deepcopy(best),
        spent,
        held,
        remaining,
        now,
    )


def extension_progress(state):
    """Recent matched regional gains after a verified completed 600-update action."""
    contract, stages = state.contract, state.stages
    if (contract.get("extension_of") is not None or state.spent != MAX_ITERATIONS
            or contract["total_iterations"] != MAX_ITERATIONS or state.remaining or state.held
            or len(stages) < 2 or any(row["status"] != "completed" for row in stages)):
        return None
    last = stages[-1]
    after = last["receipt"]
    before = last["plan"]["seed"]
    if (last["plan"]["purpose"] != "continue" or after["stop"] != "maximum_iterations"
            or after != state.best_feasible
            or not any(before == stage["receipt"] for stage in stages[:-1])
            or not _dominates(after, before) or any(
                row.get("native_accepted") is not True or row.get("quality_warnings")
                or not _feasible(row, contract) for row in (before, after))):
        return None
    unresolved = {
        key: dict(before=before["red_errors"][key], after=value,
                  improvement_percent=(1 - value / before["red_errors"][key]) * 100)
        for key, value in after["red_errors"].items()
        if value > contract["red_tolerances"][key]
    }
    if not unresolved or any(
        row["after"] >= row["before"] * (1 - contract["minimum_improvement"])
        for row in unresolved.values()
    ):
        return None
    return unresolved


def _small_change(stage, contract):
    """Only count measured, qualified work. A trade-off is not a plateau."""
    if stage["status"] != "completed":
        return False
    result = stage["receipt"]
    if (result.get("native_accepted") is not True or not result["iterations"]
            or result.get("quality_warnings") or not _feasible(result, contract)):
        return False
    before = stage["plan"]["seed"]["red_errors"]
    after = result["red_errors"]
    floor = contract["minimum_improvement"]
    unresolved = False
    for key, target in contract["red_tolerances"].items():
        if before[key] <= target and after[key] <= target:
            continue
        if (min(before[key], after[key]) <= target
                or not before[key] * (1 - floor) <= after[key] <= before[key] * (1 + floor)):
            return False
        unresolved = True
    return unresolved


def stagnation_evidence(state):
    """Return only the matched stages supporting a local, empirical plateau."""
    stages, contract = state.stages, state.contract
    if (state.held or contract.get("extension_of") or len(stages) < 3
            or any(s["status"] != "completed" for s in stages)):
        return ()
    if iterative_search(contract):
        from diffeoforge.pilot_iterative_search import exhausted_plateau

        return exhausted_plateau(state)
    purposes = tuple(stage["plan"]["purpose"] for stage in stages)
    group = _PROBES + EXTRA_PROBES if search_enabled(contract) else _PROBES
    if purposes[-len(group):] == group:
        recent = stages[-len(group):]
        if any(s["plan"]["seed"] != recent[0]["plan"]["seed"] for s in recent):
            return ()
    elif purposes[-2:] == ("continue", "continue") and "motion_probe" in purposes:
        recent = stages[-2:]
        if recent[0].get("receipt") != recent[1]["plan"]["seed"]:
            return ()
    else:
        return ()
    return recent if all(_small_change(s, contract) for s in recent) else ()


def repeated_qc_reason(state):
    """Look for a repeated guard failure across three measured sibling settings."""
    contract = state.contract
    if contract.get("review_policy") != REPEATED_QC_REVIEW or len(state.stages) < 3:
        return None
    trials = state.stages[-3:]
    first = trials[0]["plan"]
    if first["seed"] != state.best_feasible:
        return None  # The round produced a qualified improvement. Keep it eligible.
    settings = set()
    failures = Counter()
    for stage in trials:
        plan = stage["plan"]
        if (stage["status"] != "completed" or plan["purpose"] not in _PROBES + EXTRA_PROBES
                or plan["round_index"] != first["round_index"] or plan["seed"] != first["seed"]
                or plan["iterations"] != first["iterations"]):
            return None
        row = stage["receipt"]
        if not (row.get("native_accepted") and row["finite"] and row["iterations"]):
            return None
        settings.add((row["basis_sha256"], row["movement_width"],
                      tuple(sorted(row["red_weights"].items()))))
        # A failed summary flag alone cannot identify a shared cause.
        failed = set(row.get("quality_warnings", ())) - {"numerical_selection_suitable"}
        if row["outside_error"] > contract["outside_limit"]:
            failed.add("outside_preserved")
        if any(row["green_errors"][k] > v for k, v in contract["green_limits"].items()):
            failed.add("explicit_fixed_preserved")
        if any(row["global_tails"][k] > v for k, v in contract.get("global_limits", {}).items()):
            failed.add("whole_surface")
        failures.update(failed)
    if len(settings) < 3 or len({width for _, width, _ in settings}) < 2:
        return None
    repeated = {key for key, count in failures.items() if count >= 2}
    if "whole_surface" in repeated:
        return "Whole-surface P95 or P99 increased in multiple comparisons."
    if "no_new_intersection_flags" in repeated:
        return "Multiple comparisons flagged new surface intersections."
    if repeated:
        return "Multiple comparisons failed the same surface check."
    return None


def next_decision(state):
    """One numerical experiment or a conservative stop; never an anatomical decision."""
    contract, stages = state.contract, state.stages

    def stop(reason):
        result = dict(
            kind="stop",
            reason=reason,
            reference=deepcopy(state.best_feasible),
            requires_review=True,
            anatomical_approval=False,
            state_head=state.head,
        )
        warnings = list(
            dict.fromkeys(
                key for row in stages for key in row.get("receipt", {}).get("quality_warnings", [])
            )
        )
        if warnings:
            result.update(quality_warnings=warnings, cp_bottleneck_proven=False)
        return result

    if state.active and state.expired:
        return dict(
            kind="cancel",
            stage_id=state.active["stage_id"],
            state_head=state.head,
            reason="Request verified supervisor shutdown; the declared deadline ended.",
        )
    if state.active:
        return dict(
            kind="wait",
            stage_id=state.active["stage_id"],
            state_head=state.head,
            reason="A reserved child must be reconciled; its full cap remains held.",
        )
    if state.expired:
        return stop("The declared wall-time allowance ended; retain the best feasible field.")
    wide = wide_probes(contract)
    if wide and stagnation_evidence(state):
        return stop(STAGNATION)
    reached = "The declared red-ROI numerical targets were reached; anatomy still needs review."
    if state.remaining == 0:
        if (iterative_search(contract) and all(s["status"] == "completed" for s in stages)
                and _score(state.best_feasible, contract)[0] <= 1):
            return stop(reached)
        if contract.get("extension_of") is not None:
            return stop("The additional 300-iteration allowance ended.")
        return stop(BUDGET_EXHAUSTED)
    if any(row["status"] == "aborted" for row in stages):
        return stop(
            "A child did not finish with verified numerical evidence; inspect the retained field."
        )
    if contract.get("extension_of") is not None and stages:
        return stop("The additional same-objective continuation ended.")
    if _score(state.best_feasible, contract)[0] <= 1:
        return stop(reached)
    reason = repeated_qc_reason(state)
    if reason:
        return stop(reason)
    if state.sequence + 2 > _MAX_EVENTS:
        return stop("No space for another complete stage in this journal. Review the saved fit.")
    search = search_enabled(contract)
    group = _PROBES + EXTRA_PROBES if search else _PROBES
    probes = [row for row in stages if row["plan"]["purpose"] in group]
    settings = {}
    if iterative_search(contract):
        from diffeoforge.pilot_iterative_search import propose

        proposal = propose(state)
        if isinstance(proposal, str):
            return stop(proposal)
        purpose, seed, iterations, settings = proposal
    elif contract.get("extension_of") is not None:
        purpose, seed, iterations = "continue", state.baseline, EXTENSION_ITERATIONS
    elif probes and len(probes) < len(group):
        purpose = group[len(probes)]
        seed = probes[0]["plan"]["seed"]
        iterations = contract["probe_iterations"]
    elif probes and stages[-1]["plan"]["purpose"] == group[-1]:
        group_seed = probes[0]["plan"]["seed"]
        if state.best_feasible["field_sha256"] == group_seed["field_sha256"]:
            if search:
                return stop("No tested setting improved the marked areas while passing all checks.")
            return stop(
                "No qualified controlled capacity/movement contrast improved the retained red ROIs."
            )
        purpose, seed = "continue", state.best_feasible
        iterations = min(contract["warm_iterations"], state.remaining)
    elif not stages:
        purpose, seed = "warm", state.baseline
        iterations = min(contract["warm_iterations"], state.remaining)
    else:
        last = stages[-1]
        receipt, seed = last["receipt"], state.best_feasible
        qc_only = (
            last["plan"]["purpose"] == "warm"
            and not probes
            and _qc_only_warm_failure(receipt, contract)
        )
        if not _feasible(receipt, contract) and not qc_only:
            return stop(
                "Native acceptance, qualification or retained-area checks failed; "
                "retain the earlier feasible field."
            )
        before = last["plan"]["seed"]["red_errors"]
        stalled = any(
            receipt["red_errors"][key] > contract["red_tolerances"][key]
            and receipt["red_errors"][key] >= before[key] * (1 - contract["minimum_improvement"])
            for key in before
        )
        if search and not probes:
            if state.remaining < len(group) * contract["probe_iterations"]:
                return stop("Insufficient iterations for all six matched comparisons.")
            purpose, iterations = group[0], contract["probe_iterations"]
        elif search and (receipt != state.best_feasible or not receipt["iterations"]):
            return stop("Continuation did not improve the retained result. Review the saved fit.")
        elif (stalled or qc_only) and not probes:
            if state.remaining < 3 * contract["probe_iterations"]:
                return stop(
                    "Too little declared budget remains for a matched three-arm comparison."
                )
            purpose, iterations = _PROBES[0], contract["probe_iterations"]
        elif stalled and not (
            wide and last["plan"]["purpose"] == "continue"
            and receipt == state.best_feasible and receipt["iterations"] > 0
        ):
            return stop(
                "The selected contrast stalled; further adaptation requires researcher review."
            )
        else:
            purpose, iterations = "continue", min(contract["warm_iterations"], state.remaining)
    if iterations > state.remaining:
        return stop("The next sealed stage would exceed the remaining action allowance.")
    if search and not iterative_search(contract):
        settings["red_weight"] = seed.get("red_weight", 1.0) if purpose == "continue" else 1.0
        if purpose in EXTRA_PROBES:
            settings.update(_search_settings(probes, contract))
    return dict(
        kind="stage",
        **settings,
        stage_id=f"stage-{len(stages) + 1:04d}",
        purpose=purpose,
        iterations=iterations,
        seed=deepcopy(seed),
        objective_sha256=contract["objective_sha256"],
        marks_sha256=contract["marks_sha256"],
        evaluation_sha256=contract["evaluation_sha256"],
        initialization="zero_residual" if (purpose in group or
            purpose == "warm" and contract.get("residual_start")) else "learned",
        optimizer_history="new",
        wall_deadline=state.deadline,
        state_head=state.head,
        anatomical_approval=False,
        cp_bottleneck_proven=False,
    )


def _binding(binding, decision, state):
    row, purpose, seed = deepcopy(binding), decision["purpose"], decision["seed"]
    for key in (
        "child_manifest_sha256",
        "seed_sha256",
        "objective_sha256",
        "marks_sha256",
        "evaluation_sha256",
        "basis_sha256",
        "parent_basis_sha256",
    ):
        _hash(row.get(key), key)
    if (
        row["seed_sha256"] != seed["field_sha256"]
        or any(
            row[key] != decision[key]
            for key in ("objective_sha256", "marks_sha256", "evaluation_sha256")
        )
        or row.get("initialization") != decision["initialization"]
        or row.get("optimizer_history") != "new"
    ):
        raise ValueError(
            "The child changed its seed, objective, marks, or fresh-optimizer contract"
        )
    _integer(row.get("control_count"), "control_count", 1, 2_000)
    _number(row.get("movement_width"), "movement_width", positive=True)
    if search_enabled(state.contract) and (
        _number(row.get("red_weight"), "red weight", positive=True) != decision["red_weight"]
    ):
        raise ValueError("The prepared red weight is not the selected one")
    if iterative_search(state.contract) and (
        validate_weights(row.get("red_weights"), state.contract) != decision["red_weights"]
    ):
        raise ValueError("The prepared red weights differ from the selected settings")
    expected_prefix = (seed["field_sha256"] if decision["initialization"] == "zero_residual"
                       else seed.get("prefix_sha256"))
    if row.get("prefix_sha256") != expected_prefix:
        raise ValueError("The complete accepted field/prefix must remain unchanged")
    if purpose == "cp_probe":
        if (
            row.get("basis_relation") != "nested"
            or row["parent_basis_sha256"] != seed["basis_sha256"]
            or row["control_count"] <= seed["control_count"]
            or row["movement_width"] != seed["movement_width"]
        ):
            raise ValueError(
                "The CP contrast must isolate added zero-field controls at the same width"
            )
    elif purpose in EXTRA_PROBES:
        arm = next(s["binding"] for s in state.stages
                   if s["plan"]["purpose"] == decision["basis_arm"]
                   and s["plan"].get("round_index") == decision.get("round_index"))
        if (not search_enabled(state.contract) or row.get("basis_relation") != "unchanged"
                or row["basis_sha256"] != arm["basis_sha256"]
                or row["parent_basis_sha256"] != arm["basis_sha256"]
                or row["control_count"] != arm["control_count"]
                or row["movement_width"] != seed["movement_width"] * decision["width_factor"]):
            raise ValueError("The search trial changed its selected basis or movement width")
    elif purpose == "motion_probe":
        cp = next(s["binding"] for s in state.stages if s["plan"]["purpose"] == "cp_probe")
        if (
            row.get("basis_relation") != "unchanged"
            or row["basis_sha256"] != cp["basis_sha256"]
            or row["parent_basis_sha256"] != cp["basis_sha256"]
            or row["control_count"] != cp["control_count"]
            or row["movement_width"] >= cp["movement_width"]
            or (wide_probes(state.contract)
                and row["movement_width"] != cp["movement_width"] * 0.5)
        ):
            raise ValueError(
                "The motion contrast must retain the CP arm's basis and narrow only its width"
            )
    elif (
        row.get("basis_relation") != "unchanged"
        or row["basis_sha256"] != seed["basis_sha256"]
        or row["parent_basis_sha256"] != seed["basis_sha256"]
        or row["control_count"] != seed["control_count"]
        or row["movement_width"] != seed["movement_width"]
    ):
        raise ValueError("This stage must preserve its exact accepted control basis and width")
    return row


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _LIMIT:
        raise ValueError("Invalid adaptive ledger file")
    return json.loads(
        path.read_text(encoding="utf-8"),
        parse_constant=lambda value: (_ for _ in ()).throw(
            ValueError("Nonfinite adaptive ledger JSON: " + value)
        ),
    )


def _publish(path, value):
    """Exclusive complete-file publication; existing journal bytes are never replaced."""
    raw = _json(value).encode()
    temporary = path.with_name(".pending-" + uuid4().hex)
    try:
        with temporary.open("xb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != raw:
                raise StaleLedger(
                    "The adaptive ledger advanced or existing evidence changed"
                ) from None
    finally:
        temporary.unlink(missing_ok=True)


def _marker(root, sequence, head):
    _publish(root / "commits" / f"{sequence:06d}.json", dict(sequence=sequence, head=head))


def create_ledger(path, contract, *, baseline, now=None):
    contract = _contract(contract)
    baseline = _receipt(baseline, contract, seed=True)
    if not _feasible(baseline, contract):
        raise ValueError(
            "The baseline needs a finite accepted field with verified green/outside protection"
        )
    root = Path(path).absolute()
    root.mkdir(parents=False, exist_ok=False)
    if root.resolve() != root or root.is_symlink():
        raise ValueError("Adaptive ledger directory is not a new independent directory")
    (root / "events").mkdir()
    (root / "commits").mkdir()
    header = dict(contract=contract, contract_sha256=digest(contract), baseline=baseline)
    _publish(root / "contract.json", header)
    _marker(root, 0, digest(header))
    return load_ledger(root, now=now)


def _matching_plan(plan, state):
    expected = next_decision(state)
    if iterative_search(state.contract):
        # Numeric equality would also accept True in place of a weight of 1.
        return digest(plan) == digest(expected)
    return plan == expected


def load_ledger(path, *, now=None):
    return _replay(path, now, None)[0]


def _replay(path, now, retry_id):
    """Verify every file on each read. Accumulate the prefix once per replay."""
    root = Path(path).absolute()
    if root.resolve() != root or root.is_symlink():
        raise ValueError("Adaptive ledger identity changed")
    header = _read(root / "contract.json")
    contract = _contract(header["contract"])
    if header["contract_sha256"] != digest(contract):
        raise ValueError("Adaptive action contract hash changed")
    baseline = _receipt(header["baseline"], contract, seed=True)
    if not _feasible(baseline, contract):
        raise ValueError("Adaptive baseline protection evidence changed")
    head, stages, operations = digest(header), [], set()
    previous_time = contract["created_at"]
    markers = sorted((root / "commits").glob("*.json"))
    if not markers or _read(markers[0]) != dict(sequence=0, head=head):
        raise ValueError("The adaptive ledger lost its initial commit marker")
    paths = sorted((root / "events").glob("*.json"))
    if len(paths) > _MAX_EVENTS:
        raise ValueError("Oversized adaptive action ledger")
    heads = [head]
    best, spent, retry = baseline, 0, None
    for index, path in enumerate(paths, 1):
        event = _read(path)
        payload = {key: value for key, value in event.items() if key != "event_hash"}
        if (
            path.name != f"{index:06d}.json"
            or event.get("sequence") != index
            or event.get("previous_hash") != head
            or event.get("event_hash") != digest(payload)
            or event.get("request_id") in operations
        ):
            raise ValueError("Adaptive ledger chain or operation identity changed")
        stamp = _number(event.get("recorded_at"), "recorded_at")
        if stamp < previous_time:
            raise ValueError("Adaptive action clock moved backwards")
        active = stages[-1] if stages and stages[-1]["status"] == "reserved" else None
        if event["event"] == "stage_reserved":
            if active:
                raise ValueError("A previous adaptive child still holds its reservation")
            # This view never escapes the replay. Only the final state needs a
            # detached copy of the complete history and retained receipt.
            state = LedgerState(contract, baseline, head, index - 1, tuple(stages),
                                best, spent, 0, contract["total_iterations"] - spent, stamp)
            row = event["payload"]
            if (
                not _matching_plan(row["plan"], state)
                or row["plan"]["kind"] != "stage"
                or row["stage_id"] != row["plan"]["stage_id"]
            ):
                raise ValueError("Reserved child differs from the bounded adaptive policy")
            _binding(row["binding"], row["plan"], state)
            stages.append(dict(row, status="reserved"))
        else:
            if not active or event["payload"].get("stage_id") != active["stage_id"]:
                raise ValueError("Adaptive terminal event has no matching reserved child")
            row = stages[-1]
            if event["event"] == "stage_completed":
                receipt = _receipt(event["payload"]["receipt"], contract, stage=active)
                row.update(status="completed", receipt=receipt)
                best = _retained(contract, row, best)
                spent += receipt["iterations"]
            elif event["event"] == "stage_aborted":
                if event["payload"].get("shutdown_verified") is not True:
                    raise ValueError("An unverified backend cannot release its action reservation")
                row.update(status="aborted", reason=event["payload"]["reason"])
                spent += row["plan"]["iterations"]
            else:
                raise ValueError("Unknown adaptive ledger event")
        head, previous_time = event["event_hash"], stamp
        if retry_id is not None and event["request_id"] == retry_id:
            retry = event
        operations.add(event["request_id"])
        heads.append(head)
    for marker in markers:
        value = _read(marker)
        sequence = value.get("sequence")
        if (
            type(sequence) is not int
            or not 0 <= sequence < len(heads)
            or marker.name != f"{sequence:06d}.json"
            or value.get("head") != heads[sequence]
        ):
            raise ValueError("A committed adaptive ledger tail was removed or changed")
    stamp = _number(time.time() if now is None else now, "now")
    if stamp < previous_time:
        raise ValueError("Adaptive action clock moved backwards; its budget cannot be reset")
    return _state(contract, baseline, head, len(paths), stages, stamp), retry


def _append(root, kind, payload, request_id, expected_head, now):
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", request_id):
        raise ValueError("An adaptive operation needs a stable retry identity")
    state, old = _replay(root, now, request_id)
    if old:
        if old["event"] != kind or digest(old["payload"]) != digest(payload):
            raise StaleLedger("An adaptive retry changed its already recorded operation")
        _marker(root, old["sequence"], old["event_hash"])
        return load_ledger(root, now=now)
    if state.head != expected_head:
        raise StaleLedger("The adaptive action advanced; reload before preparing another child")
    event = dict(
        sequence=state.sequence + 1,
        previous_hash=state.head,
        event=kind,
        request_id=request_id,
        recorded_at=state.now,
        payload=deepcopy(payload),
    )
    event["event_hash"] = digest(event)
    # Fully validate the proposed operation before any journal file is published.
    if kind == "stage_reserved":
        if not _matching_plan(payload["plan"], state) or payload["plan"]["kind"] != "stage":
            raise ValueError("Adaptive stage plan is stale or changes the declared budget")
        _binding(payload["binding"], payload["plan"], state)
    elif not state.active or payload["stage_id"] != state.active["stage_id"]:
        raise ValueError("No matching active adaptive stage")
    elif kind == "stage_completed":
        _receipt(payload["receipt"], state.contract, stage=state.active)
    elif kind != "stage_aborted" or payload.get("shutdown_verified") is not True:
        raise ValueError("A verified terminal shutdown is required")
    _publish(root / "events" / f"{event['sequence']:06d}.json", event)
    _marker(root, event["sequence"], event["event_hash"])
    return load_ledger(root, now=now)


def reserve_stage(path, decision, binding, *, request_id, expected_head, now=None):
    """Reserve the full cap durably BEFORE native launch; retry never spends twice."""
    root = Path(path).absolute()
    payload = dict(
        stage_id=decision["stage_id"], plan=deepcopy(decision), binding=deepcopy(binding)
    )
    state = _append(root, "stage_reserved", payload, request_id, expected_head, now)
    return next(deepcopy(row) for row in state.stages if row["stage_id"] == decision["stage_id"])


def complete_stage(path, stage_id, verified_receipt, *, request_id, expected_head, now=None):
    """Reconcile actual effort; only a normally stopped bound child releases unused cap."""
    return _append(
        Path(path).absolute(),
        "stage_completed",
        dict(stage_id=stage_id, receipt=deepcopy(verified_receipt)),
        request_id,
        expected_head,
        now,
    )


def abort_stage(path, stage_id, *, reason, shutdown_verified, request_id, expected_head, now=None):
    """Keep the entire uncertain reservation charged, stop, and retain the feasible field."""
    if not isinstance(reason, str) or not reason or len(reason) > 2000:
        raise ValueError("A bounded adaptive abort reason is required")
    return _append(
        Path(path).absolute(),
        "stage_aborted",
        dict(stage_id=stage_id, reason=reason, shutdown_verified=shutdown_verified),
        request_id,
        expected_head,
        now,
    )
