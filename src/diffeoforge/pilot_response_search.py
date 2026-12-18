"""Bounded comparisons driven by per-area evidence in the current round.

Only settings can cross between siblings. Every candidate starts with a new
zero residual on the round's common field and is checked independently.
"""

from itertools import combinations

from . import pilot_adaptive_fit as policy
from .pilot_iterative_search import _coordinate, _gain, _unresolved, _weights
from .pilot_region_scope import label


def area_name(key):
    return label(int(key[1:])) if key.startswith(("R", "G")) and key[1:].isdigit() else key


def coordinate(probe):
    plan = probe["plan"]
    return (*_coordinate(plan), tuple(sorted(plan["red_weights"].items())))


def matched(probes, contract):
    """Retain one qualified measurement per physical setting, at equal caps."""
    if not probes:
        return []
    ref = probes[0]["plan"]
    seen = set()
    rows = []
    for p in probes:
        plan = p["plan"]
        if (p["status"] != "completed" or plan["iterations"] != ref["iterations"]
                or plan["round_index"] != ref["round_index"] or plan["seed"] != ref["seed"]
                or not policy._qualified_trial(p["receipt"], contract)):
            continue
        key = coordinate(p)
        if key not in seen:
            rows.append(p)
            seen.add(key)
    return rows


def missing_flat_width(state, probes):
    """Isolate movement at the round's original weights while all trials are flat.

    Spend existing comparison slots early enough to leave room for weights.
    A short budget must not itself count as evidence for a plateau.
    """
    contract = state.contract
    if (contract["probe_profile"] != policy.WIDTH_PROBES or len(probes) < 2
            or not all(policy._small_change(p, contract) for p in probes)
            or len(matched(probes, contract)) != len(probes)):
        return None

    # Prefer the nested grid, where the normal motion probe has already
    # measured half width. Dense starts and later rounds have just one grid.
    anchor = probes[0]["plan"]["seed"]
    arm = ("cp_probe" if any(p["plan"]["purpose"] == "cp_probe" for p in probes)
           else "baseline_probe")
    weights = tuple(sorted(_weights(anchor, contract).items()))
    observed = {coordinate(p) for p in probes}
    minimum = .25 * state.baseline["movement_width"]
    allowed = [f for f in policy.ITERATIVE_WIDTHS
               if f < 1 and f * anchor["movement_width"] >= minimum]
    for factor in (.5, min(allowed, default=1.)):
        if factor in allowed and (arm, factor, weights) not in observed:
            return arm, factor
    return None


def flat_round(probes, contract):
    """Require both width and weight contrasts before ending a flat search."""
    if len(probes) < 6 or not all(policy._small_change(p, contract) for p in probes):
        return False
    rows = matched(probes, contract)
    return (len(rows) == len(probes)
            and len({coordinate(p)[1] for p in rows}) > 1
            and not _untried_weights(rows, contract))


def _untried_weights(rows, contract):
    seed = rows[0]["plan"]["seed"]
    weights = _weights(seed, contract)
    return {k for k in _unresolved(seed, contract)
            if all(p["plan"]["red_weights"][k] == weights[k] for p in rows)}


def _merge(base, left, right):
    """Combine two changes relative to one measured centre, never their fields."""
    a, b, weights = base
    coords = [(a, b, *(v for _, v in weights))]
    for arm, width, values in (left, right):
        coords.append((arm, width, *(v for _, v in values)))
    out = []
    for start, x, y in zip(*coords, strict=True):
        if x != start and y != start and x != y:
            return None
        out.append(y if x == start else x)
    return out[0], out[1], tuple((k, v) for (k, _), v in zip(weights, out[2:], strict=True))


def _complementary(rows, observed, contract):
    # A combination is a hypothesis, never an estimated improvement. Prefer
    # coverage of more marks, then a smaller worst gap, then fewer controls.
    floor = contract["minimum_improvement"]
    choices = []
    for base in rows:
        center = base["receipt"]
        keys = _unresolved(center, contract)
        if len(keys) < 2:
            continue
        gains = [(p, {k for k in keys if _gain(center, p["receipt"], k) > floor})
                 for p in rows if p is not base]
        for (one, x), (two, y) in combinations(gains, 2):
            if not x - y or not y - x:
                continue
            mix = _merge(coordinate(base), coordinate(one), coordinate(two))
            if mix is None or mix in observed:
                continue
            count = next(p["receipt"]["control_count"] for p in rows
                         if coordinate(p)[0] == mix[0])
            worst = max(policy._score(p["receipt"], contract)[0] for p in (one, two))
            names = (area_name(min(x - y)), area_name(min(y - x)))
            choices.append((-len(x | y), worst, count, mix, names))
    if choices:
        _, _, _, mix, (a, b) = min(choices)
        return mix, (f"Different settings helped {a} and {b} in separate tests. "
                     "Test their combination from the same starting fit.")
    return None


def _widths(rows, arm, width, weights, key, floor):
    # Isolate width on a single grid. Compare both distances to the same mark.
    curve = {}
    for trial in rows:
        a, w, values = coordinate(trial)
        if (a, values) == (arm, weights):
            curve[w] = trial["receipt"]
    current = curve[width]
    name = area_name(key)
    if len(curve) > 1:
        neighbor = min((v for v in curve if v != width), key=lambda v: (abs(v - width), v))
        gain = _gain(curve[neighbor], current, key)
        if gain > floor:
            sign = 1 if width > neighbor else -1
            yield width + sign * .25, f"Follow the width change that helped {name}."
        elif gain < -floor:
            sign = 1 if neighbor > width else -1
            yield neighbor + sign * .25, f"Extend the width change that helped {name}."
        yield (neighbor + width) / 2, f"Test an intermediate width for {name}."
    for factor in (.5, 1.25, .25, .75, .875, 1.125):
        yield factor, f"Compare a different movement width for {name}."


def _alternative(state, probes, winner):
    contract = state.contract
    seed = probes[0]["plan"]["seed"]
    rows = matched(probes, contract)
    observed = {coordinate(p) for p in probes}
    floor = contract["minimum_improvement"]
    if not rows:
        return None

    def proposal(coord, note, *, combined=False):
        basis, width, values = coord
        if values == tuple(sorted(_weights(seed, contract).items())):
            purpose = "radius_probe"
        elif any(p["plan"]["purpose"] in ("weight_probe", "refine_probe") for p in probes):
            purpose = "refine_probe"
        else:
            purpose = "weight_probe"
        settings = dict(basis_arm=basis, width_factor=width,
                        red_weights=dict(values), reason=note)
        return (purpose, settings), combined

    mix = _complementary(rows, observed, contract)
    if mix:
        return proposal(*mix, combined=True)
    # Choose the least costly grid at equal scores. Even when every measured
    # sibling lost a trade-off, reuse only its settings on the original seed.
    center = winner or min(rows, key=lambda p: (
        policy._score(p["receipt"], contract), p["receipt"]["control_count"]))
    current = center["receipt"]
    arm, width, values = coordinate(center)
    limits = contract["red_tolerances"]
    untried = _untried_weights(rows, contract)
    keys = sorted(_unresolved(current, contract),
                  key=lambda k: (_gain(seed, current, k) > floor, k not in untried,
                                 -current["red_errors"][k] / limits[k], k))
    if not keys:
        return None
    key = keys[0]
    last = probes[-1]
    failed = last not in rows
    prefix = "Last test failed checks. " if failed else ""
    original = state.baseline["movement_width"]

    if contract["probe_profile"] in policy.HISTORY_PROFILES:
        from .pilot_search_history import reverse_weight

        reverse = reverse_weight(state, rows, last, center, keys)
        if reverse:
            trial, group, target = reverse
            coord = arm, width, trial
            if coord not in observed:
                subject = "joint weight" if len(group) > 1 else "weight"
                return proposal(coord, f"The last {subject} change worsened {area_name(target)}. "
                                "Test the opposite direction on the same grid.")

    def movement():
        for factor, note in _widths(rows, arm, width, values, key, floor):
            actual = seed["movement_width"] * factor
            coord = arm, factor, values
            if (factor in policy.ITERATIVE_WIDTHS and coord not in observed
                    and .25 * original <= actual <= 1.25 * original):
                return proposal(coord, prefix + note)
        return None

    def weight():
        groups = [(k,) for k in keys] if contract["separate_weights"] else [tuple(limits)]
        # For many red marks, reserve a contrast for the remaining group.
        untouched = tuple(k for k in keys if k in untried)
        if contract["separate_weights"] and len(untouched) > 1 and len(probes) >= 8:
            groups.insert(0, untouched)
        for group in groups:
            name = ("all red areas" if len(group) == len(limits) > 1
                    else ", ".join(map(area_name, group)))
            for factor in (2., .5):
                adjusted = tuple((k, v * factor if k in group else v) for k, v in values)
                coord = arm, width, adjusted
                if coord in observed or any(v not in policy.SEARCH_WEIGHTS for _, v in adjusted):
                    continue
                verb = "Increase" if factor > 1 else "Reduce"
                return proposal(coord, prefix + f"{verb} the weight on {name} at the same width.")
        return None

    weighted = [p for p in probes if p["plan"]["purpose"] in ("weight_probe", "refine_probe")]
    # On a flat round, cover the other marks before repeating an unchanged
    # weight contrast on a second grid. This frees a slot for narrower movement.
    pending = (contract["probe_profile"] == policy.WIDTH_PROBES and untried
               and len(rows) == len(probes)
               and all(policy._small_change(p, contract) for p in probes))
    if (not pending and weighted and last is weighted[-1] and last is not winner
            and not failed and not winner and len(weighted) == 1):
        # A flat isolated change may need extra degrees of freedom.
        for p in rows:
            a, w, _ = coordinate(p)
            coord = a, w, coordinate(last)[2]
            if a != arm and coord not in observed:
                return proposal(coord, "Test the same weights on the other control grid.")
    stalled = _gain(seed, current, key) <= floor
    if ((stalled and (not weighted or key in untried))
            or last["plan"]["purpose"] == "radius_probe"
            or (last is winner and last in weighted) or (failed and last in weighted)):
        return weight() or movement()
    return movement() or weight()


def alternative(state, probes, winner):
    choice = _alternative(state, probes, winner)
    if (not choice or len(probes) != 1 or probes[0]["plan"]["round_index"] < 2
            or state.contract["probe_profile"] not in policy.HISTORY_PROFILES):
        return choice
    from .pilot_search_history import follow_history

    # A new round begins with a fresh measurement of the starting settings.
    # This first proposal is on that exact grid, with a zero residual.
    (_, settings), _ = choice
    center = probes[0]
    receipt = center["receipt"]
    candidate = (receipt["basis_sha256"],
                 receipt["movement_width"] * settings["width_factor"],
                 tuple(sorted(settings["red_weights"].items())))
    keys = _unresolved(receipt, state.contract)
    previous = follow_history(state, center, keys, candidate)
    if not previous:
        return choice
    (factor, trial), number, name, group, target, sign = previous
    subject = ("movement width" if name == "width" else
               "joint weight" if len(group) > 1 else f"weight on {area_name(target)}")
    direction = "Increase" if sign > 0 else "Reduce"
    return (("radius_probe" if name == "width" else "weight_probe"),
            dict(basis_arm="baseline_probe", width_factor=factor, red_weights=dict(trial),
                 reason=f"{direction} the {subject}. The opposite change worsened "
                        f"{area_name(target)} in round {number}. "
                        "Check this direction here.")), False
