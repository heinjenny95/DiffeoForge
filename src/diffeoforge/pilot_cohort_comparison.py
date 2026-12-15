"""Descriptive comparison of verified, single-form pilot results.

A setting is a shared model and a fixed trial protocol. No fields are pooled and
a measured result never counts towards the common-model approval ledger.
"""

from dataclasses import dataclass
from math import isfinite

from diffeoforge.config import load_config
from diffeoforge.guided_density import controls_for
from diffeoforge.reference_attachment_comparison import METHODS, VERSION
from diffeoforge.reference_calibration import _canonical_hash
from diffeoforge.reference_guided_pilot import record


@dataclass(frozen=True)
class Setting:
    method: str
    attachment: float
    movement: float
    noise: float
    spacing: float
    controls: int
    grid: str
    template: str
    timepoints: int
    rk2: bool
    precision: str
    tolerance: float
    iterations: int
    start: str
    protocol: str


@dataclass(frozen=True)
class Observation:
    setting: Setting
    specimen: str
    intervals: dict
    issues: tuple[str, ...]


def _setting(snapshot, candidate):
    comparison = snapshot.attachment_comparison
    identifier = candidate.candidate_id
    config = load_config(candidate.config_path)
    model, runtime, optimization = config["model"], config["runtime"], config["optimization"]
    deformation = model["deformation"]
    method = comparison["methods"][identifier]
    if (method not in METHODS or model["attachment"]["type"] != method
            or not optimization["freeze_template"] or not optimization["freeze_control_points"]):
        return None
    controls = controls_for(comparison, identifier)
    refinement = comparison.get("refinement") or {}
    start = refinement.get("initialization") or ("saved" if refinement else "fresh")
    if start == "fresh" and deformation.get("initial_momenta"):
        start = "saved"
    # Keep nominally similar protocols apart even if the labels round identically.
    protocol = _canonical_hash(dict(
        optimization=optimization,
        execution={k: runtime.get(k) for k in (
            "backend", "device", "precision", "kernel_backend", "random_seed",
            "threads", "processes",
        )},
        sampling={k: comparison.get(k) for k in (
            "version", "samples_per_repeat", "repeats", "region_grid",
        )},
    ))
    setting = Setting(
        method, model["attachment"]["kernel_width"], deformation["kernel_width"],
        model["noise_std"], deformation["initial_control_point_spacing"],
        controls["count"], controls["sha256"], snapshot.plan.template_sha256,
        deformation["timepoints"], deformation["use_rk2"], runtime["precision"],
        optimization["convergence_tolerance"], comparison["iterations"], start, protocol,
    )
    if (not all(isfinite(x) and x > 0 for x in (
            setting.attachment, setting.movement, setting.noise, setting.spacing,
            setting.controls, setting.timepoints, setting.tolerance, setting.iterations))
            or not all(isinstance(s, str) and s for s in (setting.grid, setting.template))):
        raise ValueError("Missing pilot settings")
    return setting


def _intervals(row):
    """Same two-sample bounds as the method comparison, in original diagonals."""
    diagonal = row["diagonal"]
    repeats = row["repeats"]
    if len(repeats) != 2 or not isfinite(diagonal) or diagonal <= 0:
        raise ValueError("Invalid surface measurement")
    samples = {}
    for repeat in repeats:
        for key in ("p95", "p99", "regional_tail"):
            samples.setdefault(key, []).append(repeat[key] / diagonal)
        # Compare the same original-side cells, including sparse cells present
        # in only one repeat. The fitted-side cells move between reconstructions.
        for cell, data in repeat["regions"].items():
            if cell.startswith("0:"):
                samples.setdefault(cell, []).append(data["tail"] / diagonal)
    if any(not isfinite(d) or d < 0 for distances in samples.values() for d in distances):
        raise ValueError("Invalid paired distance")
    return {key: (min(v), max(v)) for key, v in samples.items()}


def _observe(snapshot, candidate, setting, target):
    metrics = candidate.metrics or {}
    detail = metrics.get("attachment_comparison") or {}
    subjects = detail.get("subjects") or {}
    if (candidate.status != "completed" or metrics.get("completed") is not True
            or metrics.get("fit_scope") != "full_targets" or detail.get("version") != VERSION
            or metrics.get("subject_reconstruction_count") != 1 or set(subjects) != {target}):
        return Observation(setting, target, {}, ("no complete result",))
    row = subjects[target]
    try:
        intervals = _intervals(row)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return Observation(setting, target, {}, ("incomplete distances",))
    issues = []
    stop = metrics.get("optimizer_stop_signal")
    if (metrics.get("converged") is not True
            or stop not in {"tolerance_threshold", "lbfgs_tolerance"}
            or metrics.get("maximum_iterations") != setting.iterations):
        issues.append("provisional")
    if (metrics.get("invalid_face_count") != 0 or row.get("warnings") != []
            or (row.get("ordinary_quality") or {}).get("passed") is not True
            or (row.get("refinement_guard") or {}).get("severe")):
        issues.append("checks incomplete or flagged")
    decision = snapshot.visual_reviews.get(candidate.candidate_id)
    if decision is not True:
        issues.append("needs improvement" if decision is False else "awaiting review")
    return Observation(setting, target, intervals, tuple(issues))


def _ordinary(snapshot):
    info, comparison = record(snapshot), snapshot.attachment_comparison
    strategy = info.get("strategy") or {}
    return (info["phase"] != "joint" and snapshot.plan.pilot_subject_count == 1
            and comparison.get("version") == VERSION and not comparison.get("regional_objective")
            and not comparison.get("early_density_comparison")
            and not strategy.get("approved_projection")
            and (strategy.get("common_multiscale") or {}).get("stage") != "capture")


def prepare(snapshot, verified_batches):
    """Use only the snapshots already verified by guided_strategy.state.

    Older pilots may lack the details required for this optional display. The
    regular lineage, integrity and eligibility checks run before this function.
    """
    try:
        return _collect(snapshot, verified_batches)
    except InterruptedError:
        raise
    except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def _collect(snapshot, verified_batches):
    info = record(snapshot)
    if not info or not info.get("history") or len(set(info.get("pilot_order", ()))) < 2:
        return None
    batches = {b.study_directory: b for b in verified_batches if _ordinary(b)}
    if len({record(b)["target"] for b in batches.values()
            if any(c.status == "completed" for c in b.candidates)}) < 2:
        return None
    observations, subjects = [], {}
    for batch in batches.values():
        source = record(batch)
        if (source["origin"] != info["origin"] or source["pilot_order"] != info["pilot_order"]
                or batch.attachment_comparison["source_manifest_sha256"]
                != snapshot.attachment_comparison["source_manifest_sha256"]):
            return None
        target = source["target"]
        subject, = batch.plan.selected_pilot_subjects
        if (subject.filename != target or target not in info["pilot_order"]
                or subjects.setdefault(target, subject.sha256) != subject.sha256):
            return None
        for candidate in batch.candidates:
            setting = _setting(batch, candidate)
            if setting:
                observations.append(_observe(batch, candidate, setting, target))
    return compare(tuple(info["pilot_order"]), observations)


def _matched(settings):
    return (all(s.start == "fresh" for s in settings)
            and len({(s.template, s.protocol, s.iterations, s.timepoints, s.rk2, s.precision)
                     for s in settings}) == 1)


def _advantage(first, second):
    """As in the method comparison, one local regression vetoes a preference."""
    better = False
    for target, row in first.items():
        other = second[target].intervals
        if row.intervals.keys() != other.keys():
            return False
        for key, (_, high) in row.intervals.items():
            low = other[key][0]
            if high > low + 1e-6:
                return False
            better |= high + 1e-6 < low
    return better


def contrast(order, first, second):
    """Describe a selected pair without ranking settings on different forms."""
    if not _matched((first["setting"], second["setting"])):
        return dict(status="unmatched")
    a, b = first["results"], second["results"]
    paired = [name for name in order if name in a and name in b
              and a[name].intervals and b[name].intervals]
    if len(paired) < 2:
        return dict(status="insufficient")
    if any(a[name].issues or b[name].issues for name in paired):
        return dict(status="review")
    if any(a[name].intervals.keys() != b[name].intervals.keys() for name in paired):
        return dict(status="unmatched")
    left = {n: a[n] for n in paired}
    right = {n: b[n] for n in paired}
    for side, other, setting in ((left, right, first), (right, left, second)):
        if _advantage(side, other):
            return dict(status="advantage" if len(paired) == len(order) else "partial",
                        setting=setting["setting"], paired=len(paired))
    # Distinguish opposite effects between forms or between global and local fit
    # from differences that cannot be separated from resampling variability.
    signs = set()
    for name in paired:
        for key, (low, high) in a[name].intervals.items():
            other_low, other_high = b[name].intervals[key]
            if high + 1e-6 < other_low:
                signs.add(-1)
            if other_high + 1e-6 < low:
                signs.add(1)
    return dict(status="tradeoff" if len(signs) == 2 else "mixed")


def compare(order, observations):
    """Keep the most recent attempt per form. Never select a best retry."""
    groups = {}
    for row in observations:
        group = groups.setdefault(row.setting, {})
        group[row.specimen] = row
    if len({name for group in groups.values() for name, row in group.items()
            if row.intervals}) < 2:
        return None
    rows = []
    for setting, group in groups.items():
        measured = {name: group[name] for name in order if name in group and group[name].intervals}
        worst = max(measured, key=lambda n: measured[n].intervals["p95"][1], default=None)
        rows.append(dict(
            setting=setting, results=group, worst=worst,
            missing=tuple(name for name in order if name not in measured),
        ))

    # Legacy and learned starts remain descriptive. Different retained fields,
    # stopping rules or budgets cannot isolate the effect of model settings.
    winner = None
    if any(row["missing"] for row in rows):
        status = "missing"
    elif len(groups) < 2:
        status = "single"
    elif not _matched(groups):
        status = "unmatched"
    elif any(row.issues for group in groups.values() for row in group.values()):
        status = "review"
    else:
        winner = next((s for s, group in groups.items() if all(
            _advantage(group, other) for key, other in groups.items() if key != s
        )), None)
        status = "advantage" if winner else "mixed"
    return dict(order=order, rows=rows, winner=winner, status=status)
