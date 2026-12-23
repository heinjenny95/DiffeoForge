"""Verify the matched interactive default and explicit standard alternatives."""

from copy import deepcopy

import pytest
from test_adaptive_desktop_flow import bounded
from test_auto_correction_ui import unmarked as unmarked
from test_guided_suitable_dialog import panel as panel
from test_matched_manual_search import _review
from test_matched_manual_search import comparison as comparison

from diffeoforge.pilot_adaptive_fit import digest


def test_saved_red_review_defaults_to_matched_preparation(comparison, monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from test_pilot_dead_end_journeys import dialog_for

    from diffeoforge.desktop.pilot_assistant_context import context_for_view

    snapshot, marks, _ = comparison
    snapshot = _review(snapshot, marks)
    app, dialog = dialog_for(snapshot, monkeypatch)
    try:
        calls = []
        monkeypatch.setattr(dialog, "_start_pilot", lambda **kw: calls.append(kw))
        offer = dialog._prepared_view.guidance["matched_manual_correction"]
        assert offer["manual_marks_sha256"] == digest(marks)
        button = dialog.next_step_button
        assert button.isVisible() and button.isEnabled()
        assert dialog._pilot_route[3] is button and button.objectName() == "primary"
        assert button.text() == "Prepare interactive correction"
        assert "same local fit" in dialog.status.text()
        assert dialog.interactive_button.isHidden()
        back = dialog.correction_back_button
        assert back.text() == "Back" and back.isVisible()
        opened = []
        monkeypatch.setattr(dialog, "_open_interactive_correction",
                            lambda *args: opened.append(args))
        back.click()
        assert opened == [(offer["identifier"], offer["reference"])]
        assert not calls
        assert not dialog.content.findChild(QPushButton, "matchedManualCorrection")
        assert dialog._guided_footer_action[1] == "adaptive_auto_correction"
        assert not any("adaptive correction" in b.text() and b.isVisible()
                       for b in dialog.content.findChildren(QPushButton))
        context, _ = context_for_view(dialog, dialog._prepared_view)
        assert context["facts"]["next_label"] == button.text()
        assert context["facts"]["next_reason"] == offer["reason"]
        assert not calls
        button.click()
        assert calls == [dict(adaptive=False, guided_action=(
            "adaptive_auto_correction", offer["identifier"], offer))]
        assert dialog.snapshot.visual_reviews[offer["identifier"]] is False
    finally:
        dialog.close()
        app.processEvents()


def test_later_specimen_uses_its_own_reviewed_areas(tmp_path, monkeypatch):
    from test_guided_pilot import approve, run_batch
    from test_interactive_pilot import geometry_receipt, initial
    from test_pilot_dead_end_journeys import dialog_for
    from test_pilot_region_feedback import reject

    from diffeoforge import pilot_adaptive_native, pilot_auto_correction
    from diffeoforge import reference_guided_pilot as guided

    arm = "guided-varifold"
    first = approve(run_batch(initial(tmp_path), monkeypatch), arm)
    second = guided.next_action(first.study_directory, "adaptive_confirm", arm)
    second = run_batch(second, monkeypatch)
    geometry_receipt(second, arm, monkeypatch)
    snapshot = reject(second, arm, marked=True)
    target = guided.record(snapshot)["target"]
    assert target != guided.record(first)["target"]
    monkeypatch.setattr(pilot_adaptive_native, "ordinary_start", lambda *_a, **_kw: True)
    monkeypatch.setattr(pilot_auto_correction, "_local_runtime", lambda *_: True)
    app, dialog = dialog_for(snapshot, monkeypatch)
    try:
        calls = []
        monkeypatch.setattr(dialog, "_start_pilot", lambda **kw: calls.append(kw))
        assert dialog.next_step_button.objectName() == "primary"
        assert dialog.next_step_button.text() == "Prepare interactive correction"
        dialog.next_step_button.click()
        action, identifier, offer = calls[0]["guided_action"]
        assert len(calls) == 1 and (action, identifier) == ("adaptive_auto_correction", arm)
        assert offer["local_residual"] and offer["reference"]["target"] == target
        assert offer["manual_marks_sha256"] == digest(snapshot.problem_regions[arm][target])
    finally:
        dialog.close()
        app.processEvents()


def _manual(panel):
    del panel.guidance["automatic_correction"]
    areas = [dict(purpose="problem", symptom="detail", radius=0.11)]
    panel.guidance["feedback"][panel.offer["identifier"]]["problem_regions"] = {
        panel.info["target"]: areas}
    offer = panel.guidance["matched_manual_correction"] = dict(
        panel.offer, title="Prepare interactive correction",
        local_residual=True, manual_marks_sha256=digest(areas))
    return areas, offer


def test_manual_dispatch_is_bound_to_view_marks_and_explicit_limit(unmarked):
    from diffeoforge.desktop.pilot_adaptive_display import CorrectionTime

    p, w = unmarked, unmarked.window
    marks, offer = _manual(p)
    original = deepcopy(offer)
    p.render()
    button = w.next_step_button
    assert w._guided_footer_action[1] == "adaptive_auto_correction"
    clock = next(c for c in w.content.findChildren(CorrectionTime) if c.isVisible())
    assert not clock.limit.isChecked()
    clock.limit.click()
    clock.minutes.setValue(67)
    for attr in ("_review_saving", "_restoring_search", "_view_loading", "_view_closed"):
        setattr(w, attr, True)
        button.click()
        setattr(w, attr, False)
    marks[0]["radius"] = 0.41
    button.click()
    marks[0]["radius"] = 0.11
    row = p.guidance["feedback"][offer["identifier"]]
    original_reference = row["selected"]
    row["selected"] = dict(original_reference, directory="other")
    button.click()
    row["selected"] = original_reference
    assert not p.invoked
    button.click()
    assert p.invoked == [((), dict(adaptive=False, guided_action=(
        "adaptive_auto_correction", offer["identifier"], dict(offer, wall_seconds=4020))))]
    assert offer == original and w._guided_footer_action[1] == "adaptive_auto_correction"


@pytest.mark.parametrize("blocked", ["green", "pending", "invalid", "running", "approved",
                                     "unsupported"])
def test_no_matched_preparation_on_ineligible_fit(unmarked, blocked, monkeypatch):
    from PySide6.QtWidgets import QLabel, QPushButton

    p, w = unmarked, unmarked.window
    areas, offer = _manual(p)
    if blocked == "green":
        areas.append(dict(purpose="fixed"))
        del p.guidance["matched_manual_correction"]
    elif blocked == "unsupported":
        del p.guidance["matched_manual_correction"]
    elif blocked == "pending":
        p.candidate.status = "pending"
    elif blocked == "invalid":
        p.guidance["allowed"][offer["identifier"]] = False
    elif blocked == "running":
        w._worker = object()
    else:
        monkeypatch.setattr("diffeoforge.desktop.guided_pilot.remaining_forms",
                            lambda *_a, **_kw: 0)
        p.snapshot.visual_reviews[offer["identifier"]] = True
    p.render()
    assert not w.content.findChild(QPushButton, "matchedManualCorrection")
    assert not w._guided_footer_action or w._guided_footer_action[1] != "adaptive_auto_correction"
    if blocked == "unsupported":
        assert any("unavailable" in n.text() and "whole surface" in n.text() and n.isVisible()
                   for n in w.content.findChildren(QLabel))
    if blocked == "green":
        assert any("Green marks" in n.text() and n.isVisible()
                   for n in w.content.findChildren(QLabel))
    assert not p.invoked


@pytest.mark.parametrize("status", ["pending", "running", "completed"])
def test_matched_local_trial_identifies_manual_areas_and_global_limits(panel, status, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from diffeoforge.desktop.guided_feedback import prepare_context

    p = panel
    strategy = dict(matched_manual_regions=dict(local_residual=True))
    p.info.update(goal="regional", strategy=strategy)
    p.snapshot.attachment_comparison["guided"] = dict(strategy=strategy)
    p.candidate.status = status
    p.window.layout().addWidget(p.window.start_button)
    if status == "running":
        p.window._worker = object()
    p.snapshot.visual_reviews.clear()
    p.guidance.update(bounded_adaptive=bounded(closed=status == "completed"), feedback={},
                      proposals={}, regional_scope=dict(text="This trial: improve A, B."))
    p.render()
    note = p.window.content.findChild(QLabel, "manualCorrectionAreas")
    from diffeoforge.desktop.info_disclosure import InfoDisclosure

    assert not note.isVisible()
    next(w for w in p.window.content.findChildren(InfoDisclosure)
         if w.title == "Correction details").toggle_button.click()
    assert note.isVisible() and "manually marked areas" in note.text()
    assert "automatically detected" not in note.text()
    assert "P95 or P99" in note.text() and "whole surface after fitting" in note.text()
    if status == "pending":
        assert "adaptive local correction" in p.window.start_button.text()
    if status == "completed":
        monkeypatch.setattr("diffeoforge.guided_feedback.presentation",
                            lambda *_: dict(comparison=None))
        context = prepare_context(p.snapshot, p.candidate.candidate_id)
        assert context["local_correction_scope"] == note.text()
    assert not p.invoked and not p.snapshot.visual_reviews
