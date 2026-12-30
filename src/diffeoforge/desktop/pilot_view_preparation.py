"""Bound pilot presentation prepared away from the GUI event loop."""

from dataclasses import dataclass, field
from pathlib import Path

from diffeoforge import reference_calibration_study as study
from diffeoforge.desktop.pilot_resolution_progress import resolution_summary
from diffeoforge.desktop.reference_calibration_presentation import OBJECTIVE_WINDOW, ObjectiveTrend
from diffeoforge.runs import verified_terminal_convergence


@dataclass(frozen=True)
class PilotView:
    snapshot: study.ReferenceCalibrationStudySnapshot
    manifest: dict
    assessment: object
    fits: dict
    provisional_ids: frozenset[str]
    report: dict | None
    sequence_info: dict | None
    sequence_progress: dict | None
    density_rows: tuple | None
    guidance: dict | None = None
    objective_trends: dict[str, ObjectiveTrend] = field(default_factory=dict)
    resolution_summaries: dict[str, str] = field(default_factory=dict)


def _objective_trends(snapshot) -> dict[str, ObjectiveTrend]:
    """Resolve each saved fit once on the view worker, including Stage 3 aliases."""
    trends = {}
    for candidate in snapshot.candidates:
        metrics = candidate.metrics or {}
        end = metrics.get("final_iteration")
        if (candidate.status != "completed" or metrics.get("converged") is not False
                or metrics.get("optimizer_stop_signal") != "maximum_iterations"
                or metrics.get("metric_version") == "fixed-state-resolution-adoption-v1"
                or type(end) is not int or end < OBJECTIVE_WINDOW):
            continue
        start = end - OBJECTIVE_WINDOW
        continuation = metrics.get("pilot_continuation") or {}
        if not isinstance(continuation, dict):
            continue
        initial = continuation.get("initial_iteration", 0)
        if type(initial) is not int or start < initial:
            continue
        try:
            run = study.calibration_candidate_run_directory(candidate)
            result = study._read_json(run / "result.json", "pilot result")
            if result.get("status") != "completed" or result.get("run_id") != run.name:
                continue
            rows, hashes, limitations = verified_terminal_convergence(
                run, result, strict_legacy=True,
            )
        except (OSError, ValueError):
            # A missing optional comparison must never become evidence of a plateau.
            continue
        if (limitations or not rows or rows[-1].iteration != end
                or not {"logs/convergence.csv", "logs/deformetrica.log"} <= hashes.keys()):
            continue
        earlier = next((row for row in reversed(rows) if row.iteration == start), None)
        if earlier is not None:
            trends[candidate.candidate_id] = ObjectiveTrend(
                start, end, earlier.log_likelihood, rows[-1].log_likelihood,
            )
    return trends


def prepare_pilot_view(directory: Path, snapshot=None, *, local_worker=False) -> PilotView:
    """Read-only presentation; dispatch still performs its own fresh verification."""
    from diffeoforge.reference_sequential_fit import sequence_info, sequence_progress

    root = Path(directory).resolve()
    with study.calibration_verification_scope():
        snapshot = snapshot or study.load_reference_calibration_study(root)
        if snapshot.study_directory.resolve() != root:
            raise ValueError("Pilot presentation belongs to a different study")
        manifest = study._read_json(root / study.STUDY_MANIFEST, "study")
        if snapshot.status == "preparation_pending":
            # The decision is frozen. No new fits, reviews or alternative
            # guidance are offered until its preparation has finished.
            return PilotView(snapshot, manifest, None, {}, frozenset(), None, None, None, None)
        assessment = None
        receipts = {}
        provisional = set()
        stage = snapshot.current_stage
        if snapshot.status == "awaiting_review":
            assessment = study.assess_reference_calibration_snapshot(
                snapshot, visual_approvals=snapshot.visual_reviews,
                completion_preview=bool(stage and stage.order == 4),
                resolution_receipts=receipts,
            )
        if stage and stage.order != 4:
            provisional = {
                c.candidate_id for c in snapshot.candidates
                if study.iteration_limit_selection_available(snapshot, c.candidate_id)
            }
        fits = {
            c.candidate_id: study.normalized_candidate_subject_fit(snapshot, c)
            for c in snapshot.candidates if c.metrics is not None
        }
        report = (
            study.load_reference_calibration_report(root)
            if snapshot.report_json_path is not None else None
        )
        density_rows = None
        if manifest.get("control_density"):
            from diffeoforge.reference_control_density import rows

            density_rows = tuple(rows(snapshot))
        return PilotView(
            snapshot, manifest, assessment, fits, frozenset(provisional), report,
            sequence_info(root), sequence_progress(root), density_rows,
            _guidance(snapshot, manifest, local_worker=local_worker),
            objective_trends=_objective_trends(snapshot)
            if stage and stage.order == 4 and snapshot.status == "awaiting_review" else {},
            resolution_summaries={
                key: resolution_summary(receipt) for key, receipt in receipts.items()
            },
        )


def _interrupted_offer(snapshot, info, guidance, *, busy):
    """Verify a possible new preparation on the view worker, before rendering."""
    if (busy or getattr(snapshot, "status", None) == "running"
            or len(snapshot.candidates) != 1 or snapshot.candidates[0].status != "interrupted"
            or guidance.get("qualification_pending") or guidance.get("guard_failures")
            or guidance.get("common_stage_failures")):
        return None
    bounded = guidance.get("bounded_adaptive")
    if bounded:
        if (not bounded["closed"] or not bounded.get("recommendation")
                or bounded.get("resume_checks") or bounded.get("extension")):
            return None
    else:
        strategy = info.get("strategy") or {}
        recipe = strategy.get("regional_recipe") or {}
        if (info["phase"] != "refine" or info.get("goal") != "regional"
                or not snapshot.attachment_comparison.get("regional_objective")
                or strategy.get("adaptive_fit") or strategy.get("optimization")
                or recipe.get("phase") != "initial_warm" or recipe.get("residual") is not False):
            return None
    from diffeoforge.pilot_interrupted_correction import preview

    return preview(snapshot, snapshot.candidates[0].candidate_id)


def _guidance(snapshot, manifest, *, local_worker=False):
    from diffeoforge import pilot_execution_recovery
    from diffeoforge.guided_strategy import prepare_proposals, state
    from diffeoforge.pilot_adaptive_run import presentation as adaptive_presentation
    from diffeoforge.reconstruction_feedback import ReconstructionMaterialUnavailable
    from diffeoforge.reference_guided_pilot import record

    info = record(snapshot)
    if info and snapshot.current_stage and snapshot.current_stage.order == 1:
        from diffeoforge.pilot_input_topology import prepare_for_snapshot

        locked = (snapshot.study_directory / pilot_execution_recovery.LOCK).exists()
        if locked and not local_worker:
            from diffeoforge.guided_feedback import reference

            recovery = pilot_execution_recovery.inspect(snapshot)
            saved = []
            if info.get("target"):
                for candidate in snapshot.candidates:
                    if candidate.status == "completed":
                        try:
                            exact = reference(snapshot, candidate.candidate_id)
                            saved.append((candidate.label, exact))
                        except (OSError, ValueError):
                            continue
            earlier = (snapshot.attachment_comparison.get("refinement") or {}).get("reference")
            if earlier:
                saved.append(("earlier starting fit", earlier))
            return dict(unresolved_writer=True, saved_native_recovery=recovery,
                        locked_saved_fits=saved)
        from diffeoforge.reference_guard_failure import for_candidate
        from diffeoforge.reference_qualification_resume import pending

        qualification = pending(snapshot)
        if not locked and not local_worker:
            checks = pilot_execution_recovery.check_offer(snapshot, qualification)
            if checks:
                return {"recovered_checks": checks}
        verified_batches = []
        if (locked or local_worker or qualification or not info.get("history")
                or getattr(snapshot, "status", None) == "running"):
            context = state(snapshot)
        else:
            context = state(snapshot, _verified_batches=verified_batches)
        context['qualification_pending'] = qualification
        context["guard_failures"] = {
            c.candidate_id: failure for c in snapshot.candidates
            if c.candidate_id not in context['qualification_pending']
            and c.candidate_id not in context.get("common_stage_failures", {})
            if (failure := for_candidate(c)) is not None
        }
        context["input_topology"] = prepare_for_snapshot(snapshot, manifest)
        try:
            result = prepare_proposals(snapshot, context)
        except ReconstructionMaterialUnavailable as error:
            # A proposal can fail even though the saved fit and its review passed
            # verification above. Keep its bound mark editor available on reopen.
            choices = []
            for identifier, feedback in context["feedback"].items():
                selected = (feedback or {}).get("selected")
                if selected and any(mark.get("reconstruction") for mark in
                        feedback["problem_regions"].get(selected["target"], ())):
                    selected_row = next((row for row in feedback["choices"]
                                         if row["reference"] == selected), None)
                    if selected_row:
                        choices.append((identifier, selected, selected_row["label"]))
            recovery = dict(mark_review_failure=str(error), editable_mark_sources=choices)
            # A new proposal needs the edited marks on the selected mesh. An existing
            # search has its own verified areas, ledger and first-review continuation.
            if (not locked and not local_worker and not qualification
                    and not context["guard_failures"] and not context.get("common_stage_failures")
                    and not context.get("starting_fit_choice")
                    and snapshot.status == "awaiting_review" and len(snapshot.candidates) == 1
                    and snapshot.candidates[0].status == "completed"):
                paused = adaptive_presentation(snapshot)
                if (paused and paused["review_pause"] and paused["next_stage"]
                        and not paused["closed"] and not paused["resume_checks"]):
                    recovery["bounded_adaptive"] = paused
                    recovery["original_area_count"] = len(info["feedback"]["regions"])
            return recovery
        result["prepared_start_note"] = _prepared_start_note(snapshot, info)

        result['bounded_adaptive'] = adaptive_presentation(snapshot)
        if (result["bounded_adaptive"] and len(snapshot.candidates) == 1
                and context["guard_failures"] and not qualification and not locked):
            from diffeoforge.pilot_failed_comparison import preview

            identifier = snapshot.candidates[0].candidate_id
            if (context["guard_failures"].get(identifier) or {}).get("verified"):
                result["replacement_comparison"] = preview(snapshot, identifier)
        result['qualification_pending'] = context['qualification_pending']
        restart = _interrupted_offer(snapshot, info, result, busy=locked or local_worker)
        if restart:
            result["interrupted_correction"] = restart
        adaptive = result["bounded_adaptive"]
        status = snapshot.candidates[0].status if len(snapshot.candidates) == 1 else None
        if (adaptive and ((adaptive["closed"] and status in {"interrupted", "failed"})
                          or (adaptive.get("first_stage") and status == "pending"))
                and (not restart or (adaptive.get("first_stage") and status == "interrupted"
                                     and not restart.get("blocked_reason")))
                and not (locked or local_worker or qualification
                         or context.get("common_stage_failures")
                         or adaptive.get("resume_checks"))):
            from diffeoforge.pilot_completed_review import target

            result["completed_review"] = target(snapshot)
        declaration = snapshot.attachment_comparison.get('regional_objective')
        if declaration:
            from diffeoforge.desktop.pilot_area_origin import automatic_area_origin
            from diffeoforge.pilot_region_scope import summary
            from diffeoforge.regional_fit import read_plan

            result['regional_scope'] = summary(read_plan(dict(project=dict(
                parameter_provenance=dict(regional_fit=declaration)))))
            if not (info.get("strategy") or {}).get("automatic_regions"):
                result["automatic_area_origin"] = automatic_area_origin(
                    snapshot, verified_batches=verified_batches)
        if not (locked or local_worker or qualification or context["guard_failures"]):
            from diffeoforge.pilot_cohort_comparison import prepare as compare_cohort
            from diffeoforge.pilot_next_step import prepare

            prepare(snapshot, result)
            if not context.get("common_stage_failures") and (
                    result.get("common_revision") or any(
                        (f.get("common_reuse") or {}).get("mode") == "candidate_refine"
                        for f in (result.get("next_forms") or {}).values() if f) or
                    (result.get("common_recovery") or {}).get("mode") == "candidate_refine"):
                from diffeoforge.pilot_cohort_screen import display_summary, offer

                plan = offer(snapshot, result)
                if plan:
                    if all(e["saved"] for e in plan["pairs"][0]):
                        try:
                            plan["summary"] = display_summary(plan, partial=True)
                        except (OSError, KeyError, TypeError, ValueError):
                            # Keep inspection available. Explicit verification reports the
                            # problem and never reruns a previously saved probe.
                            pass
                    result["paired_screen"] = plan
            if verified_batches and (comparison := compare_cohort(snapshot, verified_batches)):
                result["cohort_comparison"] = comparison
        from diffeoforge.desktop.shared_live_preview import prepare_shared_tests

        prepare_shared_tests(snapshot, info, result)
        return result
    return None


def _prepared_start_note(snapshot, info):
    """Describe the prepared specimen's bound field independently of its settings."""
    from diffeoforge.desktop.saved_fit_comparison import trial_label
    from diffeoforge.guided_feedback import verify_reference
    from diffeoforge.guided_fit_direction import local_quality_note
    from diffeoforge.pilot_common_diagnosis import accepted_reference

    goal, target = info.get("goal"), info.get("target")
    if goal not in {"shared_check", "next_form", "form_model_check"} or not target:
        return ""
    strategy = info.get("strategy") or {}
    ledger = strategy.get("form_progress")
    refinement = snapshot.attachment_comparison.get("refinement") or {}
    if info["phase"] == "validate" and goal in {"next_form", "form_model_check"}:
        if not ledger or refinement or strategy.get("common_multiscale"):
            return ""
        protocol_ref = ledger["protocol"]["reference"]
        return (f"{target} starts from the template with zero initial momenta. "
                f"It uses the shared settings and control grid from {protocol_ref['target']}. "
                "Review the fit on this specimen.")

    seed = refinement.get("reference")
    approved = (strategy.get("shared_model_check") or {}).get("reference")
    if goal == "form_model_check" and ledger:
        approved = accepted_reference(ledger, target)
    if (not seed or seed != approved or seed["target"] != target
            or refinement.get("initialization") not in {"learned", "nested"}):
        return ""
    source = verify_reference(seed)
    if source.visual_reviews.get(seed["candidate_id"]) is not True:
        return ""
    candidate = next(c for c in source.candidates if c.candidate_id == seed["candidate_id"])
    note = (f"{target} starts from its approved individual fit, {trial_label(source, candidate)}. "
            "Its saved momenta initialize the deformation. ")
    if refinement["initialization"] == "nested":
        note += "Additional control points start with zero momentum. "
    note += "The optimizer starts a new history. Review the resulting common fit separately."
    warnings = local_quality_note(source, seed)
    return note + (" " + warnings if warnings else "")
