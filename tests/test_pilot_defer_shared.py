"""A shared check can be set aside without approving it or changing its settings."""

import pytest
from test_guided_pilot import approve, run_batch
from test_guided_suitable_dialog import panel as panel
from test_pilot_common_candidate import rejected_capacity
from test_pilot_region_feedback import reject

from diffeoforge import guided_feedback, pilot_common_candidate, pilot_common_model
from diffeoforge import guided_strategy as strategy
from diffeoforge import pilot_common_diagnosis as diagnosis
from diffeoforge import pilot_form_progress as progress
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.guided_feedback import reference

ID = "guided-varifold"
ACTION = "adaptive_defer_common"


def test_untouched_shared_check_keeps_basis_and_never_cycles(tmp_path, monkeypatch):
    _, candidate, _ = rejected_capacity(tmp_path, monkeypatch)
    approved = approve(candidate, ID)
    first = guided.next_action(approved.study_directory, "adaptive_adopt_common_model", ID)
    assert not strategy.state(first).get("defer_common")
    current = reject(run_batch(first, monkeypatch, capped=True), ID)
    marker = progress.marker(current)
    order = guided.record(current)["pilot_order"]
    reviewed = guided.record(approved)["target"]
    rejected = guided.record(current)["target"]
    individual = diagnosis.accepted_reference(marker, rejected)
    current = guided_feedback.save_feedback(current.study_directory, ID, dict(
        comparison=individual, outcome="worse", inspected_subjects=[rejected],
        display_scopes={rejected: "original_proxy"}, comparison_displayed=True))
    untouched = next(name for name in order if name not in {reviewed, rejected})
    proposal = strategy.state(current)["defer_common"]
    assert proposal["available"] and proposal["keep_settings"]
    assert proposal["target"] == untouched and proposal["marker"] == marker
    assert {row["filename"] for row in proposal["common"]} == {reviewed}
    with pytest.raises(ValueError, match="next specimen changed"):
        guided.next_action(current.study_directory, ACTION, ID, goal=rejected)
    with monkeypatch.context() as preparing:
        preparing.setattr(pilot_common_model, "apply_plan", lambda *args, **kwargs:
                          pytest.fail("A direct check cannot transfer or change the model"))
        child = guided.next_action(current.study_directory, ACTION, ID, goal=untouched)
    info = guided.record(child)
    assert info["goal"] == "form_model_check" and info["target"] == untouched
    assert info["phase"] == "validate" and child.plan.pilot_subject_count == 1
    assert info["strategy"]["control_basis"] == marker["protocol"]["reference"]
    assert progress.marker(child) == marker and not child.visual_reviews
    assert child.candidates[0].attempts == 0
    assert current.visual_reviews[ID] is False and approved.visual_reviews[ID] is True
    last = reject(run_batch(child, monkeypatch, capped=True), ID)
    assert progress.compatible(reference(last, ID), marker["protocol"])
    completed = strategy.state(last)
    assert completed["form_progress_summary"]["checked"] == 1
    assert not completed["defer_common"]["available"]
    with pytest.raises(ValueError, match="No untested specimens"):
        guided.next_action(last.study_directory, ACTION, ID)
    assert progress.marker(last) == marker and last.visual_reviews[ID] is False
    # After an explicit review change the earlier rejection still needs attention.
    accepted = approve(last, ID)
    remaining = strategy.state(accepted)["next_forms"][ID]
    assert remaining["target"] == rejected and not remaining["joint"]
    assert remaining["marker"] == marker and remaining["checked"] == 2
    # A local mismatch justifies one different surface width on the rejected specimen.
    monkeypatch.setattr(diagnosis, "diagnose", lambda *_: dict(
        gap=True, whole_gap=False, trend="plateau", warnings=[], accepted=individual,
        accepted_controls=200, current_controls=200, marked_progress=False,
        local_losses=[dict(region="mark:0:original_to_fit_p95")]))
    action = "adaptive_form_model_check"
    # A previous build failed verification after writing a prepared sibling,
    # before publishing its pointer. It must neither block nor become the retry.
    before = set(tmp_path.glob("guided-pilot-*/study.json"))
    with monkeypatch.context() as legacy:
        legacy.setattr(pilot_common_model, "matches_review_handoff",
                       lambda child, prev: child["approved"] == guided.record(prev)["approved"])
        with pytest.raises(ValueError, match="Common-candidate refinement"):
            guided.next_action(accepted.study_directory, action, ID)
    orphan, = set(tmp_path.glob("guided-pilot-*/study.json")) - before
    assert study.latest_reference_calibration_search_extension_directory(
        accepted.study_directory) == accepted.study_directory
    successor = guided.next_action(accepted.study_directory, action, ID)
    assert successor.study_directory != orphan.parent
    assert study.latest_reference_calibration_search_extension_directory(
        accepted.study_directory) == successor.study_directory
    restored = study.load_reference_calibration_study(successor.study_directory)
    step = guided.record(restored)["strategy"]["common_candidate_step"]
    assert step["reference"] == reference(current, ID) and step["kind"] == "detail"
    assert guided.record(restored)["approved"] == [
        *guided.record(accepted)["approved"], guided._approved_record(accepted, ID)]
    assert not restored.visual_reviews and restored.candidates[0].attempts == 0
    assert progress.marker(restored) == marker and orphan.is_file()
    with study.calibration_verification_scope():
        manifest = study._verify_manifest(restored.study_directory)
        saved = guided.record(restored)
        first_row, new_row = saved["approved"]
        assert not pilot_common_model.matches_review_handoff(saved, last)
        same = dict(saved, target=untouched)
        assert not pilot_common_model.matches_review_handoff(same, accepted)
        assert pilot_common_model.matches_review_handoff(dict(same, approved=[first_row]), accepted)
        forged = dict(new_row, binding=dict(new_row["binding"], result_sha256="0" * 64))
        for rows in ([first_row], [first_row, forged], [new_row], [new_row, first_row],
                     [first_row, new_row, first_row]):
            with pytest.raises(ValueError, match="Common-candidate refinement"):
                pilot_common_candidate.verify(dict(saved, approved=rows),
                    restored.attachment_comparison, manifest, restored.study_directory)


def test_next_same_settings_is_only_a_secondary_action(panel):
    from PySide6.QtWidgets import QPushButton

    identifier = panel.candidate.candidate_id
    panel.snapshot.visual_reviews[identifier] = False
    panel.guidance["defer_common"] = dict(available=True, target="next.vtk", keep_settings=True)
    panel.guidance["common_recovery"] = dict(
        available=False, mode="stalled", retained_reference={"target": "specimen.vtk"},
        label="Inspect saved fit", target="specimen.vtk", reason="No measured improvement.")
    panel.render()
    button, = [b for b in panel.window.content.findChildren(QPushButton)
               if b.text() == "Check next specimen · keep settings"]
    assert button.isEnabled() and button.objectName() != "primary"
    assert panel.window.next_step_button.text() != button.text()
    assert "next.vtk" in button.toolTip()
    button.click()
    assert panel.invoked[-1][1]["guided_action"] == (ACTION, identifier, "next.vtk")
    assert panel.snapshot.visual_reviews[identifier] is False


@pytest.mark.parametrize("paused", [True, False])
def test_comparison_veto_promotes_bound_next_specimen(panel, paused):
    identifier = panel.candidate.candidate_id
    panel.snapshot.visual_reviews[identifier] = False
    panel.guidance["defer_common"] = dict(available=True, target="next.vtk", keep_settings=True)
    panel.guidance["common_recovery"] = dict(
        available=True, mode="candidate_refine", target="specimen.vtk", label="Refine",
        reason="Test a new width.")
    panel.guidance["paired_screen"] = dict(
        action="adaptive_common_continue", identifier=identifier, target="specimen.vtk",
        summary=dict(complete=not paused, paused=paused, recommend=False, message="Keep settings."))
    panel.render()
    assert panel.window.next_step_button.text() == "Check next specimen · keep settings"
    assert panel.window._guided_footer_goal == "next.vtk"
    assert panel.window._guided_footer_action[1:] == (ACTION, identifier)
    assert panel.snapshot.visual_reviews[identifier] is False
