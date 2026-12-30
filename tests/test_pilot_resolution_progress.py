"""Time-resolution progress must describe the checked grids and only the checked fit."""

import math
from functools import partial

import pytest
from test_pilot_qualification import _complete_check
from test_resolution_adoption import _setup

from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_pilot_completion as completion
from diffeoforge import reference_pilot_qualification as qualification
from diffeoforge import reference_resolution_adoption as adoption
from diffeoforge.desktop.pilot_resolution_progress import resolution_labels, resolution_summary


def _receipt():
    return dict(
        valid_geometry=True,
        criteria=dict(completion.CRITERIA, integration_maximum=0.025),
        roundtrip={name: dict(rms=0, maximum=0) for name in ("left", "right")},
        integration={
            # Lexical sorting would place 129 first. Each worst value occurs in a different row.
            "129->257": {
                "left": dict(rms=0.001, p95=0.003, maximum=0.021),
                "right": dict(rms=0.003, p95=0.008, maximum=0.018),
            },
            "65->129": {
                "left": dict(rms=0.004, p95=0.006, maximum=0.009),
                "right": dict(rms=0.002, p95=0.005, maximum=0.01),
            },
        },
    )


def test_summary_uses_independent_maxima_over_both_grids_and_all_specimens():
    text = resolution_summary(dict(_receipt(), numerical_pass=False))
    assert "Time resolution passed" in text
    assert "65 → 129 → 257 time points" in text
    assert "each specimen’s bounding-box diagonal" in text
    assert "RMS 0.4% (limit 0.5%)" in text
    assert "P95 0.8% (limit 1%)" in text
    assert "Maximum 2.1% (limit 2.5%)" in text
    assert "left" not in text and "right" not in text


def test_inclusive_limit_is_tested_before_rounding_and_tiny_changes_are_not_zero():
    receipt = _receipt()
    row = receipt["integration"]["65->129"]["left"]
    row["rms"] = receipt["criteria"]["integration_rms"]
    assert "passed" in resolution_summary(receipt)
    row["rms"] = math.nextafter(row["rms"], 1)
    text = resolution_summary(receipt)
    assert "failed" in text and "RMS just over 0.5%" in text
    for pair in receipt["integration"].values():
        for values in pair.values():
            values["rms"] = 1.25e-8
    assert "RMS 1.25e-06%" in resolution_summary(receipt)


def test_missing_invalid_or_incomplete_evidence_never_shows_a_pass():
    receipt = _receipt()
    assert not resolution_summary(None)
    assert not resolution_summary({})
    assert "failed" in resolution_summary(dict(receipt, valid_geometry=False))
    receipt["roundtrip"]["right"]["maximum"] = 0.1
    assert "did not reproduce the saved fit" in resolution_summary(receipt)
    pair = receipt["integration"]["65->129"]
    pair["left"]["rms"] = float("nan")
    assert not resolution_summary(receipt)
    pair.pop("left")
    assert not resolution_summary(receipt)


def test_original_grid_each_step_and_tick_keep_the_actual_pair():
    events = []
    counts = [37, 73, 145]
    for n in counts:
        progress = qualification.resolution_progress(
            events.append, "continue-private", counts, n, 4
        )
        tick = dict(event="qualification_progress", phase="fixed_shooting", timepoints=n,
                    completed_subjects=2, total_subjects=4, elapsed_seconds=83.0)
        assert resolution_labels(tick) is None  # Generic surface-detail replay.
        progress(tick)
        assert "resolution_counts" not in tick
        assert events[-1]["candidate_id"] == "continue-private"
        activity, detail = resolution_labels(events[-1])
        assert "continue-private" not in activity + detail
        assert "final positions of mesh points" in detail
        assert "2 / 4 specimens written" in detail and "1.4 min this step" in detail
        assert "passed" not in detail
    assert len(events) == 6
    assert "37 time points" in resolution_labels(events[0])[0]
    assert "37 → 73" in resolution_labels(events[0])[1]
    assert "37 → 73 time points" in resolution_labels(events[2])[0]
    assert "73 → 145 time points" in resolution_labels(events[4])[0]
    assert "smaller time steps" in resolution_labels(events[5])[1]


def test_live_cached_and_adopted_results_match_one_verified_assessment(tmp_path, monkeypatch):
    events = []
    with monkeypatch.context() as patch:
        patch.setattr(completion, "run", partial(completion.run, event_callback=events.append))
        runner, checked, identifier, calls = _setup(tmp_path, monkeypatch, coarse_mismatch=True)
    assert [row["timepoints"] for row in events[:-1]] == calls
    assert all(row["resolution_counts"] == tuple(calls) for row in events[:-1])
    assert events[-1]["phase"] == "integration_measured"
    assert "failed" in resolution_labels(events[-1])[0]
    assert all(row["candidate_id"] == identifier for row in events)
    before = len(calls)
    completion.run(runner, candidate_id=identifier, event_callback=events.append)
    assert len(calls) == before
    assert events[-1]["phase"] == "integration_cached"
    assert events[-1]["resolution_receipt"] == events[-2]["resolution_receipt"]
    assert "No computation" in resolution_labels(events[-1])[1]
    assert "failed" in resolution_labels(events[-1])[1]
    adopted = adoption.run(runner, candidate_id=identifier, event_callback=events.append)
    assert len(calls) == before + 1
    assert events[-2]["timepoints"] == calls[-1]
    assert events[-2]["resolution_counts"] == tuple(calls[1:])
    assert events[-1]["candidate_id"] == adopted.candidates[-1].candidate_id != identifier
    assert "passed" in resolution_labels(events[-1])[0]
    assert "artifacts" not in events[-1]["resolution_receipt"]

    receipts = {}
    verify = completion.evidence
    verifications = []

    def observe(snapshot):
        verifications.append(snapshot)
        return verify(snapshot)

    monkeypatch.setattr(completion, "evidence", observe)
    study.assess_reference_calibration_snapshot(
        adopted, completion_preview=True, resolution_receipts=receipts,
    )
    assert verifications == [adopted]
    assert receipts[identifier] == events[-3]["resolution_receipt"]
    assert receipts[adopted.candidates[-1].candidate_id] == events[-1]["resolution_receipt"]
    assert checked.candidates == adopted.candidates[:-1]


@pytest.mark.parametrize("cancel", [None, 2])
def test_checkpoint_progress_never_reuses_previous_result_or_reports_cancel_as_pass(
    tmp_path, monkeypatch, cancel,
):
    events = []
    monkeypatch.setattr(
        qualification, "run", partial(qualification.run, event_callback=events.append)
    )
    _, checked, counts, _ = _complete_check(
        tmp_path, monkeypatch, stop="maximum_iterations", cancel_at=cancel,
    )
    grids = [row for row in events if "resolution_counts" in row]
    assert [row["timepoints"] for row in grids] == counts
    assert all(row["candidate_id"] == checked.candidates[-1].candidate_id for row in grids)
    results = [row for row in events if "resolution_receipt" in row]
    if cancel:
        assert not results
    else:
        assert len(results) == 1
        assert results[0]["candidate_id"] == checked.candidates[-1].candidate_id
        assert "passed" in resolution_labels(results[0])[0]
