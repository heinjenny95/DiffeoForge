"""Descriptive comparison of verified, single-form pilot results.

A setting is a shared model and a fixed trial protocol. No fields are pooled and
a measured result never counts towards the common-model approval ledger.
"""

from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations
from math import isfinite
from pathlib import Path

from diffeoforge.config import load_config
from diffeoforge.guided_density import controls_for
from diffeoforge.reference_attachment_comparison import METHODS, SAMPLES, VERSION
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
    samples: tuple | None = None


def _setting(snapshot, candidate):
    comparison = snapshot.attachment_comparison
    identifier = candidate.candidate_id
    config = load_config(candidate.config_path)
    model, runtime, optimization = config["model"], config["runtime"], config["optimization"]
    deformation = model["deformation"]
    method = comparison["methods"][identifier]
    controls = controls_for(comparison, identifier)
    declared, = (c.values for c in snapshot.current_stage.candidates
                 if c.candidate_id == identifier)
    if (method not in METHODS or model["attachment"]["type"] != method
            or optimization["freeze_template"] is not True
            or optimization["freeze_control_points"] is not True
            or optimization["max_iterations"] != comparison["iterations"]
            or declared["attachment_kernel_width"] != model["attachment"]["kernel_width"]
            or declared["deformation_kernel_width"] != deformation["kernel_width"]
            or declared["noise_std"] != model["noise_std"]
            or controls["spacing"] != deformation["initial_control_point_spacing"]
            or Path(deformation["initial_control_points"])
            != snapshot.study_directory / controls["copy"]):
        # Dropping just this candidate could resurrect a superseded result
        # or leave an apparent winner when a rival's metadata is incomplete.
        raise ValueError("The saved trial does not match the declared settings")
    refinement = comparison.get("refinement") or {}
    start = refinement.get("initialization") or ("saved" if refinement else "fresh")
    if start == "fresh" and (deformation.get("initial_momenta")
                             or deformation.get("initial_momenta_subjects")):
        start = "saved"
    # Keep nominally similar protocols apart even if the labels round identically.
    protocol = _canonical_hash(dict(
        optimization={k: v for k, v in optimization.items()
                      if k not in {"print_every_n_iterations", "save_every_n_iterations"}},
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


def _distance(value):
    return type(value) in (float, int) and isfinite(value) and value >= 0


def _intervals(row):
    """Same two-sample bounds as the method comparison, in original diagonals."""
    diagonal = row["diagonal"]
    repeats = row["repeats"]
    if len(repeats) != 2 or not _distance(diagonal) or diagonal == 0:
        raise ValueError("Invalid surface measurement")
    samples = {}
    for repeat in repeats:
        if repeat["p95"] > repeat["p99"]:
            raise ValueError("Invalid distance quantiles")
        for key in ("p95", "p99", "regional_tail"):
            if not _distance(repeat[key]):
                raise ValueError("Invalid surface distance")
            samples.setdefault(key, []).append(repeat[key] / diagonal)
        # Compare the same original-side cells, including sparse cells present
        # in only one repeat. The fitted-side cells move between reconstructions.
        for cell, data in repeat["regions"].items():
            if not _distance(data["tail"]):
                raise ValueError("Invalid regional distance")
            if cell.startswith("0:"):
                samples.setdefault(cell, []).append(data["tail"] / diagonal)
    if any(not isfinite(d) or d < 0 for distances in samples.values() for d in distances):
        raise ValueError("Invalid paired distance")
    return {key: (min(v), max(v)) for key, v in samples.items()}


def _samples(row):
    """Same original, seeds and grid imply identical cell support per repeat."""
    counts = []
    for repeat in row["repeats"]:
        original, totals = [], [0, 0]
        cells = repeat["regions"]
        for cell, data in cells.items():
            side, _, index = cell.partition(":")
            count = data.get("count")
            if (side not in {"0", "1"} or not index.isdecimal() or int(index) >= 64
                    or type(count) is not int or count < 1):
                return None
            totals[int(side)] += count
            if side == "0":
                original.append((cell, count))
        if (totals != [SAMPLES, SAMPLES]
                or max(data["tail"] for data in cells.values()) != repeat["regional_tail"]):
            return None
        counts.append(tuple(sorted(original)))
    return (row["diagonal"], *counts)


def _observe(snapshot, candidate, setting, target):
    metrics = candidate.metrics or {}
    detail = metrics.get("attachment_comparison") or {}
    subjects = detail.get("subjects") or {}
    if (candidate.status != "completed" or metrics.get("completed") is not True
            or metrics.get("fit_scope") != "full_targets" or detail.get("version") != VERSION
            or type(metrics.get("subject_reconstruction_count")) is not int
            or metrics["subject_reconstruction_count"] != 1 or set(subjects) != {target}):
        problem = {
            "pending": "trial pending", "failed": "trial failed",
            "interrupted": "trial interrupted", "superseded": "trial superseded",
        }.get(candidate.status, "no complete result")
        return Observation(setting, target, {}, (problem,))
    row = subjects[target]
    try:
        intervals = _intervals(row)
        samples = _samples(row)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return Observation(setting, target, {}, ("incomplete distances",))
    issues = []
    stop = metrics.get("optimizer_stop_signal")
    if (metrics.get("converged") is not True
            or stop not in {"tolerance_threshold", "lbfgs_tolerance"}
            or metrics.get("maximum_iterations") != setting.iterations):
        issues.append("provisional")
    if (type(metrics.get("invalid_face_count")) is not int
            or metrics["invalid_face_count"] != 0 or row.get("warnings") != []
            or (row.get("ordinary_quality") or {}).get("passed") is not True
            or (row.get("refinement_guard") or {}).get("severe")):
        issues.append("checks incomplete or flagged")
    elif samples is None:
        issues.append("incomplete regional samples")
    if "original_surface_fit" in metrics:
        # Both views must describe the same endpoint, not an earlier attempt's
        # summary combined with the latest trial's regional samples.
        saved = metrics["original_surface_fit"].get(target, {})
        if (saved.get("diagonal") != row["diagonal"]
                or any(saved.get(key) != max(rep[key] for rep in row["repeats"])
                       for key in ("p95", "p99"))):
            issues.append("inconsistent surface measurements")
    decision = snapshot.visual_reviews.get(candidate.candidate_id)
    if decision is not True:
        issues.append("needs improvement" if decision is False else "awaiting review")
    return Observation(setting, target, intervals, tuple(issues), samples)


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
    batches = {}
    for batch in verified_batches:
        if not _ordinary(batch):
            continue
        # A repeated reference is one trial. A second version of the same
        # directory in one read makes its review or chronology ambiguous.
        if batches.setdefault(batch.study_directory, batch) is not batch:
            return None
    if len({record(b)["target"] for b in batches.values()
            if any(c.status == "completed" for c in b.candidates)}) < 2:
        return None
    # Replay in the declared order, including a failed last retry. A repeated
    # ancestor in the history does not become a new observation.
    history = dict.fromkeys(Path(entry["directory"]) for entry in info["history"])
    if snapshot.study_directory in history:
        return None
    if _ordinary(snapshot):
        if batches.get(snapshot.study_directory) is not snapshot:
            return None
        history[snapshot.study_directory] = None
    if not batches.keys() <= history.keys():
        return None
    subjects = {}
    for batch in batches.values():
        source = record(batch)
        if (source["origin"] != info["origin"] or source["pilot_order"] != info["pilot_order"]
                or batch.attachment_comparison["source_manifest_sha256"]
                != snapshot.attachment_comparison["source_manifest_sha256"]):
            return None
        target = source["target"]
        subject, = batch.plan.selected_pilot_subjects
        if (not subject.sha256 or subject.filename != target or target not in info["pilot_order"]
                or subjects.setdefault(target, subject.sha256) != subject.sha256):
            return None
    counts = Counter(subjects.values())
    observations = []
    for path in history:
        if path not in batches:
            continue
        batch = batches[path]
        target = record(batch)["target"]
        comparison = batch.attachment_comparison
        sampling = (comparison.get("samples_per_repeat"), comparison.get("repeats"),
                    comparison.get("region_grid"))
        seen = set()
        for candidate in batch.candidates:
            setting = _setting(batch, candidate)
            if setting in seen:
                return None
            seen.add(setting)
            observation = _observe(batch, candidate, setting, target)
            extra = []
            if counts[subjects[target]] > 1:
                extra.append("duplicate source surface")
            if sampling != (SAMPLES, 2, 4):
                extra.append("unverified sampling settings")
            if extra:
                observation = replace(observation, issues=(*observation.issues, *extra))
            observations.append(observation)
    return compare(tuple(info["pilot_order"]), observations)


def _mismatch(settings):
    if any(s.start != "fresh" for s in settings):
        return "saved starts"
    for key, reason in (
        ("template", "templates"), ("iterations", "iteration budgets"),
        ("tolerance", "convergence tolerances"), ("timepoints", "integration grids"),
        ("rk2", "integration schemes"), ("precision", "numerical precision"),
        ("protocol", "solver or sampling settings"),
    ):
        if len({getattr(s, key) for s in settings}) > 1:
            return reason
    return None


def _aligned(first, second):
    return (first.samples == second.samples and first.intervals.keys() == second.intervals.keys())


def _advantage(first, second):
    """As in the method comparison, one local regression vetoes a preference."""
    better = False
    for target, row in first.items():
        other = second[target].intervals
        if not _aligned(row, second[target]):
            return False
        for key, (_, high) in row.intervals.items():
            low = other[key][0]
            if high > low + 1e-6:
                return False
            better |= high + 1e-6 < low
    return better


def contrast(order, first, second):
    """Describe a selected pair without ranking settings on different forms."""
    reason = _mismatch((first["setting"], second["setting"]))
    if reason:
        return dict(status="unmatched", reason=reason)
    a, b = first["results"], second["results"]
    paired = [name for name in order if name in a and name in b
              and a[name].intervals and b[name].intervals]
    if len(paired) < 2:
        return dict(status="insufficient")
    # A failed or rejected attempt on an unpaired form must not make either
    # setting appear better merely by disappearing from the paired subset.
    if any(row.issues or not row.intervals for group in (a, b) for row in group.values()):
        return dict(status="review")
    for name in paired:
        if not _aligned(a[name], b[name]):
            return dict(status="unmatched", reason="original samples", specimen=name)
    left = {n: a[n] for n in paired}
    right = {n: b[n] for n in paired}
    for side, other, setting in ((left, right, first), (right, left, second)):
        if _advantage(side, other):
            return dict(status="advantage" if len(paired) == len(order) else "partial",
                        setting=setting["setting"], paired=len(paired))
    # Distinguish opposite effects between forms or between global and local fit
    # from differences that cannot be separated from resampling variability.
    # Identify the actual conflicting forms. The largest absolute P95 might
    # belong to a third form where both settings are equally close.
    separations = [None, None]
    for name in paired:
        for key, (low, high) in a[name].intervals.items():
            other_low, other_high = b[name].intervals[key]
            for side, gap in enumerate((other_low - high, low - other_high)):
                previous = separations[side]
                if gap > 1e-6 and (not previous or gap > previous["gap"]):
                    separations[side] = dict(specimen=name, metric=key, gap=gap)
    if all(separations):
        return dict(status="tradeoff", differences=tuple(separations))
    return dict(status="mixed")


def _initial_indices(rows, winner):
    """Prefer a usable matched pair, never choose by observed distance."""
    if len(rows) < 3:
        return tuple(range(len(rows)))
    if winner is not None:
        # A global preference already required every form and setting to match.
        index = next(i for i, row in enumerate(rows) if row["setting"] == winner)
        return (index, 0 if index else 1)
    measured = [{n for n, r in row["results"].items() if r.intervals} for row in rows]
    clear = [all(not r.issues for r in row["results"].values()) for row in rows]
    largest, second = sorted(map(len, measured), reverse=True)[:2]
    best = None
    selected = (0, 1)
    for i, j in combinations(range(len(rows)), 2):
        left, right = rows[i], rows[j]
        shared = measured[i] & measured[j]
        if best and best[0] and len(shared) < best[1]:
            continue
        settings = (left["setting"], right["setting"])
        matched = (len(shared) >= 2 and not _mismatch(settings) and all(
            _aligned(left["results"][n], right["results"][n]) for n in shared
        ))
        score = (matched, len(shared), matched and clear[i] and clear[j],
                 len(measured[i]) + len(measured[j]))
        if best is None or score > best:
            best, selected = score, (i, j)
            if score == (True, second, True, largest + second):
                break
    return selected


def compare(order, observations):
    """Keep the most recent attempt per form. Never select a best retry."""
    if len(set(order)) != len(order):
        return None
    groups, attempts = {}, Counter()
    for row in observations:
        if row.specimen not in order:
            return None
        attempts[row.setting, row.specimen] += 1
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
            attempts={name: attempts[setting, name] for name in group},
            missing=tuple(name for name in order if name not in measured),
        ))

    # Legacy and learned starts remain descriptive. Different retained fields,
    # stopping rules or budgets cannot isolate the effect of model settings.
    winner = None
    if any(row["missing"] for row in rows):
        status = "missing"
    elif len(groups) < 2:
        status = "single"
    elif _mismatch(groups):
        status = "unmatched"
    elif any(row.issues for group in groups.values() for row in group.values()):
        status = "review"
    else:
        winner = next((s for s, group in groups.items() if all(
            _advantage(group, other) for key, other in groups.items() if key != s
        )), None)
        status = "advantage" if winner else "mixed"
    return dict(order=order, rows=rows, winner=winner, status=status,
                initial_indices=_initial_indices(rows, winner))
