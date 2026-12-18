"""Paired surface comparisons. No diagnostic result changes the approval ledger."""

import math

from diffeoforge.anatomy_retention import _change
from diffeoforge.anatomy_retention_material import LIMIT_PERCENT, METRICS


def _interval(pair):
    if pair is None:
        return None
    if (len(pair) != 2 or not all(type(x) in (float, int) and math.isfinite(x) for x in pair)
            or not 0 <= pair[0] <= pair[1]):
        raise ValueError("Invalid distance interval in the shared comparison.")
    return tuple(pair)


def _measures(result):
    values = {}
    for row in result["retention"]["rows"]:
        key = (row["area"], row["metric"])
        if key in values:
            raise ValueError("Duplicate shared comparison distance.")
        values[key] = (_interval(row["approved"]), _interval(row["observed"]))
    if not {(None, "p95"), (None, "p99")} <= values.keys():
        raise ValueError("The shared comparison is missing whole-surface measurements.")
    return values


def compare(current, proposed):
    """Use both sampling repeats. A better average cannot offset a lost anatomical area."""
    for k in ("target", "original_sha256", "approved_reference", "template_sha256",
              "control_points_sha256"):
        if not current.get(k) or current[k] != proposed.get(k):
            raise ValueError("The comparison needs matching originals, references and controls.")
    left, right = _measures(current), _measures(proposed)
    if left.keys() != right.keys():
        raise ValueError("The two probes cover different anatomical measurements.")
    checks = proposed["numerical_checks"]
    passed = checks.get("passed") is True
    approved_loss = proposed["retention"]["status"] == "regression"
    unknown = any(r["retention"]["status"] not in {"comparable", "regression"}
                  or r["retention"]["warnings"] for r in (current, proposed))
    changes = set()
    affected = {}
    for (area, metric), (baseline, before) in left.items():
        anchor, after = right[area, metric]
        if anchor != baseline:
            raise ValueError("The approved distances changed between probes.")
        if not all((baseline, before, after)):
            unknown = True
            continue
        if metric in METRICS:
            approved_loss |= after[1] > LIMIT_PERCENT
            outcome = "worse" if after[1] > LIMIT_PERCENT else "unclear"
        else:
            approved_loss |= _change(baseline, after) == "worse"
            outcome = _change(before, after)
        changes.add(outcome)
        if area is not None:
            affected.setdefault(area, set()).add(outcome)

    def peak(interval):
        return interval[1] if interval else None

    improved = "better" in changes
    worse = "worse" in changes
    mixed = improved and worse
    blocked = unknown or approved_loss or not passed or worse
    status = ("Incomplete" if unknown else "Mixed" if mixed else "Worse" if worse
              else "Keep current" if blocked
              else "Better" if improved else "No clear gain")
    gains = sum("better" in v and "worse" not in v for v in affected.values())
    losses = sum("worse" in v for v in affected.values())
    detail = []
    if unknown:
        detail.append("Incomplete comparison.")
    if approved_loss:
        detail.append("The proposal loses detail or surface agreement vs the individual fit.")
    if not passed:
        count = checks.get("new_intersection_faces")
        detail.append(f"New intersection flags on {count} faces." if count
                      else "Numerical checks failed.")
    if worse:
        detail.append("At least one distance increased vs the current setting.")
    if not detail:
        detail.append("Both samples support a gain." if improved
                      else "No clear improvement across both samples.")
    detail.append("P95 shows the higher of two measurements.")
    return dict(target=current["target"], approved=peak(left[None, "p95"][0]),
                current=peak(left[None, "p95"][1]), trial=peak(right[None, "p95"][1]),
                marked=f"{gains} better · {losses} worse" if affected else "—",
                qc="Failed" if not passed else "Incomplete" if unknown else
                "Loss vs approved" if approved_loss else "Passed",
                detail=" ".join(detail), status=status, veto=blocked,
                improved=improved, worse=worse)


def verdict(rows, targets, *, paused=False, stopped=False):
    """Keep the incumbent on ties, partial comparisons, QC failures or conflicts."""
    if len(set(targets)) != len(targets) or [r["target"] for r in rows] != targets[:len(rows)]:
        raise ValueError("Comparison results do not match the pilot order.")
    complete = len(rows) == len(targets) >= 2 and not (paused or stopped)
    better = any(r["improved"] for r in rows)
    worse = any(r["worse"] for r in rows)
    veto = any(r["veto"] for r in rows)
    conflict = better and worse
    recommend = complete and not veto and rows[0]["improved"]
    if stopped:
        message = "Stopped. Current settings retained."
    elif paused:
        message = ("Keep current settings. A check failed or a distance worsened. "
                   "The comparison is incomplete.")
    elif not complete:
        message = "Incomplete comparison. Keep current settings."
    elif conflict:
        message = "Keep current settings. Gains in some measurements come with losses in others."
    elif veto:
        message = "Keep current settings. The proposal did not pass all checks."
    elif recommend:
        message = ("The proposed setting improved the target with no confirmed loss on other "
                   "specimens. Full fits still need review.")
    else:
        message = "Keep current settings. There was no clear gain for the target specimen."
    return dict(rows=rows, complete=complete, recommend=recommend, stopped=stopped, paused=paused,
                conflict=conflict, message=message)
