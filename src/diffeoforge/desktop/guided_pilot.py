"""Compact guided actions, separate method cards and visible recovery after rejection."""

import math
from copy import deepcopy
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.desktop.pilot_adaptive_display import (
    COMPARISONS,
    SEARCH_DESCRIPTION,
    CorrectionTime,
    adaptive_phase,
    automatic_areas,
    correction_label,
    local_scope,
    show_search_step,
)
from diffeoforge.guided_strategy import remaining_forms
from diffeoforge.reference_guided_pilot import ATLAS_FIRST, record


def choose_method(window):
    view = window._prepared_view
    if not view or not view.guidance.get("method_choice_pending"):
        return
    snapshot = view.snapshot
    comparison = view.guidance["provisional_comparison"]
    dialog = QDialog(window)
    dialog.setWindowTitle("Which method fit this specimen better?")
    layout = QVBoxLayout(dialog)
    prompt = QLabel("Choose a starting method for refinement. Both fits keep their "
                    "Needs improvement rating.")
    prompt.setWordWrap(True)
    layout.addWidget(prompt)
    selection = None

    def option(label, action, identifier=None):
        button = QPushButton(label)
        button.setAutoDefault(False)

        def select():
            nonlocal selection
            selection = action, identifier, None
            dialog.accept()

        button.clicked.connect(select)
        layout.addWidget(button)

    for candidate in snapshot.candidates:
        option(f"{candidate.label} fit better", "adaptive_prefer", candidate.candidate_id)
    if comparison["available"]:
        option("No clear winner · prepare both methods on the next specimen",
               "adaptive_compare_unresolved")
        detail = "Next specimen: " + comparison["target"] + ". Choose Run to start the two fits."
    else:
        detail = comparison["explanation"]
    note = QLabel(detail)
    note.setTextFormat(Qt.TextFormat.PlainText)
    note.setWordWrap(True)
    layout.addWidget(note)
    cancel = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    cancel.rejected.connect(dialog.reject)
    layout.addWidget(cancel)
    cancel.button(QDialogButtonBox.StandardButton.Cancel).setFocus()
    try:
        if (dialog.exec() == QDialog.DialogCode.Accepted and selection
                and window._prepared_view is view
                and window.study_directory == snapshot.study_directory
                and not (window._view_loading or window._view_closed or window._review_saving
                         or window._worker or window._restoring_search)):
            window._start_pilot(adaptive=False, guided_action=selection)
    finally:
        dialog.deleteLater()


def _extension_reason(offer):
    areas = ", ".join(
        f"Area {area['label']} ({area['improvement_percent']:.1f}%)"
        for area in offer["remaining_regions"]
    )
    return (
        f"600 iterations used. Surface error fell in every open area in the last stage ({areas}). "
        "Protection checks passed."
    )


def _regional_check_note(quality, *, capped, approved, starting_choice, detected=False):
    failures = [
        label for key, label in (
            ("no_new_intersection_flags", "new surface intersection flags"),
            ("spatial_resolution_sufficient", "source geometry refinement limit"),
            ("temporal_grid_stable", "time-grid stability"),
            ("transition_preserved", "transition fit"),
            ("outside_preserved", "preservation outside the area"),
            ("shape_preserved", "preservation of marked part shape"),
            ("explicit_fixed_preserved", "preservation of fixed marked areas"),
        ) if quality.get(key) is False
    ]
    if not failures and quality.get("numerical_selection_suitable") is not False:
        return (
            "Local, transition and preservation checks passed. Inspect anatomy. "
            "This regional objective still needs a shared cohort protocol."
        )
    causes = ", ".join(failures) or "an unresolved numerical check"
    before, after = quality.get("baseline_surface_p95"), quality.get("active_surface_p95")
    improvement = ""
    if (quality.get("local_improved") is True
            and all(type(value) in (float, int) and math.isfinite(value)
                    for value in (before, after))
            and 0 <= after < before):
        name = "Detected-area" if detected else "Marked-area"
        improvement = f"{name} P95 distance fell by {(1 - after / before) * 100:.1f}%. "
    if approved:
        result = "Your suitable-fit decision is saved. Surface checks still report " + causes + "."
    elif starting_choice:
        result = f"This attempt reports {causes}. Choose the saved starting fit explicitly."
    else:
        result = f"This attempt fails: {causes}. Review the fit and its saved starting fit."
    return (
        improvement + result
        + (" Review these checks before spending more iterations on the same settings."
           if capped else "")
    )


def _locked_view(window, snapshot, guidance, running):
    from diffeoforge.desktop.pilot_common_model import pin_action

    for button in (window.start_button, window.advance_button, window.review_next_button,
                   window.keep_previous_button, window.find_fit_button, window.selection_combo,
                   window.next_step_button, window.pilot_assistant_button):
        button.hide()
    window._guided_footer_action = None
    window._guided_review_target = None
    window._mark_error_action = None
    window.pilot_tools.setEnabled(False)
    window.cancel_button.setVisible(running)
    window.cancel_button.setEnabled(running)
    if running:
        window.status.setText("The pilot worker is active.")
        return
    recovery = guidance.get("saved_native_recovery")
    checks = guidance.get("recovered_checks")
    if checks:
        message = ("The recovered native fit is ready for its surface checks. Run the checks "
                   "on this saved result before reviewing its anatomy.")
        pin_action(window, snapshot, "Resume surface checks on recovered fit",
                   "resume_recovered_fit_checks", checks["candidate"], message, goal=checks)
    elif recovery:
        message = ("The native fit finished and its worker has released the pilot. Recover "
                   "the saved fit, then resume its surface checks.")
        pin_action(window, snapshot, "Recover saved fit for surface checks",
                   "recover_saved_native_fit", recovery["candidate"], message, goal=recovery)
    else:
        message = ("This pilot is locked. Check the original Pilot window, then refresh here. "
                   "If it has closed, use the path below for support. Recovery requires a released "
                   "worker and a verified completed fit from a supported single-stage test.")
    window.status.setText(message)
    refresh = QPushButton("Refresh pilot status")
    refresh.setObjectName("refreshPilotStatus")
    refresh.clicked.connect(window._retry_view)
    window.content_layout.addWidget(refresh)
    paths = []
    for candidate in snapshot.candidates:
        if candidate.run_directory and (
                candidate.status == "orphaned" or (checks or recovery or {}).get("candidate")
                == candidate.candidate_id):
            paths.append(f"{candidate.label} · Attempt {candidate.attempts}\n"
                         f"{candidate.run_directory}")
    path = QLabel("\n".join(paths) or str(snapshot.study_directory))
    path.setObjectName("unresolvedAttemptPath")
    path.setTextFormat(Qt.TextFormat.PlainText)
    path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    path.setWordWrap(True)
    window.content_layout.addWidget(path)
    for label, source in guidance.get("locked_saved_fits", ()):
        button = QPushButton("Inspect saved " + label)
        button.clicked.connect(lambda _=False, ref=source: window._open_guided_saved_fit(ref))
        window.content_layout.addWidget(button)


def _show_area_scope(layout, info, action=None, *, inherited=False):
    """Keep fitting rules and per-area measurements together, below the brief status."""
    scope = local_scope(info)
    automatic = inherited or automatic_areas(info)
    if inherited:
        scope = ("These areas were detected in an earlier test. This correction also fits "
                 "the whole surface.")
    if not (scope or automatic or action):
        return None
    content = QWidget()
    details = QVBoxLayout(content)
    details.setContentsMargins(0, 0, 0, 0)
    if scope or automatic:
        note = QLabel(scope or
                      "DiffeoForge selected the areas from surface distances. "
                      "Check the anatomy before accepting the fit.")
        note.setObjectName("automaticCorrectionAreas" if automatic else "manualCorrectionAreas")
        note.setWordWrap(True)
        details.addWidget(note)
    if action:
        show_search_step(details, action, automatic=automatic)
    layout.addWidget(InfoDisclosure("Correction details", content))
    return details


def _adaptive_checks_view(window, info, action, running, *, inherited=False):
    """Keep the original Start dispatch, but never offer the retained fit as this test."""
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis

    window._guided_review_target = None
    window._mark_error_action = None
    window.review_next_button.hide()
    window.progress.setVisible(running)
    window.progress.setRange(0, 0)
    window.cancel_button.setVisible(running)
    window.cancel_button.setEnabled(running)
    window.status.setText("Verifying the saved fit and resuming surface checks." if running else
                          "The fit is saved. Its surface checks did not finish.")
    title = QLabel("Finish checks on the saved fit")
    title.setObjectName("sectionTitle")
    window.content_layout.addWidget(title)
    scope = QLabel(f"{info['target']}\nTest {info['screen_trials_spent']}")
    scope.setTextFormat(Qt.TextFormat.PlainText)
    scope.setObjectName("pilotScope")
    scope.setWordWrap(True)
    window.content_layout.addWidget(scope)
    deadline = action["deadline_unix"]
    if deadline is not None:
        deadline = datetime.fromtimestamp(deadline).strftime("%d %b %Y, %H:%M:%S")
    if action["checks_only"]:
        label = "Check saved fit only"
        message = (f"The original deadline passed ({deadline} local time). " if deadline else "")
        message += "Only surface checks will run. No further fitting or comparisons."
    elif action.get("first_stage"):
        label = "Resume checks on saved fit"
        message = "Finish the surface checks and stop for review before any comparison."
    else:
        label = "Resume checks on saved fit"
        message = ("This fit will not run again. After its checks, planned comparisons may "
                   f"start automatically within the original {action['total']}-iteration limit")
        message += f" and deadline ({deadline} local time)." if deadline else ". No time limit."
    note = QLabel(message)
    note.setObjectName("adaptiveCheckPlan")
    note.setWordWrap(True)
    window.content_layout.addWidget(note)
    effort = QLabel(f"{action['spent']} / {action['total']} iterations accounted for "
                    f"· {action['held']} reserved pending checks")
    effort.setObjectName("adaptiveEffort")
    effort.setWordWrap(True)
    window.content_layout.addWidget(effort)
    _show_area_scope(window.content_layout, info, action, inherited=inherited)
    window.start_button.setText(label)
    window.start_button.setToolTip(message)
    window.start_button.setVisible(not running)
    window.start_button.setEnabled(not running)
    _set_action_emphasis(window.start_button, not running)


def show_adjustments(window, identifier):
    selector = window.content.findChild(QComboBox, "pilotAdjustment-" + identifier)
    if selector is None:
        window.status.setText("Review the saved fit before choosing an adjustment.")
        return
    parent = selector.parentWidget()
    while parent is not None and parent is not window.content:
        if isinstance(parent, InfoDisclosure):
            parent.toggle_button.setChecked(True)
        parent = parent.parentWidget()
    window.scroll.ensureWidgetVisible(selector)
    selector.setFocus()


def render(window, prepared):
    from diffeoforge.desktop.pilot_cohort_comparison import present as show_cohort
    from diffeoforge.desktop.pilot_routing import present
    from diffeoforge.desktop.pilot_shared_steps import guide_action

    window._pilot_route = None
    window._pilot_adjustment = None
    preferred_retry = _render(window, prepared)
    if (not (window._worker or window._restoring_search)
            and prepared.guidance.get("completed_review")):
        _completed_review(window, prepared.snapshot, prepared.guidance["completed_review"])
        preferred_retry = False
    present(window, prepared, preferred_retry=bool(preferred_retry))
    guide_action(window, prepared)
    show_cohort(window, prepared.guidance)


def _completed_review(window, snapshot, saved):
    """Keep the preceding completed field distinct from the current correction."""
    from diffeoforge.desktop.pilot_common_model import pin_action
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis

    number = saved["trial_index"]
    approved = saved["approved"]
    prepared = snapshot.candidates[0].status == "pending"
    seed = prepared or saved.get("initial_source", False)
    cancelled = seed and not prepared
    window._guided_review_target = dict(
        kind="completed_stage", root=snapshot.study_directory, initial_source=seed,
        pending=approved is None or (cancelled and approved is False),
        reference=saved["reference"], trial_index=number, warnings=saved["warnings"],
    )
    button = window.review_next_button
    button.setText(("Review" if approved is None else "Reopen") + f" completed fit · Test {number}")
    button.setToolTip("Review the last completed fit against the original. No fit starts.")
    button.setEnabled(True)
    button.show()
    if seed:
        button.setText(f"Review saved fit · Test {number}")
        if prepared and approved is not True and local_scope(record(snapshot)):
            window._correction_snapshot = snapshot
            window.correction_back_button.setEnabled(True)
            window.correction_back_button.show()
        window.status.setText(f"Correction cancelled. Review Test {number} to change its rating."
                              if cancelled else
                              f"Test {number} is saved. The new correction has not started.")
    if approved is True:
        window.start_button.hide()
        window._guided_footer_action = None
        pin_action(window, snapshot, f"Use approved Test {number} · prepare next step",
                   "adaptive_use_completed", saved["identifier"],
                   "Prepare the next pilot step from your approved fit. No fit starts.",
                   goal=saved["reference"])
        window.status.setText(f"Test {number} saved as suitable. No fit is running.")
    elif approved is None:
        _set_action_emphasis(window.next_step_button, False)
        if not seed:
            window.status.setText(f"The comparison stopped. Test {number} is ready for review."
                                  + (" Check the surface warnings." if saved["warnings"] else ""))


def _area_offer(snapshot, guidance, info, *, matched=False):
    """Keep preparation tied to a rejected fit or a settled, explicit method choice."""
    offer = guidance.get("matched_manual_correction" if matched else "automatic_correction")
    if not offer:
        return None
    identifier = offer["identifier"]
    feedback = guidance.get("feedback", {}).get(identifier) or {}
    marks = feedback.get("problem_regions") or {}
    if matched:
        from diffeoforge.pilot_adaptive_fit import digest

        areas = marks.get(info["target"])
        if (not areas or not offer.get("local_residual")
                or (feedback.get("selected") and feedback["selected"] != offer["reference"])
                or offer.get("manual_marks_sha256") != digest(areas)):
            return None
    elif any(marks.values()):
        return None
    inputs = guidance.get("input_review") or {}
    preferred = (info["phase"] == "screen" and len(snapshot.candidates) == 2
                 and guidance.get("provisional_comparison", {}).get("eligible")
                 and (guidance.get("preference") or {}).get("candidate_id") == identifier
                 and feedback.get("current_inspected"))
    if (snapshot.visual_reviews.get(identifier) is not False
            and not (identifier not in snapshot.visual_reviews and preferred)):
        return None
    if (any(snapshot.visual_reviews.values())
            or not guidance.get("allowed", {}).get(identifier)
            or info["target"] in feedback.get("cleared_region_subjects", ())
            or (feedback.get("feedback") or {}).get("symptom") in {
                "alignment", "topology", "view", "gap", "position"}
            or (inputs.get("identifier") == identifier
                and inputs.get("decision") == "needs_correction")
            or feedback.get("needs_direction")
            or not all(c.status == "completed" for c in snapshot.candidates)
            or not any(c.candidate_id == identifier for c in snapshot.candidates)):
        return None
    return offer


def current_correction_choice(window):
    """Recheck both buttons against the same reviewed field and review journal."""
    view = window._prepared_view
    goal = window._guided_footer_goal
    if (not view or not goal or view.snapshot is not window._correction_snapshot
            or window.study_directory != view.snapshot.study_directory
            or window._view_loading or window._review_saving or window._restoring_search
            or window._worker is not None or getattr(window, "_view_closed", False)
            or getattr(window, "_projection_page", None) is not None
            or window.next_step_button.isHidden() or not window.next_step_button.isEnabled()
            or window._guided_footer_action != (
                window.study_directory, "adaptive_auto_correction", goal.get("identifier"))):
        return None
    if _area_offer(view.snapshot, view.guidance, record(view.snapshot),
                   matched="manual_marks_sha256" in goal) == goal:
        return goal
    return None


def interactive_button(window, *, back=False):
    button = QPushButton("Back" if back else "Interactive")
    button.setAutoDefault(False)
    button.setToolTip("Return to the starting fit and edit areas. No fitting starts."
                      if back else "Mark areas to improve or protect on the selected fit.")
    button.hide()

    def open_editor():
        if button.isHidden() or not button.isEnabled():
            return
        view = window._prepared_view
        if back and view and (review := (view.guidance or {}).get("completed_review")):
            target = window._guided_review_target or {}
            if (view.snapshot is window._correction_snapshot
                    and target.get("kind") == "completed_stage"
                    and target.get("reference") == review["reference"]):
                window._open_completed_stage(target, edit=True)
            return
        choice = current_correction_choice(window)
        if choice:
            window._open_interactive_correction(choice["identifier"], choice["reference"])

    button.clicked.connect(open_editor)
    return button


def _render(window, prepared):
    from diffeoforge.desktop.pilot_common_model import pin_action, pin_recovery, pin_revision
    from diffeoforge.desktop.pilot_shared_steps import capacity_text, show_steps
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis
    from diffeoforge.pilot_form_progress import is_common_check

    snapshot = prepared.snapshot
    window._method_comparison_view = None
    window._guided_footer_action = None
    window._guided_footer_goal = None
    window._guided_footer_time = None
    window.next_step_button.hide()
    window.interactive_button.hide()
    window.correction_back_button.hide()
    window._correction_snapshot = None
    # Let the scroll area grow its content rather than compressing recovery cards.
    window.content_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    window.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    info = record(snapshot)
    guidance = prepared.guidance
    method_choice = guidance.get("method_choice_pending")
    running = window._worker is not None or window._restoring_search
    if ((guidance.get("unresolved_writer") or guidance.get("recovered_checks"))
            and (not running or "preferred" not in guidance)):
        _locked_view(window, snapshot, guidance, running)
        return
    bounded_action = guidance.get("bounded_adaptive")
    inherited = bool(guidance.get("automatic_area_origin"))
    restart = guidance.get("interrupted_correction")
    advice = bounded_action and bounded_action.get("closed") and bounded_action.get("guidance")
    regional_trial = bool(snapshot.attachment_comparison.get("regional_objective"))
    iterations = snapshot.attachment_comparison.get("iterations")
    strategy = info.get("strategy") or {}
    local_trial = local_scope(info)
    checkpoint = (strategy.get("regional_recipe") or {}).get("review_checkpoint")
    checkpoint_continuation = bool(checkpoint and strategy.get("optimization"))
    pending_choice = guidance.get("starting_fit_choice")
    optional_choice = guidance.get("optional_starting_fit_choice")
    starting_choice = (
        None if optional_choice else
        guidance["feedback"][pending_choice["identifier"]] if pending_choice else
        next((row for row in guidance.get("feedback", {}).values()
              if row and row.get("starting_fit_choice")), None)
    )
    density_pair = snapshot.attachment_comparison.get("early_density_comparison")
    common_flow = (
        info["phase"] == "joint"
        or is_common_check(info)
        or info.get("goal") in {
            "shared_check", "form_model_check", "common_continue", "common_multiscale",
        }
        or bool(guidance.get("common_recovery") or guidance.get("common_revision")
                or guidance.get("shared_model_checks"))
        or any(row.get("common_reuse") or row.get("action") == "form_model_check"
               for row in guidance.get("next_forms", {}).values())
    )
    window._guided_common_flow = common_flow
    from diffeoforge.desktop.pilot_review_target import choose as review_target

    automatic = matched = None
    area_choice = not (running or method_choice or common_flow or starting_choice or bounded_action
            or density_pair or guidance.get("guard_failures")
            or guidance.get("qualification_pending") or guidance.get("common_stage_failures"))
    if area_choice:
        automatic = _area_offer(snapshot, guidance, info)
        matched = _area_offer(snapshot, guidance, info, matched=True)
    review = review_target(snapshot, guidance, info, automatic=automatic or matched)
    if method_choice:
        review = None  # Both reviewed fits have their own equally accessible inspection buttons.
    if review and review["pending"]:
        automatic = matched = None
    fallback = getattr(window, "_manual_correction", None)
    manual = fallback[2] if automatic and fallback and fallback[:2] == (
        snapshot.study_directory, automatic) else None
    window._guided_review_target = review
    guard_failures = guidance.get("guard_failures", {})
    stopped_probe = bool(guard_failures and bounded_action and bounded_action["closed"]
                         and bounded_action.get("held")
                         and bounded_action.get("purpose") in COMPARISONS)
    checks_pending = guidance.get('qualification_pending', {})
    common_failures = guidance.get("common_stage_failures", {})
    single_restart = (
        restart and not bounded_action and regional_trial and len(snapshot.candidates) == 1
        and snapshot.candidates[0].status == "interrupted"
        and getattr(snapshot, "status", None) != "running"
        and not (running or checks_pending or guard_failures or common_failures
                 or common_flow or starting_choice or method_choice or checkpoint_continuation)
        and (restart.get("kind") == "cancelled_initial_warm" or restart.get("blocked_reason"))
    )
    window.status.setObjectName("statusWarning" if guard_failures or common_failures else "status")
    window.status.style().unpolish(window.status)
    window.status.style().polish(window.status)
    common_failure = next(iter(common_failures.values()), None)
    failure_inspection = bool(common_failure and common_failure["action"] in {
        "inspect", "inspect_template",
    })
    regional_accepted = bool(
        snapshot.attachment_comparison.get("regional_objective")
        and any(snapshot.visual_reviews.get(c.candidate_id) is True
                for c in snapshot.candidates if c.status == "completed")
    )
    controls = (
        window.find_fit_button,
        window.saved_searches_button,
        window.adaptive_fit_search,
        window.advanced_mode,
        window.afk_mode,
        window.outward_mode,
        window.collect_evidence_button,
        window.keep_previous_button,
        window.selection_combo,
        window.advance_button,
        window.compare_options_button,
        window.use_provisional_button,
        window.denser_model_button,
    )
    window._guided_hidden_visibility = {c: not c.isHidden() for c in controls}
    for control in controls:
        control.hide()
    window._visually_reviewed_candidates = set(snapshot.visual_reviews)
    window._visually_approved_candidates = {k for k, v in snapshot.visual_reviews.items() if v}
    # Generic qualification evidence alone cannot reopen a closed multistage action.
    # The worker must also verify this stage and its remaining reservation.
    if (bounded_action and bounded_action["closed"] and bounded_action.get("resume_checks")
            and len(snapshot.candidates) == 1 and not guard_failures and not common_failure
            and snapshot.candidates[0].status in {"failed", "interrupted"}
            and snapshot.candidates[0].candidate_id in checks_pending):
        _adaptive_checks_view(window, info, bounded_action, running, inherited=inherited)
        return
    approved_common_revision = bool(
        not running and len(snapshot.candidates) == 1
        and snapshot.visual_reviews.get(snapshot.candidates[0].candidate_id) is True
        and guidance.get("common_revision", {}).get(snapshot.candidates[0].candidate_id)
    )
    next_forms = guidance.get("next_forms", {})
    valid_next = next((row for row in next_forms.values() if row.get("available")), None)
    following = valid_next or next((row for row in next_forms.values()
                                    if row.get("action") == "form_model_check"), None)
    progress_summary = following or guidance.get("form_progress_summary")
    reuse = (following or {}).get("common_reuse") or guidance.get("common_recovery") or {}
    next_shared = bool(following and following.get("action") == "form_model_check"
                       and not following.get("joint") and not approved_common_revision)
    revisiting = bool(next_shared and review and review.get("deferred") and not running)
    shared = bool(is_common_check(info) or next_shared or (following or {}).get("joint")
                  or info.get("goal") == "shared_check" or guidance.get("common_recovery"))
    # A pending revision is an offer. Keep the sidebar on the active protocol until adoption.
    active_progress = (guidance.get("form_progress_summary") if approved_common_revision
                       else progress_summary)
    show_steps(window, info, active_progress, shared=shared, guidance=guidance, snapshot=snapshot)
    from diffeoforge.desktop.pilot_shared_progress import shared_specimen, trial_purpose
    from diffeoforge.desktop.shared_live_preview import common_approval

    specimen = shared_specimen(snapshot)
    doing_shared = bool(specimen and running and not (common_failure or guard_failures)
                        and snapshot.candidates[0].status not in {"completed", "failed"})
    approval = (common_approval(snapshot, snapshot.study_directory,
                                snapshot.candidates[0].candidate_id, guidance)
                if specimen else None)
    capacity = reuse.get("capacity_request") if next_shared else None
    prepared_controls = strategy.get("common_capacity_request")
    accepted_to_common = bool(regional_accepted and valid_next
                              and valid_next.get("action") == "form_model_check")
    common_step = None
    if accepted_to_common:
        mode = (valid_next.get("common_reuse") or {}).get("mode")
        common_step = ("Review the saved common fit." if mode in {"review", "feedback"}
                       else "Open the anatomy transfer." if mode == "project_approved"
                       else "Prepare the common fit.")
    saved_seed = (guidance.get("completed_review") or {}).get("initial_source")
    title = QLabel(
        trial_purpose(info) if doing_shared and not checks_pending
        else "Check all pilot specimens together" if (valid_next or {}).get("joint")
        else "Deferred shared fit" if revisiting
        else "Try a denser shared model" if capacity and reuse.get("available")
        else "Review the shared fit" if next_shared and reuse.get("mode") in {"review", "feedback"}
        else "Check the approved shape" if next_shared and reuse.get("mode") == "project_approved"
        else "Shared fit needs attention" if next_shared and not valid_next
        else "Review the shared fit" if shared and review and review["pending"] and not running
        and not (guard_failures or common_failure or checks_pending or info["phase"] == "joint")
        else f"Trial model · {prepared_controls['target_count']:,} control points"
        if prepared_controls and not (approved_common_revision or common_failure or checks_pending
                                      or guard_failures or starting_choice)
        else "Which method fit this specimen better?" if method_choice
        else "Saved fit and prepared correction" if (
            guidance.get("completed_review") and snapshot.candidates[0].status == "pending")
        else "Cancelled correction" if saved_seed
        else "Stopped comparison" if guidance.get("completed_review")
        else "Review completed fit" if (bounded_action and bounded_action.get("review_pause")
                                        and not snapshot.visual_reviews and not running)
        else "Check the approved fit with the common model" if accepted_to_common
        else "Suitable fit saved" if optional_choice
        else "Choose a starting fit" if starting_choice and not running
        else "Review the saved fit" if manual
        else f"Improve the {automatic['reference']['method'].title()} fit"
        if automatic
        else "Review the stopped test" if guard_failures or (
            bounded_action and bounded_action["closed"] and checks_pending)
        else "Finish checks on the saved fit" if checks_pending
        else "Compare control-point density"
        if density_pair
        else "Use the approved common settings"
        if approved_common_revision
        else "Shared model · capture then detail"
        if info.get("goal") == "common_multiscale"
        else "Check the next pilot form"
        if info.get("goal") == "next_form" and not guidance.get("fit_direction")
        else "Check the common model"
        if info.get("goal") in {"form_model_check", "common_continue"}
        else "Check the suitable fit with the atlas model"
        if info.get("goal") == "shared_check"
        else "Joint pilot check"
        if info["phase"] == "joint"
        else "Suitable fit saved"
        if regional_accepted
        else "Improve the fit"
        if info.get("goal") or (guidance["preferred"] and (
            guidance.get("fit_direction") or any(
                value is False for value in snapshot.visual_reviews.values())))
        else "Check another form"
        if info["phase"] == "validate"
        else "Choose a starting method: Current or Varifold"
    )
    title.setObjectName("sectionTitle")
    window.content_layout.addWidget(title)
    explanation = QLabel(
        f"One joint fit of all {snapshot.plan.pilot_subject_count} selected specimens."
        if info["phase"] == "joint"
        else f"{guidance['total']} pilot specimens" if (valid_next or {}).get("joint")
        else f"{reuse['target']} · Test {reuse['test_number']} · Needs improvement"
        if revisiting and reuse.get("test_number") is not None
        else str(reuse.get("target") or following["target"])
        if next_shared and (reuse.get("target") or following.get("target"))
        else f"{info['target']} · 1 specimen from the {guidance['total']} selected"
        if common_flow
        else f"{info['target']} · Test {info['screen_trials_spent']}"
        if bounded_action or automatic or matched
        else f"{info['target']}\nTest {info['screen_trials_spent']}"
        if guidance.get("form_progress_summary")
        else f"{info['target']}\n{guidance['total']} selected pilot forms · "
        f"{guidance['checked']} checked with these settings · "
        f"{info['screen_trials_spent']} tests prepared so far."
    )
    explanation.setObjectName("pilotScope")
    if approval and not (next_shared or (valid_next or {}).get("joint") or revisiting):
        labels = [str(info["target"])]
        if approval.start_test:
            labels.append(f"Starting fit · Test {approval.start_test}")
        if approval.approved_test:
            labels.append(f"Approved fit · Test {approval.approved_test}")
        explanation.setText("   |   ".join(labels))
    explanation.setTextFormat(Qt.TextFormat.PlainText)
    explanation.setWordWrap(True)
    window.content_layout.addWidget(explanation)
    if revisiting:
        paired = guidance.get("paired_screen")
        if (paired and paired["target"] == reuse["target"]
                and (paired.get("summary") or {}).get("rows")):
            from diffeoforge.desktop.pilot_shared_steps import comparison_label

            window.content_layout.addWidget(comparison_label(paired))
    if capacity:
        note = QLabel(capacity_text(capacity) if reuse["available"] else reuse["reason"])
        note.setWordWrap(True)
        note.setObjectName("sharedCapacityPlan")
        window.content_layout.addWidget(note)
    if next_shared and reuse.get("transfer_experiment"):
        from diffeoforge.desktop.common_projection_dialog import open_projection

        inspect_transfer = QPushButton("Inspect previous shared fit")
        experiment = reuse["transfer_experiment"]
        inspect_transfer.clicked.connect(lambda: open_projection(window, snapshot, experiment))
        window.content_layout.addWidget(inspect_transfer, 0, Qt.AlignmentFlag.AlignLeft)
    start_note = guidance.get("prepared_start_note")
    if start_note and not revisiting:
        note = QLabel(start_note)
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setWordWrap(True)
        note.setObjectName("preparedSpecimenStart")
        if guidance.get("paired_screen"):
            window.content_layout.addWidget(InfoDisclosure("Starting fit and controls", note))
        else:
            window.content_layout.addWidget(note)
    if (strategy.get("correction_policy") == ATLAS_FIRST and info["phase"] == "screen"
            and not (method_choice or automatic or matched)):
        from diffeoforge.regional_pilot import MINIMUM_NEW_NATIVE_TIMEPOINTS

        basis_note = QLabel(
            "Each specimen starts on the shared template and control grid. The pilot uses "
            f"RK2 integration with at least {MINIMUM_NEW_NATIVE_TIMEPOINTS} timepoints "
            "so a protected correction can "
            "reuse this basis. A correction with different settings requires a transfer check."
        )
        basis_note.setWordWrap(True)
        window.content_layout.addWidget(InfoDisclosure("Template and control points", basis_note))
    effort_layout = window.content_layout
    previous_individual = bool(accepted_to_common and len(snapshot.candidates) == 1
                               and not (review and review["pending"]) and not starting_choice)
    if previous_individual:
        history = QWidget()
        effort_layout = QVBoxLayout(history)
        history_toggle = InfoDisclosure(
            f"Previous individual fit · Test {info['screen_trials_spent']}", history)
        previous_name = QLabel(info["target"])
        previous_name.setTextFormat(Qt.TextFormat.PlainText)
        previous_name.setWordWrap(True)
        effort_layout.addWidget(previous_name)
    elif accepted_to_common and bounded_action:
        previous_effort = QWidget()
        effort_layout = QVBoxLayout(previous_effort)
        window.content_layout.addWidget(InfoDisclosure(
            f"Individual correction · Test {info['screen_trials_spent']}", previous_effort))
    detected = inherited or automatic_areas(info)
    scope_info = guidance.get("regional_scope")
    if bounded_action:
        extension_from = bounded_action.get("extension_from")
        effort_label = (
            f"Continuation after {extension_from} iterations" if extension_from
            else correction_label(info, bounded_action, scope_info, inherited=inherited)
        )
        effort = QLabel(
            f"{effort_label} · {bounded_action['spent']} / {bounded_action['total']} "
            "iterations used")
        if restart:
            effort.setText(
                f"Interrupted correction · {bounded_action['spent']} / {bounded_action['total']} "
                f"iterations accounted for · {bounded_action['held']} reserved for the old test")
        elif stopped_probe or (saved_seed and bounded_action.get("held")):
            effort.setText(
                f"Stopped correction · {bounded_action['spent']} / {bounded_action['total']} "
                f"iterations accounted for · {bounded_action['held']} reserved for this test")
        effort.setObjectName("adaptiveEffort")
        effort.setWordWrap(True)
        effort_layout.addWidget(effort)
        if bounded_action["closed"]:
            outcome = bounded_action["reason"]
            if not regional_accepted:
                outcome = advice or outcome + " Anatomical review is still required."
            if guidance.get("completed_review"):
                outcome = " ".join(guidance["completed_review"]["warnings"])
                if outcome:
                    outcome = f"Test {guidance['completed_review']['trial_index']} · " + outcome
            if stopped_probe:
                legacy_note = {
                    "baseline_probe": "The extra controls and narrower kernel were not tested.",
                    "cp_probe": "The narrower kernel was not tested.",
                    "motion_probe": "The narrower kernel could not be assessed.",
                }
                reason = "The search stopped before this test could be assessed."
                if not bounded_action.get("search"):
                    reason = legacy_note.get(bounded_action["purpose"], reason)
                outcome = "Comparison incomplete. " + reason
            adaptive_note = QLabel(outcome)
            adaptive_note.setObjectName("adaptiveResult")
            adaptive_note.setToolTip(bounded_action["reason"])
            adaptive_note.setWordWrap(True)
            effort_layout.addWidget(adaptive_note)
    elif regional_trial and not guard_failures and type(iterations) is int and iterations > 0:
        if single_restart:
            text = f"Interrupted single local fit · limit {iterations:,} iterations"
        elif checkpoint:
            total = checkpoint["total_iterations"]
            text = (
                f"Local continuation · up to {iterations:,} more iterations. "
                f"The correction is capped at {total:,} across both tests."
                if checkpoint_continuation else
                f"First local check · up to {iterations:,} of {total:,} correction iterations. "
                "Then inspect each marked area and the surface checks."
            )
        else:
            text = (
                f"Single protected local fit · up to {iterations:,} iterations, "
                "then surface checks."
            )
        note = QLabel(text)
        note.setObjectName("singleRegionalEffort")
        note.setWordWrap(True)
        effort_layout.addWidget(note)
    if (starting_choice or optional_choice) and not running:
        from diffeoforge.desktop.guided_feedback import render_starting_choice

        choice_card = QFrame(window.content)
        choice_card.setObjectName("card")
        choice_card.setProperty("startingFitChoice", True)
        data = starting_choice or guidance["feedback"][optional_choice["identifier"]]
        render_starting_choice(window, data["starting_fit_choice"]["identifier"],
                               QVBoxLayout(choice_card), data)
        if optional_choice:
            notice = QLabel("Checks to review · " + " ".join(optional_choice["reasons"]))
            notice.setObjectName("regionalCheckWarning")
            notice.setWordWrap(True)
            effort_layout.addWidget(notice)
            effort_layout.addWidget(InfoDisclosure("Correct this specimen further", choice_card))
        else:
            window.content_layout.addWidget(choice_card)
    if review and review["pending"] and review["kind"] != "guard_stop" and not starting_choice:
        target_note = QLabel(review["label"] if common_flow else review["explanation"])
        target_note.setObjectName("pilotReviewTarget")
        target_note.setWordWrap(True)
        window.content_layout.addWidget(target_note)
    if scope_info and not detected:
        scope_text = scope_info["text"]
        if restart:
            scope_text = scope_text.replace('This trial:', 'Interrupted trial:', 1)
        scope = QLabel(scope_text)
        scope.setWordWrap(True)
        scope.setObjectName('regionalTrialScope')
        effort_layout.addWidget(scope)
    correction_details = _show_area_scope(
        effort_layout, info, bounded_action, inherited=inherited)
    if progress_summary:
        multiscale = (info.get("strategy") or {}).get("common_multiscale")
        progress_value = (info.get("strategy") or {}).get("form_progress") or {}
        final_values = (multiscale or {}).get("specification", {}).get("stages", [{}])[-1].get(
            "values")
        adopted = (progress_value.get("protocol", {}).get("reference", {}).get("values")
                   == final_values)
        progress_note = QLabel(
            f"Accepted individual fits: {progress_summary['shapes']} / "
            f"{progress_summary['total']} · Review and adopt the new common-model candidate."
            if multiscale and not adopted else
            f"Shape review: {progress_summary['shapes']} / {progress_summary['total']} forms. "
            f"Common-model checks: {progress_summary['checked']} / "
            f"{progress_summary['total']}.")
        progress_note.setWordWrap(True)
        progress_layout = (correction_details if bounded_action and not common_flow
                           else window.content_layout)
        if shared and hasattr(window, "details_pane") and not (multiscale and not adopted):
            progress_note.deleteLater()
        else:
            progress_layout.addWidget(progress_note)
        start_description = (progress_summary.get("common_reuse") or {}).get("start_description")
        descriptions = (progress_summary.get("transfer_note"), start_description)
        if next_shared:
            details = [text for text in dict.fromkeys(descriptions) if text and text != start_note]
            if details:
                window.content_layout.addWidget(InfoDisclosure("Starting fit and settings",
                                                                "\n".join(details)))
        for description in (() if next_shared else dict.fromkeys(descriptions)):
            if not description or description == start_note:
                continue
            note = QLabel(description)
            note.setWordWrap(True)
            window.content_layout.addWidget(note)
        if not start_description and progress_summary.get("common_start") and not capacity:
            start = progress_summary["common_start"]
            note = QLabel(f"Starting model · {start['controls']} controls. "
                          + start.get("reason", "Individual fits and decisions stay saved."))
            note.setWordWrap(True)
            window.content_layout.addWidget(InfoDisclosure("Common control-point basis", note))
    if info.get("goal") == "shared_check" and not start_note:
        note = QLabel("This check uses the standard atlas surface objective. Review the "
                      "result against your approved individual fit before checking other forms.")
        note.setWordWrap(True)
        window.content_layout.addWidget(InfoDisclosure("How this atlas-model check starts", note))
    if info["phase"] == "joint":
        flags = snapshot.attachment_comparison.get("confirmation_freeze_settings", {})
        moving = [name for key, name in (("freeze_template", "template"),
                  ("freeze_control_points", "control points")) if flags.get(key) is False]
        conditions = QLabel(
            ("This joint test estimates the shared " + " and ".join(moving) + ". "
             if moving else "This joint test keeps the template and control points fixed. ")
            + ("It starts from all accepted individual deformation fields on the same basis. "
               if snapshot.attachment_comparison.get("joint_initialization")
               else "It starts new deformation fields. ")
            + "Review every form after the joint fit."
        )
        conditions.setWordWrap(True)
        conditions.setObjectName("jointFitConditions")
        window.content_layout.addWidget(conditions)
    if density_pair:
        from diffeoforge.guided_early_density import ITERATIONS, outcome

        note = QLabel(f"Both fits start from the same saved deformation. Each gets up to "
                      f"{ITERATIONS} iterations with the same integration and fitting settings. "
                      "Compare the whole shape and the marked areas before choosing a fit.")
        note.setWordWrap(True)
        window.content_layout.addWidget(note)
        comparison = outcome(snapshot)
        if comparison:
            conclusion = QLabel({
                "regression": "The denser fit triggered a surface-distance or geometry warning.",
                "improved": "With more points, marked-area distances improved without a "
                            "measured regression elsewhere.",
                "unclear": "The measurements show no clear advantage for more points.",
                "unavailable": "Both fits are saved. A paired measurement is unavailable.",
            }[comparison] + " Inspect the two fits before choosing one.")
            conclusion.setWordWrap(True)
            window.content_layout.addWidget(conclusion)
    if (info.get("goal") and not density_pair and not regional_accepted and not local_trial
            and not detected
            and not approved_common_revision and not guard_failures and not checks_pending):
        from diffeoforge.pilot_recovery import DESCRIPTIONS

        reason = DESCRIPTIONS.get(info["goal"])
        if reason:
            description = QLabel(reason[0] + ". " + reason[1])
            description.setWordWrap(True)
            if bounded_action and not common_flow:
                correction_details.addWidget(description)
            else:
                window.content_layout.addWidget(
                    InfoDisclosure("Why this test was prepared", description)
                    if common_flow else description
                )
    if (info["phase"] == "screen" and not guidance.get("fit_direction")
            and not method_choice and not automatic and not matched):
        why = QLabel(
            "Current uses oriented surfaces; Varifold ignores normal direction. "
            "Inspect each result when ready. You can choose a starting method even if "
            "a feature still needs work."
        )
        why.setWordWrap(True)
        window.content_layout.addWidget(why)
    completed = [c for c in snapshot.candidates if c.status == "completed"]
    window.review_next_button.setText(review["label"] if review else "Review result")
    window.review_next_button.setVisible(bool(review) and not running)
    window.review_next_button.setEnabled(bool(review) and not running)
    if previous_individual and review and review["kind"] == "current" and not running:
        reopen = QPushButton("Reopen approved individual fit")
        reopen.clicked.connect(window.review_next_button.click)
        effort_layout.addWidget(reopen)
        window.review_next_button.hide()
    window.review_next_button.setToolTip(
        review["explanation"] if review else "No completed result is ready for review.")
    _set_action_emphasis(window.review_next_button,
                        bool(review and review["pending"]))
    pending = [c for c in snapshot.candidates if c.status != "completed"]
    unresolved = [
        c for c in snapshot.candidates if c.status not in {"completed", "failed", "interrupted"}
    ]
    failed = [c for c in snapshot.candidates if c.status == "failed"]
    interrupted = [c for c in snapshot.candidates if c.status == "interrupted"]
    resume_checks = (not bounded_action and bool(pending)
                     and all(c.candidate_id in checks_pending for c in pending))
    retry_blocked = any(c.candidate_id in guard_failures for c in pending)
    window.progress.setVisible((running and not doing_shared) or (bool(completed) and not shared))
    window.progress.setRange(0, len(snapshot.candidates))
    window.progress.setValue(len(completed))
    window.progress.setFormat(f"{len(completed)} of {len(snapshot.candidates)} trials completed")
    window.start_button.setText(
        common_failure["label"]
        if common_failure
        else "Review numerical failure · this test cannot be rerun"
        if retry_blocked
        else "Resume checks on saved fit · no new fitting"
        if resume_checks
        else f"Run joint check · {snapshot.plan.pilot_subject_count} specimens"
        if info["phase"] == "joint"
        else "Run common-model test · capture → detail · 2 stages"
        if (info.get("strategy") or {}).get("common_multiscale", {}).get("stage") == "capture"
        else "Run final detail stage · retain the checked capture"
        if (info.get("strategy") or {}).get("common_multiscale", {}).get("stage") == "detail"
        else f"Run control-point comparison · {len(pending)} remaining"
        if density_pair
        else f"Retry {interrupted[0].label} on this specimen"
        if len(pending) == len(interrupted) == 1
        else f"Run remaining {pending[0].label} fit · 1 specimen"
        if (info["phase"] == "screen" and len(snapshot.candidates) == 2
            and len(pending) == 1 and pending[0].status == "pending")
        else f"Compare Current / Varifold · {len(pending)} trials on 1 specimen"
        if len(snapshot.candidates) == 2
        else "Run prepared test · 1 trial on 1 specimen"
    )
    if (shared and not common_failure and not retry_blocked and not resume_checks
            and len(pending) == 1 and pending[0].status == "pending"
            and info["phase"] != "joint" and info.get("goal") != "common_multiscale"
            and type(iterations) is int and iterations > 0):
        window.start_button.setText(f"Run shared fit · up to {iterations} iterations")
    elif common_flow and not common_failure and info["phase"] != "joint" and info.get("target"):
        window.start_button.setText(f"{window.start_button.text()} · {info['target']}")
    can_run = bool(pending) and not failure_inspection
    if bounded_action:
        can_run = can_run and not bounded_action["closed"] and not checks_pending
        action_name = "adaptive local correction" if local_trial else "adaptive correction"
        window.start_button.setText(
            "Run +300 continuation" if bounded_action.get("extension_from") else
            f"Run {action_name} · ≤{bounded_action['total']} total iterations")
        if can_run and bounded_action.get("first_stage"):
            window.start_button.setText(
                f"Run correction · ≤{bounded_action['stage_iterations']} iterations, then review")
    elif regional_trial and can_run and not (resume_checks or common_flow or retry_blocked):
        window.start_button.setText(
            "Run local continuation" if checkpoint_continuation else
            f"Run first local check · up to {iterations} iterations" if checkpoint else
            "Run single protected local fit"
        )
    if (can_run and not running and not resume_checks and not retry_blocked and not common_failure
            and not density_pair and info.get("goal") != "common_multiscale"
            and not bounded_action and not regional_trial and type(iterations) is int
            and iterations > 0):
        effort = QLabel(f"Up to {iterations:,} optimizer iterations per trial. "
                        "Inspect the result and its surface checks after fitting.")
        effort.setObjectName("preparedTrialEffort")
        effort.setWordWrap(True)
        window.content_layout.addWidget(effort)
    window.start_button.setVisible(can_run and not retry_blocked and not doing_shared)
    window.start_button.setEnabled(can_run and not running and not retry_blocked)
    window.start_button.setToolTip(
        common_failure["message"]
        if common_failure
        else "Inspect the retained fit and numerical failure. The same failed test cannot be rerun."
        if retry_blocked else "Reverify the saved native result and finish its surface checks. "
        "The optimizer will not be started again."
        if resume_checks else ""
    )
    _set_action_emphasis(window.start_button, can_run and not running and not retry_blocked)
    window.cancel_button.setVisible(running)
    window.cancel_button.setEnabled(running)
    inspected_feedback = any(
        value and value.get("current_inspected")
        for value in guidance.get("feedback", {}).values()
    )
    window.status.setText(
        "Checking the saved shared fit…" if doing_shared and checks_pending
        else "Fitting the original with shared settings…" if doing_shared
        else "Computing the confirmed batch…"
        if running
        else common_failure["message"]
        if common_failure
        else review["explanation"] if review and review["kind"] == "guard_stop" and retry_blocked
        else next(iter(guard_failures.values()))["message"]
        if retry_blocked
        else "Fit saved; checks incomplete. Resume checks without fitting again."
        if resume_checks
        else "This adaptive test stopped. The saved fit cannot resume its checks here."
        if bounded_action and checks_pending
        else f"Test {info['screen_trials_spent']} is saved as suitable. {common_step}"
        if common_step
        else reuse.get("reason") or "Review the deferred fit." if revisiting
        else valid_next.get("transfer_note") or "Suitable fit saved. Prepare the next check."
        if valid_next
        else "This trial stopped before completion. You can retry it from the saved pilot."
        if interrupted and not failed
        else "A trial failed. Inspect details, retry, or choose an approved alternative."
        if failed
        else "Suitable fit saved. Review the next-form input issue below."
        if next_forms
        else "Suitable fit saved. Next: prepare its atlas-model check below."
        if regional_accepted and any(row.get("available") for row in
            guidance.get("shared_model_checks", {}).values())
        else "Fit saved as suitable. Inspect or close; further refinement is optional."
        if regional_accepted
        else "Feedback saved."
        if completed and inspected_feedback
        else "Waiting for your review. Compare the shared fit with the approved shape."
        if specimen and approval and completed and review and review["pending"]
        else "Result ready for review."
        if completed
        else "Continuation prepared. Select Run to continue from the saved fit."
        if bounded_action and bounded_action.get("extension_from")
        else "Test prepared. Select Run when ready."
    )
    if not running and common_failure:
        if common_failure["action"] == "inspect_template":
            pin_action(window, snapshot, common_failure["label"], "inspect_failed_template",
                       common_failure["candidate_id"], common_failure["message"])
        elif common_failure.get("reference"):
            pin_action(window, snapshot, common_failure["label"], "common_retained",
                       common_failure["reference"], common_failure["message"])
    if (approved_common_revision and not unresolved and not common_failure and not starting_choice
            and (guidance.get("common_recovery") or {}).get("mode") == "adopt"):
        pin_revision(window, snapshot, guidance, info.get("target"))
    if (not running and not unresolved and not common_failure and not starting_choice
            and not window._guided_footer_action):
        for identifier, following in next_forms.items():
            if following.get("available"):
                if ((following.get("common_reuse") or {}).get("mode") in {"review", "feedback"}
                        and review and review["kind"] == "common"):
                    continue  # The fixed review button already names this exact saved result.
                window.next_step_button.setText(following["label"])
                window.next_step_button.setVisible(True)
                window.next_step_button.setEnabled(True)
                window.next_step_button.setToolTip(
                    following.get("transfer_note") or "Prepare the next pilot step.")
                window._guided_footer_action = (snapshot.study_directory,
                    "adaptive_" + following["action"], identifier)
                reuse = following.get("common_reuse") or {}
                if reuse.get("mode") in {"review", "feedback"}:
                    window._guided_footer_action = (snapshot.study_directory,
                        "common_review", reuse["reference"])
                elif reuse.get("mode") == "project_approved":
                    window._guided_footer_action = (snapshot.study_directory,
                        "project_approved", reuse)
                    window.next_step_button.setToolTip(reuse["reason"])
                _set_action_emphasis(window.next_step_button, True)
                break

    direction_pinned = False
    area_pinned = False
    direction = None if starting_choice or automatic or matched else guidance.get("fit_direction")
    resume_search = bool(direction and direction["mode"] == "blocked"
                         and direction.get("resume_adaptive") and bounded_action
                         and bounded_action.get("review_pause") and not bounded_action["closed"])
    retry_selected = bool(
        advice and direction and direction.get("explicit_start")
        and direction["mode"] == "trial" and not regional_accepted
        and direction["request"].get("bounded_fit_available")
    )
    deferred = guidance.get("defer_common") or {}
    defer_label = "Review next specimen · " + (deferred.get("target") or "")
    defer_reason = ("This shared-settings check stays open. Prepare the individual fit for "
                    f"{deferred.get('target')}, then return to the shared checks.")
    keep_settings = deferred.get("keep_settings", False)
    if keep_settings:
        defer_label = "Check next specimen · keep settings"
        defer_reason = (f"Prepare one common fit for {deferred['target']} with the same settings. "
                        "This fit stays unresolved. Choose Run separately.")
    comparison = (guidance.get("paired_screen") or {}).get("summary") or {}
    keep_advised = keep_settings and (comparison.get("paused") or
                                      comparison.get("complete") and not comparison["recommend"])
    stalled = (guidance.get("common_recovery") or {}).get("mode") == "stalled"
    if (deferred.get("available") and not running and not unresolved
            and not common_failure and not starting_choice
            and (keep_advised or (not keep_settings and stalled))):
        if pin_action(window, snapshot, defer_label, "adaptive_defer_common",
                      snapshot.candidates[0].candidate_id, defer_reason,
                      goal=deferred["target"] if keep_settings else None):
            window.status.setText(comparison["message"] if keep_advised else defer_reason)
    marked_direction = bool(direction and direction["mode"] == "trial" and not common_flow
                            and direction["request"]["goal"] == "regional")
    offers = guidance.get("density_comparisons", {})
    optional_density = None
    if single_restart:
        label = "Retry single local fit now"
        if type(iterations) is int and iterations > 0:
            label += f" · up to {iterations:,} iterations"
        window.start_button.setText(label)
        window.start_button.setToolTip("Rerun the single test with its original settings.")
        if restart.get("blocked_reason"):
            window.status.setText(restart["blocked_reason"])
        else:
            pin_action(window, snapshot, "Prepare adaptive correction",
                       "adaptive_restart_interrupted", interrupted[0].candidate_id,
                       SEARCH_DESCRIPTION + " Choose Run separately.", goal=restart)
            window.status.setText("Prepare a new search from the saved fit and marks, then choose "
                                  "Run. The interrupted test stays stopped.")
    elif method_choice and not running:
        comparison = guidance["provisional_comparison"]
        reason = ("Both fits need improvement. Which method better preserved the overall shape "
                  "and the projections that matter to you? " + (
                      "If neither looks better, compare both on the next specimen."
                      if comparison["available"] else comparison["explanation"]))
        pin_action(window, snapshot, "Choose starting method", "choose_method", None, reason)
        window.status.setText(reason)
    elif not running and not unresolved and not common_failure and not starting_choice:
        pin_recovery(
            window, snapshot, guidance.get("common_recovery"), current_target=info.get("target"),
        )
        pin_revision(window, snapshot, guidance, info.get("target"))
        if manual:
            area_pinned = pin_action(
                window, snapshot, "Mark areas on the saved fit", "manual_correction",
                (automatic["identifier"], automatic["reference"]),
                "Inspect the saved fit and choose areas to improve. No fitting starts.",
            )
            if area_pinned:
                window.status.setText(manual)
                window.status.show()
        elif automatic or matched:
            # The area source changes, the local objective does not. Keep the
            # standard whole-surface alternative inside the adjustment panel.
            offer = matched or automatic
            area_pinned = pin_action(
                window, snapshot, offer["title"], "adaptive_auto_correction",
                offer["identifier"], offer["reason"] + " Choose Run separately.",
                goal=deepcopy(offer),
            )
            if area_pinned:
                window._correction_snapshot = snapshot
                if automatic:
                    window.interactive_button.setEnabled(True)
                    window.interactive_button.show()
                else:
                    window.correction_back_button.setEnabled(True)
                    window.correction_back_button.show()
                window.status.setText(offer["reason"] if matched else
                                      "Automatic finds areas. Interactive lets you mark them.")
                window.status.show()
        if direction and not common_flow and (retry_selected or not (review and review["pending"])):
            mode = direction["mode"]
            if mode == "compare":
                direction_pinned = pin_action(
                    window, snapshot, ("Compare affected areas" if direction.get("tradeoff")
                                       else "Compare saved fits"),
                    "fit_direction_compare", direction,
                    "Open both saved fits at the same scale. Starts no fitting.",
                )
            elif mode == "inputs":
                direction_pinned = pin_action(
                    window, snapshot, "Inspect template and alignment",
                    "fit_direction_inputs", direction["current"],
                    "Open the saved input surfaces. Starts no fitting.",
                )
            elif mode == "return":
                direction_pinned = pin_action(
                    window, snapshot, f"Work from saved fit · {direction['start_label']}",
                    "fit_direction_working", (direction["identifier"], direction["current"]),
                    "Open the saved reconstruction to confirm areas to improve and retain.",
                    goal=direction.get("partial", False),
                )
            elif mode == "blocked":
                if not resume_search:
                    direction_pinned = pin_action(
                        window, snapshot, "Review other adjustments and input checks",
                        "show_adjustments", direction["identifier"],
                        "See other options for this starting fit and its existing marks.",
                    )
                window.status.setText(direction["reason"])
            elif mode == "trial":
                from diffeoforge import regional_joint_surface
                from diffeoforge.pilot_adaptive_run import eligible as adaptive_eligible

                bounded = (not common_flow
                           and direction["request"].get("bounded_fit_available") is True
                           and adaptive_eligible(direction["request"]))
                title = direction["title"]
                if bounded:
                    title = ("Fit marked areas together · adaptive correction"
                             if regional_joint_surface.supported(direction["request"]["regions"])
                             else "Adaptive correction") + " · ≤600 total iterations"
                if marked_direction:
                    title += " · includes whole surface"
                direction_pinned = pin_action(
                    window, snapshot,
                    title + " · " + direction['start_label'],
                    "adaptive_bounded_fit" if bounded else direction.get(
                        "action", "adaptive_recover_start"), direction["identifier"],
                    (SEARCH_DESCRIPTION + " Choose Run separately."
                     if bounded
                     else "Prepare this one test. Fitting starts only when you choose Run."),
                    goal=(dict(bounded_action=direction.get(
                        "action", "adaptive_recover_start"), goal=direction["request"])
                        if bounded else direction["request"]),
                )
            elif mode == "density":
                identifier = direction["identifier"]
                direction_pinned = pin_action(
                    window, snapshot, _density_label(offers[identifier]),
                    "adaptive_density_comparison", identifier,
                    "Prepare two short trials from the same saved fit. Run starts both.",
                )
            if direction_pinned:
                window.status.setText(direction["reason"])
        identifier = direction["identifier"] if direction else None
        if identifier not in offers:
            identifier = next((key for key, row in offers.items()
                               if row["reference"]["method"] == guidance["preferred"]),
                              next(iter(offers), None))
        if (identifier is not None and not common_flow
                and not (direction_pinned and direction["mode"] == "density")):
            optional_density = identifier

    def add_density_offer(dispatch):
        # The paired view clears the previous layout. Attach the optional
        # comparison only after the active view has built its own controls.
        if optional_density is None:
            return
        density = QPushButton(_density_label(offers[optional_density]))
        density.setToolTip("Prepare two short trials from the same saved fit. Run starts both.")
        density.clicked.connect(lambda: dispatch(optional_density))
        window.content_layout.addWidget(InfoDisclosure("Optional control-point test", density))

    def recovery_tools(candidate, layout):
        if starting_choice or method_choice:
            return  # No parameter adjustment may silently select an older field.
        if ((direction and direction.get("explicit_start")
             and direction["identifier"] != candidate.candidate_id)
                or (matched and matched["identifier"] != candidate.candidate_id)):
            # Choosing the other method is still explicit on its card. Do not
            # duplicate the selected field's adjustments under another method.
            return
        if not (direction_pinned or marked_direction or area_pinned or resume_search):
            _recovery(window, snapshot, candidate, layout, guidance)
            return
        panel = QWidget()
        pinned_request = (direction["request"]["request"] if direction_pinned
                          and direction["mode"] in {"trial", "density"}
                          and direction["identifier"] == candidate.candidate_id else None)
        _recovery(window, snapshot, candidate, QVBoxLayout(panel), guidance,
                  optional=True, pinned_request=pinned_request)
        adjustments = InfoDisclosure("Other adjustments and input checks", panel)
        adjustments.setObjectName("adjustments-" + candidate.candidate_id)
        layout.addWidget(adjustments)

    def action(layout, label, kind, identifier, *, goal=None, available=True, fixed=False):
        enabled = not running and not unresolved and available and not starting_choice
        dispatch = kind if kind == "finish_joint" else "adaptive_" + kind
        if fixed and enabled and pin_action(
            window, snapshot, label, dispatch, identifier, "Prepare the next pilot step.",
            goal=goal,
        ):
            return window.next_step_button
        button = QPushButton(label, window.content)
        button.setVisible(enabled)
        button.setEnabled(enabled)
        _set_action_emphasis(button, enabled and not common_flow)
        button.clicked.connect(
            lambda: window._start_pilot(adaptive=False, guided_action=(dispatch, identifier, goal))
        )
        layout.addWidget(button)
        return button

    if starting_choice and not running and not unresolved:
        pending_choice = starting_choice["starting_fit_choice"]
        pin_action(window, snapshot, "Choose starting fit", "fit_direction_choose_start",
                   dict(starting_fit_choice=pending_choice, choices=starting_choice["choices"]),
                   "Inspect the latest fit or the earlier comparison, then explicitly save "
                   "the starting fit and its red/green areas. Starts no fitting.")
        window.status.setText("Starting fit not selected. Review the reported checks, then "
                              "choose the exact saved fit to continue from.")

    # A closed action can recommend an earlier field. A verified human choice
    # or approval already has its own next step, including after reopening.
    extension = (bounded_action or {}).get("extension")
    reviewed_next = valid_next or regional_accepted or (
        direction_pinned and direction.get("explicit_start") and not extension)
    pending_latest = review and review["pending"] and review["kind"] == "current"
    if retry_selected and direction_pinned:
        adaptive_note.hide()  # The user has already inspected and chosen the next starting fit.
    if (bounded_action and bounded_action.get("review_pause")
            and not bounded_action["closed"] and len(completed) == 1
            and not (running or pending or starting_choice or guard_failures or common_failure
                     or checks_pending or valid_next or regional_accepted)
            and snapshot.visual_reviews.get(completed[0].candidate_id) is not True):
        number = info["screen_trials_spent"]
        window.start_button.setText("Continue adaptive search")
        window.start_button.setToolTip(
            f"Start the next comparison (up to {bounded_action['next_stage']['iterations']} "
            f"iterations) and continue within the original {bounded_action['total']}-iteration "
            "budget. The saved fit stays available.")
        window.start_button.setEnabled(True)
        window.start_button.show()
        if pending_latest:
            window.review_next_button.setText(f"Review completed fit · Test {number}")
            window.status.setText(
                f"Test {number} saved. Review the fit or continue the search. No fit is running.")
            _set_action_emphasis(window.start_button, False)
        elif not window._guided_footer_action:
            if resume_search:
                window.status.setText(direction["reason"])
                window.status.show()
            else:
                window.status.setText("Review saved. Continue the search to test other settings.")
    if (advice and pending_latest and not (running or starting_choice or reviewed_next
            or common_failure or retry_blocked or unresolved or extension)):
        retained = bounded_action.get("recommendation")
        if retained and retained["directory"] != str(snapshot.study_directory):
            # Keep the latest attempt available for its own decision. A retained
            # fit is a separate, inspectable starting point, never a new approval.
            pin_action(window, snapshot, "Review saved fit · " + bounded_action["retained_label"],
                       "bounded_retained", (snapshot.candidates[0].candidate_id, retained),
                       "Inspect this saved fit and its marks. No fit starts.")
        window.status.setText(advice)
        adaptive_note.hide()
    if (bounded_action and bounded_action.get("recommendation") and not running
            and not starting_choice and not reviewed_next
            and not (pending_latest and not extension)
            and not common_failure and not retry_blocked):
        retained = bounded_action["recommendation"]
        identifier = snapshot.candidates[0].candidate_id
        # A numerical recommendation is viewable; it is not a saved human choice.
        window._guided_footer_action = None
        if extension or restart:
            if restart:
                # The inspected selection stays editable, even when a new preparation
                # is blocked. Never send the primary action back to the same editor.
                adaptive_note.hide()
                label = bounded_action["retained_label"]
                blocked = restart.get("blocked_reason")
                if blocked:
                    window.next_step_button.hide()
                    window.status.setText(blocked)
                else:
                    pin_action(window, snapshot, f"Prepare new adaptive correction · {label}",
                               "adaptive_restart_interrupted", identifier,
                               "Use the selected fit and saved marks. Choose Run to start fitting.",
                               goal=restart)
                    window.status.setText(
                        f"{label} selected. Prepare a new correction with the saved marks, "
                        "then choose Run. The interrupted test stays stopped.")
            else:
                pin_action(window, snapshot, "Prepare +300 iterations",
                           "adaptive_extend_bounded", identifier,
                           "Continue from this exact saved fit with the same areas and settings. "
                           "Fitting starts when you select Run.",
                           goal=extension)
                window.status.setText(_extension_reason(extension))
            if not pending_latest:
                review = None
                window._guided_review_target = dict(
                    root=snapshot.study_directory, kind="bounded_retained",
                    candidate_id=identifier, reference=retained,
                )
                window.review_next_button.setText("Review retained fit · mark / edit areas")
                window.review_next_button.setToolTip("Inspect the saved fit and its areas.")
                window.review_next_button.setEnabled(True)
                window.review_next_button.show()
        else:
            review = None
            window._guided_review_target = None
            window.review_next_button.hide()
            title = ("Review saved fit · " + bounded_action["retained_label"] if advice else
                     "Review retained adaptive fit · mark / edit areas")
            if saved_seed:
                title = f"Edit correction areas · {bounded_action['retained_label']}"
            elif guidance.get("completed_review") and bounded_action.get("retained_label"):
                title = f"Inspect retained fit · {bounded_action['retained_label']}"
            pin_action(window, snapshot, title,
                       "bounded_retained", (identifier, retained),
                       "Inspect the verified retained field. Save a starting fit and its marks "
                       "explicitly before preparing another action.")
            window.status.setText(advice or bounded_action["reason"] + " Review the retained fit.")
            if advice:
                adaptive_note.hide()

    if window._guided_footer_action and window._guided_footer_action[1] in {
            "adaptive_bounded_fit", "adaptive_restart_interrupted", "adaptive_auto_correction"}:
        window._guided_footer_time = CorrectionTime()
        if single_restart:
            window._guided_footer_time.limit.setText("Limit adaptive correction time")
        window.content_layout.addWidget(window._guided_footer_time)

    if (area_choice and not automatic and not matched and not regional_trial and not unresolved
          and not (review and review["pending"])
          and (marks := [mark for key, row in guidance.get("feedback", {}).items()
                         if snapshot.visual_reviews.get(key) is False
                         for mark in ((row or {}).get("problem_regions") or {}).get(
                             info["target"], ())])):
        reason = ("Green marks require the standard protected correction."
                  if any(mark.get("purpose") == "fixed" for mark in marks)
                  else "The local fit used by Automatic is unavailable for this selection.")
        note = QLabel(reason + " Standard correction also fits the whole surface.")
        note.setWordWrap(True)
        window.content_layout.addWidget(note)

    # Once a starting method is chosen, its own recovery or continuation takes over.
    screen_methods = snapshot.attachment_comparison.get("methods", {})
    if (info["phase"] == "screen" and len(completed) == len(snapshot.candidates) == 2
            and {screen_methods.get(c.candidate_id) for c in completed} == {"current", "varifold"}
            and not (running or density_pair or starting_choice or guard_failures or common_flow
                     or checks_pending or direction or automatic or matched
                     or guidance.get("working_proposals")
                     or any(row.get("available") for row in next_forms.values()))):
        from diffeoforge.desktop.pilot_method_comparison import render as compare_methods

        def current_view():
            return (window._prepared_view is prepared and window.study_directory ==
                    snapshot.study_directory and not (
                        window._view_loading or window._view_closed or window._review_saving
                        or window._worker or window._restoring_search))

        def choose(kind, identifier, evidence=None):
            if current_view():
                window._start_pilot(adaptive=False,
                                    guided_action=("adaptive_" + kind, identifier, evidence))

        def inspect(candidate):
            if current_view():
                window._open_candidate(candidate)

        compare_methods(window, prepared, info, choose=choose, inspect=inspect)
        add_density_offer(lambda selected: choose("density_comparison", selected))
        window.next_step_button.hide()
        window.review_next_button.hide()
        window.progress.hide()
        can_choose = guidance.get("screen_references") or all(
            c.candidate_id in snapshot.visual_reviews for c in completed)
        window.status.setText("Choose a starting method." if can_choose
                              else "Inspect and rate the fits.")
        window.status.hide()
        return

    add_density_offer(lambda selected: window._start_pilot(
        adaptive=False, guided_action=("adaptive_density_comparison", selected, None)))

    # Candidate identity is captured by each card's callbacks, never a shared selector.
    for candidate in snapshot.candidates:
        feedback = guidance.get("feedback", {}).get(candidate.candidate_id)
        working = guidance.get("working_proposals", {}).get(candidate.candidate_id)
        separate_start = bool(working and candidate.status == "completed" and not running
                              and snapshot.visual_reviews.get(candidate.candidate_id) is not True)
        if separate_start:
            from diffeoforge.desktop.guided_feedback import render_starting_fits

            start_card = QFrame(window.content)
            start_card.setObjectName("card")
            start_card.setProperty("workingFit", True)
            start_layout = QVBoxLayout(start_card)
            render_starting_fits(
                window, snapshot, candidate.candidate_id, start_layout, feedback,
                edit_current=bool(direction and direction["mode"] == "blocked"
                                  and direction["identifier"] == candidate.candidate_id),
            )
            if not unresolved:
                recovery_tools(candidate, start_layout)
            if review and review["pending"] and review["kind"] == "common":
                for button in start_card.findChildren(QPushButton):
                    _set_action_emphasis(button, False)
                window.content_layout.addWidget(InfoDisclosure(
                    "Earlier starting fit and optional repair tools", start_card))
            else:
                window.content_layout.addWidget(start_card)
        card = QFrame(window.content)
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        card.setObjectName("card")
        card.setProperty(
            "pilotMethod", snapshot.attachment_comparison["methods"][candidate.candidate_id]
        )
        card.setProperty("pilotCandidate", candidate.candidate_id)
        layout = QVBoxLayout(card)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        if revisiting:
            previous = QLabel(info["target"])
            previous.setTextFormat(Qt.TextFormat.PlainText)
            previous.setWordWrap(True)
            layout.addWidget(previous)
            if start_note:
                note = QLabel(start_note)
                note.setTextFormat(Qt.TextFormat.PlainText)
                note.setWordWrap(True)
                layout.addWidget(note)
        candidate_label = candidate.label
        if stopped_probe or (bounded_action and bounded_action.get("search")):
            method = snapshot.attachment_comparison["methods"][candidate.candidate_id]
            phase = ("Standard correction" if inherited else "Automatic" if detected
                     else COMPARISONS[bounded_action["purpose"]] if not bounded_action.get("search")
                     else "Marked-area search" if (bounded_action.get("joint_status")
                                                   or bounded_action.get("iterative"))
                     else adaptive_phase(bounded_action))
            candidate_label = method.title() + " · " + phase
        method_title = QLabel(("Latest attempt · saved for comparison: " if separate_start else "")
                              + candidate_label)
        method_title.setObjectName("sectionTitle")
        layout.addWidget(method_title)
        from diffeoforge.pilot_multiscale_study import marker as multiscale_marker

        multiscale = multiscale_marker(snapshot.attachment_comparison)
        if multiscale:
            number = 1 if multiscale["stage"] == "capture" else 2
            description = ("Capture the overall shape; detail follows after its checks."
                           if number == 1 else
                           "Match detail from this form's checked capture; review this result.")
            note = QLabel(f"Common model · stage {number} of 2: {description} "
                          f"{multiscale['specification']['controls']:,} shared control points "
                          "· up to 120 iterations in this stage.")
            note.setObjectName("commonMultiscaleStage")
            note.setWordWrap(True)
            layout.addWidget(note)
        decision = snapshot.visual_reviews.get(candidate.candidate_id)
        already_inspected = bool(feedback and feedback.get("current_inspected"))
        state = (
            "Fit saved · checks incomplete"
            if candidate.candidate_id in checks_pending
            else candidate.status.title()
            if candidate.status in {"failed", "interrupted"}
            else "Suitable for this form"
            if decision is True
            else "Needs improvement"
            if decision is False
            else "Inspected · suitability not yet approved"
            if already_inspected
            else "Ready to inspect"
            if candidate.status == "completed"
            else "Computing / queued"
            if running
            else candidate.status.title()
        )
        runtime = (candidate.metrics or {}).get("runtime_seconds")
        total = (candidate.metrics or {}).get("pipeline_wall_seconds")
        effort = (candidate.metrics or {}).get("objective_stages") or {}
        if multiscale and effort.get("stage") == "detail":
            if total is not None and effort.get("capture_pipeline_wall_seconds") is not None:
                total += effort["capture_pipeline_wall_seconds"]
            if runtime is not None and effort.get("capture_runtime_seconds") is not None:
                runtime += effort["capture_runtime_seconds"]
        if total is not None:
            state += f" · {total / 60:.1f} min total"
            if runtime is not None:
                state += (f" ({runtime / 60:.1f} min fitting across both stages)"
                          if multiscale and effort.get("stage") == "detail" else
                          f" · {runtime / 60:.1f} min fit run" if regional_trial else
                          f" ({runtime / 60:.1f} min fitting)" if multiscale else
                          f" ({runtime / 60:.1f} min including review waits)")
        elif runtime is not None:
            state += f" · {runtime / 60:.1f} min"
        resumed = (candidate.metrics or {}).get('qualification_resume_wall_seconds')
        if resumed is not None:
            state += f" · {resumed / 60:.1f} min resumed checks, no new fitting"
        from diffeoforge.guided_progress import iteration_limited

        capped = iteration_limited(candidate)
        if capped:
            state += " · iteration limit, provisional"
        elif (candidate.metrics or {}).get("optimizer_stop_signal") == "pilot_review_request":
            state += " · ended at intermediate review, not converged"
        # The live header also follows export and checks. A static "Computing"
        # label here would outlive the optimizer.
        label = QLabel(state)
        label.setWordWrap(True)
        if doing_shared:
            label.hide()
        layout.addWidget(label)
        subjects = (candidate.metrics or {}).get("attachment_comparison", {}).get("subjects", {})
        ordinary = next((r["ordinary_quality"] for r in subjects.values()
                         if r.get("ordinary_quality")), None)
        if ordinary:
            checked = QLabel("Source, time-resolution and native-export checks passed. "
                "Inspect the shape before choosing Suitable fit."
                if ordinary.get("passed") else
                "Numerical checks did not pass. Your earlier fit stays saved; inspect "
                "the technical measurements before another test.")
            checked.setWordWrap(True)
            checked.setObjectName("commonOrdinaryQuality")
            layout.addWidget(checked)
        cohort = [r["cohort_quality"] for r in subjects.values() if r.get("cohort_quality")]
        if cohort:
            checked = QLabel(f"Shared-source, time-resolution and export checks passed for "
                f"all {len(cohort)} forms. Review the checked reconstructions below."
                if all(r.get("passed") for r in cohort) else
                "Shared-field checks did not pass for every form. Earlier suitable fits "
                "and decisions stay saved.")
            checked.setObjectName("commonCohortQuality")
            checked.setWordWrap(True)
            layout.addWidget(checked)
        quality = next((r["regional_quality"] for r in subjects.values()
                        if r.get("regional_quality")), None)
        if quality:
            if quality.get('qualification_wall_seconds') is not None:
                state += f" · {quality['qualification_wall_seconds']/60:.1f} min checks"
                label.setText(state)
            if quality.get('numerical_selection_suitable') is False:
                label.setText('Numerical checks did not pass · '+state)
                label.setObjectName('statusWarning')
            note = QLabel(_regional_check_note(
                quality, capped=capped, approved=decision is True, starting_choice=starting_choice,
                detected=detected,
            ))
            note.setObjectName("regionalCheckOutcome")
            note.setWordWrap(True)
            layout.addWidget(note)
            from diffeoforge.desktop.pilot_area_progress import area_changes

            changes, protected = area_changes(
                info.get("feedback"), subjects.get(info["target"], {}), automatic=detected)
            if changes or protected:
                measurements = correction_details if bounded_action else layout
                area_label = "Detected" if detected else "Improve"
                areas = QLabel(
                    ("Current trial · " if bounded_action else "") +
                    "P95 change in percentage points of the original diagonal · "
                    "Original → fit / fit → original · Negative means closer"
                    + (f"\n{area_label}   " + "   |   ".join(changes) if changes else "")
                )
                areas.setObjectName("markedAreaP95Changes")
                areas.setWordWrap(True)
                measurements.addWidget(areas)
                if protected:
                    fixed = QLabel("Retain   " + "   |   ".join(protected))
                    fixed.setObjectName("retainedAreaP95Changes")
                    fixed.setWordWrap(True)
                    measurements.addWidget(fixed)
        from diffeoforge.guided_density import refinement_for

        initialization = refinement_for(snapshot.attachment_comparison, candidate.candidate_id)
        if guidance.get("common_capacity_start"):
            starting = QLabel(guidance["common_capacity_start"])
            starting.setWordWrap(True)
            if approval and approval.start_test and approval.approved_test:
                layout.addWidget(InfoDisclosure("Why this starting fit?", starting))
            else:
                (correction_details if bounded_action else layout).addWidget(starting)
        elif (initialization and not start_note and candidate.candidate_id not in guard_failures
              and not (local_trial and initialization.get("initialization") == "residual")):
            starting = QLabel(
                "Starting from your saved fitted shape; optimizer history starts anew."
                if initialization.get("initialization") == "learned"
                else "Starting from the saved deformation with additional zero-momentum "
                "control points; optimizer history starts anew."
                if initialization.get("initialization") == "nested"
                else "Retaining your saved deformation as a fixed prefix and fitting a "
                "local residual. The complete field chain is evaluated from the original source."
                if initialization.get("initialization") == "residual"
                else "This adjustment requires a fresh fit. "
                "Compare it with your saved starting fit."
            )
            starting.setWordWrap(True)
            layout.addWidget(starting)
        if density_pair and candidate.status == "completed":
            metrics = candidate.metrics or {}
            surface = metrics.get("original_surface_fit", {}).get(info["target"], {})
            if surface.get("diagonal"):
                diagonal = surface["diagonal"]
                distances = QLabel(
                    f"P95 {100 * surface['p95'] / diagonal:.3f}% · "
                    f"P99 {100 * surface['p99'] / diagonal:.3f}% of target diagonal · "
                    f"{metrics['final_iteration']} / {metrics['maximum_iterations']} iterations"
                )
                distances.setWordWrap(True)
                layout.addWidget(distances)
        report = common_failures.get(candidate.candidate_id)
        if report:
            detail = QLabel(report["detail"])
            detail.setTextFormat(Qt.TextFormat.PlainText)
            detail.setWordWrap(True)
            layout.addWidget(InfoDisclosure(report["title"], detail))
        elif candidate.status in {"failed", "interrupted", "orphaned"}:
            failure = guard_failures.get(candidate.candidate_id)
            if failure and not (review and review["kind"] == "guard_stop"
                                and review["candidate_id"] == candidate.candidate_id):
                note = QLabel(failure["message"])
                note.setWordWrap(True)
                note.setObjectName("statusWarning")
                layout.addWidget(note)
            if candidate.candidate_id in checks_pending:
                note = QLabel(
                    "This adaptive test cannot resume surface checks here."
                    if bounded_action else
                    "The native fit finished. Choose Resume checks on saved fit "
                    "to complete its checks without fitting again.")
                note.setWordWrap(True)
                layout.addWidget(note)
            else:
                title = "Technical failure" if candidate.status == "failed" else "Attempt details"
                details = InfoDisclosure(title, candidate.error or (failure or {}).get("reason")
                                         or "No usable result")
                details.setObjectName("attemptDetails-" + candidate.candidate_id)
                layout.addWidget(details)
            if (not running and candidate.status == "failed"
                    and candidate.candidate_id not in checks_pending):
                from diffeoforge.desktop.guided_failed_parent import render as failed_actions

                failed_actions(window, snapshot, candidate, layout, guidance, action)
        if candidate in completed and not running:
            from diffeoforge.desktop.guided_accepted_fit import render as accepted_fit

            following = next_forms.get(candidate.candidate_id)
            revision = guidance.get("common_revision", {}).get(candidate.candidate_id)
            paired = guidance.get("paired_screen")
            if paired and not revisiting and (paired.get("summary") or {}).get("rows"):
                from diffeoforge.desktop.pilot_shared_steps import comparison_label

                layout.addWidget(comparison_label(paired))
                if (window._guided_footer_action and
                        window._guided_footer_action[1] == "adaptive_defer_common"):
                    action(layout, "Review shared comparison", "common_continue",
                           candidate.candidate_id, goal=paired["target"])
            if (deferred.get("available") and not starting_choice and not common_failure
                    and not (window._guided_footer_action and
                             window._guided_footer_action[1] == "adaptive_defer_common")):
                button = action(layout, defer_label, "defer_common", candidate.candidate_id,
                                goal=deferred["target"] if keep_settings else None)
                button.setToolTip(defer_reason)
            if revision:
                from diffeoforge.desktop.pilot_common_model import revision as render_revision

                render_revision(window, layout, candidate.candidate_id, revision)
            if (following and not revisiting and not following.get("available")
                    and not (revision and (following.get("common_reuse") or {}).get("mode")
                             == "adopt")):
                reason = QLabel("Next form could not be prepared: " + following["reason"])
                reason.setWordWrap(True)
                reason.setObjectName("statusWarning")
                layout.addWidget(reason)
            accepted = (guidance.get("accepted_fits", {}).get(candidate.candidate_id)
                        if decision is not True and not starting_choice else None)
            if paired and accepted:
                options = QWidget()
                accepted_fit(window, candidate.candidate_id, QVBoxLayout(options), accepted)
                layout.addWidget(InfoDisclosure("Approved individual fit", options))
            else:
                accepted_fit(window, candidate.candidate_id, layout, accepted)
            if decision is True and snapshot.attachment_comparison.get("regional_objective"):
                check = guidance.get("shared_model_checks", {}).get(candidate.candidate_id)
                if check and check["available"]:
                    next_check = action(window.content_layout if accepted_to_common else layout,
                        f"Prepare atlas-model check · {info['target']} · Test "
                        f"{info['screen_trials_spent']}", "shared_check", candidate.candidate_id,
                        available=guidance.get("allowed", {}).get(candidate.candidate_id, False),
                        fixed=True)
                    next_check.setToolTip("Keeps the saved local fit and prepares one separate "
                        "standard-objective test from its complete field. Local constraints "
                        "and approval remain with the local fit. No new fit starts here.")
                elif check:
                    reason = QLabel(check["reason"])
                    reason.setWordWrap(True)
                    layout.addWidget(reason)
            has_fixed_review = (
                common_flow and review and review.get("candidate_id") == candidate.candidate_id
            )
            if not has_fixed_review:
                inspect = QPushButton("Inspect " + candidate.label + " fit")
                inspect.setAccessibleName(inspect.text())
                inspect.setProperty("pilotCandidate", candidate.candidate_id)
                inspect.clicked.connect(
                    lambda _checked=False, c=candidate: window._open_candidate(c),
                )
                _set_action_emphasis(inspect, False)
                layout.addWidget(inspect)
            subjects = (
                (candidate.metrics or {}).get("attachment_comparison", {}).get("subjects", {})
            )
            outcomes = [
                r["marked_regions"]["outcome"] for r in subjects.values() if r.get("marked_regions")
            ]
            if outcomes:
                subject = "Detected-area" if detected else "Marked-area"
                message = (
                    f"{subject} or whole-shape distances worsened. Inspect the trade-off."
                    if "regression" in outcomes
                    else f"{subject} distances improved without a measured whole-shape "
                    "regression. Inspect to confirm."
                    if all(v == "improved" for v in outcomes)
                    else f"{subject} measurements are inconclusive. Visual review is still needed."
                )
                label = QLabel(message)
                label.setWordWrap(True)
                layout.addWidget(label)
            guards = [r["refinement_guard"] for r in subjects.values() if r.get("refinement_guard")]
            if any(g["outcome"] == "regression" for g in guards):
                regressed = [name for name, row in subjects.items()
                             if row.get("refinement_guard", {}).get("outcome") == "regression"]
                warning = QLabel(
                    "Joint fitting worsened agreement compared with your accepted individual "
                    "fit(s): " + ", ".join(regressed) + ". Inspect these forms before approval."
                    if snapshot.attachment_comparison.get("joint_initialization") else
                    "This test worsened whole-shape agreement. Keep the earlier "
                    "starting fit and inspect the difference before another change.")
                warning.setObjectName("statusWarning")
                warning.setWordWrap(True)
                layout.addWidget(warning)
            method = snapshot.attachment_comparison["methods"][candidate.candidate_id]
            valid = guidance.get("allowed", {}).get(candidate.candidate_id, False)
            if info["phase"] != "screen":
                from diffeoforge.desktop.guided_feedback import (
                    render_feedback,
                    render_starting_fits,
                )

                history_body = QWidget()
                history_layout = QVBoxLayout(history_body)
                collapse_history = decision is True or bool(paired)
                feedback_layout = history_layout if collapse_history else layout
                render_feedback(window, snapshot, candidate.candidate_id, feedback_layout, feedback)
                if not separate_start:
                    render_starting_fits(window, snapshot, candidate.candidate_id,
                                         feedback_layout, feedback)
                if collapse_history:
                    layout.addWidget(InfoDisclosure(
                        "Earlier fits and optional feedback", history_body))
                else:
                    history_body.deleteLater()
            if decision is False and not valid:
                explanation = QLabel(
                    "This result is technically invalid. Check the failure, input meshes and "
                    "alignment before retrying; it cannot be a starting fit.")
                explanation.setWordWrap(True)
                layout.addWidget(explanation)
            can_switch = (already_inspected and decision is None
                          and guidance.get("provisional_comparison", {}).get("eligible"))
            if ((decision is False or can_switch) and valid and not unresolved and not method_choice
                    and guidance["preferred"] != method and info["phase"] != "joint"):
                action(layout, "Use " + candidate.label + " as starting method → improve",
                       "prefer", candidate.candidate_id)
            has_start = bool(feedback and feedback["selected"])
            if (not separate_start and decision is not True and (decision is False or has_start)
                    and (valid or has_start) and not unresolved
                    and (guidance["preferred"] == method or has_start or info["phase"] == "joint")):
                recovery_tools(candidate, layout)
            regional = bool(snapshot.attachment_comparison.get("regional_objective"))
            if decision is True and regional and not separate_start:
                next_area = guidance.get("next_area")
                if next_area and next_area["identifier"] == candidate.candidate_id:
                    button = action(layout, next_area["title"],
                                    next_area["action"].removeprefix("adaptive_"),
                                    candidate.candidate_id, goal=next_area["request"])
                    button.setToolTip(next_area["reason"])
                    _set_action_emphasis(button, False)
                note = QLabel("This fit is saved as suitable for this specimen. Further "
                              "refinement is optional. The shared atlas setup still needs "
                              "its own check.")
                note.setWordWrap(True)
                layout.addWidget(note)
                # A local seed conflict deliberately has no prepared adjustments.
                # Its inspected choices remain in the earlier-fit disclosure above.
                if (candidate.candidate_id in guidance.get("proposals", {})
                        or guidance.get("working_proposals", {}).get(candidate.candidate_id)):
                    optional = QWidget()
                    optional_layout = QVBoxLayout(optional)
                    _recovery(window, snapshot, candidate, optional_layout, guidance, optional=True)
                    disclosure = InfoDisclosure("Optional further refinement", optional)
                    _set_action_emphasis(disclosure.toggle_button, False)
                    disclosure.toggle_button.setToolTip(
                        "Show optional adjustments. Opening these controls starts no fit.")
                    layout.addWidget(disclosure)
            if (decision is True and info["phase"] != "joint" and not regional
                    and candidate.candidate_id not in next_forms):
                remaining = remaining_forms(snapshot, candidate.candidate_id, context=guidance)
                confirm = action(
                    layout,
                    ("Check remaining forms" if remaining else "Prepare joint check")
                    + f" · {info['target']} · Test {info['screen_trials_spent']}"
                    if common_flow else "Use " + candidate.label + (
                        " → check remaining forms" if remaining else " → prepare joint check"
                    ),
                    "confirm",
                    candidate.candidate_id,
                    available=not unresolved and valid,
                    fixed=common_flow,
                )
                if not common_flow:
                    confirm.setProperty("pilotConfirmCandidate", candidate.candidate_id)
        if revisiting:
            window.content_layout.addWidget(InfoDisclosure(
                f"Previous shared fit · Test {info['screen_trials_spent']}", card))
        elif accepted_to_common:
            if quality and quality.get("numerical_selection_suitable") is False:
                warning = QLabel(f"Previous individual fit · {info['target']} · "
                                 f"Test {info['screen_trials_spent']} has numerical warnings.")
                warning.setTextFormat(Qt.TextFormat.PlainText)
                warning.setObjectName("statusWarning")
                warning.setWordWrap(True)
                window.content_layout.addWidget(warning)
            if previous_individual:
                effort_layout.addWidget(card)
                window.content_layout.addWidget(history_toggle)
            else:
                window.content_layout.addWidget(InfoDisclosure(
                    f"Individual fit results · Test {info['screen_trials_spent']}", card))
        else:
            window.content_layout.addWidget(card)
    if running or not completed:
        return retry_selected and direction_pinned
    approved = [c for c in completed if snapshot.visual_reviews.get(c.candidate_id) is True]
    if info["phase"] == "joint":
        action(
            window.content_layout,
            f"Check time resolution · joint fit Test {info['screen_trials_spent']} "
            f"· {snapshot.plan.pilot_subject_count} forms",
            "finish_joint",
            approved[0].candidate_id if approved else None,
            available=len(approved) == 1,
            fixed=True,
        )
        return
    if len(snapshot.candidates) == 2 and not density_pair and not method_choice:
        covered = {r["filename"] for r in info["approved"]} | {info["target"]}
        remaining = set(info["pilot_order"]) - covered
        action(
            window.content_layout,
            "No clear preference → compare another form (2 tests)",
            "tie",
            None,
            available=len(approved) == 2 and bool(remaining),
        )
        comparison = guidance.get("provisional_comparison") or {}
        if len(approved) != 2 and comparison.get("eligible"):
            note = QLabel(comparison["explanation"])
            note.setObjectName("status")
            note.setWordWrap(True)
            window.content_layout.addWidget(note)
            if comparison["available"]:
                button = action(
                    window.content_layout,
                    "No clear winner yet → compare another form provisionally (2 tests)",
                    "compare_unresolved",
                    None,
                )
                button.setToolTip("Next selected form: " + comparison["target"])
                _set_action_emphasis(button, False)
        if len(approved) == 2 and not remaining:
            tie = QLabel(
                "Both methods passed the tested forms. Choose a starting method; "
                "recorded runtime can guide an efficiency choice."
            )
            tie.setWordWrap(True)
            window.content_layout.addWidget(tie)
    unsure = QLabel(
        "Mark a fit suitable when the shape features relevant to your study are represented. "
        "Choose Needs improvement if a missing projection or detail matters to your study. "
        "Small surface differences can be acceptable. "
        "You can close the review without saving."
    )
    unsure.setWordWrap(True)
    window.content_layout.addWidget(InfoDisclosure("Help with visual assessment", unsure))
    return retry_selected and direction_pinned


def _density_label(option):
    return (f"Compare {option['initial_control_count']} and {option['denser_control_count']} "
            "control points")


def _recovery(window, snapshot, candidate, layout, guidance, *, optional=False,
              pinned_request=None):
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis
    from diffeoforge.guided_strategy import default_recovery_symptom
    from diffeoforge.pilot_recovery import DESCRIPTIONS
    from diffeoforge.pilot_regions import SYMPTOMS

    identifier = candidate.candidate_id
    common = guidance.get("common_recovery")
    if common and not optional:
        from diffeoforge.desktop.pilot_common_model import recovery

        paired = guidance.get("paired_screen")
        if paired and common["mode"] == "candidate_refine":
            details = QWidget()
            recovery(window, QVBoxLayout(details), identifier, common, paired=paired)
            layout.addWidget(InfoDisclosure("Previous transfer and surface checks", details))
        else:
            recovery(window, layout, identifier, common)
        panel = QWidget()
        inner = QVBoxLayout(panel)
        _recovery(window, snapshot, candidate, inner, guidance, optional=True)
        layout.addWidget(InfoDisclosure(
            "Optional: change settings or repair this individual fit", panel))
        return
    working = guidance.get("working_proposals", {}).get(identifier)
    heading = QLabel(
        "Shared settings stay unchanged until you explicitly adopt a suitable ordinary fit. "
        "An individual protected repair remains separate from the common-model checks."
        if common else
        "Improve the selected starting fit — the latest attempt stays saved"
        if working else
        "Optional: what would you like to improve further?"
        if optional else "This configuration has not passed this form. What needs improvement?")
    heading.setWordWrap(True)
    heading.setObjectName("status")
    layout.addWidget(heading)
    symptoms = QComboBox()
    symptoms.setAccessibleName("What is wrong with " + candidate.label + "?")
    for key, label in SYMPTOMS.items():
        symptoms.addItem(label, key)
    saved_feedback = guidance.get("feedback", {}).get(identifier) or {}
    regions = saved_feedback.get("problem_regions", {})
    symptoms.setCurrentIndex(symptoms.findData(default_recovery_symptom(saved_feedback)))
    layout.addWidget(symptoms)
    explanation = QLabel()
    explanation.setWordWrap(True)
    explanation.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    layout.addWidget(explanation)
    time_choice = CorrectionTime()
    layout.addWidget(time_choice)
    prepare = QPushButton()
    layout.addWidget(prepare)
    state = {}
    alternatives = QComboBox()
    alternatives.setObjectName("pilotAdjustment-" + identifier)
    alternatives.setAccessibleName("Alternative adjustment for " + candidate.label)
    alternatives.addItem("Use the suggested next step", None)
    proposals = working or guidance["proposals"][identifier]
    for key, (title, _reason) in DESCRIPTIONS.items():
        alternatives.addItem(title, key)
        option = proposals.get("goal:" + key)
        if option and not option["available"]:
            item = alternatives.model().item(alternatives.count() - 1)
            item.setEnabled(False)
            item.setToolTip(option.get("blocked_reason") or "Unavailable for this saved fit.")
    options = QFrame()
    options_layout = QVBoxLayout(options)
    options_layout.addWidget(alternatives)
    adjustment_choices = InfoDisclosure("Other adjustments", options)
    adjustment_choices.setObjectName("adjustmentChoices")
    layout.addWidget(adjustment_choices)
    from diffeoforge.desktop.guided_diagnosis import render as render_diagnosis

    diagnostics = render_diagnosis(window, snapshot, identifier, layout, guidance)
    recover = "adaptive_recover_start" if working else "adaptive_recover"

    def update(*_):
        selected = alternatives.currentData()
        local = not common and any(regions.values()) and symptoms.currentData() not in {
            "alignment", "topology", "view"}
        request = ("goal:" + selected if selected else
                   "regional:" + symptoms.currentData() if local else symptoms.currentData())
        proposed = proposals[request]
        state.clear()
        state.update(proposed)
        state["request"] = request
        from diffeoforge.pilot_adaptive_run import eligible as adaptive_eligible

        state["bounded"] = (not common and selected is None
                            and proposed.get("bounded_fit_available") is True
                            and adaptive_eligible(proposed))
        explanation.setText(
            f"{proposed['reason']} "
            + ("Reuse a compatible saved single-form deformation on the same basis. "
               if proposed['initialization'] == 'learned'
               else "Keep saved control points and momenta; add zero-momentum controls. "
               if proposed['initialization'] == 'nested'
               else "Retain the saved deformation and add a local residual field. "
               if proposed['initialization'] == 'residual'
               else "This changes the deformation basis or method and needs a fresh start. ")
            + (f"Keep all fitting settings; allow up to {proposed['optimization_iterations']} "
               "new iterations from that saved field, with new optimizer history. "
               if proposed['numerical_extension'] else "")
            + ("Compare settings within one shared iteration budget. Review the best saved fit. "
               if state["bounded"] else
               "Prepare one protected regional test, then inspect it. Regional constraints "
               "remain explicit; a shared cohort objective needs separate validation. "
               if proposed['goal'] == 'regional' else
               f"Prepare one test here, then inspect it. If suitable: "
               f"{proposed['remaining_checks']} other form(s), then a joint check. ")
            + "Earlier results stay saved."
            if proposed["available"] else
            proposed.get("blocked_reason", "This unchanged combination has already been tested. "
                         "Inspect saved alternatives or select another adjustment below; "
                         "no repeat is prepared.")
        )
        prepare.setText("Prepare adaptive correction · ≤600 total iterations"
                        if state["bounded"] else
                        proposed["title"] + " · prepare 1 trial on 1 specimen")
        if state["bounded"]:
            explanation.setText(SEARCH_DESCRIPTION + " Check the red and green areas after Run.")
        if proposed["available"] and proposed["goal"] == "regional":
            prepare.setText(prepare.text() + " · includes whole surface")
        duplicates_footer = request == pinned_request
        explanation.setVisible(not duplicates_footer)
        prepare.setEnabled(proposed["available"] and not duplicates_footer)
        prepare.setVisible(proposed["available"] and not duplicates_footer)
        _set_action_emphasis(prepare, proposed["available"] and not duplicates_footer
                             and not optional and not getattr(window, "_guided_common_flow", False))
        data = guidance.get("feedback", {}).get(identifier)
        time_choice.setVisible(state["bounded"] and not duplicates_footer
                               and not (data and data["needs_direction"]))
        if data and data["needs_direction"]:
            prepare.setEnabled(False)
            _set_action_emphasis(prepare, False)
            explanation.setText(
                "Tell us whether the last change helped, or choose an earlier starting fit above. "
                "This prevents another change from building blindly on a worse attempt.")
        if diagnostics and not proposed["available"]:
            diagnostics.toggle_button.setChecked(True)
        follow = getattr(window, "_pilot_adjustment", None)
        if follow:
            follow(alternatives, prepare, recover, request, proposed.get("reason", ""))

    symptoms.currentIndexChanged.connect(update)
    alternatives.currentIndexChanged.connect(update)
    def prepare_selected():
        action = recover
        payload = state["request"]
        if state.get("bounded"):
            payload = time_choice.request(dict(bounded_action=action, goal=payload))
            action = "adaptive_bounded_fit"
        window._start_pilot(adaptive=False, guided_action=(action, identifier, payload))

    prepare.clicked.connect(prepare_selected)
    update()
    if common:
        local = QPushButton("Prepare optional protected individual repair · "
                            "not a common-model check")
        local.setEnabled(bool(any(regions.values())))
        local.clicked.connect(lambda: window._start_pilot(adaptive=False,
            guided_action=("adaptive_recover_start" if working else "adaptive_recover",
                           identifier, "regional:" + symptoms.currentData())))
        layout.addWidget(local)
    if len(snapshot.candidates) == 1:
        other = QPushButton("Alternatively: check the other method here · prepare 1 trial")
        other_proposal = (working or guidance["proposals"][identifier])["other_method"]
        data = guidance.get("feedback", {}).get(identifier)
        other.setEnabled(other_proposal["available"] and not (data and data["needs_direction"]))
        if not other_proposal["available"]:
            other.setText("Inspect saved fit with the other method")
            reference = next((r.get("fit") for r in reversed(guidance["cases"])
                if r["method"] != other_proposal["anchor"]["method"]
                and r["target"] == other_proposal["target"] and r.get("fit")), None) \
                if other_proposal.get("anchor") else None
            other.setEnabled(bool(reference))
            other.setVisible(bool(reference))
            other.clicked.connect(
                lambda _checked=False, ref=reference: window._open_guided_saved_fit(ref))
        else:
            other.clicked.connect(lambda: window._start_pilot(
                adaptive=False, guided_action=("adaptive_recover_start" if working else
                                              "adaptive_recover", identifier, "other_method")
            ))
        other.setStyleSheet("QPushButton { border: 1px solid #789994; "
                           "border-radius: 4px; padding: 8px; }")
        layout.addWidget(other)
    from diffeoforge.desktop.guided_input_checks import input_checks

    saved = guidance.get("feedback", {}).get(identifier) or {}
    reference = saved.get("selected") or saved.get("comparison") or guidance.get("preference")
    input_checks(window, layout, guidance, reference)
