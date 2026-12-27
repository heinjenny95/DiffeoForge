"""Shared-grid corrections and individual-first handoffs; synthetic data only."""

import pytest
from test_guided_pilot import approve, run_batch
from test_guided_suitable_dialog import panel as panel
from test_pilot_form_progress import regional_fit
from test_pilot_region_feedback import reject
from test_reference_calibration_study import _project
from test_regional_protected_capture import setup_data

from diffeoforge import guided_strategy, regional_pilot
from diffeoforge import pilot_common_capacity as capacity
from diffeoforge import pilot_form_progress as progress
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.config import load_config
from diffeoforge.guided_feedback import reference
from diffeoforge.reference_attachment_comparison import VERSION


def new_pilot(tmp_path):
    path = _project(tmp_path)
    config = load_config(path)
    config["project"]["parameter_provenance"]["attachment_selection"] = dict(
        version=VERSION, mode="auto", state="pending", workflow=guided.ADAPTIVE_VERSION)
    study._write_yaml(path, config, overwrite=True)
    source = study.create_reference_calibration_study(path, tmp_path / "study")
    return guided.prepare(source.study_directory)


def test_new_pilot_uses_one_grid_on_distinct_representative_forms(tmp_path, monkeypatch):
    from diffeoforge.desktop.pilot_review_target import choose

    first = new_pilot(tmp_path)
    source_config = load_config(first.candidates[0].config_path)
    assert guided.record(first)["strategy"]["correction_policy"] == guided.ATLAS_FIRST
    grid = source_config["model"]["deformation"]
    assert grid["use_rk2"] and grid["timepoints"] >= regional_pilot.MINIMUM_NEW_NATIVE_TIMEPOINTS
    accepted = approve(run_batch(first, monkeypatch), "guided-varifold")
    state = guided_strategy.state(accepted)
    following = state["next_forms"]["guided-varifold"]
    assert following["action"] == "next_form" and following["checked"] == 1
    alternate = choose(accepted, state, guided.record(accepted))
    assert alternate["candidate_id"] == "guided-current"
    assert not alternate["pending"] and alternate["label"].startswith("Inspect alternative fit")
    second = guided.next_action(accepted.study_directory, "adaptive_next_form", "guided-varifold")
    assert guided.record(second)["target"] != guided.record(first)["target"]
    assert second.attachment_comparison["controls"]["sha256"] == first.attachment_comparison[
        "controls"]["sha256"]
    assert progress.marker(second)["reviews"] == [
        guided._approved_record(accepted, "guided-varifold")]
    assert second.candidates[0].attempts == 0 and not second.visual_reviews
    settings = load_config(second.candidates[0].config_path)
    assert settings["model"]["deformation"]["timepoints"] == grid["timepoints"]
    assert "initial_momenta" not in settings["model"]["deformation"]


def test_off_protocol_approval_reviews_other_individuals_before_checking_shared_settings(
        tmp_path, monkeypatch):
    from diffeoforge import guided_feedback, pilot_common_model, pilot_common_projection

    first = reject(run_batch(new_pilot(tmp_path), monkeypatch), "guided-varifold")
    trial = guided.next_action(first.study_directory, "adaptive_recover", "guided-varifold",
                               goal="goal:detail")
    accepted = regional_fit(run_batch(trial, monkeypatch), monkeypatch)
    row = guided._approved_record(accepted, "guided-varifold")
    target = row["filename"]
    # This receipt-only fixture emulates a correction that needed more controls.
    monkeypatch.setattr(capacity, "demand", lambda value: {target: 480})
    following = guided_strategy.state(accepted)["next_forms"]["guided-varifold"]
    assert following["shapes"] == 1 < following["total"]
    exact = reference(accepted, "guided-varifold")
    assert progress.marker(accepted) is None
    historical = progress.transfer_marker(accepted, target, exact)
    assert historical["stage"] == "model" and historical["reviews"] == [row]
    changed = dict(exact, manifest_sha256="changed")
    assert progress.transfer_marker(accepted, target, changed) is None
    order = guided.record(accepted)["pilot_order"]
    seen = {target}
    for _ in order[1:]:
        assert following["action"] == "next_form" and following["target"] not in seen
        assert "Prepare individual fit" in following["label"]
        assert not following.get("common_reuse")
        assert not guided_strategy.state(accepted).get("shared_model_checks")
        child = guided.next_action(accepted.study_directory, "adaptive_next_form",
                                   "guided-varifold")
        assert row in progress.marker(child)["reviews"]
        assert child.candidates[0].attempts == 0 and not child.visual_reviews
        seen.add(guided.record(child)["target"])
        accepted = approve(run_batch(child, monkeypatch), "guided-varifold")
        following = guided_strategy.state(accepted)["next_forms"]["guided-varifold"]
    assert seen == set(order)
    assert following["action"] == "form_model_check" and following["target"] == target
    assert following["common_reuse"]["mode"] == "fresh"
    assert following["checked"] == len(order) - 1
    assert following["label"] == f"Check shared settings on {target} · 1 specimen"
    # Only a measured loss on this grid corroborates the earlier rejected
    # direct attempt. Missing evidence alone cannot trigger a larger grid.
    value = following["marker"]
    with monkeypatch.context() as blocked, study.calibration_verification_scope():
        transfer = dict(target=target, basis_reference=value["protocol"]["reference"],
                        approved_reference=exact)
        evidence = dict(projection="completed", projection_numerical={"passed": True},
                        projection_retention={"status": "regression"}, can_fit_original=False)
        blocked.setattr(pilot_common_projection, "offer", lambda *a, **k: transfer)
        blocked.setattr(pilot_common_projection, "default_directory", lambda *a: tmp_path)
        blocked.setattr(pilot_common_projection, "status", lambda _: evidence)
        failed = pilot_common_model.preview(accepted, {}, target, value=value)
        assert failed["mode"] == "capacity" and failed["proposed_controls"] == 180
        assert failed["reference"]["directory"] == str(first.study_directory)
        assert "increased surface distances" in failed["transfer_issue"]
        with monkeypatch.context() as unsafe:
            unsafe.setattr(guided_feedback, "severe_regression", lambda *args: True)
            stopped = pilot_common_model.preview(accepted, {}, target, value=value)
            assert stopped["mode"] == "stalled" and not stopped["available"]
        evidence["projection_retention"]["status"] = "unmeasured"
        assert pilot_common_model.preview(accepted, {}, target, value=value)["mode"] == "fresh"
    check = guided.next_action(accepted.study_directory, "adaptive_form_model_check",
                               "guided-varifold")
    assert {r["filename"] for r in progress.marker(check)["reviews"]} == set(order)
    controls = check.attachment_comparison["controls"]
    assert controls["sha256"] == first.attachment_comparison["controls"]["sha256"]
    assert "common_capacity_request" not in guided.record(check)["strategy"]
    assert check.candidates[0].attempts == 0 and not check.visual_reviews
    reviewed = approve(run_batch(check, monkeypatch), "guided-varifold")
    state = guided_strategy.state(reviewed)
    assert state["next_forms"]["guided-varifold"]["joint"]
    assert state["common_recovery"]["mode"] == "approved"
    with pytest.raises(ValueError, match="already has common-model approval"):
        progress.transition(reviewed, "guided-varifold", common_target=target)
    joint = guided.next_action(reviewed.study_directory, "adaptive_form_model_check",
                               "guided-varifold")
    assert guided.record(joint)["phase"] == "joint"
    assert {r["filename"] for r in guided.record(joint)["approved"]} == set(order)
    assert joint.attachment_comparison["controls"]["sha256"] == controls["sha256"]
    assert not joint.visual_reviews and not joint.candidates[0].attempts


def test_first_far_feature_with_fixed_areas_prefers_direct_shared_field(monkeypatch):
    data, info = setup_data()
    info["strategy"] = {"correction_policy": guided.ATLAS_FIRST}
    data["references"][data["anchor"]["directory"]].attachment_comparison = {}
    data["regional_capture"].update(symmetric_tail=.4, original_to_fit_p95=.4)
    monkeypatch.setattr(guided, "record", lambda _: info)
    first = regional_pilot.proposal(None, "x", data, symptom="detail")
    assert first["available"] and first["initialization"] == "learned"
    width = data["anchor"]["values"]["deformation_kernel_width"]
    assert first["values"]["deformation_kernel_width"] == width
    assert first["regions"] == data["regions"]
    data["context"]["cases"] = [dict(family="regional", target="shape.vtk", method="varifold")]
    later = regional_pilot.proposal(None, "x", data, symptom="detail")
    assert later["initialization"] == "residual"
    assert later["regions"] == data["regions"]


def test_resuming_an_early_model_revision_reviews_unseen_specimen_next(tmp_path, monkeypatch):
    first = approve(run_batch(new_pilot(tmp_path), monkeypatch), "guided-varifold")
    first_target = guided.record(first)["target"]
    first_approval = guided._approved_record(first, "guided-varifold")
    second = guided.next_action(first.study_directory, "adaptive_next_form", "guided-varifold")
    second = reject(run_batch(second, monkeypatch), "guided-varifold")
    trial = guided.next_action(second.study_directory, "adaptive_recover", "guided-varifold",
                               goal="goal:detail")
    second = regional_fit(run_batch(trial, monkeypatch), monkeypatch)
    second_target = guided.record(second)["target"]
    second_approval = guided._approved_record(second, "guided-varifold")
    monkeypatch.setattr(capacity, "demand", lambda _: {first_target: 200, second_target: 480})
    transfer = guided.next_action(second.study_directory, "adaptive_form_model_check",
                                  "guided-varifold")
    assert guided.record(transfer)["target"] == second_target
    assert transfer.attachment_comparison["controls"]["count"] == 120
    failed = reject(run_batch(transfer, monkeypatch), "guided-varifold")
    revision = guided.next_action(failed.study_directory, "adaptive_common_continue",
                                  "guided-varifold")
    assert guided.record(revision)["target"] == second_target
    assert revision.attachment_comparison["controls"]["count"] == 180
    accepted_transfer = approve(run_batch(revision, monkeypatch), "guided-varifold")
    incomplete = dict(progress.marker(accepted_transfer), reviews=[first_approval])
    assert progress.retain_review_for_trial(
        accepted_transfer, "guided-varifold", {"form_progress": incomplete}
    )["form_progress"]["reviews"] == [first_approval]
    check = guided.next_action(accepted_transfer.study_directory, "adaptive_adopt_common_model",
                               "guided-varifold")
    assert guided.record(check)["target"] not in {first_target, second_target}
    assert guided.record(check)["goal"] == "next_form"
    assert progress.marker(check)["reviews"] == [first_approval, second_approval]
    assert check.attachment_comparison["controls"]["sha256"] == (
        revision.attachment_comparison["controls"]["sha256"])
    config = load_config(check.candidates[0].config_path)
    assert "initial_momenta" not in config["model"]["deformation"]
    assert not check.visual_reviews and check.candidates[0].attempts == 0


def test_old_rejected_common_fit_can_wait_while_remaining_specimens_get_reviewed(
        tmp_path, monkeypatch):
    first = reject(run_batch(new_pilot(tmp_path), monkeypatch), "guided-varifold")
    repair = guided.next_action(first.study_directory, "adaptive_recover", "guided-varifold",
                                goal="goal:detail")
    accepted = regional_fit(run_batch(repair, monkeypatch), monkeypatch)
    row = guided._approved_record(accepted, "guided-varifold")
    monkeypatch.setattr(capacity, "demand", lambda _: {row["filename"]: 480})
    # Explicitly reproduce the early shared check prepared by an older version.
    early = guided.next_action(accepted.study_directory, "adaptive_form_model_check",
                               "guided-varifold")
    assert early.candidates[0].attempts == 0
    assert not guided_strategy.state(early).get("defer_common")
    rejected = reject(run_batch(early, monkeypatch), "guided-varifold")
    state = guided_strategy.state(rejected)
    pending = state["defer_common"]
    assert pending["available"] and pending["target"] != row["filename"]
    child = guided.next_action(rejected.study_directory, "adaptive_defer_common", "guided-varifold")
    info = guided.record(child)
    assert info["goal"] == "next_form" and info["target"] == pending["target"]
    assert progress.marker(child)["reviews"] == [row] and guided.record(child)["approved"] == []
    assert not child.visual_reviews and child.candidates[0].attempts == 0
    assert study.load_reference_calibration_study(rejected.study_directory).visual_reviews == {
        "guided-varifold": False}
    assert guided._approved_record(study.load_reference_calibration_study(accepted.study_directory),
                                   "guided-varifold") == row


def test_primary_action_explains_and_prepares_next_individual(panel):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    identifier = "guided-varifold"
    panel.snapshot.visual_reviews[identifier] = True
    note = "next.vtk still needs an individual review before the joint check."
    panel.guidance["next_forms"] = {identifier: dict(
        available=True, target="next.vtk", label="Prepare individual fit · next.vtk",
        action="next_form", shapes=1, checked=0, total=3, transfer_note=note)}
    panel.render()
    assert any(label.text() == note and label.isVisible()
               for label in panel.window.findChildren(QLabel))
    assert panel.window.next_step_button.text() == "Prepare individual fit · next.vtk"
    panel.window._worker = None
    panel.window._restoring_search = False
    panel.window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(panel.window))
    panel.window.next_step_button.click()
    assert panel.invoked[-1][1]["guided_action"] == ("adaptive_next_form", identifier, None)


def test_restored_old_transfer_uses_saved_approval_and_rejects_the_other_fit(tmp_path, monkeypatch):
    from test_reviewed_start_progress import selected_local_after_common_failure

    retained, rejected = selected_local_after_common_failure(tmp_path, monkeypatch)
    exact = reference(retained, "guided-varifold")
    assert progress.transfer_marker(rejected, exact["target"], exact) == progress.marker(rejected)
    different = reference(rejected, "guided-varifold")
    assert progress.transfer_marker(rejected, exact["target"], different) is None


def test_stalled_early_common_check_offers_next_specimen_without_approval(panel):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    identifier = panel.candidate.candidate_id
    panel.snapshot.visual_reviews[identifier] = False
    panel.guidance["defer_common"] = dict(available=True, target="unseen.vtk")
    panel.guidance["common_recovery"] = dict(
        available=False, mode="stalled", retained_reference={"target": "specimen.vtk"},
        label="Inspect saved fit", target="specimen.vtk", reason="No measured improvement.")
    panel.window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(panel.window))
    panel.render()
    assert panel.window.next_step_button.text() == "Review next specimen · unseen.vtk"
    assert "stays open" in panel.window.status.text()
    panel.window.next_step_button.click()
    assert panel.invoked[-1][1]["guided_action"] == ("adaptive_defer_common", identifier, None)
    assert panel.snapshot.visual_reviews[identifier] is False


def test_first_approved_projection_opens_its_bounded_workspace(panel, monkeypatch):
    from diffeoforge.desktop import common_projection_dialog
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    identifier = "guided-varifold"
    panel.snapshot.visual_reviews[identifier] = True
    label = "Transfer approved anatomy to shared controls"
    choice = {"mode": "project_approved", "reason": "Check the approved shape on shared controls."}
    panel.guidance["next_forms"] = {identifier: dict(
        available=True, target="specimen.vtk", label=label, action="form_model_check",
        shapes=1, checked=0, total=3, common_reuse=choice)}
    panel.render()
    assert panel.window.next_step_button.text() == "Open shared model check"
    opened = []
    monkeypatch.setattr(
        common_projection_dialog, "open_projection", lambda *args: opened.append(args))
    panel.window.snapshot = panel.snapshot
    panel.window.next_step_button.clicked.connect(
        lambda: ReferenceCalibrationDialog._perform_final_next_step(panel.window))
    panel.window.next_step_button.click()
    assert opened == [(panel.window, panel.snapshot, choice)]
    assert not panel.invoked
