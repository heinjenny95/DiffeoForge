"""Compare saved directional measurements only on their exact starting surface."""

import math

from diffeoforge.pilot_region_scope import label


def _distance(row, key):
    samples = [repeat.get(key) for repeat in row.get("repeats", [])]
    if len(samples) == 2 and all(
        type(x) in (float, int) and math.isfinite(x) and x >= 0 for x in samples
    ):
        return max(samples)
    return None


def _change(left, right, key, *, relative):
    start, end = _distance(left, key), _distance(right, key)
    if start is None or end is None:
        return "unavailable"
    if relative:
        if start == 0:
            return "unchanged" if end == 0 else "increased from zero"
        return f"{100 * (end - start) / start:+.2f}%"
    return f"{100 * (end - start) / left['diagonal']:+.2f} pp"


def area_changes(feedback, subject, *, relative=False, automatic=False):
    before = (feedback or {}).get("baseline", [])
    after = (subject.get("marked_regions") or {}).get("measurements", [])
    improve, retain = [], []
    if len(before) != len(after):
        return improve, retain
    quality = subject.get("regional_quality") or {}
    fixed = quality.get("fixed_protection") or {}
    checks = {row["region"]: row.get("passed") for row in fixed.get("regions", [])
              if type(row.get("region")) is int}
    fixed_index = -1
    for index, (left, right) in enumerate(zip(before, after, strict=True)):
        area = left.get("region") or {}
        # The protection report numbers only fixed marks, even when red
        # and fixed marks are interleaved in the original review.
        if area.get("purpose") == "fixed":
            fixed_index += 1
        diagonal = left.get("diagonal")
        if (not area or area != right.get("region")
                or type(diagonal) not in (int, float) or not math.isfinite(diagonal)
                or diagonal <= 0 or diagonal != right.get("diagonal")):
            continue
        distances = " / ".join(
            _change(left, right, key, relative=relative)
            for key in ("original_to_fit_p95", "fit_to_original_p95")
        )
        result = f"{index + 1 if automatic else label(index)} · {distances}"
        if area.get("purpose", "problem") == "problem":
            improve.append(result)
        elif area["purpose"] == "fixed":
            checked = checks.get(fixed_index)
            state = ("within limit" if checked is True else "exceeded limit"
                     if checked is False else "movement unverified")
            retain.append(f"{result} ({state})")
    return improve, retain


def review_summary(snapshot, identifier, comparison, trial, *, inherited=False):
    """Keep the saved trial's baseline separate from later manual selections."""
    from diffeoforge.desktop.pilot_adaptive_display import automatic_areas
    from diffeoforge.reference_guided_pilot import record

    info = record(snapshot) or {}
    feedback = info.get("feedback") or {}
    automatic = inherited or automatic_areas(info)
    identity = ("directory", "manifest_sha256", "candidate_id", "target", "binding")
    if not all(feedback.get(k) and feedback[k] == comparison.get(k) for k in identity):
        return ""
    candidate = next(c for c in snapshot.candidates if c.candidate_id == identifier)
    subjects = (candidate.metrics or {}).get("attachment_comparison", {}).get("subjects", {})
    subject = subjects.get(comparison["target"], {})
    improve, retain = area_changes(feedback, subject, relative=True, automatic=automatic)
    if not (improve or retain):
        return ""
    rows = [f"P95 change vs {trial} · Original → fit / fit → original · Negative means closer"]
    if improve:
        rows.append(("Detected   " if automatic else "Improve   ") + "     |     ".join(improve))
    if retain:
        rows.append("Retain   " + "     |     ".join(retain))
    return "\n".join(rows)


def add_review_progress(layout, context, saved):
    """Keep the original comparison visible, but never assign it to another fit."""
    from PySide6.QtWidgets import QLabel

    text = context.get("area_summary")
    if not text:
        return
    summary = QLabel(text)
    summary.setWordWrap(True)
    summary.setObjectName("reviewAreaChanges")
    summary.setToolTip(
        "Each change compares the larger of two P95 surface distances with its starting value. "
        "The movement limit checks how far the protected vertices moved."
    )
    layout.addWidget(summary)
    if saved is not None:
        def update(*_args):
            pair = saved.choice.currentData()
            matches = (
                pair and str(pair.reconstruction_path) == context["comparison_reconstruction_path"]
                and pair.reconstruction_sha256 == context["comparison_reconstruction_sha256"]
            )
            summary.setVisible(not saved.toggle.isChecked() or bool(matches))

        saved.toggle.toggled.connect(update)
        saved.choice.currentIndexChanged.connect(update)
        update()
