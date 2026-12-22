"""Cross-check pilot guidance against real Qt transitions using synthetic evidence."""

import time
from copy import deepcopy
from types import SimpleNamespace

import pytest
from pilot_view_helpers import close_pilot_dialog, wait_pilot_view
from test_guided_feedback import attempted
from test_guided_pilot import approve, run_batch
from test_guided_suitable_dialog import panel as panel
from test_interactive_pilot import initial
from test_interrupted_pilot_ui import interrupted as interrupted
from test_pilot_common_candidate import rejected_capacity
from test_pilot_dead_end_journeys import dialog_for
from test_pilot_form_progress import local_fit
from test_pilot_region_feedback import reject
from test_provisional_method_compare import _bind_previews

from diffeoforge import guided_strategy as strategy
from diffeoforge import pilot_assistant_model
from diffeoforge import pilot_form_progress as progress
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.pilot_assistant import reply


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(pilot_assistant_model, "generate", lambda *_a, **_kw: None)


def _chat(dialog):
    from diffeoforge.desktop.pilot_assistant_context import context_for_view

    context, callbacks = context_for_view(dialog, dialog._prepared_view)
    answer = reply(context, "What next?")
    assert answer.get("verified"), answer
    assert set(answer["actions"]) <= callbacks.keys()
    return answer, callbacks


def _primary(dialog, expected):
    buttons = (dialog.review_next_button, dialog.next_step_button, dialog.start_button)
    assert [
        button for button in buttons if button.isVisible() and button.objectName() == "primary"
    ] == [expected]
    assert expected.isEnabled()
    answer, callbacks = _chat(dialog)
    assert expected.text() in answer["message"], answer
    return answer, callbacks


def test_interrupted_review_edit_restart_and_stale_chat(interrupted, monkeypatch):
    from diffeoforge.desktop import pilot_assistant, pilot_assistant_context

    p = interrupted
    window = p.window
    window._view_closed = False

    def render():
        window._prepared_view = SimpleNamespace(snapshot=p.snapshot, guidance=p.guidance)
        p.render()

    render()
    answer, _ = _primary(window, window.next_step_button)
    assert answer["actions"] == ("retained",)
    calls = {}
    monkeypatch.setattr(pilot_assistant, "show", lambda *_a, **kw: calls.update(kw))
    pilot_assistant_context.open_chat(window)
    calls["invoke"]("retained")
    identifier = p.candidate.candidate_id
    assert p.inspected == [(identifier, p.ref)]

    reason = "Select at least one red area on the saved fit."
    p.guidance["interrupted_correction"] = {"blocked_reason": reason}
    render()
    assert window.status.text() == reason
    answer, callbacks = _chat(window)
    assert reason in answer["message"]
    assert window.review_next_button.text() in answer["message"]
    (edit,) = answer["actions"]
    callbacks[edit]()
    assert p.inspected == [(identifier, p.ref)] * 2
    assert not p.invoked

    offer = {"previous_head": "a" * 64}
    p.guidance["interrupted_correction"] = offer.copy()
    render()
    answer, _ = _primary(window, window.next_step_button)
    assert not answer["actions"]
    calls["invoke"]("retained")
    assert len(p.inspected) == 2 and not p.invoked
    window.next_step_button.click()
    assert p.invoked == [
        (
            (),
            dict(adaptive=False, guided_action=("adaptive_restart_interrupted", identifier, offer)),
        )
    ]
    assert not p.snapshot.visual_reviews


def _forbid_optimizer(monkeypatch):
    monkeypatch.setattr(
        study.ReferenceCalibrationStudyRunner,
        "run_current_stage",
        lambda *_a, **_kw: pytest.fail("Navigation started the optimizer"),
    )


def _wait_for(app, dialog, ready, *, timeout=40):
    deadline = time.monotonic() + timeout
    while not ready() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    assert ready(), (
        f"Pilot wait exceeded {timeout}s (worker={dialog._worker is not None}, "
        f"saving={dialog._review_saving}, loading={dialog._view_loading}): "
        f"{dialog.operation_error.text()}"
    )
    wait_pilot_view(dialog, timeout=timeout)


@pytest.mark.parametrize("busy", ["worker", "review"])
def test_timed_out_pilot_closes_without_modal_prompt(tmp_path, monkeypatch, busy):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    app, dialog = dialog_for(initial(tmp_path), monkeypatch)
    prompts = []
    monkeypatch.setattr(QMessageBox, "information", lambda _, title, text: prompts.append(title))
    dialog.operation_error.setText("test deadline")
    if busy == "worker":
        # A guided preparation may finish atomically after the test deadline.
        dialog._worker = SimpleNamespace(request_cancel=lambda: False)
        QTimer.singleShot(0, lambda: setattr(dialog, "_worker", None))
    else:
        dialog._review_saving = True
        QTimer.singleShot(0, lambda: setattr(dialog, "_review_saving", False))
    try:
        with pytest.raises(AssertionError, match="test deadline"):
            try:
                _wait_for(app, dialog, lambda: False, timeout=0)
            finally:
                close_pilot_dialog(app, dialog)
        assert not prompts
        assert not dialog.isVisible()
    finally:
        app.processEvents()
        dialog.close()


def test_stalled_worker_does_not_hide_the_original_timeout():
    cancelled = []
    worker = SimpleNamespace(request_cancel=lambda: cancelled.append(True))
    dialog = SimpleNamespace(
        _worker=worker, _review_saving=False, close=lambda: pytest.fail("Unsafe close")
    )
    with pytest.raises(AssertionError, match="original failure") as failure:
        try:
            raise AssertionError("original failure")
        finally:
            close_pilot_dialog(None, dialog, timeout=0)
    assert cancelled == [True]
    assert dialog._worker is worker
    assert "worker" in failure.value.__notes__[-1]
    with pytest.raises(AssertionError, match="pilot worker"):
        close_pilot_dialog(None, dialog, timeout=0)


def _click_and_wait(app, dialog, button):
    view = dialog._prepared_view
    button.click()
    _wait_for(app, dialog, lambda: not dialog._worker and not dialog._view_loading)
    assert dialog._prepared_view is not view, dialog.operation_error.text()


def _pending(dialog):
    answer, _ = _primary(dialog, dialog.start_button)
    assert not answer["actions"]
    assert not dialog.snapshot.visual_reviews
    assert all(c.attempts == 0 for c in dialog.snapshot.candidates)


@pytest.mark.parametrize("common", [False, True], ids=["individual", "common"])
def test_accept_prepare_and_reopen_without_computing(tmp_path, monkeypatch, common):
    if common:
        _, root, _ = rejected_capacity(tmp_path, monkeypatch)
        parent = approve(root, "guided-varifold")
        original = deepcopy(progress.marker(parent))
        key, action = "common_revision", "adaptive_adopt_common_model"
    else:
        _, parent = local_fit(tmp_path, monkeypatch)
        key, action = "next_forms", "adaptive_next_form"
    expected = strategy.state(parent)[key]["guided-varifold"]["target"]
    _forbid_optimizer(monkeypatch)
    app, dialog = dialog_for(parent, monkeypatch)
    try:
        answer, _ = _primary(dialog, dialog.next_step_button)
        assert expected in answer["message"]
        assert not answer["actions"]
        assert dialog._guided_footer_action == (parent.study_directory, action, "guided-varifold")
        _click_and_wait(app, dialog, dialog.next_step_button)
        child = dialog.snapshot
        assert child.study_directory != parent.study_directory
        assert guided.record(child)["target"] == expected
        if common:
            assert progress.marker(child)["reviews"] == original["reviews"]
            assert progress.marker(child)["protocol"] != original["protocol"]
        _pending(dialog)
    finally:
        close_pilot_dialog(app, dialog)

    app, reopened = dialog_for(
        study.load_reference_calibration_study(child.study_directory), monkeypatch
    )
    try:
        _pending(reopened)
        assert guided.record(reopened.snapshot)["target"] == expected
    finally:
        close_pilot_dialog(app, reopened)


def test_method_choice_chat_to_matching_preparation(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    snapshot = run_batch(initial(tmp_path), monkeypatch)
    _bind_previews(snapshot, tmp_path, monkeypatch)
    _forbid_optimizer(monkeypatch)
    app, dialog = dialog_for(snapshot, monkeypatch)
    try:
        answer, _ = _chat(dialog)
        assert "Use Current or Use Varifold" in answer["message"]
        assert not answer["actions"]
        choice = next(
            b
            for b in dialog.content.findChildren(QPushButton)
            if b.text() == "Use Varifold" and b.isVisible()
        )
        _wait_for(app, dialog, choice.isEnabled)
        _click_and_wait(app, dialog, choice)
        event = study._load_events(snapshot.study_directory)[-1]
        assert event["event"] == "guided_method_preference"
        assert not event["anatomical_approval_created"] and not event["optimizer_started"]
        assert dialog._guided_footer_action[2] == "guided-varifold"
        answer, _ = _primary(dialog, dialog.next_step_button)
        assert "Varifold" in answer["message"] and not answer["actions"]
        _click_and_wait(app, dialog, dialog.next_step_button)
        assert guided.record(dialog.snapshot)["strategy"]["baseline"] == event["preference"]
        _pending(dialog)
    finally:
        close_pilot_dialog(app, dialog)


def test_pending_individual_then_rejected_resolves_to_visible_action(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    base, snapshot = attempted(tmp_path, monkeypatch)
    _forbid_optimizer(monkeypatch)
    app, dialog = dialog_for(snapshot, monkeypatch)
    try:
        answer, callbacks = _primary(dialog, dialog.review_next_button)
        assert answer["actions"] == ("review",)
        opened = []
        monkeypatch.setattr(dialog, "_open_candidate", opened.append)
        callbacks["review"]()
        assert [c.candidate_id for c in opened] == ["guided-varifold"]
        assert not dialog.snapshot.visual_reviews
    finally:
        close_pilot_dialog(app, dialog)

    rejected = reject(snapshot, "guided-varifold")
    app, dialog = dialog_for(rejected, monkeypatch)
    try:
        answer, callbacks = _chat(dialog)
        assert not dialog.start_button.isVisible()
        assert not dialog.next_step_button.isVisible()
        assert not dialog.snapshot.visual_reviews["guided-varifold"]
        work = next(
            b
            for b in dialog.content.findChildren(QPushButton)
            if b.isVisible() and b.text().startswith("Work from this starting fit")
        )
        assert work.isEnabled() and "Work from this starting fit" in answer["message"]
        (action,) = answer["actions"]
        choices = []
        monkeypatch.setattr(
            dialog,
            "_open_guided_working_fit",
            lambda *args, **kwargs: choices.append((args, kwargs)),
        )
        callbacks[action]()
        work.click()
        assert len(choices) == 2 and choices[0] == choices[1]
        (identifier, reference), _ = choices[0]
        assert identifier == "guided-varifold"
        assert reference["directory"] == str(base.study_directory)
    finally:
        close_pilot_dialog(app, dialog)
