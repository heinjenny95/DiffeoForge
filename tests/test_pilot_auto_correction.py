"""An unmarked review may propose a protected search, never approve or run it."""

from copy import deepcopy

import pytest
from test_guided_pilot import run_batch
from test_interactive_pilot import geometry_receipt, initial
from test_pilot_region_feedback import patch, reject

from diffeoforge import guided_strategy as strategy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_auto_correction as auto
from diffeoforge import pilot_auto_regions as detector
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.pilot_adaptive_fit import digest

ARM = "guided-varifold"


def _rejected(tmp_path, monkeypatch, *, marked=False):
    first = run_batch(initial(tmp_path), monkeypatch)
    geometry_receipt(first, ARM, monkeypatch)
    unwanted = reject(reject(first, "guided-current"), ARM, marked=marked)
    monkeypatch.setattr(native, "ordinary_start", lambda *_a, **_kw: True)
    monkeypatch.setattr(study.ReferenceCalibrationStudyRunner, "run_current_stage",
                        lambda *_a, **_kw: pytest.fail("Preparation started a fit"))
    return guided.next_action(unwanted.study_directory, "adaptive_prefer", ARM)


def _offer(snapshot):
    return strategy.prepare_proposals(snapshot, strategy.state(snapshot))["automatic_correction"]


def test_rejected_unmarked_proposal_preserves_review_and_bindings(tmp_path, monkeypatch):
    s = _rejected(tmp_path, monkeypatch)
    journal = s.study_directory / study.STUDY_EVENTS
    before = journal.read_bytes()
    target = s.plan.selected_pilot_subjects[0]
    detected = [patch(target.sha256, version="surface-region-v2", purpose="problem")]
    calls = []

    def detect(*meshes, **opts):
        assert len(meshes) == 2 and opts["source_sha256"] == target.sha256
        calls.append(opts)
        return deepcopy(detected)

    monkeypatch.setattr(detector, "detect", detect)
    goal = _offer(s)
    assert goal["trigger"] == "needs_improvement" and goal["identifier"] == ARM
    assert not calls and journal.read_bytes() == before
    for changed in (dict(goal, visual_head="a"*64), dict(goal, review_head="c"*64),
                    dict(goal, trigger="method_preference"),
                    dict(goal, reference=dict(goal["reference"], target="different"))):
        with pytest.raises(ValueError, match="review or starting fit changed"):
            guided.next_action(s.study_directory, "adaptive_auto_correction", ARM, goal=changed)
    assert not calls
    captured = {}

    class Prepared(Exception):
        pass

    def capture(plan, **kwargs):
        captured.update(plan)
        assert kwargs["wall_seconds"] == 3600
        raise Prepared

    monkeypatch.setattr(adaptive, "prepare", capture)
    from diffeoforge import regional_material_frame

    monkeypatch.setattr(regional_material_frame, "warm_start_requires_residual",
                        lambda *_a, **_k: False)
    monkeypatch.setattr(adaptive, "has_bidirectional_baseline", lambda *_a, **_k: True)
    with pytest.raises(Prepared):
        guided.next_action(s.study_directory, "adaptive_auto_correction", ARM,
                           goal=dict(goal, wall_seconds=3600))
    assert len(calls) == 1 and calls[0]["tolerance"] == goal["reference"]["values"]["noise_std"]/4
    declaration = captured["strategy"]["automatic_regions"]
    assert declaration["marks_sha256"] == digest(captured["feedback"]["regions"])
    assert declaration["reconstruction_sha256"] == calls[0]["reconstruction_sha256"]
    assert captured["feedback"]["regions"] == detected
    assert captured["strategy"]["baseline"] == goal["reference"]
    assert captured["approved"] == [] and captured["goal"] == "regional"
    assert journal.read_bytes() == before and not s.problem_regions.get(ARM)


def test_no_local_evidence_does_not_schedule_previous_adjustment(tmp_path, monkeypatch):
    s = _rejected(tmp_path, monkeypatch)
    monkeypatch.setattr(detector, "detect", lambda *_a, **_kw: [])
    monkeypatch.setattr(adaptive, "prepare", lambda *_a, **_kw: pytest.fail("Unexpected plan"))
    with pytest.raises(auto.NoAutomaticRegions, match="No consistent"):
        guided.next_action(s.study_directory, "adaptive_auto_correction", ARM, goal=_offer(s))
    assert not (s.study_directory / "fit-search-latest.json").exists()


def test_explicit_marks_win_and_unavailable_exports_are_not_offered(tmp_path, monkeypatch):
    s = _rejected(tmp_path, monkeypatch, marked=True)
    assert not _offer(s)
    row = strategy.state(s)
    chosen = strategy._explicit_start(s, row)
    data = row["feedback"][ARM]
    data["problem_regions"] = {}
    assert auto.offer(s, row, chosen)
    for reason in ("alignment", "topology", "view", "gap", "position"):
        data["feedback"] = dict(symptom=reason)
        assert not auto.offer(s, row, chosen)
    data["feedback"] = None
    data["cleared_region_subjects"] = [guided.record(s)["target"]]
    assert not auto.offer(s, row, chosen)
    data["cleared_region_subjects"] = []
    monkeypatch.setattr(native, "ordinary_start", lambda *_a, **_kw: False)
    monkeypatch.setattr(native, "eligible_seed", lambda *_a, **_kw: False)
    assert not auto.offer(s, row, chosen)


@pytest.mark.parametrize("outcome", ["same", "worse", "unsure"])
def test_reviewed_successor_detects_on_the_retained_field(tmp_path, monkeypatch, outcome):
    from test_guided_feedback import attempted, decision

    from diffeoforge import guided_feedback

    base, trial = attempted(tmp_path, monkeypatch)
    monkeypatch.setattr(native, "ordinary_start", lambda *_a, **_kw: True)
    feedback = decision(base, trial, outcome)
    rated = guided_feedback.save_feedback(trial.study_directory, ARM, feedback)
    assert not _offer(rated)
    target = guided.record(rated)["target"]
    reviewed = study.record_reference_calibration_candidate_review(
        trial.study_directory, candidate_id=ARM, approved=False, reviewed_subjects=(target,),
        subject_decisions={target: "fail"}, display_scopes={target: "preview"})
    goal = _offer(reviewed)
    assert goal["reference"] == feedback["comparison"]
    assert goal["trigger"] == "needs_improvement" and goal["visual_head"]
    seen = []

    def surfaces(s, candidate, name, marks):
        seen.append((s.study_directory, candidate.candidate_id, name, marks))
        return None, None, "a"*64, "b"*64, {}

    from diffeoforge import pilot_recovery

    monkeypatch.setattr(pilot_recovery, "feedback_surfaces", surfaces)
    monkeypatch.setattr(detector, "detect", lambda *_a, **_kw: [])
    with pytest.raises(auto.NoAutomaticRegions):
        guided.next_action(reviewed.study_directory, "adaptive_auto_correction", ARM, goal=goal)
    assert seen == [(base.study_directory, ARM, target, [])]
