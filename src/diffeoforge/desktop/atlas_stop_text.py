"""Shared descriptions for live and verified joint atlas observations."""

from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_CONVERGENCE,
    GRADIENT_CONVERGENCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
)

RULE_LABELS = {
    DEFORMETRICA_CONVERGENCE: "Deformetrica convergence",
    GRADIENT_CONVERGENCE: "Gradient convergence",
    MORPHOSPACE_STABILITY: "Morphospace stability",
    ITERATION_TARGET: "Fixed iteration limit",
}

STABILITY_CHECK = (
    "Every 25 accepted joint iterations, compare pairwise shape distances over the "
    "200- and 400-iteration windows. Both must show less than 1% change for the cohort "
    "and less than 2% for every specimen."
)

RULE_DETAILS = {
    DEFORMETRICA_CONVERGENCE: (
        "The original Deformetrica 4.3 test compares the latest objective change with the "
        "change since the start. The Float64 optimizer stays active. Its trajectory can "
        "differ from historical Deformetrica runs."
    ),
    GRADIENT_CONVERGENCE: (
        "The scaled gradient must reach or fall below the gradient tolerance. "
        "The standard gradient tolerance is 10⁻⁶."
    ),
    MORPHOSPACE_STABILITY: (
        STABILITY_CHECK + " Stability alone cannot establish numerical optimality, "
        "anatomical accuracy or biological validity."
    ),
    ITERATION_TARGET: (
        "The joint fit runs to the requested accepted iteration even if other criteria "
        "are met earlier. Stationarity, cancellation or a technical stop can end it sooner."
    ),
}

OLDER_SEARCH_ADVICE = (
    "For runs before v303, start a new atlas from the saved pilot to use the updated search."
)

TERMINAL_REASONS = {
    "morphospace_stable": "Morphospace stability criterion met",
    "native_tolerance": "Optimizer tolerance reached",
    "iteration_limit": "Iteration limit reached",
    "line_search_exhausted": "Line search exhausted",
    "numerical_stagnation": "Numerical stagnation (changes below resolution)",
    "exact_stationarity": "Gradient is zero · selected criterion unmet",
    "optimizer_callback": "Optimizer stopped by its callback",
    "numerical_failure": "Numerical failure",
    "backend_failure": "Backend failure",
    "cancelled": "Cancelled",
}


def reason_label(reason, mode):
    if reason == "line_search_exhausted" and mode == MORPHOSPACE_STABILITY:
        return "Line search exhausted · morphospace stability unconfirmed"
    if reason == "iteration_limit" and mode == MORPHOSPACE_STABILITY:
        return "Iteration limit reached · stability criterion unmet"
    if reason == "native_tolerance" and mode in (DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE):
        return RULE_LABELS[mode] + " criterion met"
    return TERMINAL_REASONS[reason]


def incomplete_atlas_warning(review):
    """Keep unmet stopping criteria visible after export, visual review and PCA."""
    if review is None or review.engine_route != "deformetrica_reference":
        return ""
    reason = getattr(review, "optimizer_termination_reason", None)
    stability_cap = (
        reason == "iteration_limit" and review.atlas_stop_mode == MORPHOSPACE_STABILITY
    )
    if not stability_cap and reason not in {
        "line_search_exhausted", "numerical_stagnation", "exact_stationarity",
        "optimizer_callback", "unverified_stop", "numerical_failure", "backend_failure",
    }:
        return ""
    if reason == "unverified_stop":
        return "Atlas stop unverified. Check the original run before interpreting any results."
    label = review.atlas_stop_label or TERMINAL_REASONS[reason]
    state = "accepted" if review.optimizer_last_logged_iteration is not None else "last logged"
    advice = "Check the stop details before using these results."
    if reason == "line_search_exhausted":
        advice = "The optimizer found no acceptable step. " + OLDER_SEARCH_ADVICE
    elif stability_cap:
        advice = "Continue from the saved checkpoint to check morphospace stability."
    return (
        f"Atlas incomplete · {state} iteration {review.optimizer_cycles_completed:,}. "
        f"{label}. {advice} Reconstructions and PCA are for diagnosis only."
    )


def rule_text(policy):
    label = RULE_LABELS[policy["mode"]]
    if "tolerance" in policy:
        return f"{label} · tolerance {policy['tolerance']}"
    if policy.get("unlimited_iterations"):
        return label + " · no iteration limit"
    return label


def criterion_label(key):
    if key == MORPHOSPACE_STABILITY:
        return RULE_LABELS[key]
    if key.startswith("iteration_target_"):
        return "Fixed iteration limit " + key.removeprefix("iteration_target_")
    name, value = key.split("_", 1)
    tolerance = {"1e-4": "10⁻⁴", "1e-6": "10⁻⁶"}.get(value, value)
    return f"{name.capitalize()} {tolerance}"


def criteria_summary(data, *, completed=False):
    """Keep earlier stages visible without inventing their unobserved first hits."""
    origin = data["joint_origin_iteration"]
    lines = []
    for key, start in data["tracking"].items():
        iteration = data["hits"].get(key)
        if iteration is not None:
            caption = "Observed at iteration" if start > origin else "Iteration"
            status = f"{caption} {iteration:,}"
        elif completed:
            status = "Not reached" if key in data["evaluated"] else "Not evaluable"
        else:
            status = "In progress"
        if start > origin:
            status += f" · unknown before {start:,}"
        mark = "✓" if iteration is not None else "○"
        lines.append(f"{mark} {criterion_label(key)}   {status}")
    return "\n".join(lines)


def joint_progress(mode, tolerance, maximum, row):
    iteration = row["iteration"]
    if mode == ITERATION_TARGET:
        return f"{iteration:,} of {maximum:,} accepted iterations · {maximum - iteration:,} left"
    if mode == DEFORMETRICA_CONVERGENCE:
        measure = row["relative_change"]
        label = "Relative objective change"
        missing = "undefined"
        operator = "<"
    else:
        measure = row["gradient_measure"]
        label = "Scaled gradient"
        missing = "unavailable"
        operator = "≤"
    value = str(measure) if measure is not None else missing
    return f"{label} {value} · target {operator} {tolerance} · iteration {iteration:,}"


def provisional(row):
    return (row["window_iterations"] < 200
            or row.get("long_window", {}).get("window_iterations", 0) < 400)


def stability_note(row, *, historical=False):
    if historical:
        rule = ("The short window alone could end this run before 400 joint iterations."
                if "long_window" in row else "Only the 200-iteration window was required.")
        return "Historical rule v1. " + rule
    if provisional(row):
        return "Provisional stability assessment. Full 200- and 400-iteration windows are required."
    if any(w["status"] != "measured" for w in (row, row["long_window"])):
        return "Stability could not be verified in both windows."
    return ""


def change_percent(value, threshold):
    """Keep distinct results on opposite sides of a strict limit distinguishable."""
    formatted = f"{value:.4g}"
    if float(formatted) == threshold and value != threshold:
        formatted = repr(value)
    return formatted + "%"
