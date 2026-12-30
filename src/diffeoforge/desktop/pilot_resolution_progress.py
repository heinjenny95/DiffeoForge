"""Plain-language progress and results for a fixed pilot deformation."""

import math
from collections.abc import Mapping


def _percent(value: float) -> str:
    return f"{100 * value:.3g}%"


def _measurement(label: str, value: float, limit: float) -> str:
    shown, threshold = _percent(value), _percent(limit)
    if shown == threshold and value != limit:
        # Rounding must never turn a value just above its limit into an apparent pass.
        shown = ("just over " if value > limit else "just under ") + threshold
    return f"{label} {shown} (limit {threshold})"


def resolution_summary(receipt: Mapping | None) -> str:
    """Summarize verified evidence only for the fit to which it belongs."""
    from diffeoforge.reference_pilot_completion import integration_failures

    if not receipt:
        return ""
    try:
        # Keep the existing decision, including geometry and roundtrip checks.
        # A legacy numerical_pass also covers optimizer changes and is distinct.
        failures = integration_failures(receipt)
        pairs = receipt["integration"]
        (a, b), (c, d) = sorted(tuple(map(int, key.split("->"))) for key in pairs)
        if not (1 < a < b == c < d):
            return ""
        limits = receipt["criteria"]
        if any(not math.isfinite(value) or value < 0 for value in limits.values()):
            return ""
        measurements = []
        for key, label in (("rms", "RMS"), ("p95", "P95"), ("maximum", "Maximum")):
            worst = max(row[key] for subjects in pairs.values() for row in subjects.values())
            measurements.append(_measurement(label, worst, limits["integration_" + key]))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return ""
    result = "failed" if failures else "passed"
    if receipt.get("valid_geometry") is not True:
        result += " (invalid geometry or incomplete cohort)"
    elif any(reason.startswith("roundtrip ") for reason in failures):
        result += " (the original grid did not reproduce the saved fit)"
    return (
        f"Time resolution {result} · {a} → {b} → {d} time points. "
        "Largest shifts across both comparisons as % of each specimen’s bounding-box diagonal. "
        + " · ".join(measurements)
    )


def resolution_labels(event: Mapping) -> tuple[str, str] | None:
    """Return labels only for the pilot check, leaving other surface replays alone."""
    phase = event.get("phase")
    if phase in ("integration_cached", "integration_measured"):
        summary = resolution_summary(event.get("resolution_receipt"))
        if not summary:
            return None
        if phase == "integration_cached":
            return "Reusing verified time-resolution check", f"No computation needed. {summary}"
        outcome, _, detail = summary.partition(" · ")
        return outcome, detail

    counts = event.get("resolution_counts")
    current = event.get("timepoints")
    if (phase != "fixed_shooting" or not isinstance(counts, (tuple, list)) or len(counts) != 3
            or any(type(n) is not int for n in counts) or not 1 < counts[0] < counts[1] < counts[2]
            or current not in counts):
        return None
    index = counts.index(current)
    if index == 0:
        activity = f"Time resolution · {current} time points"
        detail = (
            "Replaying the saved deformation to record the final positions of mesh points. "
            f"The first comparison uses {current} → {counts[1]} time points."
        )
    else:
        activity = f"Time resolution · {counts[index - 1]} → {current} time points"
        detail = (
            "Replaying the same deformation with smaller time steps to compare "
            "the final positions of mesh points."
        )
    progress = []
    total, completed = event.get("total_subjects"), event.get("completed_subjects")
    if type(total) is int and total > 1 and type(completed) is int and 0 <= completed <= total:
        progress.append(f"{completed} / {total} specimens written")
    elapsed = event.get("elapsed_seconds")
    if type(elapsed) in (float, int) and math.isfinite(elapsed) and elapsed >= 0:
        duration = f"{elapsed / 60:.1f} min" if elapsed >= 60 else f"{int(elapsed)} s"
        progress.append(f"{duration} this step")
    return activity, " ".join((detail, " · ".join(progress))).strip()
