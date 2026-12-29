"""Shared descriptions for live and verified joint atlas observations."""

TERMINAL_REASONS = {
    "morphospace_stable": "Morphospace stability criterion met",
    "native_tolerance": "Optimizer tolerance reached",
    "iteration_limit": "Iteration limit reached",
    "line_search_exhausted": "Line search exhausted",
    "numerical_stagnation": "Numerical stagnation (changes below resolution)",
    "optimizer_callback": "Optimizer stopped by its callback",
    "numerical_failure": "Numerical failure",
    "backend_failure": "Backend failure",
    "cancelled": "Cancelled",
}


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
