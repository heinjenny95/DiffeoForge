"""Describe the retained fit and measured trade-offs without changing its status."""

from itertools import combinations

from . import pilot_adaptive_fit as policy
from .pilot_iterative_search import _gain, _group
from .pilot_response_search import area_name, coordinate, matched


def _conflict(row, key, contract):
    seed, after = row["plan"]["seed"], row["receipt"]
    if (not after["finite"] or after.get("native_accepted") is not True
            or not after["iterations"]
            or _gain(seed, after, key) <= contract["minimum_improvement"]):
        return None
    flags = set(after.get("quality_warnings", ()))
    fixed = [area_name(k) for k, limit in contract["green_limits"].items()
             if after["green_errors"][k] > limit]
    if fixed:
        return "protected area " + ", ".join(fixed) + " moved beyond its limit"
    if (after["outside_error"] > contract["outside_limit"]
            or flags & {"outside_preserved", "explicit_fixed_preserved", "shape_preserved",
                        "transition_preserved"}):
        return "a protection check failed"
    if "no_new_intersection_flags" in flags:
        return "new intersection flags appeared"
    if "spatial_resolution_sufficient" in flags:
        return "surface resolution was insufficient"
    if not policy._qualified_trial(after, contract):
        return "numerical checks did not pass"
    worse = [area_name(k) for k, value in seed["red_errors"].items()
             if after["red_errors"][k] > value]
    if worse:
        return "error increased at " + ", ".join(worse)
    return None


def _contrast(rows, key, floor):
    """Report one observed contrast, never infer an anatomical cause."""
    best = None
    for earlier, later in combinations(rows, 2):
        a, b = coordinate(earlier), coordinate(later)
        different = [i for i in range(3) if a[i] != b[i]]
        if len(different) != 1:
            continue
        axis = different[0]
        if axis == 2:
            changed = [k for k, v in a[2] if dict(b[2])[k] != v]
            if key not in changed:
                continue
            name = "Area weight" if len(changed) == 1 else "Joint weights"
        else:
            name = ("Control grid", "Movement width")[axis]
        gain = _gain(earlier["receipt"], later["receipt"], key)
        if abs(gain) > floor and (best is None or abs(gain) > abs(best[0])):
            best = gain, name, earlier["receipt"], later["receipt"]
    if not best:
        return ""
    gain, name, a, b = best

    def value(r):
        if name == "Control grid":
            return r["control_count"]
        if name == "Movement width":
            return r["movement_width"]
        return r["red_weights"][key]

    return (f"{name} {value(a):.3g} → {value(b):.3g} · P95 {a['red_errors'][key]:.3g} "
            f"→ {b['red_errors'][key]:.3g} ({-gain:+.1%}) "
            f"· {a['iterations']} / {b['iterations']} iterations.")


def _within(before, after, key, floor):
    start = before["red_errors"][key]
    return start * (1 - floor) <= after["red_errors"][key] <= start * (1 + floor)


def report(state, *, joint=False):
    if (not state.stages or state.held
            or any(p["status"] != "completed" for p in state.stages)):
        return []
    contract, retained = state.contract, state.best_feasible
    probes = _group(state)
    rows = matched(probes, contract)
    floor = contract["minimum_improvement"]
    index = state.stages[-1]["plan"]["round_index"]
    recent = [row for row in state.stages if row["plan"]["round_index"] == index]
    notes = []

    def order(k):
        return (0, int(k[1:])) if k.startswith("R") and k[1:].isdigit() else (1, k)

    for key in sorted(contract["red_tolerances"], key=order):
        target = contract["red_tolerances"][key]
        value = retained["red_errors"][key]
        initial = state.baseline["red_errors"][key]
        flat = (len(rows) >= 3 and all(
            row["plan"]["seed"]["red_errors"][key] > target
            and row["receipt"]["red_errors"][key] > target
            and _within(row["plan"]["seed"], row["receipt"], key, floor)
            for row in rows))
        # A later continuation can invalidate a previously flat response.
        if flat and retained not in [r["receipt"] for r in rows]:
            flat = _within(rows[0]["plan"]["seed"], retained, key, floor)
        conflict = next((msg for row in reversed(recent)
                         if (msg := _conflict(row, key, contract))), None)
        if value <= target:
            status = "Target met"
            advice = "Check the anatomy before accepting."
        elif conflict and (flat or _gain(state.baseline, retained, key) <= floor):
            status = "Trade-off"
            advice = "Review the affected surfaces before another test."
        elif flat:
            status = "Little change"
            advice = (f"Within {floor:.1%} of the round start across {len(rows)} checked settings. "
                      "Check the mark and template detail before repeating.")
        elif _gain(state.baseline, retained, key) > floor:
            status = "Improved"
            advice = "Still above target. Inspect the remaining gap."
        else:
            status = "Above target"
            advice = "No clear improvement yet."
        metric = "Patch P95" if joint else "P95"
        parts = [f"{area_name(key)} · {status} · {metric} {initial:.3g} → {value:.3g} "
                 f"(target ≤{target:.3g}).", advice]
        if conflict and value > target:
            parts.append(f"A trial reduced the error here, but {conflict}.")
        pair = retained.get("red_directions", {}).get(key)
        if pair:
            forward, reverse = pair["original_to_fit_p95"], pair["fit_to_original_p95"]
            parts.append(f"Original to fit {forward:.3g} · fit to original {reverse:.3g}.")
            if joint and reverse > target >= forward:
                parts.append("Check the fitted patch boundary. It can extend past the mark "
                             "even when the full surfaces match.")
            elif joint and forward > target >= reverse:
                parts.append("Check the original tip and the fitted patch boundary. "
                             "The patch may cover only part of the mark.")
            elif forward > target >= reverse:
                parts.append("Look for a missed projection on the original.")
            elif reverse > target >= forward:
                parts.append("Check where the reconstruction extends beyond the original.")
        contrast = _contrast(rows, key, floor)
        if contrast:
            parts.append(contrast)
        notes.append(dict(area=area_name(key), status=status, text=" ".join(parts)))
    return notes
