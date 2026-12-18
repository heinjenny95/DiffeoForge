"""Learn directions from comparable trials within one adaptive correction.

Contrasts are always within a round. A later round can borrow a direction,
never a distance, fitted field, optimizer state or anatomical decision.
"""

from collections import defaultdict
from itertools import combinations

from . import pilot_adaptive_fit as policy
from .pilot_iterative_search import _gain


def _settings(receipt):
    return (receipt["basis_sha256"], receipt["movement_width"],
            tuple(sorted(receipt["red_weights"].items())))


def _axis(left, right, separate):
    """Recognize one physical change, including the coupled single-term case."""
    grid, width, values = left
    other_grid, other_width, others = right
    if grid != other_grid:
        return None
    if width != other_width:
        if values == others:
            return "width", (), width, other_width
        return None
    changed = tuple(k for (k, v), (_, w) in zip(values, others, strict=True) if v != w)
    if len(changed) != (1 if separate else len(values)):
        return None
    k = changed[0]
    return "weight", changed, dict(values)[k], dict(others)[k]


def _observations(stages, contract, center, cap, targets):
    """Group evidence by physical knob and mark. Never compare across seeds."""
    by_round = defaultdict(list)
    for row in stages:
        plan = row["plan"]
        if (row["status"] == "completed" and plan["purpose"] not in ("warm", "continue")
                and plan["iterations"] == cap
                and policy._qualified_trial(row["receipt"], contract)):
            by_round[plan["round_index"]].append(row)
    floor = contract["minimum_improvement"]
    for number, rows in by_round.items():
        for one, two in combinations(rows, 2):
            a, b = one["receipt"], two["receipt"]
            if (one["plan"]["seed"] != two["plan"]["seed"]
                    or a["iterations"] != b["iterations"]):
                continue
            x, y = _settings(a), _settings(b)
            if center not in (x, y):
                continue
            if center == y:
                a, b, x, y = b, a, y, x
            axis = _axis(x, y, contract["separate_weights"])
            if not axis:
                continue
            name, group, start, end = axis
            for key in group or targets:
                if key not in targets:
                    continue
                gain = _gain(a, b, key)
                if abs(gain) <= floor:
                    continue
                better, worse = (b, a) if gain > 0 else (a, b)
                direction = 1 if (end > start) == (gain > 0) else -1
                # A benefit that costs another mark cannot drive extrapolation.
                if not policy._dominates(better, worse):
                    direction = 0
                yield (name, group, key), (number, direction, abs(gain), _settings(worse))


def _next_value(axis, sign, width, weights, original):
    """One bounded step on an already supported axis."""
    name, group, _ = axis
    if name == "width":
        factor = 1 + .25 * sign
        if not .25 * original <= width * factor <= 1.25 * original:
            return None
        return factor, weights
    change = 2. if sign > 0 else .5
    new = tuple((k, v * change if k in group else v) for k, v in weights)
    if any(v not in policy.SEARCH_WEIGHTS for _, v in new):
        return None
    return 1., new


def reverse_weight(state, rows, last, center, keys):
    """Test the other side of a weight that worsened an isolated comparison."""
    if last is center or last not in rows or last["plan"]["purpose"] != "weight_probe":
        return None
    # Without a denser grid, reversing the first weight immediately can
    # trigger re-centering before the pilot ever compares movement widths.
    if not any(s["plan"]["purpose"] in ("motion_probe", "radius_probe")
               for s in state.stages):
        return None
    current = center["receipt"]
    settings = _settings(current)
    for axis, (_, sign, _, _) in _observations([center, last], state.contract, settings,
                                             center["plan"]["iterations"], keys):
        name, group, key = axis
        if name != "weight" or not sign or not policy._dominates(current, last["receipt"]):
            continue
        choice = _next_value(axis, sign, settings[1], settings[2],
                             state.baseline["movement_width"])
        if choice:
            return choice[1], group, key
    return None


def follow_history(state, center, keys, proposed):
    """After re-centering, use the new baseline to choose a single retest."""
    plan = center["plan"]
    if plan["round_index"] < 2 or plan["purpose"] != "baseline_probe":
        return None
    current = center["receipt"]
    seed = plan["seed"]
    settings = _settings(current)
    limits = state.contract["red_tolerances"]
    targets = {k for k in keys if seed["red_errors"][k] > limits[k]}
    if not targets:
        return None
    signals = defaultdict(list)
    directions = defaultdict(set)
    for axis, observation in _observations(state.stages, state.contract, settings,
                                           plan["iterations"], tuple(limits)):
        directions[axis[:2]].add(observation[1])
        if axis[2] in targets:
            signals[axis].append(observation)
    choices = []
    for axis, observations in signals.items():
        signs = directions[axis[:2]]
        if len(signs) != 1 or 0 in signs:
            continue
        # Do not extrapolate a past trend just because it helped once.
        # Only redirect a proposal that would revisit a measured loss.
        support = {r for r, _, _, worse in observations if worse == proposed}
        if not support:
            continue
        sign = next(iter(signs))
        step = _next_value(axis, sign, settings[1], settings[2],
                           state.baseline["movement_width"])
        if not step:
            continue
        name, group, key = axis
        # A failed check is not a measurement of a response. Avoid reusing
        # that exact combination for this hint even on a later starting fit.
        physical = (settings[0], settings[1] * step[0], step[1])
        if any(s["status"] == "completed"
               and not policy._qualified_trial(s["receipt"], state.contract)
               and _settings(s["receipt"]) == physical for s in state.stages):
            continue
        strength = min(item[2] for item in observations)
        choices.append((keys.index(key), -len(support), -strength, -max(support),
                        name, group, key, sign, step))
    if not choices:
        return None
    _, _, _, negative_round, name, group, key, sign, step = min(choices)
    return step, -negative_round, name, group, key, sign
