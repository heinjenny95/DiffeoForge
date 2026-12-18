"""Exercise the shared settings dialog without native runs or project writes."""

from threading import get_ident
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from diffeoforge.desktop import pilot_cohort_dialog as ui


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(ui, "notify", lambda *args, **kwargs: None)
    return QApplication.instance() or QApplication([])


@pytest.fixture
def plan():
    return dict(targets=["A.vtk", "B.vtk"], target="B.vtk", adopt=False,
                change="Surface width · 1 → 0.9", checked=1, steps=12,
                total=48, ready=False, remaining=4)


def _result(**updates):
    rows = [dict(target=name, approved=2., current=2.2, trial=2.1, marked="1 better",
                 qc="Passed", status="Closer", detail="One area improved.")
            for name in ("B.vtk", "A.vtk")]
    result = dict(recommend=True, message="Candidate improved", rows=rows,
                  complete=True, stopped=False, conflict=False)
    return dict(result, **updates)


def _wait(app, condition):
    deadline = monotonic() + 5
    while not condition() and monotonic() < deadline:
        app.processEvents()
        sleep(.002)
    assert condition()


def test_reopen_after_early_veto_requires_explicit_remaining_comparison(
        app, plan, monkeypatch):
    calls = []
    preview = _result(complete=False, recommend=False, paused=True, rows=_result()["rows"][:1],
                      message="Keep current settings.")
    monkeypatch.setattr(ui, "_run", lambda p, *_: calls.append(p) or _result(recommend=False))
    dialog = ui.CohortDialog(None, dict(plan, summary=preview, remaining=2))
    dialog.show()
    try:
        assert not calls and dialog._rows == {"B.vtk": preview["rows"][0]}
        assert dialog.back.objectName() == "primary"
        assert dialog.primary.text() == "Compare remaining specimens"
        dialog.primary.click()
        _wait(app, lambda: dialog.operation is None)
        assert len(calls) == 1 and calls[0]["finish_all"]
        assert dialog.decision is None
    finally:
        dialog.close()


@pytest.mark.parametrize("late", ["success", "paused"])
def test_explicit_run_cancel_resume_and_review(app, monkeypatch, plan, late):
    calls, messages = [], []
    parent_thread = get_ident()

    def compare(settings, cancel, progress):
        assert settings == plan and get_ident() != parent_thread
        calls.append(cancel)
        if len(calls) == 1:
            progress(dict(done=2, total=4, rows=_result()["rows"][:1], message="Second fit"))
            assert cancel.wait(5)
            progress(dict(done=3, total=4, rows=[], message="Late progress"))
            if late == "paused":
                return _result(paused=True, complete=False, recommend=False, conflict=True)
        return _result()  # A terminal success can already be in flight during cancellation.

    monkeypatch.setattr(ui, "_run", compare)
    monkeypatch.setattr(ui, "notify", lambda _, title, *args, **kwargs: messages.append(title))
    dialog = ui.CohortDialog(None, plan)
    dialog.show()
    try:
        assert not calls and dialog.operation is None and dialog.primary.isVisible()
        assert "12 iterations" in dialog.effort.text() and "48 total" in dialog.effort.text()
        dialog.primary.click()
        dialog._dispatch()
        _wait(app, lambda: dialog.bar.value() == 2)
        assert dialog.bar.maximum() == 4 and len(calls) == 1
        assert dialog.table.item(1, 0).text() == "B.vtk"
        assert dialog.table.item(1, 3).text() == "2.1%"
        assert dialog.table.item(1, 4).text() == "1 better"
        assert dialog.table.item(1, 5).text() == "Passed"
        assert dialog.table.item(0, 3).text() == "—"
        assert "One area improved" in dialog.detail.text()
        dialog.reject()
        dialog.close()
        dialog.accept()
        assert dialog.isVisible() and not dialog.back.isEnabled()
        dialog.cancel_run.click()
        assert calls[0].is_set() and not dialog.cancel_run.isEnabled()
        _wait(app, lambda: dialog.operation is None)
        assert dialog.primary.text() == "Resume comparison"
        assert not messages and not dialog.timer.isActive() and dialog.decision is None
        dialog.primary.click()
        dialog._progress(calls[0], {"message": "Stale progress"})
        assert dialog.status.text() != "Stale progress"
        _wait(app, lambda: dialog.operation is None)
        assert len(calls) == 2 and len(messages) == 1
        assert not dialog.advanced.isVisible() and dialog.decision is None
        assert dialog.primary.text() == "Prepare full fit"
        dialog.primary.click()
        assert dialog.decision == "proceed" and not dialog.isVisible()
    finally:
        dialog._cancel()
        _wait(app, lambda: dialog.operation is None)
        dialog.close()


@pytest.mark.parametrize("case", ["missing", "duplicate", "error", "incomplete", "stopped",
                                  "unknown", "missing_distance", "nonfinite"])
def test_verify_requires_complete_matching_pairs(app, monkeypatch, plan, case):
    runs = []
    plan["ready"] = True

    def verify(settings, cancel, progress):
        runs.append(settings["ready"])
        if case == "error":
            raise ValueError("Evidence changed")
        result = _result(complete=case != "incomplete", stopped=case == "stopped")
        if case == "missing":
            result["rows"].pop()
        if case == "duplicate":
            result["rows"].append(result["rows"][0])
        if case == "unknown":
            result["rows"][0]["status"] = "Incomplete"
        if case == "missing_distance":
            result["rows"][0]["current"] = None
        if case == "nonfinite":
            result["rows"][1]["trial"] = float("nan")
        return result

    monkeypatch.setattr(ui, "_run", verify)
    dialog = ui.CohortDialog(None, plan)
    dialog.show()
    try:
        assert dialog.primary.text() == "Verify saved comparison" and not runs
        dialog.primary.click()
        _wait(app, lambda: dialog.operation is None)
        assert runs == [True] and not dialog.advanced.isVisible()
        assert not dialog.primary.isVisible() or dialog.primary.text() == "Verify saved comparison"
        if case == "error":
            assert "Evidence changed" in dialog.status.text()
        dialog.back.click()
        assert dialog.decision is None
    finally:
        dialog.close()


@pytest.mark.parametrize("outcome", ["positive", "negative", "cancel", "failed", "changed"])
def test_saved_preview_is_immediate_but_never_enables_a_decision(app, monkeypatch, plan, outcome):
    positive = outcome != "negative"
    preview = _result(recommend=positive, conflict=not positive, message="Saved comparison.")
    plan.update(summary=preview, ready=True, remaining=0, adopt=not positive)
    calls, messages = [], []

    def run(settings, cancel, progress):
        calls.append(settings)
        progress(dict(done=1, total=4, rows=[], message="Reading saved evidence"))
        if outcome == "failed":
            raise ValueError("Evidence changed")
        if outcome == "cancel":
            assert cancel.wait(5)
            return _result(conflict=True, complete=False, paused=True, recommend=False, rows=[])
        if outcome == "changed":
            return _result(recommend=False, conflict=True, message="Verified loss.")
        return preview

    monkeypatch.setattr(ui, "_run", run)
    monkeypatch.setattr(ui, "notify", lambda _, title, *args, **kwargs: messages.append(title))
    dialog = ui.CohortDialog(None, plan)
    dialog.show()
    try:
        assert not calls and dialog.status.text() == preview["message"]
        assert dialog.table.item(1, 3).text() == "2.1%" and "no new fits" in dialog.effort.text()
        assert dialog.primary.text() == ("Verify for full fit" if positive else
                                         "Verify for model change")
        assert (dialog.back.objectName() == "primary") == (not positive)
        assert not dialog.advanced.isVisible() and not dialog._recommended
        dialog.primary.click()
        if outcome == "cancel":
            _wait(app, lambda: dialog.bar.value() == 1)
            assert dialog.table.item(1, 3).text() == "2.1%"
            dialog.cancel_run.click()
        _wait(app, lambda: dialog.operation is None)
        assert calls == [plan] and not messages and dialog.decision is None
        assert dialog._recommended == (outcome == "positive")
        assert dialog.advanced.isVisible() == (outcome in ("negative", "changed"))
        if outcome == "changed":
            assert dialog.status.text() == "Verified loss."
        if outcome == "cancel":
            assert dialog.primary.text() == "Verify for full fit"
    finally:
        dialog._cancel()
        _wait(app, lambda: dialog.operation is None)
        dialog.close()


def test_early_conflict_waits_for_explicit_completion(app, monkeypatch, plan):
    calls = []

    def run(settings, cancel, progress):
        calls.append(settings)
        if len(calls) == 1:
            return _result(conflict=True, complete=False, paused=True, recommend=False,
                           rows=_result()["rows"][:1], message="One area regressed.")
        return _result(conflict=True, paused=False, recommend=False)

    monkeypatch.setattr(ui, "_run", run)
    dialog = ui.CohortDialog(None, plan)
    dialog.show()
    try:
        dialog.primary.click()
        _wait(app, lambda: dialog.operation is None)
        assert calls == [plan] and dialog.back.objectName() == "primary"
        assert dialog.status.text() == "One area regressed."
        assert not dialog.advanced.isVisible() and dialog.decision is None
        assert dialog.primary.text() == "Compare remaining specimens"
        assert dialog.primary.objectName() == "secondary"
        dialog.primary.click()
        _wait(app, lambda: dialog.operation is None)
        assert calls == [plan, dict(plan, finish_all=True)]
        assert dialog.advanced.isVisible() and dialog.decision is None
        assert not dialog.primary.isVisible() and dialog.back.objectName() == "primary"
        dialog.back.click()
        assert dialog.decision is None
    finally:
        dialog.close()


def test_manual_adoption_requires_disclosure_and_confirmation(app, monkeypatch, plan):
    plan.update(remaining=1, adopt=True)
    prompts = []
    options = QMessageBox.StandardButton
    answers = iter([options.Cancel, options.Yes])

    def confirm(parent, title, text, buttons, default):
        prompts.append((text, default))
        return next(answers)

    monkeypatch.setattr(ui.QMessageBox, "warning", confirm)
    monkeypatch.setattr(ui, "_run", lambda *_: _result(conflict=True))
    dialog = ui.CohortDialog(None, plan)
    dialog.show()
    try:
        assert dialog.primary.text() == "Resume comparison"
        dialog.primary.click()
        _wait(app, lambda: dialog.operation is None)
        assert dialog.back.objectName() == "primary" and not dialog.primary.isVisible()
        assert dialog.advanced.isVisible() and not dialog.override.isVisible()
        dialog._override()
        assert not prompts
        dialog.advanced.toggle_button.click()
        dialog.override.click()
        assert prompts[0][1] == options.Cancel and "reopen 1 shared check" in prompts[0][0]
        assert dialog.isVisible() and dialog.decision is None
        dialog.override.click()
        assert len(prompts) == 2 and dialog.decision == "proceed"
    finally:
        dialog.close()


@pytest.mark.parametrize("choice", ["inspect", "keep", "proceed", "stale"])
def test_parent_restored_before_dispatch(app, monkeypatch, plan, choice):
    pilot = QDialog()
    pilot.snapshot = object()
    pilot._projection_page = None
    plan.update(adopt=True)
    actions = []

    def choose(page):
        assert pilot._projection_page is page
        if choice == "inspect":
            page.inspect.click()
        elif choice == "keep":
            page.back.click()
        else:
            page.primary.click()
            _wait(app, lambda: page.operation is None)
            assert page.primary.text() == "Use proposed settings"
            if choice == "stale":
                plan["target"] = "A.vtk"
            page.primary.click()
        return page.result()

    def record(action):
        assert pilot._projection_page is None
        actions.append(action)

    monkeypatch.setattr(ui.CohortDialog, "exec", choose)
    monkeypatch.setattr(ui, "_run", lambda *_: _result())
    ui.open_cohort(pilot, plan, lambda: record("proceed"), lambda: record("inspect"))
    assert actions == ([choice] if choice in ("inspect", "proceed") else [])
    assert pilot._projection_page is None
    pilot.close()


def test_parent_cannot_close_or_open_a_second_dialog_while_comparing(
        app, monkeypatch, plan, tmp_path):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    snapshot = SimpleNamespace(study_directory=tmp_path, plan=SimpleNamespace(
        qc_recalibration_source=None))
    monkeypatch.setattr(ReferenceCalibrationDialog, "_render", lambda *_: None)
    pilot = ReferenceCalibrationDialog(tmp_path, verified_snapshot=snapshot)
    pilot.show()
    app.processEvents()
    calls = []

    def run(settings, cancel, progress):
        calls.append(settings)
        assert cancel.wait(5)
        return _result(stopped=True, complete=False, rows=[])

    def choose(page):
        page.show()
        page.primary.click()
        try:
            _wait(app, lambda: bool(calls))
            pilot.reject()
            pilot.close()
            ui.open_cohort(pilot, plan, pytest.fail, pytest.fail)
            assert page.isVisible() and pilot.isVisible() and not pilot._view_closed
            assert pilot._projection_page is page
        finally:
            page._cancel()
            _wait(app, lambda: page.operation is None)
            page.reject()
        return page.result()

    monkeypatch.setattr(ui.CohortDialog, "exec", choose)
    monkeypatch.setattr(ui, "_run", run)
    try:
        ui.open_cohort(pilot, plan, pytest.fail, pytest.fail)
        assert calls == [plan] and pilot._projection_page is None
    finally:
        pilot.close()
