"""Synthetic, offscreen comparisons and bounded correction recovery."""

from types import SimpleNamespace

import pytest
from test_adaptive_desktop_flow import bounded, retained_reference
from test_guided_suitable_dialog import panel as panel

from diffeoforge.desktop.pilot_area_progress import review_summary


def _row(purpose, index, forward, reverse):
    return dict(
        region=dict(purpose=purpose, center=[index, 0, 0]), diagonal=10.0,
        repeats=[
            dict(original_to_fit_p95=forward, fit_to_original_p95=0.1),
            dict(original_to_fit_p95=0.1, fit_to_original_p95=reverse),
        ],
    )


def test_review_changes_compare_only_exact_saved_regions_in_both_directions(panel, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from diffeoforge import reference_guided_pilot

    monkeypatch.setattr(reference_guided_pilot, "record", lambda _: panel.info)
    ref = retained_reference(panel.snapshot.study_directory)
    panel.info["feedback"] = dict(ref, baseline=[
        _row("fixed", 0, 1, 2), _row("problem", 1, 4, 5), _row("problem", 2, 1, 1),
    ])
    subject = panel.candidate.metrics["attachment_comparison"]["subjects"]["specimen.vtk"]
    subject["regional_quality"]["fixed_protection"] = dict(
        regions=[dict(region=0, passed=True)])
    subject["marked_regions"] = dict(outcome="regression", measurements=[
        _row("fixed", 0, 1, 2), _row("problem", 1, 2, 6), _row("problem", 2, 1, None),
    ])

    def summary(reference):
        return review_summary(panel.snapshot, panel.candidate.candidate_id, reference, "Test 3")

    text = summary(ref)
    assert "Test 3" in text and "Original → fit / fit → original" in text
    assert "Improve   B · -50.00% / +20.00%" in text
    assert "C · +0.00% / unavailable" in text
    assert "Retain   A · +0.00% / +0.00% (within limit)" in text
    assert not summary(dict(ref, binding=dict(metrics_sha256="changed")))
    panel.render()
    fixed = panel.window.findChild(QLabel, "retainedAreaP95Changes")
    assert "within limit" in fixed.text() and "B ·" not in fixed.text()
    subject["marked_regions"]["measurements"][1]["region"]["center"] = [5, 0, 0]
    assert "B ·" not in summary(ref)


def test_interleaved_protection_rows_follow_fixed_order_even_if_first_pair_unavailable():
    from diffeoforge.desktop.pilot_area_progress import area_changes

    baseline = [_row(kind, i, 1, 1)
                for i, kind in enumerate(("problem", "fixed", "problem", "fixed"))]
    after = list(baseline)
    after[1] = dict(after[1], diagonal=2.0)
    subject = dict(
        marked_regions=dict(measurements=after),
        regional_quality=dict(fixed_protection=dict(regions=[
            dict(region=0, passed=True), dict(region=1, passed=False),
        ])),
    )
    _, fixed = area_changes(dict(baseline=baseline), subject)
    assert len(fixed) == 1 and fixed[0].startswith("D ·") and "exceeded limit" in fixed[0]


def test_detected_area_changes_use_the_same_ids_in_details_and_review(panel, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from diffeoforge import reference_guided_pilot

    monkeypatch.setattr(reference_guided_pilot, "record", lambda _: panel.info)
    ref = retained_reference(panel.snapshot.study_directory)
    panel.info.update(
        strategy=dict(automatic_regions=dict(local_residual=True)),
        feedback=dict(ref, baseline=[_row("problem", 0, 4, 5), _row("problem", 1, 1, 1)]))
    subject = panel.candidate.metrics["attachment_comparison"]["subjects"]["specimen.vtk"]
    subject["marked_regions"] = dict(outcome="regression", measurements=[
        _row("problem", 0, 2, 6), _row("problem", 1, 1, 1)])
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(bounded_adaptive=bounded(closed=True), feedback={}, proposals={})
    panel.render()
    summary = review_summary(panel.snapshot, panel.candidate.candidate_id, ref, "Test 3")
    assert "Detected   1 · -50.00% / +20.00%" in summary
    details = panel.window.findChild(QLabel, "markedAreaP95Changes")
    assert not details.isVisible()
    assert "Current trial" in details.text() and "Detected   1 · -20.00 pp" in details.text()
    assert "2 ·" in details.text() and "A ·" not in details.text()
    assert any("distances worsened" in label.text() and label.isVisible()
               for label in panel.window.content.findChildren(QLabel))
    assert not panel.invoked and not panel.snapshot.visual_reviews


def test_marked_distances_hide_when_another_comparison_is_shown(panel):
    from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel

    from diffeoforge.desktop.pilot_area_progress import add_review_progress

    saved = SimpleNamespace(toggle=QCheckBox(), choice=QComboBox())
    for digest in ("original", "another"):
        saved.choice.addItem(digest, SimpleNamespace(
            reconstruction_path="earlier.vtk", reconstruction_sha256=digest))
    add_review_progress(panel.window.layout(), dict(
        area_summary="Test 3", comparison_reconstruction_path="earlier.vtk",
        comparison_reconstruction_sha256="original",
    ), saved)
    label = panel.window.findChild(QLabel, "reviewAreaChanges")
    panel.window.show()
    saved.toggle.setChecked(True)
    assert label.isVisible()
    saved.choice.setCurrentIndex(1)
    assert label.isHidden()
    saved.toggle.setChecked(False)
    assert label.isVisible()


def test_inspect_fit_keeps_mark_summary_and_advice_separate_from_user_decision(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel
    from test_guided_feedback import attempted

    from diffeoforge import guided_feedback, reference_guided_pilot
    from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
    from diffeoforge.desktop.reference_calibration_dialog import (
        CalibrationCandidateViewerDialog,
        CalibrationQcPair,
    )

    app = QApplication.instance() or QApplication([])
    _, trial = attempted(tmp_path, monkeypatch)
    monkeypatch.setattr(PreviewMeshLoader, "request_paths", lambda *_a, **_k: None)
    target = reference_guided_pilot.record(trial)["target"]
    pair = CalibrationQcPair(
        pair_id="current", label=target, required=True, original_path=tmp_path / target,
        reconstruction_path=tmp_path / "current.vtk",
        original_sha256="0" * 64, reconstruction_sha256="1" * 64,
    )
    context = guided_feedback.presentation(trial, "guided-varifold")
    context.update(area_summary="P95 vs Test 3", adaptive_guidance="Check Test 3.")
    viewer = CalibrationCandidateViewerDialog(
        trial.study_directory, trial.candidates[0], pairs=(pair,), compact_review=True,
        guided_feedback_context=context,
    )
    viewer.show()
    app.processEvents()
    assert viewer.findChild(QLabel, "reviewAreaChanges").isVisible()
    assert viewer.findChild(QLabel, "adaptiveReviewGuidance").text() == "Check Test 3."
    assert not viewer.review_recorded and not viewer.complete_button.isEnabled()
    viewer.close()
    app.processEvents()


@pytest.mark.parametrize("stagnated", [False, True])
def test_stopped_comparison_offers_both_latest_and_retained_without_approval(panel, stagnated):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    retained = retained_reference(panel.snapshot.study_directory)
    result = bounded(closed=True, recommendation=retained)
    text = "Limited further improvement." if stagnated else "Control points changed."
    result.update(stagnated=stagnated, guidance=text, retained_label="Test 3")
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(bounded_adaptive=result, feedback={}, proposals={})
    panel.window._snapshot = panel.snapshot
    opened = []
    panel.window._open_guided_working_fit = lambda *args: opened.append(args)
    panel.render()
    assert panel.window.status.text() == text
    assert panel.window.review_next_button.isVisible()
    assert panel.window.next_step_button.text() == "Review saved fit · Test 3"
    ReferenceCalibrationDialog._open_next_review(panel.window)
    ReferenceCalibrationDialog._perform_final_next_step(panel.window)
    assert panel.inspected == [panel.candidate]
    assert opened == [(panel.candidate.candidate_id, retained)]
    assert not panel.invoked and not panel.snapshot.visual_reviews


def test_explicit_new_adaptive_choice_keeps_previous_attempt_inspectable(panel):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    identifier = panel.candidate.candidate_id
    retained = retained_reference(panel.snapshot.study_directory)
    result = bounded(closed=True, recommendation=retained)
    result.update(guidance="Earlier comparison stopped.", retained_label="Test 3")
    panel.snapshot.visual_reviews.clear()
    panel.guidance.update(bounded_adaptive=result, feedback={}, proposals={}, fit_direction=dict(
        mode="trial", explicit_start=True, title="Correct", start_label="Test 3",
        identifier=identifier, reason="Review the saved marks.",
        request=dict(goal="regional", request="regional:unsure", bounded_fit_available=True,
                     regions=[dict(purpose="problem")], reference=retained),
    ))
    panel.render()
    assert panel.window.review_next_button.isVisible()
    assert panel.window.next_step_button.objectName() == "primary"
    assert panel.window._guided_footer_action[1:] == ("adaptive_bounded_fit", identifier)
    assert not panel.invoked and not panel.snapshot.visual_reviews
    ReferenceCalibrationDialog._perform_final_next_step(panel.window)
    assert panel.invoked[0][1]["guided_action"][0] == "adaptive_bounded_fit"
