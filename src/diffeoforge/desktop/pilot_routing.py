"""Bind the pilot and assistant to the same eligible controls for one verified view."""

from PySide6.QtWidgets import QComboBox, QPushButton

from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.pilot_next_step import decide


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


def present(window, view, *, preferred_retry):
    from diffeoforge.desktop.guided_pilot import show_adjustments
    from diffeoforge.desktop.reference_calibration_dialog import _set_action_emphasis

    guidance = view.guidance
    running = window._worker is not None or window._restoring_search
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
    work = [b for b in window.content.findChildren(QPushButton, "primary")
            if b.property("pilotWorkingCandidate") and b.isEnabled()]
    if len(work) == 1 and len(view.snapshot.candidates) == 1:
        buttons["work"] = work[0]
        available.add("work")
    inputs = guidance.get("input_review") or {}
    identifier = (inputs.get("identifier") or (guidance.get("fit_direction") or {}).get(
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
    primary = buttons.get(route.role)
    for button in window.content.findChildren(QPushButton, "primary"):
        if button is not primary:
            _set_action_emphasis(button, False)
    for button in buttons.values():
        _set_action_emphasis(button, button is primary)
    window._pilot_route = (view.snapshot, footer, route, primary)
