"""A candidate can change surface settings without reopening the same grid transfer."""

import pytest
from test_guided_pilot import run_batch
from test_pilot_common_candidate import compared
from test_pilot_common_projection import Controller, source_project, synthetic_evidence
from test_pilot_region_feedback import reject

from diffeoforge import (
    anatomy_retention,
    guided_feedback,
    guided_strategy,
    ordinary_field_quality,
    pilot_common_diagnosis,
    pilot_common_model,
    pilot_form_progress,
)
from diffeoforge import pilot_common_projection as transfer
from diffeoforge import reference_guided_pilot as guided


def test_rejected_refinement_stays_bounded_after_negative_transfer(tmp_path, monkeypatch):
    local, origin = source_project(tmp_path, monkeypatch)
    identifier = "guided-varifold"
    accepted = guided_feedback.reference(local, identifier)
    target = accepted["target"]
    ledger = pilot_form_progress.marker(origin)

    def plateau(*args):
        return dict(gap=True, whole_gap=False, trend="plateau", warnings=[],
                    accepted=accepted, current_controls=201, accepted_controls=201,
                    local_losses=[dict(region="mark:0:original_to_fit_p95")], marked_progress=False)

    monkeypatch.setattr(pilot_common_diagnosis, "diagnose", plateau)
    monkeypatch.setattr(transfer, "_evidence", synthetic_evidence)
    monkeypatch.setattr(transfer, "_check_numerics", lambda *args: dict(passed=True))
    monkeypatch.setattr(ordinary_field_quality, "qualify",
                        lambda *args, **kwargs: dict(numerical_selection_suitable=True))
    monkeypatch.setattr(anatomy_retention, "compare_approved_endpoint",
                        lambda *args, **kwargs: dict(status="regression", rows=[]))

    def choice(snapshot):
        return guided_strategy.state(snapshot)["common_recovery"]

    def contrast(snapshot):
        prepared = guided.next_action(snapshot.study_directory, "adaptive_common_continue",
                                      identifier)
        assert prepared.attachment_comparison["controls"]["sha256"] == (
            origin.attachment_comparison["controls"]["sha256"])
        return compared(reject(run_batch(prepared, monkeypatch, capped=True), identifier), "same")

    initial = choice(origin)
    assert initial["mode"] == "project_approved"
    path = transfer.default_directory(origin, initial)
    transfer.prepare(origin, initial, path)
    transfer.ProjectionRunner(path, controller_factory=Controller).run_projection()
    assert not transfer.status(path)["can_fit_original"]
    assert choice(origin)["kind"] == "detail"

    candidate = contrast(origin)
    assert choice(candidate)["kind"] == "weight"
    offer = transfer.offer(candidate)
    assert offer["basis_reference"] != initial["basis_reference"]
    assert not transfer.default_directory(candidate, offer).exists()
    with monkeypatch.context() as edited:
        edited.setattr(guided_feedback, "region_state",
                       lambda *args, **kwargs: ([dict(name="Changed area")], False))
        revised = pilot_common_model.preview(candidate, {}, target, value=ledger)
        assert revised["mode"] == "project_approved"
        assert revised["approved_regions_sha256"] != initial["approved_regions_sha256"]

    last = contrast(candidate)
    result = choice(last)
    assert result["mode"] == "stalled" and result["bounded_exhausted"]
    assert pilot_form_progress.marker(last) == ledger and last.visual_reviews[identifier] is False
    # An existing preparation remains reachable, even in a legacy same-grid successor.
    saved = transfer.offer(last)
    existing = transfer.default_directory(last, saved)
    transfer.prepare(last, saved, existing)
    assert choice(last) == saved
    assert transfer.status(existing)["projection"] == "pending"


@pytest.mark.parametrize("stage", ["first", "different_target", "pending", "interrupted",
                                   "changed", "rejected"])
def test_guard_requires_a_bound_completed_transfer(tmp_path, monkeypatch, stage):
    origin = dict(target="original")
    info = dict(target="other" if stage == "different_target" else "original",
                strategy=dict(common_candidate_step=dict(capacity_origin=origin)))
    current = dict(target="original", approved_reference={"id": 1}, approved_regions_sha256="hash")
    prior = dict(current, basis_reference=origin)
    monkeypatch.setattr(guided, "record", lambda _: info)
    monkeypatch.setattr(guided_feedback, "verify_reference", lambda _: object())
    monkeypatch.setattr(transfer, "offer", lambda *a, **k: prior)
    path = tmp_path / "absent" if stage == "first" else tmp_path
    monkeypatch.setattr(transfer, "default_directory", lambda *a: path)
    monkeypatch.setattr(transfer, "contract",
                        lambda _: dict(choice={} if stage == "changed" else prior))
    monkeypatch.setattr(transfer, "status", lambda _: dict(
        projection="interrupted" if stage == "interrupted" else "completed",
        original="pending" if stage == "pending" else "completed", can_fit_original=True))
    if stage == "changed":
        with pytest.raises(ValueError, match="different candidate"):
            pilot_common_model._candidate_already_transferred(None, current, {})
    else:
        assert pilot_common_model._candidate_already_transferred(None, current, {}) == (
            stage == "rejected")
