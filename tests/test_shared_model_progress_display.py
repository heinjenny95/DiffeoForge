"""A shared-model change is visible before adoption and stays scoped to its basis."""

from copy import deepcopy

import pytest
from test_guided_suitable_dialog import panel as panel

from diffeoforge.desktop import pilot_shared_steps as steps


@pytest.fixture
def revision(panel):
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

    window, snapshot = panel.window, panel.snapshot
    window.details_pane = QWidget(window)
    QVBoxLayout(window.details_pane)
    window.pilot_title = QLabel()
    window.pilot_details = QLabel()
    identifier = panel.candidate.candidate_id
    snapshot.visual_reviews[identifier] = True
    snapshot.attachment_comparison.pop("regional_objective")
    snapshot.attachment_comparison.update(guided=panel.info, controls=dict(count=1055))
    old = dict(directory="original", candidate_id=identifier, binding="original")
    new = dict(directory="revised", candidate_id=identifier, binding="new")
    prior = dict(protocol=dict(reference=old))
    replacement = dict(protocol=dict(reference=new))
    panel.info.update(goal="density", strategy=dict(
        form_progress=prior, common_capacity_request=dict(target_count=1055)))
    proposed = dict(marker=replacement, shapes=4, checked=1, total=4,
                    action="form_model_check", target="next.vtk", available=True)
    panel.guidance["proposals"].clear()
    panel.guidance.update(
        total=4, checked=2, form_progress_summary=dict(shapes=4, checked=2, total=4),
        common_revision={identifier: proposed},
        next_forms={identifier: dict(proposed, available=False, common_reuse=dict(mode="adopt"))},
        common_recovery=dict(mode="adopt", available=False, reason="Review the candidate."),
        cases=[dict(fit=old, control_count=175), dict(fit=new, control_count=1055),
               dict(fit=dict(new, binding="other"), control_count=500)],
    )
    return panel


def test_revision_shows_coverage_before_adoption_and_after_reload(revision):
    from PySide6.QtWidgets import QLabel

    window, guidance = revision.window, revision.guidance
    identifier = revision.candidate.candidate_id
    before = deepcopy(guidance)
    revision.render()
    assert window._guided_footer_action[1] == "adaptive_adopt_common_model"
    assert window.status.isVisible()
    assert "Current model: 2/4 approved at 175 control points" in window.status.text()
    assert "Proposed model: 1/4 approved at 1,055 control points" in window.status.text()
    assert "3 specimens still to check" in window.status.text()
    label = window._steps_widget.findChild(QLabel, "pilotStep-shared")
    assert "2/4" in label.text() and "175 control points" in label.text()
    assert guidance == before and not revision.invoked

    # A subsequent check has a new verified protocol but the same four individual reviews.
    steps.reset_steps(window)
    proposed = guidance["common_revision"][identifier]
    revision.info["strategy"]["form_progress"] = proposed["marker"]
    steps.show_steps(window, revision.info, dict(shapes=4, checked=2, total=4),
                     shared=True, guidance=guidance)
    current = window._steps_widget.findChild(QLabel, "pilotStep-shared")
    assert "2/4" in current.text() and "1,055 control points" in current.text()
    assert "4/4" in window._steps_widget.findChild(QLabel, "pilotStep-individual").text()


@pytest.mark.parametrize("problem", ["unknown", "changed", "conflict"])
def test_never_infer_control_counts_from_the_latest_trial(revision, problem):
    cases = revision.guidance["cases"]
    if problem == "unknown":
        cases.clear()
    elif problem == "changed":
        for case in cases:
            case["fit"] = dict(case["fit"], binding="different")
    else:
        cases.extend([dict(case, control_count=250) for case in cases])
    revision.render()
    text = revision.window.status.text()
    assert "2/4 approved" in text and "1/4 approved" in text
    assert "control points" not in text
    assert not revision.invoked


def test_trial_and_model_approvals_stay_separate_until_revision(revision):
    from PySide6.QtWidgets import QLabel

    window, guidance, snapshot = revision.window, revision.guidance, revision.snapshot
    active = guidance["form_progress_summary"]
    trial = snapshot.attachment_comparison["controls"]
    trial["count"] = 263
    revision.info["strategy"]["common_capacity_request"]["target_count"] = 263
    revised = guidance["common_revision"][revision.candidate.candidate_id]
    new = revised["marker"]
    origin = dict(filename="first.vtk", binding="new")
    new.update(origin_review=origin, reviews=[dict(filename="first.vtk", binding="individual")])
    guidance["cases"][1].update(control_count=263, individual=False, approval=origin)
    before = deepcopy(guidance)

    steps.show_steps(window, revision.info, active, shared=True, guidance=guidance,
                     snapshot=snapshot)
    label = window._steps_widget.findChild(QLabel, "pilotStep-shared")
    assert "2/4 specimens approved" in label.text()
    assert "Active · 175 control points" in label.text()
    assert "Trial · 263 control points" in label.text()
    assert "263 control points" in label.accessibleName()
    assert window._shared_controls == 175
    assert "You decide" in window._steps_widget.findChild(QLabel, "sharedModelScope").text()
    steps.reset_steps(window)
    assert window._shared_controls is None

    # Re-opening the next specimen must explain why fewer approvals count,
    # even with no previous page retained in memory.
    revision.info["strategy"] = dict(form_progress=deepcopy(new))
    revision.info.update(goal="form_model_check", target="next.vtk")
    steps.show_steps(window, revision.info, revised, shared=True, guidance=guidance,
                     snapshot=snapshot)
    label = window._steps_widget.findChild(QLabel, "pilotStep-shared")
    assert "1/4 specimens approved" in label.text()
    assert "Active · 263 control points" in label.text() and "Trial" not in label.text()
    assert window._shared_controls == 263
    assert "4/4" in window._steps_widget.findChild(QLabel, "pilotStep-individual").text()
    note = window._steps_widget.findChild(QLabel, "sharedModelScope")
    assert "Only approvals under the new settings count" in note.text()
    assert guidance == before and not revision.invoked


@pytest.mark.parametrize("problem", ["regional", "other_specimen", "missing", "ambiguous"])
def test_trial_count_requires_single_prepared_common_fit(revision, problem):
    from PySide6.QtWidgets import QLabel

    snapshot = revision.snapshot
    record = snapshot.attachment_comparison
    if problem == "regional":
        record["regional_objective"] = {"version": "bound-local-objective"}
    elif problem == "other_specimen":
        record["guided"] = dict(revision.info, target="other.vtk")
    elif problem == "missing":
        record.pop("controls")
    else:
        snapshot.candidates *= 2
    steps.show_steps(revision.window, revision.info, revision.guidance["form_progress_summary"],
                     shared=True, guidance=revision.guidance, snapshot=snapshot)
    label = revision.window._steps_widget.findChild(QLabel, "pilotStep-shared")
    assert "Active · 175 control points" in label.text()
    assert "Trial" not in label.text()
