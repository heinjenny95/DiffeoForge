"""Show the shared-model decision separately from the last individual correction."""

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from diffeoforge.pilot_form_progress import is_common_check


def progress_widget(stage, shapes=None, checked=None, total=None):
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
        if known:
            text += f"   {count}/{total}"
        label = QLabel(text)
        label.setObjectName("pilotStep-" + key)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setAccessibleName(name + (" · current step" if active else
                                       " · complete" if done else " · pending"))
        font = label.font()
        font.setBold(active)
        label.setFont(font)
        layout.addWidget(label)
    return panel


def reset_steps(window):
    old = getattr(window, "_steps_widget", None)
    if old is not None:
        old.hide()
        old.deleteLater()
        window._steps_widget = None
    window._shared_counts = (None, None, None)
    window.pilot_details.show()


def show_steps(window, info, summary, *, shared):
    """The details pane survives successive renderings, unlike the trial cards."""
    if not hasattr(window, "details_pane"):
        return
    stage = "joint" if info["phase"] == "joint" else "shared" if shared else "individual"
    if not summary and stage == "individual":
        return
    summary = summary or {}
    window._shared_counts = tuple(summary.get(k) for k in ("shapes", "checked", "total"))
    widget = progress_widget(stage, *window._shared_counts)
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
