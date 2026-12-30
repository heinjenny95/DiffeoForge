"""Show the shared-model decision separately from the last individual correction."""

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from diffeoforge.pilot_form_progress import is_common_check


def verified_controls(guidance, reference):
    """Use only the verified case for this reference, never a later trial or its seed."""
    if not reference:
        return None
    counts = {case.get("control_count") for case in guidance.get("cases", ())
              if case.get("fit") == reference}
    if len(counts) == 1:
        count = counts.pop()
        if type(count) is int and count > 0:
            return count
    return None


def _controls(guidance, marker):
    return verified_controls(guidance, ((marker or {}).get("protocol") or {}).get("reference"))


def _trial_controls(snapshot, info):
    """A proposed next action is not the prepared specimen's trial."""
    if not snapshot or not is_common_check(info) or len(snapshot.candidates) != 1:
        return None
    record = snapshot.attachment_comparison or {}
    if (record.get("guided") != info or record.get("regional_objective")
            or record.get("early_density_comparison") or snapshot.plan.pilot_subject_count != 1):
        return None
    count = (record.get("controls") or {}).get("count")
    if type(count) is int and count > 0:
        return count
    return None


def _revised_model(marker, guidance):
    """An approved shared fit became the active basis, distinct from individual reviews."""
    origin = (marker or {}).get("origin_review")
    return bool(origin and origin not in marker.get("reviews", ()) and any(
        case.get("approval") == origin and case.get("individual") is False
        for case in guidance.get("cases", ())))


def _revision_summary(info, guidance, identifier):
    current = guidance.get("form_progress_summary") or {}
    proposed = guidance.get("common_revision", {}).get(identifier) or {}
    total = current.get("total")
    if (not total or proposed.get("total") != total
            or any(row.get("checked") is None for row in (current, proposed))):
        return None

    def coverage(row, marker):
        count = _controls(guidance, marker)
        suffix = f" at {count:,} control points" if count else ""
        return f"{row['checked']}/{total} approved{suffix}"

    active = coverage(current, (info.get("strategy") or {}).get("form_progress"))
    new = coverage(proposed, proposed.get("marker"))
    left = total - proposed["checked"]
    hint = (f"{left} specimen{'s' if left != 1 else ''} still to check. " if left else "")
    return (f"Current model: {active}. Proposed model: {new}. "
            f"{hint}Your individual fits stay saved.")


def progress_widget(stage, shapes=None, checked=None, total=None, *, controls=None,
                    trial_controls=None, revised=False):
    """Report anatomical decisions for the active protocol, never trial completion."""
    panel = QWidget(objectName="pilotSteps")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 6)
    layout.setSpacing(9)
    rows = (("individual", "Individual fits", shapes),
            ("shared", "Shared model", checked),
            ("joint", "Joint pilot", None),
            ("atlas", "Atlas setup", None))
    for index, (key, name, count) in enumerate(rows, 1):
        active = key == stage
        known = count is not None and total
        done = known and count == total and not active
        icon = "✓" if done else "›" if active else str(index)
        text = f"{icon}   {name}"
        active_shared = active and key == "shared"
        distinct_trial = controls and trial_controls and trial_controls != controls
        if active_shared:
            if known:
                noun = "specimen" if total == 1 else "specimens"
                text += f"\n    {count}/{total} {noun} approved"
            if controls:
                text += f"\n    Active · {controls:,} control points"
            if distinct_trial:
                text += f"\n    Trial · {trial_controls:,} control points"
        elif known:
            text += f"   {count}/{total}"
        label = QLabel(text)
        label.setObjectName("pilotStep-" + key)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setAccessibleName(text[len(icon):].strip() + (
            " · current step" if active else " · complete" if done else " · pending"))
        font = label.font()
        font.setBold(active)
        label.setFont(font)
        layout.addWidget(label)
        if active_shared and (distinct_trial or (revised and known and count < total)):
            note = QLabel(
                "You decide whether to use the trial settings."
                if distinct_trial else
                "Only approvals under the new settings count.",
                objectName="sharedModelScope",
            )
            note.setWordWrap(True)
            layout.addWidget(note)
    return panel


def reset_steps(window):
    old = getattr(window, "_steps_widget", None)
    if old is not None:
        old.hide()
        old.deleteLater()
        window._steps_widget = None
    window._shared_counts = (None, None, None)
    window._shared_controls = None
    window.pilot_details.show()


def show_steps(window, info, summary, *, shared, guidance, snapshot=None):
    """The details pane survives successive renderings, unlike the trial cards."""
    if not hasattr(window, "details_pane"):
        return
    stage = "joint" if info["phase"] == "joint" else "shared" if shared else "individual"
    if not summary and stage == "individual":
        return
    summary = summary or {}
    window._shared_counts = tuple(summary.get(k) for k in ("shapes", "checked", "total"))
    marker = summary.get("marker", (info.get("strategy") or {}).get("form_progress"))
    window._shared_controls = _controls(guidance, marker) if stage == "shared" else None
    widget = progress_widget(
        stage, *window._shared_counts, controls=window._shared_controls,
        trial_controls=_trial_controls(snapshot, info) if stage == "shared" else None,
        revised=stage == "shared" and _revised_model(marker, guidance),
    )
    window._steps_widget = widget
    window.details_pane.layout().insertWidget(1, widget)
    if stage != "individual":
        window.pilot_details.hide()
        window.pilot_title.setText(
            "Joint pilot" if stage == "joint" else "Shared model calibration")


def capacity_run(choice):
    """A click can authorize only the one verified, capped, single-specimen trial shown."""
    if not choice or not choice.get("available") or choice.get("mode") not in {
            "capacity", "fresh_capacity"}:
        return None
    request = choice.get("capacity_request")
    if not (request and request.get("available") and choice.get("target")
            and choice.get("additional_iterations") == 120
            and 0 < request["current_controls"] < request["target_count"] <= 2000):
        return None
    return dict(target=choice["target"], request=deepcopy(request),
                seed=deepcopy(choice.get("reference")))


def matches_preparation(result, run, origin):
    """Stale presentation may never dispatch another experiment or an old attempt."""
    from diffeoforge.reference_guided_pilot import record

    info = record(result) or {}
    strategy = info.get("strategy") or {}
    comparison = result.attachment_comparison or {}
    return bool(
        result.study_directory != origin and result.status == "ready"
        and result.plan.pilot_subject_count == 1 and len(result.candidates) == 1
        and result.candidates[0].status == "pending" and not result.candidates[0].attempts
        and info.get("phase") == "refine" and info.get("target") == run["target"]
        and is_common_check(info) and strategy.get("common_capacity_request") == run["request"]
        and strategy.get("baseline") == run["seed"]
        and (strategy.get("previous") or {}).get("directory") == str(origin)
        and comparison.get("iterations") == 120 and not comparison.get("regional_objective")
        and (comparison.get("controls") or {}).get("count") == run["request"]["target_count"]
    )


def capacity_text(request):
    count = request["target_count"]
    if request.get("bounded") and request["required_controls"] > count:
        return (f"The most complex individual fit used {request['required_controls']:,} controls "
                f"across several steps. Test one shared model at the pilot limit of {count:,}. "
                "Review the result before changing any shared settings.")
    return (f"Test {count:,} shared control points, up from {request['current_controls']:,}. "
            "Review the result before changing any shared settings.")


def comparison_label(plan):
    """Keep the difference between short probes and the actual fit visible."""
    row = plan["summary"]["rows"][0]
    parts = []
    for key, name in (("approved", "Approved individual"), ("current", "Current"),
                      ("trial", "Proposed")):
        value = row[key]
        parts.append(f"{name} {value:.3f}%" if value is not None else f"{name} —")
    label = QLabel("Short comparison · P95 of original diagonal\n" + "    ".join(parts))
    label.setWordWrap(True)
    label.setToolTip(row["detail"])
    return label


def guide_action(window, view):
    """Explain only the verified primary action. Never promote a fallback over a review."""
    window._shared_run = None
    route = window._pilot_route
    if not route or not window._guided_common_flow:
        return
    snapshot, footer, decision, button = route
    if decision.role == "start" and button is window.start_button:
        prepared = ((snapshot.attachment_comparison.get("guided") or {}).get("strategy")
                    or {}).get("common_capacity_request")
        if prepared and all(c.status == "pending" for c in snapshot.candidates):
            window.status.setText("Fit the original with shared settings, then compare it "
                                  "with the approved individual fit.")
    if decision.role != "next" or not footer or button is not window.next_step_button:
        return
    _, action, identifier = footer
    if action == "adaptive_adopt_common_model":
        info = snapshot.attachment_comparison.get("guided") or {}
        notice = _revision_summary(info, view.guidance, identifier)
        if notice:
            window.status.setText(notice)
            window.status.show()
        return
    plan = view.guidance.get("paired_screen")
    if plan and action == "adaptive_defer_common" and plan.get("summary"):
        window.status.setText(plan["summary"]["message"] + " This fit stays open.")
        window.status.show()
        return
    if plan and (action, identifier) == (plan["action"], plan["identifier"]):
        summary = plan.get("summary") or {}
        button.setText("Review shared comparison" if plan["ready"] or summary.get("paused") else
                       "Resume shared comparison" if plan["remaining"] < 2 * len(plan["targets"])
                       else f"Compare settings on {len(plan['targets'])} specimens")
        note = ("Review the saved comparison before changing shared settings."
                if plan["ready"] else
                "Check how the change affects every specimen before changing the shared model.")
        keep = (summary.get("paused") or summary.get("complete") and not summary["recommend"])
        if keep and (view.guidance.get("defer_common") or {}).get("keep_settings"):
            note = summary["message"] + " Check the next specimen or review this fit."
        elif keep or summary.get("recommend"):
            note = summary["message"]
        if keep and action == "adaptive_form_model_check":
            review = window._guided_review_target or {}
            reopen = window.review_next_button
            if (review.get("deferred") and review["reference"] == plan["inspect"]
                    and reopen.isEnabled() and not reopen.isHidden()):
                from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis
                from diffeoforge.pilot_next_step import Decision

                # Returning from a negative comparison should lead to the
                # actual anatomical decision, not back to the same table.
                note += " Review the saved fit to decide whether it is suitable."
                _set_action_emphasis(button, False)
                _set_action_emphasis(reopen, True)
                window._pilot_route = (snapshot, footer, Decision("review", note), reopen)
        window.status.setText(note)
        button.setToolTip(plan["change"] + " · Individual fits stay saved.")
        window.status.show()
        return
    if action == "project_approved":
        button.setText("Open shared model check")
        window.status.setText("Check whether one set of atlas settings can reproduce "
                              "the approved shape. Your individual fit stays saved.")
        return
    if action == "adaptive_form_model_check":
        following = view.guidance.get("next_forms", {}).get(identifier) or {}
        choice = following.get("common_reuse")
        if following.get("joint"):
            window.status.setText("Shared settings approved for all pilot specimens. "
                                  "Prepare a joint fit and review the specimens together.")
            return
    elif action == "adaptive_common_continue":
        choice = view.guidance.get("common_recovery")
    else:
        return
    run = capacity_run(choice)
    if not run:
        if choice and choice.get("transfer_issue") and choice["mode"] in {"fresh", "basis"}:
            window.status.setText(choice["transfer_issue"] + " Check the original with the "
                                  "current settings. The transfer will not be used.")
            window.status.show()
        return
    window._shared_run = (snapshot, footer, run)
    count = run["request"]["target_count"]
    button.setText(f"Run shared fit · {count:,} controls · up to 120 iterations")
    button.setToolTip("Prepare and run one fit to the original. Your individual fit stays saved.")
    reason = choice.get("transfer_issue")
    window.status.setText(
        reason + " Your individual fit stays saved." if reason else
        "Test a denser model on the original. Your individual fit stays saved.")
    window.status.show()


def compare_before_change(window, kwargs):
    """Intercept both the fixed footer and secondary buttons for this exact offer."""
    action = kwargs.get("guided_action")
    view = getattr(window, "_prepared_view", None)
    if not action or not view or not view.guidance:
        return False
    plan = view.guidance.get("paired_screen")
    if not plan:
        return False
    if (plan["action"] == "adaptive_form_model_check"
            and action == ("adaptive_common_continue", plan["identifier"], plan["target"])):
        # A secondary action for the same deferred target needs the same screen.
        action = (plan["action"], plan["identifier"], None)
        kwargs = dict(kwargs, guided_action=action)
    if action[:2] != (plan["action"], plan["identifier"]):
        return False
    from diffeoforge.desktop.pilot_cohort_dialog import open_cohort

    def current():
        return (window._prepared_view is view and window._snapshot is view.snapshot
                and window.study_directory == view.snapshot.study_directory
                and not (window._worker or window._review_saving or window._view_loading
                         or window._restoring_search or window._view_closed))

    dispatched = False

    def prepare():
        nonlocal dispatched
        if current():
            dispatched = True
            window._start_pilot(**kwargs, checked_screen=plan)

    def inspect():
        nonlocal dispatched
        if current():
            dispatched = True
            if plan["action"] == "adaptive_form_model_check":
                window._open_common_saved_fit(plan["inspect"])
            else:
                window._open_guided_saved_fit(plan["inspect"])

    if current() and action[2] in (None, plan["target"]):
        open_cohort(window, plan, prepare, inspect)
        if not dispatched and not plan["ready"] and current():
            from diffeoforge.pilot_cohort_screen import _root, probe

            if any(not e["saved"] and probe.ready(_root(e["key"]))
                   for pair in plan["pairs"] for e in pair):
                window._render()
    return True
