"""An interrupted comparison and a paused correction both lead to an actual review."""

from types import SimpleNamespace

import pytest
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel


@pytest.fixture
def pilot(panel, monkeypatch):
    from diffeoforge import reference_guided_pilot
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    w = panel.window
    w.layout().addWidget(w.start_button)
    panel.snapshot.current_stage = SimpleNamespace(order=1)
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(feedback={})
    panel.candidate.error = None
    w._snapshot = panel.snapshot
    w._view_closed = False
    w._prepared_view = SimpleNamespace(snapshot=w._snapshot, guidance=panel.guidance)
    monkeypatch.setattr(reference_guided_pilot, "record", lambda _: panel.info)
    w.start_button.clicked.connect(lambda: ReferenceCalibrationDialog._start(w))
    w.review_next_button.clicked.connect(lambda: ReferenceCalibrationDialog._open_next_review(w))
    w.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(w))
    return panel


@pytest.mark.parametrize("decision", [None, False, True])
def test_review_and_explicit_continuation_have_separate_controls(pilot, decision):
    w = pilot.window
    token = dict(purpose="baseline_probe", iterations=40, ledger_head="a"*64)
    pilot.guidance["bounded_adaptive"] = dict(
        bounded(), first_stage=True, review_pause=True, next_stage=token)
    if decision is not None:
        pilot.snapshot.visual_reviews[pilot.candidate.candidate_id] = decision
    pilot.render()
    assert not pilot.invoked and not pilot.inspected
    if decision is True:
        assert w.start_button.isHidden()
        return
    assert w.start_button.isVisible() and w.start_button.text() == "Continue adaptive search"
    if decision is None:
        assert w.review_next_button.objectName() == "primary"
        assert w.start_button.objectName() != "primary"
        assert "Review completed fit" in w.review_next_button.text()
        w.review_next_button.click()
        assert pilot.inspected == [pilot.candidate] and not pilot.invoked
    w.start_button.click()
    assert pilot.invoked == [((), dict(adaptive=False, adaptive_continuation=token))]


def test_refined_fit_continues_the_existing_search_without_a_new_trial(pilot):
    w = pilot.window
    identifier = pilot.candidate.candidate_id
    pilot.snapshot.visual_reviews[identifier] = False
    token = dict(purpose="baseline_probe", iterations=40, ledger_head="b"*64)
    reason = "Continue the original search from its retained fit."
    pilot.guidance.update(
        bounded_adaptive=dict(bounded(), first_stage=True, review_pause=True, next_stage=token),
        fit_direction=dict(identifier=identifier, mode="blocked", reason=reason,
                           resume_adaptive=True))
    pilot.render()
    assert w.status.text() == reason
    assert w.next_step_button.isHidden()
    assert w.start_button.isVisible() and w.start_button.objectName() == "primary"
    assert w.start_button.text() == "Continue adaptive search"
    assert not pilot.invoked
    w.start_button.click()
    assert pilot.invoked == [((), dict(adaptive=False, adaptive_continuation=token))]


@pytest.mark.parametrize("decision", [None, False, True])
def test_stopped_comparison_reviews_preceding_child_without_selecting_it(pilot, decision):
    w = pilot.window
    pilot.candidate.status = "interrupted"
    pilot.candidate.error = "Comparison stopped."
    pilot.guidance["proposals"] = {}
    pilot.candidate.metrics = None
    ref = retained_reference(w.study_directory)
    completed = dict(ref, directory=str(w.study_directory / "completed"))
    pilot.guidance.update(
        bounded_adaptive=bounded(closed=True, recommendation=ref),
        completed_review=dict(reference=completed, identifier=pilot.candidate.candidate_id,
                              trial_index=6, approved=decision, warnings=["surface warning"]))
    w._open_completed_stage = pilot.inspected.append
    pilot.render()
    assert not pilot.invoked and not pilot.inspected
    assert w.start_button.isHidden() and w.review_next_button.isVisible()
    assert "Test 6" in w.review_next_button.text()
    if decision is None:
        assert w.review_next_button.objectName() == "primary"
        assert "warnings" in w.status.text()
    w.review_next_button.click()
    assert pilot.inspected[0]["reference"] == completed
    assert not pilot.invoked and not w._snapshot.visual_reviews
    if decision is True:
        assert "Use approved Test 6" in w.next_step_button.text()
        w.next_step_button.click()
        assert pilot.invoked == [((), dict(
            adaptive=False,
            guided_action=("adaptive_use_completed", pilot.candidate.candidate_id, completed)))]
    else:
        assert w._guided_footer_action[1] == "bounded_retained"


def test_first_check_retry_promises_review_not_automatic_continuation(pilot):
    pilot.candidate.status = "failed"
    pilot.candidate.metrics = None
    pilot.guidance.update(
        bounded_adaptive=dict(bounded(closed=True), first_stage=True,
                              resume_checks=True, checks_only=False, deadline_unix=None),
        qualification_pending={pilot.candidate.candidate_id: {}})
    pilot.render()
    assert "stop for review" in pilot.window.start_button.toolTip()
    assert not pilot.invoked


@pytest.mark.parametrize("decision", [False, True])
def test_cancelled_first_correction_promotes_seed_review_over_editing(pilot, decision):
    w = pilot.window
    pilot.candidate.status = "interrupted"
    pilot.candidate.metrics = None
    pilot.candidate.error = "Correction stopped."
    ref = retained_reference(w.study_directory)
    pilot.guidance.update(
        proposals={}, bounded_adaptive=dict(bounded(closed=True, recommendation=ref),
                                            first_stage=True, held=100, retained_label="Test 5"),
        completed_review=dict(reference=ref, identifier=pilot.candidate.candidate_id,
                              trial_index=5, approved=decision, initial_source=True,
                              warnings=["surface warning"]))
    w._open_completed_stage = pilot.inspected.append
    pilot.render()
    assert not pilot.invoked and not pilot.inspected
    assert w.start_button.isHidden() and w.review_next_button.isVisible()
    assert w.review_next_button.text() == "Review saved fit · Test 5"
    if decision:
        assert w.next_step_button.objectName() == "primary"
        assert "Use approved Test 5" in w.next_step_button.text()
        w.next_step_button.click()
        assert pilot.invoked == [((), dict(
            adaptive=False,
            guided_action=("adaptive_use_completed", pilot.candidate.candidate_id, ref)))]
    else:
        assert w.review_next_button.objectName() == "primary"
        assert w.next_step_button.text() == "Edit correction areas · Test 5"
        assert w.next_step_button.objectName() != "primary"
        w.review_next_button.click()
        assert pilot.inspected[0]["reference"] == ref and pilot.inspected[0]["initial_source"]
        assert pilot.inspected[0]["warnings"] == ["surface warning"] and not pilot.invoked


@pytest.mark.parametrize("decision", [None, False, True])
def test_unstarted_correction_reopens_seed_independently_of_run(pilot, decision):
    w = pilot.window
    pilot.candidate.status = "pending"
    pilot.candidate.metrics = None
    ref = retained_reference(w.study_directory)
    pilot.guidance.update(
        proposals={}, bounded_adaptive=dict(bounded(), first_stage=True, stage_iterations=100),
        completed_review=dict(reference=ref, identifier=pilot.candidate.candidate_id,
                              trial_index=5, approved=decision, warnings=["surface warning"]))
    w._open_completed_stage = pilot.inspected.append
    pilot.render()
    assert w.review_next_button.isVisible() and not pilot.invoked
    assert "Review saved fit · Test 5" == w.review_next_button.text()
    assert "stopped" not in w.status.text()
    w.review_next_button.click()
    assert pilot.inspected[0]["reference"] == ref and not pilot.invoked
    assert pilot.inspected[0]["warnings"] == ["surface warning"]
    if decision:
        assert w.start_button.isHidden() and w.next_step_button.isVisible()
        w.next_step_button.click()
        assert pilot.invoked == [((), dict(
            adaptive=False,
            guided_action=("adaptive_use_completed", pilot.candidate.candidate_id, ref)))]
    else:
        assert w.start_button.isVisible() and w.start_button.isEnabled()
        assert w.start_button.text() == "Run correction · ≤100 iterations, then review"


def test_back_from_pending_local_fit_opens_only_the_saved_seed(pilot):
    w = pilot.window
    pilot.candidate.status = "pending"
    pilot.candidate.metrics = None
    ref = retained_reference(w.study_directory)
    pilot.info["strategy"] = dict(matched_manual_regions=dict(local_residual=True))
    pilot.guidance.update(
        proposals={}, bounded_adaptive=dict(bounded(), first_stage=True, stage_iterations=100),
        completed_review=dict(reference=ref, identifier=pilot.candidate.candidate_id,
                              trial_index=5, approved=False, warnings=[]))
    w._open_completed_stage = lambda t, *, edit: pilot.inspected.append((t["reference"], edit))
    pilot.render()
    assert w.correction_back_button.isVisible() and w.correction_back_button.isEnabled()
    w.correction_back_button.click()
    assert pilot.inspected == [(ref, True)]
    assert not pilot.invoked
