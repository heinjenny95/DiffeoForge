"""Deterministic local search from v4 onwards. Every proposal is replayable from measured stages."""

from __future__ import annotations

from . import pilot_adaptive_fit as policy

# Keep the cost of one comparison fixed within a group, including after a short
# native stop. The attempt bound also applies when native stops use zero updates.
_MAX_GROUPS = 4
_MAX_COMPARISONS = 10
_CONTINUE_BLOCK = 60


def _weights(seed, contract):
    return dict(seed.get("red_weights") or {k: 1.0 for k in contract["red_tolerances"]})


def _coordinate(plan):
    """Use physical settings for deduplication, independent of the trial label."""
    if plan["purpose"] in policy.EXTRA_PROBES:
        return plan["basis_arm"], plan["width_factor"]
    if plan["purpose"] == "motion_probe":
        return "cp_probe", 0.5
    return plan["purpose"], 1.0


def _gain(before, after, key):
    old = before["red_errors"][key]
    return (old - after["red_errors"][key]) / old if old else 0.0


def _unresolved(receipt, contract):
    return [k for k, target in contract["red_tolerances"].items()
            if receipt["red_errors"][k] > target]


def _progress(stage, contract):
    before, after = stage["plan"]["seed"], stage["receipt"]
    return (policy._qualified_trial(after, contract)
            and policy._dominates(after, before)
            and all(_gain(before, after, k) > contract["minimum_improvement"]
                    for k in _unresolved(after, contract)))


def _weight_options(seed, result, weights, contract):
    """Address a missed target with little progress first, then the worst relative gap."""
    limits = contract["red_tolerances"]

    def priority(k):
        stuck = _gain(seed, result, k) <= contract["minimum_improvement"]
        return not stuck, -result["red_errors"][k] / limits[k], k

    unresolved = sorted(_unresolved(result, contract), key=priority)
    groups = [(k,) for k in unresolved] if contract["separate_weights"] else []
    if not groups or len(unresolved) > 1:
        groups.append(tuple(unresolved if contract["separate_weights"] else weights))
    for group in groups:
        for factor in (2, 0.5):
            proposed = dict(weights)
            for k in group:
                proposed[k] = min(4.0, max(0.5, weights[k] * factor))
            if proposed != weights:
                yield proposed, factor


def _width_options(center, tried):
    """Probe farther in a useful direction, then bisect gaps to rejected widths."""
    if center < 1:
        yield center * .5
    for other in sorted(tried - {center}, key=lambda v: (abs(v - center), v)):
        yield (other + center) / 2
    for offset in (-.5, -.25, .25, -.125, .125):
        yield center + offset


def _alternatives(state, probes, winner):
    contract = state.contract
    seed = probes[0]["plan"]["seed"]
    current = winner["receipt"] if winner else seed
    arm, width = _coordinate(winner["plan"]) if winner else ("baseline_probe", 1.0)
    weights = _weights(current, contract)
    observed = [(*_coordinate(p["plan"]), p["plan"]["red_weights"]) for p in probes]
    widths = {w for basis, w, values in observed if basis == arm and values == weights}
    weight_tested = any(p["plan"]["purpose"] in ("weight_probe", "refine_probe") for p in probes)
    prev = probes[-1]
    purpose = prev["plan"]["purpose"]
    failed = prev is not winner
    rollback = failed and (not policy._qualified_trial(prev["receipt"], contract)
                           or not policy._dominates(prev["receipt"], seed))

    # When one grid or objective alone did not help, try their interaction.
    # Only use a measured grid with valid geometry. No discarded field is reused.
    if not winner and weight_tested and failed:
        other = [p for p in probes if p["plan"]["purpose"] in ("motion_probe", "cp_probe")
                 and policy._qualified_trial(p["receipt"], contract)]
        if other:
            grid = min(other, key=lambda p: policy._score(p["receipt"], contract))
            basis, factor = _coordinate(grid["plan"])
            values = next(p["plan"]["red_weights"] for p in probes
                          if p["plan"]["purpose"] == "weight_probe")
            if (basis, factor, values) not in observed:
                return "refine_probe", dict(
                    basis_arm=basis, width_factor=factor, red_weights=values,
                    reason="Compare the same weights on the denser grid.")

    def kernel():
        for factor in _width_options(width, widths):
            # Keep even repeated changes inside the original safe width interval.
            actual = factor * seed["movement_width"]
            original = state.baseline["movement_width"]
            if (factor not in policy.ITERATIVE_WIDTHS or factor in widths
                    or not .25 * original <= actual <= 1.25 * original):
                continue
            if any(min(w, width) < factor < max(w, width) for w in widths):
                note = "Compare an intermediate movement width."
            elif factor < width:
                note = "Test more local movement on the retained grid."
            else:
                note = "Test broader movement on the retained grid."
            yield "radius_probe", factor, weights, note

    def adjust():
        for values, factor in _weight_options(seed, current, weights, contract):
            if (arm, width, values) not in observed:
                note = ("Give unresolved areas more influence." if factor > 1 else
                        "Test less pressure on the marked surface.")
                yield "refine_probe" if weight_tested else "weight_probe", width, values, note

    # Respond to a failed direction immediately. If narrowing helped and the
    # next step overshot, try an intermediate value before changing objective.
    narrowed = width < 1 and purpose == "radius_probe" and failed
    previously_weighted = purpose in ("weight_probe", "refine_probe")
    prefer_weight = (
        (purpose == "motion_probe" and failed and not winner)
        or (purpose == "radius_probe" and not narrowed)
        or (previously_weighted and (not failed or not any(
            p["plan"]["purpose"] == "refine_probe" for p in probes)))
    )
    for options in ((adjust, kernel) if prefer_weight else (kernel, adjust)):
        for name, factor, values, note in options():
            if rollback:
                note = "Previous trial discarded. " + note
            return name, dict(basis_arm=arm, width_factor=factor, red_weights=values,
                              reason=note)
    return None


def _group(state):
    index = state.stages[-1]["plan"]["round_index"]
    return [s for s in state.stages if s["plan"]["round_index"] == index
            and s["plan"]["purpose"] not in ("warm", "continue")]


def exhausted_plateau(state):
    """Two slow blocks alone must not suppress a new direction."""
    probes = _group(state)
    if state.contract["probe_profile"] in policy.RESPONSE_PROFILES:
        from .pilot_response_search import flat_round, missing_flat_width

        if flat_round(probes, state.contract) and not missing_flat_width(state, probes):
            return tuple(probes)
        return ()
    if (len(probes) >= _MAX_COMPARISONS
            and all(policy._small_change(s, state.contract) for s in probes)):
        return tuple(probes)
    return ()


def propose(state):
    """Return a sealed stage proposal or a terminal review reason."""
    contract, stages, best = state.contract, state.stages, state.best_feasible
    cap = contract["probe_iterations"]
    index = stages[-1]["plan"]["round_index"] if stages else 0

    def stage(purpose, seed, reason, *, limit=cap, **kwargs):
        settings = dict(round_index=index, red_weight=1.0, reason=reason,
                        red_weights=_weights(seed, contract))
        settings.update(kwargs)
        return purpose, seed, min(limit, state.remaining), settings

    def advance():
        return stage("continue", best, "Continue with the best verified settings.",
                     limit=min(_CONTINUE_BLOCK, contract["warm_iterations"]))

    if contract.get("extension_of"):
        return stage("continue", best, "Continue the selected fit with its saved weights.",
                     limit=policy.EXTENSION_ITERATIONS)
    if not stages:
        if "global_limits" in contract:
            # The fixed-prefix baseline is itself the first matched control.
            index = 1
            return stage("baseline_probe", best, "Fit local errors on the original control grid.")
        return stage("warm", best, "Measure progress with the starting settings.",
                     limit=contract["warm_iterations"])

    last = stages[-1]
    if not last["receipt"]["finite"]:
        return "The numerical result is invalid. Review the saved fit."
    purpose = last["plan"]["purpose"]
    if purpose in ("warm", "continue"):
        if purpose == "continue" and last["receipt"] == best and _progress(last, contract):
            return advance()
        if state.remaining < cap * 2:
            if purpose == "warm" and last["receipt"] == best and _progress(last, contract):
                return advance()
            return "Too few iterations remain for a matched comparison. Review the saved fit."
        if index >= _MAX_GROUPS:
            return "The search reached its comparison round limit. Review the best saved fit."
        index += 1
        reason = ("Compare alternatives from the retained fit." if purpose == "warm"
                  else "Progress slowed or a check failed. Compare from the best saved fit.")
        return stage("baseline_probe", best, reason)

    probes = _group(state)
    anchor = probes[0]["plan"]["seed"]
    winner = next((p for p in probes if p["receipt"] == best), None)
    if state.remaining < cap:
        if winner and _progress(winner, contract):
            return advance()
        return "Too few iterations remain for another matched trial. Review the saved fit."

    # The first group isolates control density and width. A later group
    # starts directly on the selected grid, with its individual weights.
    if index == 1 and anchor["control_count"] < 1900:
        if purpose == "baseline_probe":
            return stage("cp_probe", anchor, "Compare extra controls at the same width.")
        if purpose == "cp_probe":
            return stage("motion_probe", anchor, "Halve movement width on the denser grid.")

    weighted = [s for s in probes if s["plan"]["purpose"] in ("weight_probe", "refine_probe")]
    response = contract["probe_profile"] in policy.RESPONSE_PROFILES
    option = None
    if response and len(probes) < _MAX_COMPARISONS:
        from .pilot_response_search import alternative, missing_flat_width

        narrow = missing_flat_width(state, probes)
        if narrow:
            arm, factor = narrow
            return stage("radius_probe", anchor,
                         "Little change so far. Test a narrower movement width on the same grid.",
                         basis_arm=arm, width_factor=factor)
        proposal = alternative(state, probes, winner)
        if proposal is None and not winner:
            return ("No further safe comparison is available. Review the saved fit "
                    "and the surface checks.")
        if proposal:
            option, combined = proposal
            if combined:
                return stage(option[0], anchor, **option[1])
    if winner and _progress(winner, contract) and weighted:
        # Keep exploring when the next higher weight could improve a winning
        # first adjustment. Otherwise spend the next block on the winner.
        if len(weighted) > 1 or winner is not weighted[0]:
            return advance()
    if (winner and len(weighted) >= 2 and winner not in probes[-2:]
            and not _progress(winner, contract)
            and not policy._small_change(winner, contract)
            and state.remaining >= 2 * cap):
        # Some areas improved, another still lags. Recenter on the better field
        # rather than spending the rest of the budget on the previous anchor.
        if index < _MAX_GROUPS:
            index += 1
            return stage("baseline_probe", best,
                         "Some areas still lag. Compare from the improved fit.")
    if len(probes) < _MAX_COMPARISONS:
        if not response:
            option = _alternatives(state, probes, winner)
        if option:
            name, settings = option
            return stage(name, anchor, **settings)
    if winner and any(not policy._small_change(p, contract) for p in probes):
        return advance()
    return "No further qualified direction found. Review the best saved fit."
