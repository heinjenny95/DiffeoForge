"""Matched diagnostic pairs on the entire pilot, separate from the approval ledger."""

from pathlib import Path

from diffeoforge import pilot_cohort_probe as probe
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.config import load_config
from diffeoforge.guided_density import controls_for
from diffeoforge.guided_feedback import inspected, reference, region_state, verify_reference
from diffeoforge.mesh import sha256_file
from diffeoforge.pilot_common_basis import direct_field_physics
from diffeoforge.pilot_common_diagnosis import accepted_reference
from diffeoforge.pilot_form_progress import is_common_check, marker, verify_marker
from diffeoforge.reference_calibration import _canonical_hash


def _basis(parent, identifier):
    item = next(c for c in parent.candidates if c.candidate_id == identifier)
    cfg = load_config(item.config_path)
    return (controls_for(parent.attachment_comparison, identifier)["sha256"],
            study._verify_manifest(parent.study_directory)["inputs"]["template"]["sha256"],
            direct_field_physics(cfg))


def _seeds(snapshot, basis, targets):
    """Reuse only an inspected field of the same original on this exact ambient grid.

    A rejected field can be an initial condition for both arms but never an approval.
    Attachment changes do not change the ambient deformation.
    """
    info = guided.record(snapshot)
    grid = _basis(verify_reference(basis), basis["candidate_id"])
    seeds = {}
    for entry in [None, *reversed(info["history"])]:
        if len(seeds) == len(targets):
            break
        parent = snapshot
        if entry:
            root = Path(entry["directory"])
            if sha256_file(root / study.STUDY_MANIFEST) != entry["manifest_sha256"]:
                raise ValueError("Shared comparison history changed.")
            parent = study.load_reference_calibration_study(root)
        row = guided.record(parent)
        name = row["target"]
        if (name in seeds or name not in targets or row["origin"] != info["origin"]
                or not is_common_check(row) or parent.plan.pilot_subject_count != 1
                or parent.attachment_comparison.get("regional_objective")):
            continue
        for item in parent.candidates:
            cid = item.candidate_id
            if (item.status == "completed" and cid in parent.visual_reviews
                    and parent.attachment_comparison["methods"][cid] == basis["method"]
                    and inspected(parent, cid) and _basis(parent, cid) == grid
                    and (item.metrics or {}).get("invalid_face_count") == 0):
                seeds[name] = reference(parent, cid)
                break
    return seeds


def _root(key):
    from diffeoforge.desktop.recent_projects import default_store_path

    return default_store_path().parent / "screens" / key[:24]


def _change(current, proposed):
    labels = {"attachment_kernel_width": "Surface width", "noise_std": "Noise scale"}
    changed = [key for key, v in current.items() if v != proposed[key]]
    if not changed or set(changed) - labels.keys():
        return None
    return " · ".join(f"{labels[k]} {current[k]:.4g} → {proposed[k]:.4g}" for k in changed)


def offer(snapshot, guidance):
    """Build on the verified view worker. No writes or automatic launches."""
    info = guided.record(snapshot)
    if (not info or info.get("phase") == "joint" or not is_common_check(info)
            or len(snapshot.candidates) != 1 or snapshot.candidates[0].status != "completed"
            or snapshot.attachment_comparison.get("regional_objective")):
        return None
    ledger = marker(snapshot)
    order = info["pilot_order"]
    if (not ledger or ledger["stage"] != "model" or len(order) < 2
            or {r["filename"] for r in ledger["reviews"]} != set(order)):
        return None
    current = ledger["protocol"]["reference"]
    identifier = snapshot.candidates[0].candidate_id
    target = info["target"]
    revision = (guidance.get("common_revision") or {}).get(identifier)
    choice = guidance.get("common_recovery") or {}
    adopt = bool(revision and snapshot.visual_reviews.get(identifier) is True)
    following = (guidance.get("next_forms") or {}).get(identifier) or {}
    deferred = (not adopt and snapshot.visual_reviews.get(identifier) is True
                and following.get("available") and following.get("action") == "form_model_check"
                and not following.get("joint") and following.get("target") in order
                and following["target"] != target)
    source = snapshot
    if deferred:
        target = following["target"]
        choice = following.get("common_reuse") or {}
        previous = choice.get("review_reference")
        if (choice.get("mode") != "candidate_refine" or choice.get("target") != target
                or not previous or previous["target"] != target
                or not any(h["directory"] == previous["directory"]
                           and h["manifest_sha256"] == previous["manifest_sha256"]
                           for h in info["history"])):
            return None
        # Reconstruct the original experiment at the deferred review. Later
        # approvals affect coverage, never the starting fields of either arm.
        source = verify_reference(previous)
        if (guided.record(source)["origin"] != info["origin"]
                or guided.record(source)["target"] != target):
            return None
    if adopt:
        candidate = reference(snapshot, identifier)
        # Compare from prior fields, never give the proposed protocol a head start
        # by using its own finished result as the seed after its visual review.
        step = (info.get("strategy") or {}).get("common_candidate_step")
        if step:
            source = verify_reference(step["reference"])
        if (candidate["method"] != current["method"]
                or _basis(snapshot, identifier) != _basis(
                    verify_reference(current), current["candidate_id"])):
            return None
        values = candidate["values"]
        inspect = candidate
    elif (choice.get("mode") == "candidate_refine" and choice.get("available")
          and choice["target"] == target and choice["kind"] in ("detail", "weight")
          and source.visual_reviews.get(choice["review_reference"]["candidate_id"]) is False):
        seed = choice["reference"]
        if (seed["target"] != target or seed["method"] != current["method"]
                or _basis(verify_reference(seed), seed["candidate_id"]) != _basis(
                    verify_reference(current), current["candidate_id"])):
            return None
        values = choice["values"]
        inspect = choice["review_reference"]
    else:
        return None
    change = _change(current["values"], values)
    if not change:
        return None
    verify_marker(ledger, info["origin"], order)
    targets = [target, *(name for name in order if name != target)]
    seeds = _seeds(source, current, targets)
    if not adopt:
        seeds[target] = seed
    elif step:
        seeds[target] = step["reference"]
    pairs = []
    remaining = 0
    for name in targets:
        approved = accepted_reference(ledger, name)
        marks, _ = region_state(verify_reference(approved), approved["candidate_id"], name)
        pair = []
        for settings in (current["values"], values):
            args = dict(approved=approved, basis=current, seed=seeds.get(name), values=settings)
            key = _canonical_hash(dict(schema=1, regions=marks, **args))
            exists = probe.ready(_root(key))
            remaining += int(not exists)
            pair.append(dict(key=key, args=args, region_hash=_canonical_hash(marks), saved=exists))
        pairs.append(pair)
    operation = "adaptive_adopt_common_model" if adopt else "adaptive_common_continue"
    if deferred:
        operation = "adaptive_form_model_check"
    checked = guidance["form_progress_summary"]["checked"]
    return dict(directory=str(snapshot.study_directory),
                signature=_signature_for_root(snapshot.study_directory),
                action=operation, identifier=identifier, inspect=inspect, target=target,
                targets=targets, pairs=pairs, change=change, adopt=adopt, checked=checked,
                steps=probe.BUDGET, total=probe.BUDGET * 2 * len(targets),
                remaining=remaining, ready=not remaining)


def _assert_current(plan):
    directory = Path(plan["directory"])
    from diffeoforge.pilot_execution_recovery import LOCK

    if (_signature_for_root(directory) != plan["signature"]
            or (directory / LOCK).exists()):
        raise ValueError("This pilot changed. Reopen the comparison before continuing.")


def _signature_for_root(directory):
    return {name: sha256_file(directory / name) if (directory / name).is_file() else None
            for name in (study.STUDY_MANIFEST, "events.jsonl", "visual-reviews.json")}


def verify_plan(plan):
    """Refresh references, targets and trial settings before any computation."""
    from diffeoforge import pilot_execution_recovery
    from diffeoforge.guided_strategy import state

    _assert_current(plan)
    directory = Path(plan["directory"])
    with study.calibration_verification_scope():
        if (directory / pilot_execution_recovery.LOCK).exists():
            raise ValueError("Finish or recover the running pilot first.")
        snapshot = study.load_reference_calibration_study(directory)
        actual = offer(snapshot, state(snapshot))
    if actual is None or _identity(actual) != _identity(plan):
        raise ValueError("The proposed settings or comparison inputs changed. Reopen this pilot.")
    return actual


def _identity(plan):
    fields = {k: v for k, v in plan.items() if k not in {
        "ready", "remaining", "finish_all", "pairs", "summary"}}
    fields["pairs"] = [[(e["key"], e["args"], e["region_hash"]) for e in pair]
                       for pair in plan["pairs"]]
    return _canonical_hash(fields)


def display_summary(plan, *, partial=False):
    """Reconstruct a read-only table from sealed results, without starting a worker."""
    from diffeoforge.pilot_cohort_verdict import compare, verdict

    if not plan["ready"] and not partial:
        raise ValueError("The shared comparison is incomplete.")
    rows = []
    for pair in plan["pairs"]:
        if not all(e["saved"] for e in pair):
            break
        results = [probe.cached_summary(_root(e["key"]), **e["args"],
                                        region_hash=e["region_hash"]) for e in pair]
        rows.append(compare(*results))
    return verdict(rows, plan["targets"],
                   paused=not plan["ready"] and any(r["veto"] for r in rows))


def verify_decision(plan, origin, action):
    """Rebind an explicit choice to its current offer and evidence before preparation."""
    if (Path(origin) != Path(plan["directory"]) or action[:2] != (
            plan["action"], plan["identifier"]) or action[2] not in (None, plan["target"])):
        raise ValueError("This decision belongs to a different shared comparison.")
    actual = verify_plan(plan)
    summary = display_summary(actual)
    if not summary["complete"] or any(
            row["status"] == "Incomplete" for row in summary["rows"]):
        raise ValueError("A complete shared comparison is required before proceeding.")
    _assert_current(actual)


def _read_pair(spec, plan, index, stop, progress):
    results = []
    for side, entry in enumerate(spec):
        if stop.is_set():
            raise InterruptedError
        _assert_current(plan)
        key, args = entry["key"], entry["args"]
        title = ("Current", "Proposed")[side]
        root = _root(key)
        cache = plan["ready"] or entry["saved"]
        number = index * 2 + side

        def update(message, done=number, label=title):
            progress(done, f"{index + 1}/{len(plan['targets'])} · {label} · {message}")

        update("Verifying saved evidence" if cache else "Checking inputs")
        result = probe.run_probe(root, **args, cancel=stop, progress=update, cached_only=cache)
        if result["target"] != plan["targets"][index]:
            raise ValueError("This diagnostic belongs to a different specimen.")
        results.append(result)
    return results


def run(plan, *, cancel, progress=None):
    """Stop at a veto before spending more compute. Only a complete screen may recommend."""
    from diffeoforge.pilot_cohort_verdict import compare, verdict
    from diffeoforge.pilot_projection_worker import stage_lock

    rows = []
    total = 2 * len(plan["targets"])

    def report(done, message):
        if progress and not cancel.is_set():
            progress(dict(done=done, total=total, message=message, rows=list(rows)))

    try:
        if cancel.is_set():
            raise InterruptedError
        report(0, "Verifying the cohort and individual approvals")
        actual = verify_plan(plan)
        # One writer per experiment, across app instances, retries and adoption.
        root = _root(plan["pairs"][0][0]["key"]).parent
        root.mkdir(parents=True, exist_ok=True)
        guard = _canonical_hash([e["key"] for p in plan["pairs"] for e in p])
        with stage_lock(root, guard[:24], busy_message="This comparison is already running."):
            for i, pair in enumerate(plan["pairs"]):
                if cancel.is_set():
                    raise InterruptedError
                with probe.paired_measurements():
                    outcomes = _read_pair(pair, plan, i, cancel, report)
                row = compare(*outcomes)
                rows.append(row)
                report(2 * len(rows), row["status"])
                if (row["veto"] and not plan.get("finish_all")
                        and any(not e["saved"] for p in actual["pairs"][i + 1:] for e in p)):
                    _assert_current(plan)
                    return verdict(rows, plan["targets"], paused=True)
            _assert_current(plan)
            if cancel.is_set():
                raise InterruptedError
    except InterruptedError:
        return verdict(rows, plan["targets"], stopped=True)
    return verdict(rows, plan["targets"])
