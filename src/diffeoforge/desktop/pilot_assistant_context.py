"""Bind pilot chat replies to the verified view and its real review actions."""

from PySide6.QtWidgets import QInputDialog

from diffeoforge.guided_density import controls_for
from diffeoforge.pilot_assistant import reply


def open_chat(window):
    from diffeoforge.desktop.pilot_assistant import show

    view = window._prepared_view
    if not view or window._view_loading or window._view_closed:
        return
    # Choosing an adjustment can repurpose the same footer button without
    # replacing the view. A previous inspection must never prepare that trial.
    route = getattr(window, "_pilot_route", None)
    footer = window._guided_footer_action

    def invoke(action):
        if (window._prepared_view is not view
                or getattr(window, "_pilot_route", None) is not route
                or window._guided_footer_action is not footer
                or window.study_directory != view.snapshot.study_directory
                or window._view_loading or window._view_closed or window._review_saving
                or window._worker is not None or window._restoring_search):
            window.status.setText("Pilot state changed. Reopen Pilot chat for the current actions.")
        elif action in callbacks:
            callbacks[action]()

    context, callbacks = context_for_view(window, view, invoke=invoke)
    return show(window, context, reply=reply, invoke=invoke)


def context_for_view(window, view, *, invoke=None):
    snapshot, guidance = view.snapshot, view.guidance
    running = window._worker is not None or window._restoring_search
    record = snapshot.attachment_comparison
    direction = guidance.get("fit_direction") or {}
    review = window._guided_review_target or {}
    pair = record.get("early_density_comparison")
    marks = guidance.get("feedback", {})
    facts = dict(running=running, saved_tests={}, coverage=(guidance["checked"], guidance["total"]))
    labels, callbacks = {}, {}

    def offer(action, label, callback):
        labels[action], callbacks[action] = label, callback

    def enabled(button):
        return not button.isHidden() and button.isEnabled() and not running

    if not running and getattr(window, "_method_comparison_view", None) is view:
        if guidance.get("screen_references"):
            facts["screening_pair"] = True
            facts["next_reason"] = (
                "Once both previews are ready, choose Use Current or Use Varifold "
                "under the fit you prefer. Inspect is optional. Your choice leaves "
                "the ratings unchanged and starts no fit.")
            return dict(assistant_actions=labels, facts=facts), callbacks
        if guidance.get("method_choice_pending"):
            from diffeoforge.desktop.guided_pilot import choose_method

            offer("choose_method", "Choose a starting method", lambda: choose_method(window))
            facts.update(next_label=labels["choose_method"], next_action="choose_method",
                         next_reason=window.status.text())
            return dict(assistant_actions=labels, facts=facts), callbacks
        if review.get("pending"):
            offer("review", review["label"], window._open_next_review)
            facts.update(next_label=labels["review"], next_action="review")

    footer = window._guided_footer_action
    route = getattr(window, "_pilot_route", None)
    if route and (route[0] is not snapshot or route[1] != footer or running):
        route = None

    def selected(button):
        # Older/non-guided error views can replace a control after rendering.
        return button is route[3] if route else button.objectName() == "primary"

    if enabled(window.review_next_button):
        offer("review", window.review_next_button.text(), window.review_next_button.click)
        if selected(window.review_next_button):
            facts["next_label"], facts["next_action"] = labels["review"], "review"
    footer_action = footer[1] if footer else None
    if route:
        _, _, decision, button = route
        if decision.reason:
            facts["next_reason"] = decision.reason
        if decision.role == "next" and button is not window.next_step_button and enabled(button):
            # The inline coverage confirmation prepares a test. As with the
            # normal footer, name it without offering preparation in chat.
            facts["next_label"] = button.text()
        if decision.role in {"work", "adjust", "repeat"} and enabled(button):
            name = "adjustments" if decision.role == "adjust" else "retained"
            offer(name, button.text(), button.click)
            facts.update(next_label=button.text(), next_action=name)
    next_selected = enabled(window.next_step_button) and selected(window.next_step_button)
    if next_selected:
        facts["next_label"] = window.next_step_button.text()
        # A chat action may open a view. Trial preparation stays in the regular pilot.
        mode = {"choose_method": "choose_method",
                "fit_direction_compare": "compare", "fit_direction_inputs": "inputs",
                "inspect_failed_template": "inputs", "common_retained": "retained",
                "common_review": "review", "fit_direction_choose_start": "choose_start",
                "fit_direction_working": "retained", "bounded_retained": "retained",
                "review_failed_marks": "retained", "manual_correction": "retained",
                "show_adjustments": "adjustments"}.get(
                    footer_action)
        if mode:
            offer(mode, facts["next_label"], window.next_step_button.click)
            facts["next_action"] = mode
    if (not facts.get("next_label") and enabled(window.start_button)
            and selected(window.start_button)):
        facts["next_label"] = window.start_button.text()
    if facts.get("next_label") and not window.status.isHidden():
        facts["next_status"] = window.status.text()
    if facts.get("next_action") == "choose_method":
        facts["next_reason"] = window.status.text()
        return dict(assistant_actions=labels, facts=facts), callbacks
    if review.get("kind") == "guard_stop" and "review" in labels:
        facts.update(guard_stop=guidance["guard_failures"][review["candidate_id"]]["message"],
                     next_reason=(review["explanation"] if facts.get("next_action") == "review"
                                  else facts.get("next_status")))
        return dict(assistant_actions=labels, facts=facts), callbacks
    failure = next(iter(guidance.get("common_stage_failures", {}).values()), None)
    common = guidance.get("common_recovery") or {}
    inspecting_common = (footer_action == "fit_direction_inputs"
                         and common.get("mode") == "inspect_alignment")
    if failure and not running:
        facts["next_reason"] = failure["message"]
    elif next_selected and footer_action == "manual_correction":
        direction = guidance["automatic_correction"]
        facts["next_reason"] = window.status.text()
    elif next_selected and footer_action == "adaptive_auto_correction":
        direction = guidance["automatic_correction"]
        facts["next_reason"] = direction["reason"]
        facts["expected_result"] = (
            f"The saved {direction['reference']['method'].title()} fit remains available. "
            "Fitting starts only when you choose Run.")
    elif (next_selected and not facts.get("next_reason") and common.get("reason")
          and (inspecting_common or footer_action in {"adaptive_common_continue",
                                                       "common_retained"})):
        facts["next_reason"] = common["reason"]
        facts["expected_result"] = common.get("expected")
    elif (next_selected and direction and not facts.get("next_reason") and footer_action in {
        "fit_direction_compare", "fit_direction_inputs", "fit_direction_working",
        "adaptive_recover", "adaptive_recover_start", "adaptive_density_comparison",
    }):
        facts["next_reason"] = direction["reason"]
    accepted = ((common.get("diagnosis") or {}).get("accepted")
                or common.get("accepted_reference"))
    if accepted and not running:
        offer("accepted", "Inspect accepted individual fit",
              lambda: window._open_guided_saved_fit(accepted))
    candidate_id = direction.get("identifier") or next(iter(marks), None)
    feedback = marks.get(candidate_id) or {}
    working = (direction.get("current") if direction.get("mode") == "return"
               else feedback.get("selected"))
    if not running and not review.get("pending"):
        if (route and "compare" not in labels and direction.get("alternative")
                and getattr(window, "_pilot_compare_direction", None) is direction):
            from diffeoforge.desktop.guided_fit_direction import open_comparison

            offer("compare", "Compare saved fits", lambda: open_comparison(window, direction))
        history = []
        for row in feedback.get("choices", []):
            reference, label = row["reference"], row["label"]
            action = f"work:{len(history)}"
            restore_partial = reference == working and direction.get("partial")
            options = {"restore_partial": True} if restore_partial else {}
            offer(action, "Open starting fit · " + label,
                  lambda ref=reference, opts=options: window._open_guided_working_fit(
                      candidate_id, ref, **opts))
            history.append(action)
            facts["saved_tests"].setdefault(row["trial_index"], []).append((label, action))
            if reference == working:
                facts["working_label"], facts["working_action"] = label, action
                facts["working_quality_warning"] = direction.get("quality_warning")

        def choose_saved():
            options = [labels[key] for key in history]
            selected, ok = QInputDialog.getItem(
                window, "Saved fits", "Choose a starting fit", options, editable=False)
            if ok and selected in options:
                # The modal chooser runs a nested event loop. Recheck the
                # pilot after it returns, just like an ordinary chat click.
                action = history[options.index(selected)]
                if invoke is not None:
                    invoke(action)
                else:
                    callbacks[action]()

        if history:
            offer("history", "Saved fits", choose_saved)
        if working and "inputs" not in labels:
            from diffeoforge.desktop.guided_diagnosis import inspect_inputs

            offer("inputs", "Inspect template and alignment",
                  lambda: inspect_inputs(window, working))
    if pair:
        ids = pair["reference_candidate_id"], pair["denser_candidate_id"]
        facts["density_counts"] = tuple(controls_for(record, key)["count"] for key in ids)
        facts["density_rejected"] = all(snapshot.visual_reviews.get(key) is False for key in ids)
        facts["density_worse"] = facts["density_rejected"] and all(
            ((marks.get(key) or {}).get("feedback") or {}).get("outcome") == "worse" for key in ids)
    review_id = review.get("candidate_id")
    candidate = next((c for c in snapshot.candidates if c.candidate_id == review_id), None)
    if candidate is not None:
        from diffeoforge.guided_progress import iteration_limited

        facts["iteration_limit"] = iteration_limited(candidate)
    return dict(assistant_actions=labels, facts=facts), callbacks
