"""Use real pilot callbacks and the asynchronous Qt loader, without scientific work."""

import threading
from types import SimpleNamespace

import pytest
from test_guided_comparison_lifecycle import _wait
from test_guided_comparison_lifecycle import application as application
from test_guided_comparison_lifecycle import setup as setup

from diffeoforge.desktop import guided_diagnosis
from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog as Dialog


@pytest.fixture
def inspection(setup, monkeypatch, application):
    window, _, _, _, _ = setup
    loader = window._viewer_preparation
    window._prepared_view = None
    candidate = SimpleNamespace(candidate_id="test", status="completed")
    window._snapshot = SimpleNamespace(candidates=[candidate],
                                       early_screening={"current_child": "child"})
    ref = dict(candidate_id="test", target="surface.vtk")
    request = loader.request_operation
    entered, release = threading.Event(), threading.Event()
    starts = []

    def enqueue(key, operation):
        def verify():
            starts.append(key)
            entered.set()
            assert release.wait(4)
            raise ValueError(f"Check {len(starts)} finished")

        return request(key, verify)

    monkeypatch.setattr(loader, "request_operation", enqueue)
    state = SimpleNamespace(window=window, loader=loader, starts=starts, release=release,
                            candidate=candidate, reference=ref, entered=entered)
    try:
        yield state
    finally:
        release.set()
        _wait(application, lambda: loader._active is None)


@pytest.mark.parametrize("kind", ["review", "common", "saved", "working", "inputs",
                                  "template", "early", "plan_b"])
def test_repeated_click_does_not_discard_ongoing_verification(inspection, application, kind):
    from PySide6.QtWidgets import QPushButton

    p = inspection
    window = p.window
    window._restoring_search = False
    click = {
        "review": lambda: Dialog._open_candidate(window, p.candidate),
        "common": lambda: Dialog._open_common_saved_fit(window, p.reference.copy()),
        "saved": lambda: Dialog._open_guided_saved_fit(window, p.reference.copy()),
        "working": lambda: Dialog._open_guided_saved_fit(
            window, p.reference.copy(), working_for="test"),
        "inputs": lambda: guided_diagnosis.inspect_inputs(window, p.reference.copy()),
        "template": lambda: guided_diagnosis.inspect_template(window, "test"),
        "early": lambda: Dialog._review_early_screen(window),
        "plan_b": lambda: Dialog._compare_plan_b(window),
    }[kind]
    button = QPushButton("Inspect", window)
    button.clicked.connect(click)
    button.click()
    assert p.entered.wait(2)
    for _ in range(20):
        button.click()
    assert p.loader._pending is None
    p.release.set()
    _wait(application, lambda: p.loader._active is None)
    assert len(p.starts) == 1 and window.status.text().endswith("Check 1 finished")
    # There is no cache of a past result. A retry after a failure must reverify.
    button.click()
    _wait(application, lambda: p.loader._active is None)
    assert len(p.starts) == 2 and window.status.text().endswith("Check 2 finished")


@pytest.mark.parametrize("change", ["reference", "mode", "selection", "restore", "hint",
                                    "binding", "view", "route", "cancel"])
def test_changed_request_replaces_previous_even_on_same_study(inspection, application, change):
    p = inspection
    ref = p.reference.copy()
    options = dict(working_for="test")
    Dialog._open_guided_saved_fit(p.window, ref, **options)
    assert p.entered.wait(2)
    if change == "reference":
        ref = dict(ref, candidate_id="other")
    elif change == "mode":
        options.clear()
    elif change == "selection":
        options["require_selected"] = True
    elif change == "restore":
        options["restore_partial"] = True
    elif change == "hint":
        options["view_hint"] = dict(camera=(0, 0, 1))
    elif change == "binding":
        options["expected_starting_choice"] = dict(identifier="test")
    elif change == "view":
        p.window._prepared_view = object()
    elif change == "route":
        p.window._pilot_route = object()
    else:
        p.loader.cancel()
    Dialog._open_guided_saved_fit(p.window, ref, **options)
    queued = p.loader._pending
    assert queued is not None
    for _ in range(3):
        Dialog._open_guided_saved_fit(p.window, ref.copy(), **options)
    assert p.loader._pending is queued
    p.release.set()
    _wait(application, lambda: p.loader._active is None)
    assert len(p.starts) == 2 and p.starts[-1][2] == ref
    assert p.window.status.text().endswith("Check 2 finished")


@pytest.mark.parametrize("changed", ["_prepared_view", "_view_loading", "_pilot_route",
                                     "_restoring_search"])
@pytest.mark.parametrize("fails", [True, False])
def test_stale_fit_cannot_open_an_editor_or_overwrite_new_guidance(
    setup, application, monkeypatch, changed, fails,
):
    from diffeoforge.desktop import guided_working_fit

    window, _, _, _, _ = setup
    loader = window._viewer_preparation
    request = loader.request_operation
    opened = []
    monkeypatch.setattr(guided_working_fit, "show", lambda *_args: opened.append(True))

    def prepare():
        if fails:
            raise ValueError("Stale result")
        return "old working fit"

    monkeypatch.setattr(loader, "request_operation", lambda key, fn: request(key, prepare))
    Dialog._open_guided_saved_fit(window, dict(candidate_id="test"), working_for="test")
    setattr(window, changed, True)
    window.status.setText("Current guidance")
    _wait(application, lambda: loader._active is None)
    assert not opened and window.status.text() == "Current guidance"


def test_stale_plan_b_comparison_never_opens_on_another_study(setup, monkeypatch):
    from diffeoforge.desktop import reference_calibration_dialog as controller

    window, _, _, _, _ = setup
    monkeypatch.setattr(controller, "CalibrationCandidateViewerDialog",
                        lambda *_a, **_kw: pytest.fail("Opened the previous study"))
    Dialog._candidate_prepared(window, ("compare-plan-b", window.study_directory / "previous"),
                               (window.study_directory / "old-fit", None, ()))
