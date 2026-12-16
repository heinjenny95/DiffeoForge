"""Bind the pilot and assistant to the same eligible controls for one verified view."""

from PySide6.QtWidgets import QComboBox, QPushButton

from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.pilot_next_step import Decision, decide


def _history(window, evidence):
    if not evidence or evidence["status"] in {"unverified", "pending"}:
        return
    lines = [evidence["text"], *evidence["areas"]]
    if evidence["actions"] > 1:
        lines.append(f'{evidence["actions"]} comparable corrections. '
                     f'{evidence["repeated"]} repeated settings without a local gain.')
    if evidence["plateau"] or evidence["exhausted"]:
        lines.append("Check the retained fit. If important anatomy is represented, rate that "
                     "fit as suitable in its review. Otherwise revise the areas or settings.")
    panel = InfoDisclosure("Correction history", "\n".join(lines))
    panel.setObjectName("pilotCorrectionHistory")
    window.content_layout.insertWidget(0, panel)


def _adjustment(window, identifier, guidance):
    if not identifier:
        return False
    selector = window.content.findChild(QComboBox, "pilotAdjustment-" + identifier)
    data = guidance.get("feedback", {}).get(identifier) or {}
    return (selector is not None and selector.isEnabled() and not data.get("needs_direction")
            and any(selector.model().item(i).isEnabled() for i in range(1, selector.count())))


def _follow_adjustment(window, identifier):
    """Temporarily use the selected card's preparation in the footer and chat."""
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis

    original = active = window._pilot_route
    snapshot, footer, _, primary = original
    selector = window.content.findChild(QComboBox, "pilotAdjustment-" + identifier)
    button = window.next_step_button
    goal = window._guided_footer_goal
    interactive = window.interactive_button
    show_interactive = not interactive.isHidden()
    label, tip = button.text(), button.toolTip()
    status, hidden = window.status.text(), window.status.isHidden()
    timer = window._guided_footer_time
    show_timer = timer is not None and not timer.isHidden()
    timer_label = timer.limit.text() if show_timer else None

    def update(source, prepare, action, request, reason):
        nonlocal active
        if (source is not selector or window._pilot_route is not active
                or window._guided_footer_action != active[1]
                or window.study_directory != snapshot.study_directory
                or window._worker is not None or window._restoring_search
                or window._view_loading or window._review_saving):
            return
        if source.currentData() is not None and prepare.isEnabled():
            # The card already resolved eligibility and the chosen starting field.
            # Keep exactly one preparation action. Run stays a separate decision.
            prepare.hide()
            interactive.hide()
            _set_action_emphasis(prepare, False)
            _set_action_emphasis(primary, False)
            button.setText(prepare.text())
            button.setToolTip("Prepare this adjustment. Choose Run separately.")
            _set_action_emphasis(button, True)
            if show_timer and timer.property("sharedWithMatched"):
                timer.limit.setText("Limit matched correction time")
            elif timer is not None:
                timer.hide()
            window.status.setText(reason)
            window.status.show()
            window._guided_footer_action = snapshot.study_directory, action, identifier
            window._guided_footer_goal = request
            active = (snapshot, window._guided_footer_action, Decision("next", reason), button)
        elif active is not original:
            window._guided_footer_action, window._guided_footer_goal = footer, goal
            interactive.setVisible(show_interactive)
            button.setText(label)
            button.setToolTip(tip)
            _set_action_emphasis(button, button is primary)
            _set_action_emphasis(primary, True)
            if timer is not None:
                if show_timer:
                    timer.limit.setText(timer_label)
                timer.setVisible(show_timer)
            window.status.setText(status)
            window.status.setHidden(hidden)
            active = original
        window._pilot_route = active

    return update


def present(window, view, *, preferred_retry):
    from diffeoforge.desktop.guided_pilot import show_adjustments
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis

    guidance = view.guidance
    running = window._worker is not None or window._restoring_search
    window._pilot_compare_direction = None
    if guidance.get("unresolved_writer") or guidance.get("recovered_checks"):
        return
    evidence = guidance.get("correction_history") or {}
    footer = window._guided_footer_action
    action = footer[1] if footer else None
    review = window._guided_review_target or {}
    buttons = dict(review=window.review_next_button, next=window.next_step_button,
                   start=window.start_button)
    available = {role for role, button in buttons.items()
                 if button.isEnabled() and not button.isHidden()}
    if window._method_comparison_view is view:
        available.add("method")
    if not footer:
        available.discard("next")
        # Older individual plans keep confirmation on the approved card.
        # Do not send the reviewer back to the same already reviewed result.
        if len(view.snapshot.candidates) == 1:
            candidate = view.snapshot.candidates[0].candidate_id
            confirms = [b for b in window.content.findChildren(QPushButton, "primary")
                        if b.property("pilotConfirmCandidate") == candidate
                        and b.isEnabled() and not b.isHidden()]
            if len(confirms) == 1 and view.snapshot.visual_reviews.get(candidate) is True:
                buttons["next"] = confirms[0]
                available.add("next")
                action = "adaptive_confirm"
    work = [b for b in window.content.findChildren(QPushButton, "primary")
            if b.property("pilotWorkingCandidate") and b.isEnabled()]
    if len(work) == 1 and len(view.snapshot.candidates) == 1:
        buttons["work"] = work[0]
        available.add("work")
    inputs = guidance.get("input_review") or {}
    identifier = (footer[2] if action == "adaptive_auto_correction" else
                  footer[2][0] if action == "manual_correction" else
                  inputs.get("identifier") or (guidance.get("fit_direction") or {}).get(
        "identifier") or (view.snapshot.candidates[0].candidate_id
                          if len(view.snapshot.candidates) == 1 else None))
    if _adjustment(window, identifier, guidance):
        available.add("adjust")
    restart = guidance.get("interrupted_correction") or {}
    route = decide(
        available=available, action=action, running=running, pending=review.get("pending"),
        preferred_retry=preferred_retry, blocked=restart.get("blocked_reason"),
        input_decision=inputs.get("decision") if footer and inputs.get("reference") == footer[2]
        else None, repeated=bool(identifier and guidance.get("repeated_selection") == identifier),
        duplicate=evidence.get("projected_repeat"),
        common_reason=(guidance.get("common_recovery") or {}).get("reason", ""),
    )
    if route.role in {"method", "waiting"}:
        window._pilot_route = (view.snapshot, footer, route, None)
        return
    if "next" in available and action == "fit_direction_compare" and not review.get("pending"):
        # An alternative preparation can replace the footer. The user can
        # still explicitly compare the same verified pair from this view.
        window._pilot_compare_direction = footer[2]
    _history(window, evidence)
    if route.role == "none":
        return
    if route.role == "adjust":
        alternative = QPushButton("Other adjustments")
        alternative.clicked.connect(lambda: show_adjustments(window, identifier))
        window.content_layout.insertWidget(0, alternative)
        alternative.show()
        buttons["adjust"] = alternative
    elif route.role == "repeat":
        window.start_button.setText("Repeat this search · " + window.start_button.text())
        inspect = QPushButton("Inspect starting fit")
        inspect.clicked.connect(lambda: window._open_guided_saved_fit(evidence["starting_fit"]))
        window.content_layout.insertWidget(0, inspect)
        inspect.show()
        buttons["repeat"] = inspect
    if route.reason:
        window.status.setText(route.reason)
        window.status.show()
    if (route.role == "next" and action == "adaptive_auto_correction"
            and (guidance.get("automatic_correction") or {}).get("local_residual")
            and view.snapshot.visual_reviews.get(identifier) is False):
        # Prefer direct marking when the automatic search may miss an anatomical feature.
        if window.interactive_button.isEnabled() and not window.interactive_button.isHidden():
            buttons["work"] = window.interactive_button
            route = Decision("work", window.status.text())
    if action == "adaptive_auto_correction":
        buttons["interactive"] = window.interactive_button
    primary = buttons.get(route.role)
    for button in window.content.findChildren(QPushButton, "primary"):
        if button is not primary:
            _set_action_emphasis(button, False)
    for button in buttons.values():
        _set_action_emphasis(button, button is primary)
    window._pilot_route = (view.snapshot, footer, route, primary)
    if "adjust" in available and (route.role == "adjust" or (
        route.role in {"next", "work"} and action in {
            "show_adjustments", "fit_direction_working", "fit_direction_compare",
            "fit_direction_inputs", "adaptive_recover", "adaptive_recover_start",
            "adaptive_bounded_fit", "adaptive_density_comparison", "adaptive_auto_correction",
            "manual_correction",
        }
    )):
        window._pilot_adjustment = _follow_adjustment(window, identifier)
