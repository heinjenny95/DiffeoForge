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
