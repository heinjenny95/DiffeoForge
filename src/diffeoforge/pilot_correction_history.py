"""Read-only evidence for bounded pilot corrections, derived from sealed journals."""

import hashlib
import json
from pathlib import Path

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge.pilot_region_scope import label

_MAX_PREVIOUS = 3
_MAX_METADATA = 16 * 1024**2
_INVALID = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError,
            RecursionError, OverflowError, study.ReferenceCalibrationStudyError)


def _identity(state, context):
    """Match the experiment, ignoring only per-run identifiers and timestamps."""
    return policy.digest(dict(
        contract={k: v for k, v in state.contract.items()
                  if k not in {"action_id", "created_at", "deadline"}},
        baseline={k: v for k, v in state.baseline.items() if k != "preparation_sha256"},
        inputs={k: context[k] for k in ("source_manifest_sha256", "target", "methods", "values")},
    ))


def _settings(binding, plan):
    return policy.digest(dict(
        settings={k: v for k, v in binding.items()
                  if k not in {"study_directory", "child_manifest_sha256"}},
        iterations=plan["iterations"], errors=plan["seed"]["red_errors"],
    ))


def _flat_settings(state):
    """Count once per action and only when no red mark improved from the same seed."""
    return {
        _settings(s["binding"], s["plan"])
        for s in state.stages
        if s["status"] == "completed" and policy._qualified_trial(s["receipt"], state.contract)
        and all(s["receipt"]["red_errors"][k] >= v
                for k, v in s["plan"]["seed"]["red_errors"].items())
    }


def _bounded(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_METADATA:
        raise ValueError("Missing or oversized correction metadata")
    return path


def _read_action(root, expected=None):
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError("Correction path changed")
    raw = _bounded(root / study.STUDY_MANIFEST).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("Previous correction changed")
    mark = adaptive.marker(json.loads(raw)["attachment_comparison"])
    if not mark or Path(mark["ledger"]) != root.parent / "ledger":
        raise ValueError("Wrong adaptive action")
    ledger, state, context = adaptive._context(mark)
    _bounded(root / study.STUDY_EVENTS)
    end = adaptive._current_finish(study._load_events(root))
    if end and (
        end.get("ledger") != str(ledger)
        or end.get("contract_sha256") != policy.digest(state.contract)
        or end.get("best_reference") != state.best_feasible["reference"]
        or end.get("spent") != state.spent or end.get("held_iterations") != state.held
        or end.get("total") != state.contract["total_iterations"]
    ):
        raise ValueError("Inconsistent terminal evidence")
    last = state.stages[-1] if state.stages else None
    if last and mark["plan"] == last["plan"]:
        if last["binding"]["child_manifest_sha256"] != digest:
            raise ValueError("Stale adaptive child")
    elif mark["plan"] != policy.next_decision(state):
        raise ValueError("Historical correction stage")
    return mark, state, context, end, digest


def _completed(state, end):
    return (end and state.stages and not state.held and
            all(s["status"] == "completed" for s in state.stages) and
            not end["reason"].startswith(("Stopped by cancellation", "The next controlled stage")))


def _previous(snapshot, state, context, digest):
    """Follow only hash-linked action boundaries. Never scan a project or load meshes."""
    identity = _identity(state, context)
    seen = {state.contract["action_id"]}
    for _ in range(_MAX_PREVIOUS):
        if not context["history"]:
            return
        link = context["history"][-1]
        root = Path(link["directory"])
        if str(root) != context["initial_previous_directory"]:
            return
        first = state.stages[0]["binding"] if state.stages else {}
        pointer = dict(directory=first.get("study_directory", str(snapshot.study_directory)),
                       manifest_sha256=first.get("child_manifest_sha256", digest))
        if adaptive._read(root / adaptive._LATEST_SEARCH) != pointer:
            return
        _, state, context, end, digest = _read_action(root, link["manifest_sha256"])
        action = state.contract["action_id"]
        if action in seen:
            return
        seen.add(action)
        if _completed(state, end) and _identity(state, context) == identity:
            yield state, end


def _area_lines(state):
    best = state.best_feasible
    qualified = [s for s in state.stages if s["status"] == "completed"
                 and policy._qualified_trial(s["receipt"], state.contract)]
    rejected = [s["receipt"] for s in state.stages
                if s["status"] == "completed" and s["receipt"].get("native_accepted")
                and s["receipt"]["finite"] and s["receipt"]["iterations"]
                and not policy._qualified_trial(s["receipt"], state.contract)]
    if not qualified and not rejected:
        return ()
    lines = []
    for key, goal in state.contract["red_tolerances"].items():
        start, final = state.baseline["red_errors"][key], best["red_errors"][key]
        area = label(int(key[1:]))
        change = "unchanged" if start == final else "increased"
        if start and start != final:
            change = f"{100 * (final / start - 1):+.3g}%"
        note = "goal met" if final <= goal else "above goal"
        if final < start:
            note += f" · {best['control_count']} controls, width {best['movement_width']:.3g}"
            if policy.search_enabled(state.contract):
                weight = best.get("red_weights", {}).get(key, best.get("red_weight", 1.))
                note += f", weight ×{weight:g}"
        elif final > goal and any(s["receipt"]["red_errors"][key] < start for s in qualified):
            note += " · lower error in a different trial"
        elif final > goal:
            lower = [r for r in rejected if r["red_errors"][key] < start]
            if any(r["outside_error"] > state.contract["outside_limit"] or
                   any(r["green_errors"][g] > v for g, v in state.contract["green_limits"].items())
                   for r in lower):
                note += " · closer fits exceeded protection limits"
            elif lower:
                note += " · closer fits failed checks"
            elif not qualified:
                note += " · no qualified comparison"
        lines.append(f"{area} · retained P95 {start:.3g} → {final:.3g} ({change}) · {note}")
    return tuple(lines)


def _status(snapshot, mark, state, end):
    candidate = snapshot.candidates[0]
    reason = end["reason"] if end else ""
    if adaptive._can_resume_checks(snapshot, mark, state, end):
        return "checks_pending", "Finish the saved fit checks before comparing settings."
    if (candidate.status == "interrupted" or reason.startswith("Stopped by cancellation")
            or any(s["status"] == "aborted" for s in state.stages)):
        return "interrupted", "Correction interrupted. The retained fit is still available."
    if (candidate.status == "failed" or (state.held and end)
            or reason.startswith("The next controlled stage")
            or any(not s["receipt"]["finite"] for s in state.stages if s.get("receipt"))):
        return "technical_failure", "A test could not finish. Review the retained fit."
    if not end:
        return "pending", "Correction pending."
    if policy.stagnation_evidence(state) and reason == policy.STAGNATION:
        return "plateau", "Recent qualified comparisons changed little. Review the retained fit."
    if policy._score(state.best_feasible, state.contract)[0] <= 1:
        return "target_met", "All marked distance goals met. Check the anatomy."
    if not state.remaining:
        return "exhausted", "Iteration budget used. Review the remaining errors."
    if policy._dominates(state.best_feasible, state.baseline):
        return "progress", "The retained fit reduced marked distances."
    for s in state.stages:
        r = s["receipt"]
        if (r.get("native_accepted") and r["finite"] and r["normal_terminal"]
                and any(r["red_errors"][k] < v
                        for k, v in s["plan"]["seed"]["red_errors"].items())):
            return "tradeoff", "Some distances fell at a cost to other areas or checks."
    return "limited", "No clear gain from the tested settings. Review the retained fit."


def summary(snapshot):
    """Informational only. Never dispatch work, change the retained field or imply approval."""
    marker = adaptive.marker(snapshot.attachment_comparison or {})
    if not marker:
        return None
    result = dict(status="unverified", text="Correction history could not be verified.", areas=(),
                  actions=0, repeated=0, projected_repeat=False, plateau=False, exhausted=False)
    try:
        mark, state, context, end, digest = _read_action(snapshot.study_directory)
        if marker != mark:
            return result
        status, text = _status(snapshot, mark, state, end)
        result.update(status=status, text=text, areas=_area_lines(state), actions=1,
                      plateau=status == "plateau",
                      exhausted=bool(_completed(state, end) and state.remaining == 0))
        pending = (status == "pending" and not state.stages and not state.expired
                   and snapshot.candidates[0].status == "pending")
        if not pending and not _completed(state, end):
            return result
        flat = _flat_settings(state)
        first = (_settings(adaptive._child_binding(snapshot, mark), mark["plan"])
                 if pending else None)
        repeated = set()
        for prior, finish in _previous(snapshot, state, context, digest):
            result["actions"] += 1
            old = _flat_settings(prior)
            repeated.update(flat & old)
            result["repeated"] = len(repeated)
            if (not pending or prior.best_feasible != prior.baseline
                    or first != _settings(prior.stages[0]["binding"], prior.stages[0]["plan"])):
                continue
            qc = policy.repeated_qc_reason(prior)
            qualified_repeat = (
                first in old and all(policy._qualified_trial(s["receipt"], prior.contract)
                                     for s in prior.stages)
                and (not prior.remaining or (finish["reason"] == policy.STAGNATION
                                             and policy.stagnation_evidence(prior))))
            if (qc and finish["reason"] == qc) or qualified_repeat:
                result["projected_repeat"] = True
                result["starting_fit"] = state.baseline["reference"]
                result["text"] = ("This search already ended without a retained gain. "
                                  "Review the marks or choose a different starting fit.")
    except InterruptedError:
        raise
    except _INVALID:
        # Unavailable earlier evidence must never hide the verified current correction.
        pass
    return result
