"""Pilot checks must not look like another round of optimization."""

import pytest
from test_pilot_check_presentation import panel as _panel
from test_pilot_check_presentation import qualification_receiver as _qualification_receiver

panel = _panel
qualification_receiver = _qualification_receiver


def test_refinement_counts_persist_across_replay_and_clear_on_next_step(qualification_receiver):
    window = qualification_receiver
    send = window._worker.signals.event.emit
    activity = window._thread_pool.indicator.label
    window.status.hide()
    spatial = dict(refinement_pass=3, refinement_maximum=8)
    send(dict(event="qualification_phase", message="Checking surface detail · pass 3 of up to 8",
              qualification_elapsed_seconds=55, **spatial))
    assert not window.status.isHidden()
    assert "Fit complete" in activity.text()
    assert "Pass 3 (max 8)" in window.status.text()
    assert "55 s checking" in window.status.text()
    assert "pass 3" not in activity.text().lower()

    replay = dict(event="qualification_progress", phase="fixed_shooting", timepoints=577,
                  completed_subjects=0, total_subjects=1, elapsed_seconds=2)
    send(dict(**replay, qualification_elapsed_seconds=90, **spatial))
    assert "surface detail" in activity.text()
    assert "Pass 3 (max 8)" in window.status.text()
    assert "1.5 min checking" in window.status.text()
    assert "577 time points" in window.status.text()
    assert "0 / 1" not in window.status.text()
    assert "iteration" not in window.status.text().lower()

    send(dict(**replay, qualification_elapsed_seconds=120, check_step="Comparing the saved fit"))
    assert "Comparing the saved fit" in activity.text()
    assert "Pass" not in window.status.text()
    assert "2.0 min checking" in window.status.text()

    window._worker.runner._cancel_requested = True
    send(dict(**replay, qualification_elapsed_seconds=121, **spatial))
    assert "Cancellation requested" in activity.text()
    assert "Stopping the current surface check" in window.status.text()


def test_local_clock_is_not_presented_as_total(qualification_receiver):
    window = qualification_receiver
    window._worker.signals.event.emit(dict(
        event="qualification_progress", phase="fixed_shooting", timepoints=11,
        completed_subjects=2, total_subjects=4, elapsed_seconds=4,
        check_step="Checking time resolution",
    ))
    assert "Checking time resolution" in window._thread_pool.indicator.label.text()
    assert "4 s this step" in window.status.text()
    assert "2 / 4 specimens written" in window.status.text()


@pytest.mark.parametrize(("payload", "expected"), [
    (dict(event="qualification_phase", message="Checking the template."), "template"),
    (dict(event="qualification_progress", phase="optimizer_check", iterations=50), "50"),
    (dict(event="qualification_progress", phase="optimizer_continuation", iterations=300,
          initial_iteration=100, maximum_iterations=400), "+300"),
    (dict(event="qualification_progress", phase="integration_cached"), "No computation"),
])
def test_preflight_cache_and_optimizer_are_distinct(qualification_receiver, payload, expected):
    window = qualification_receiver
    window._worker.signals.event.emit(payload)
    activity = window._thread_pool.indicator.label.text()
    assert "Fit complete" not in activity + window.status.text()
    assert expected in window.status.text()
    assert activity and activity != window.status.text()
