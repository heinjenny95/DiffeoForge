"""One running shared fit, with an approved comparison distinct from its numerical seed."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_guided_suitable_dialog import panel as panel
from test_shared_model_progress_display import revision as revision

from diffeoforge.desktop import shared_live_preview as preview
from diffeoforge.desktop.pilot_live_preview import PilotLivePreviewPanel
from diffeoforge.desktop.pilot_shared_progress import SharedProgress
from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog


@pytest.fixture
def shared(revision, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from diffeoforge import pilot_common_review

    p = revision
    w, snapshot, candidate = p.window, p.snapshot, p.candidate
    p.info.update(origin="cohort", screen_trials_spent=9)
    seed = dict(target=p.info["target"], candidate_id="start")
    approved = dict(filename=p.info["target"], candidate_id="approved")
    p.info["strategy"]["form_progress"]["reviews"] = [approved]
    p.info["strategy"]["common_capacity_request"]["target_count"] = 263
    snapshot.attachment_comparison.update(
        controls=dict(count=263), iterations=120,
        refinement=dict(initialization="nested", reference=seed))
    snapshot.visual_reviews.clear()
    candidate.status, candidate.metrics = "pending", None
    p.guidance.update(common_revision={}, next_forms={}, common_recovery=None, feedback={})
    w._snapshot = snapshot
    w._current_worker_signal = lambda: True
    w._worker = SimpleNamespace(runner=SimpleNamespace(_cancel_requested=False))
    w._thread_pool = SimpleNamespace(indicator=SimpleNamespace(label=QLabel()))
    w._live_fit_preview = SimpleNamespace(clear=lambda: None)
    w._pilot_review_panel = SimpleNamespace(waiting=False)
    w._candidate_state_labels = {}
    w._progress_label = lambda _: "Stage 1"
    w._prepared_view = SimpleNamespace(snapshot=snapshot, guidance=p.guidance)

    def verify(ref):
        info = dict(origin="cohort", target=ref["target"],
                    screen_trials_spent={"start": 5, "approved": 8}[ref["candidate_id"]])
        return SimpleNamespace(attachment_comparison={"guided": info},
                               visual_reviews={"approved": True})

    monkeypatch.setattr(pilot_common_review, "common_seed_source", verify)
    preview.prepare_shared_tests(snapshot, p.info, p.guidance)

    def send(kind, **payload):
        event = dict(candidate_id=candidate.candidate_id)
        if kind in {"activity", "phase", "progress"}:
            event.update(event="candidate_worker_event",
                         worker_event=dict(kind=kind, payload=payload))
        else:
            event.update(event=kind, **payload)
        ReferenceCalibrationDialog._event(w, event)

    p.send = send
    return p


def test_single_fit_progress_survives_heartbeats_and_yields_to_checks_and_review(shared):
    from PySide6.QtWidgets import QLabel

    w = shared.window
    shared.render()
    assert w.progress.isHidden() and w.start_button.isHidden()
    scope = w.content.findChild(QLabel, "pilotScope").text()
    assert "Starting fit · Test 5" in scope and "Approved fit · Test 8" in scope
    assert "more control points" in w.content.findChild(QLabel, "sectionTitle").text()
    assert not shared.invoked
    shared.send("candidate_started", iteration_offset=120)
    shared.send("phase", phase="execute", message="Deformetrica is running")
    assert w.progress.isHidden() and "Fitting the original" in w._thread_pool.indicator.label.text()
    shared.send("progress", iteration=113, maximum_iterations=120)
    shared.send("activity", state="running", elapsed_seconds=78)
    assert w.progress.isVisible() and w.progress.text() == "113 of 120 new iterations"
    assert w.progress.value() == 113 and w.progress.maximum() == 120
    assert "120 previous iterations" in w.status.text() and "233 total" in w.status.text()
    assert "your review" in w.status.text()
    title = w._thread_pool.indicator.label
    assert "263 control points" in title.text() and shared.info["target"] in title.text()
    shared.send("activity", state="exporting", elapsed_seconds=91)
    assert w.progress.isHidden() and "Saving" in title.text()
    shared.send("qualification_progress", check_step="Checking saved areas", elapsed_seconds=5)
    assert "Checking saved areas" in title.text() and "5 s" in w.status.text()
    assert "review follows" in w.status.text()
    assert not any(label.isVisible() and "Computing" in label.text()
                   for label in w.content.findChildren(QLabel))
    assert "iterations" not in w.status.text() and w.progress.isHidden()
    w._worker = None
    shared.candidate.status, shared.candidate.metrics = "completed", {}
    shared.render()
    assert "Waiting for your review" in w.status.text()
    assert not shared.invoked and not shared.snapshot.visual_reviews


def test_resuming_checks_has_no_optimizer_counter_or_new_iterations(shared):
    w = shared.window
    shared.send("candidate_started", qualification_only=True, iteration_offset=120)
    assert w.progress.isHidden() and "No further fitting" in w.status.text()
    shared.send("candidate_started", iteration_offset=0)
    shared.send("progress", iteration=34, maximum_iterations=120)
    assert w.progress.text() == "34 of 120 iterations"
    assert "previous" not in w.status.text()
    w._worker.runner._cancel_requested = True
    shared.send("activity", state="running", elapsed_seconds=10)
    assert "Cancellation requested" in w.status.text()


def test_common_capture_does_not_prompt_for_review_before_detail(shared):
    shared.info["strategy"]["common_multiscale"] = {"stage": "capture"}
    shared.send("candidate_started")
    shared.send("qualification_phase", message="Checking the template before the fit.")
    assert "template" in shared.window.status.text() and "review" not in shared.window.status.text()
    shared.send("progress", iteration=5, maximum_iterations=120)
    assert "then detail fitting" in shared.window.status.text()
    shared.send("qualification_progress", check_step="Checking saved areas", elapsed_seconds=17)
    assert "Detail fitting follows if checks pass" in shared.window.status.text()
    assert shared.window.progress.isHidden()


def test_projection_only_resolves_the_approved_reference_for_this_offer(shared):
    ref = shared.guidance["shared_test_numbers"][0][0]
    choice = dict(mode="project_approved", approved_reference=ref)
    guidance = dict(next_forms={"a": {"common_reuse": choice}})
    shared.info["strategy"] = {}
    preview.prepare_shared_tests(shared.snapshot, shared.info, guidance)
    assert preview.test_number(guidance, ref) == 8
    assert preview.test_number(guidance, dict(ref, target="other.vtk")) is None
    assert "shared_start_test" not in guidance


def test_reference_and_live_labels_stay_bound_when_verified_view_arrives_late(shared):
    from PySide6.QtWidgets import QLabel

    w, root = shared.window, shared.snapshot.study_directory
    args = (shared.snapshot, root, shared.candidate.candidate_id)
    before = preview.common_approval(*args)
    after = preview.common_approval(*args, shared.guidance)
    attempt = SimpleNamespace(run=root / "run", approved=before, comparison=("a", "b"))
    pane = SimpleNamespace(_attempt=attempt, _displayed_attempt=attempt,
                           left_label=QLabel(), right_label=QLabel(), reference=QLabel(),
                           canvas=QLabel(), _shared_labels=PilotLivePreviewPanel._shared_labels)
    update = PilotLivePreviewPanel.set_shared_labels
    update(pane, root / "other", after)
    update(pane, root, replace(after, origin="another pilot"))
    assert attempt.approved == before and not pane.left_label.text()
    update(pane, root, after)
    assert "Approved fit · Test 8" in pane.left_label.text()
    assert "Shared fit from Test 5" in pane.right_label.text()
    assert pane.canvas.accessibleName() == pane.right_label.text()
    assert w._worker.runner._cancel_requested is False


@pytest.mark.parametrize("fresh", [True, False])
def test_unknown_seeds_and_other_stages_do_not_inherit_the_display(shared, monkeypatch, fresh):
    from diffeoforge import pilot_common_review

    record = shared.snapshot.attachment_comparison
    if fresh:
        record["refinement"]["initialization"] = "fresh"
    else:
        def changed(_):
            raise ValueError("unverified")
        monkeypatch.setattr(pilot_common_review, "common_seed_source", changed)
    view = {}
    preview.prepare_shared_tests(shared.snapshot, shared.info, view)
    ref = preview.common_approval(shared.snapshot, shared.snapshot.study_directory,
                                  shared.candidate.candidate_id, view)
    assert ref.start_test is None
    assert ref.approved_test == (8 if fresh else None)
    shared.info["phase"] = "joint"
    event = dict(candidate_id=shared.candidate.candidate_id)
    assert SharedProgress.begin(shared.snapshot, event) is None
