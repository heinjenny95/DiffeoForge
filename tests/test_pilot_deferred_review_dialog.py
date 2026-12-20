"""Reopen the deferred result from a later successful shared check."""

import pytest
from test_guided_suitable_dialog import panel as panel


def _defer(panel, mode="candidate_refine"):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    identifier = panel.candidate.candidate_id
    panel.info.update(phase="validate", goal="form_model_check", screen_trials_spent=9,
                      pilot_order=["deferred.vtk", "other.vtk", "specimen.vtk"])
    panel.snapshot.attachment_comparison.pop("regional_objective")
    panel.candidate.metrics["attachment_comparison"]["subjects"]["specimen.vtk"].clear()
    panel.snapshot.visual_reviews[identifier] = True
    review = dict(target="deferred.vtk", directory="result", candidate_id=identifier)
    seed = dict(review, directory="starting-fit")
    reuse = dict(mode=mode, target=review["target"], reference=seed, review_reference=review,
                 test_number=7, reason="Review the deferred specimen.", kind="weight",
                 label="Compare shared settings", available=mode != "stalled")
    panel.guidance.update(
        total=3, checked=2, common_recovery=dict(mode="approved", available=False),
        prepared_start_note="Controls for the latest specimen.",
        next_forms={identifier: dict(action="form_model_check", common_reuse=reuse,
                                     target=review["target"], shapes=3, total=3, checked=2,
                                     available=reuse["available"], label=reuse["label"],
                                     reason=reuse["reason"])})
    window = panel.window
    window._snapshot = panel.snapshot
    window._open_common_saved_fit = panel.inspected.append
    window.review_next_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._open_next_review(window))
    window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(window))
    return reuse


@pytest.mark.parametrize("cached", [False, True])
def test_deferred_review_opens_actual_result_and_primary_keeps_comparison(panel, cached):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.info_disclosure import InfoDisclosure

    reuse = _defer(panel)
    identifier = panel.candidate.candidate_id
    action = "adaptive_form_model_check"
    plan = dict(action=action, identifier=identifier, target="deferred.vtk",
                inspect=reuse["review_reference"],
                change="Weight", ready=cached, remaining=0 if cached else 6,
                targets=panel.info["pilot_order"])
    if cached:
        plan["summary"] = dict(complete=True, recommend=False, message="Keep current settings.",
                               rows=[dict(target="deferred.vtk", approved=1.1, current=1.2,
                                          trial=1.3, detail="One increase.")])
    panel.guidance["paired_screen"] = plan
    panel.render()
    window = panel.window
    review = window.review_next_button
    assert review.isVisible() and review.isEnabled()
    assert (review.objectName() == "primary") is cached
    assert "Test 7" in review.text() and "deferred.vtk" in review.text()
    scope = window.content.findChild(QLabel, "pilotScope")
    assert scope.text() == "deferred.vtk · Test 7 · Needs improvement"
    visible = [w.text() for w in window.content.findChildren(QLabel) if w.isVisible()]
    assert not any("Suitable for this form" in s or "Controls for the latest" in s for s in visible)
    assert sum("Short comparison" in s for s in visible) == int(cached)
    assert window._guided_footer_action == (window.study_directory, action, identifier)
    assert window.next_step_button.isVisible()
    assert (window.next_step_button.objectName() == "primary") is not cached
    assert window._pilot_route[3] is (review if cached else window.next_step_button)
    review.click()
    assert panel.inspected == [reuse["review_reference"]] and not panel.invoked
    assert panel.snapshot.visual_reviews == {identifier: True}
    previous = next(w for w in window.content.findChildren(InfoDisclosure)
                    if "Previous shared fit" in w.title)
    assert "Test 9" in previous.title
    previous.toggle_button.click()
    assert any(label.isVisible() and label.text() == "specimen.vtk"
               for label in previous.findChildren(QLabel))
    window.next_step_button.click()
    assert panel.invoked == [((), dict(adaptive=False, guided_action=(action, identifier, None)))]


def test_stalled_deferred_fit_remains_reviewable_without_preparing_a_trial(panel):
    reuse = _defer(panel, "stalled")
    panel.render()
    assert panel.window.next_step_button.isHidden()
    panel.window.review_next_button.click()
    assert panel.inspected == [reuse["review_reference"]] and not panel.invoked


@pytest.mark.parametrize("case", ["missing", "different", "stale"])
def test_deferred_review_never_falls_back_to_a_seed_or_changed_project(panel, case):
    reuse = _defer(panel)
    if case == "missing":
        reuse.pop("review_reference")
    if case == "different":
        reuse["review_reference"]["target"] = "other.vtk"
    panel.render()
    if case == "stale":
        panel.window.study_directory = panel.window.study_directory / "another"
        panel.window.review_next_button.click()
        assert not panel.inspected
    else:
        assert panel.window._guided_review_target["kind"] == "current"
    assert not panel.invoked
