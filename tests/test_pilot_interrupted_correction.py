"""A saved selection after interruption prepares a separate action without fitting."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_pilot_adaptive_run import action as action

from diffeoforge import guided_feedback, pilot_recovery, pilot_regions
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided

ID = "guided-varifold"
TARGET = "target.vtk"


@pytest.fixture
def interrupted(action, monkeypatch):
    """Use a real reserved ledger and real journal, with a synthetic interrupted worker."""
    for row in action.marks:
        row.update(version=pilot_regions.EDIT_VERSION, source_sha256="b" * 64,
                   space="original_mesh_coordinates")
    first = adaptive.prepare(action.arguments)
    origin = str(action.base.study_directory)
    action.base.attachment_comparison["guided"] = dict(origin=origin)
    guided.record(first).update(phase="refine", origin=origin, approved=[])
    first.current_stage.stage_id = "attachment"
    first.plan.pilot_subject_count = 1
    manifest = study._verify_manifest

    def verified(root):
        return dict(manifest(root), inputs=dict(subjects=[dict(filename=TARGET, sha256="b" * 64)]))

    monkeypatch.setattr(study, "_verify_manifest", verified)
    monkeypatch.setattr(guided_feedback, "choices", lambda *_: [dict(reference=action.seed)])

    class Cancelled(action.Runner):
        def run_current_stage(self, *, event_callback, candidate_ids):
            assert candidate_ids == {ID}
            stage = dict(candidate_id=ID, stage_id="attachment", attempt=1,
                         run_directory="runs/pilot-attempt-01")
            study._append_event(self.study_directory, "candidate_started", dict(
                stage, iteration_offset=0, qualification_only=False))
            study._append_event(self.study_directory, "candidate_interrupted", dict(
                stage, error="Candidate execution was cancelled."))
            first.candidates[0].status = "interrupted"
            first.candidates[0].attempts = 1
            first.candidates[0].run_directory = self.study_directory / stage["run_directory"]
            self.request_cancel()
            return first

    stopped = adaptive.run(Cancelled(first.study_directory))
    assert adaptive.finished_reference(stopped) == action.seed
    assert policy.load_ledger(adaptive.marker(stopped.attachment_comparison)["ledger"]).held == 100
    monkeypatch.setattr(adaptive, "prepare", action.prepare_iterative)
    return stopped


def _save(stopped, seed, marks):
    decision = dict(reference=seed, inspected_subjects=[TARGET], display_scopes={TARGET: "preview"},
                    problem_regions={TARGET: marks} if marks else {})
    return guided.next_action(stopped.study_directory, "adaptive_working_start", ID, goal=decision)


@pytest.mark.parametrize("edited", [False, True])
def test_interrupted_save_prepare_reopens_new_action(action, interrupted, monkeypatch, edited):
    from diffeoforge import pilot_interrupted_correction as restart

    assert restart.preview(interrupted, ID) is None
    original = adaptive.marker(interrupted.attachment_comparison)
    old_root = interrupted.study_directory
    old_ledger = Path(original["ledger"])
    old_files = {path: path.read_bytes() for path in old_ledger.parent.rglob("*")
                 if path.is_file() and path.name != study.STUDY_EVENTS}
    _save(interrupted, action.seed, action.marks)
    marks = deepcopy(action.marks)
    if edited:
        marks[0]["radius"] = 1.25
    reopened = _save(interrupted, action.seed, marks)
    saved = study._load_events(old_root)
    assert [e["event"] for e in saved[-2:]] == ["guided_starting_fit_selected"] * 2
    offer = restart.preview(reopened, ID)
    assert offer and "blocked_reason" not in offer
    assert not (old_root / "fit-search-latest.json").exists()
    assert study._load_events(old_root) == saved
    measured = []

    def capture(parent, identifier, target, *, regions, **kwargs):
        assert parent is action.base and identifier == ID and target == TARGET
        assert regions == marks
        measured.append(regions)
        return dict(deepcopy(action.arguments["feedback"]), regions=regions,
                    baseline=[dict(region=regions[0], repeats=[
                        dict(original_to_fit_p95=13., fit_to_original_p95=11.)])])

    monkeypatch.setattr(pilot_recovery, "capture", capture)
    # The synthetic baseline receipt validates its inputs against this list.
    action.marks[:] = marks
    seconds = 3600 if edited else None
    prepared = guided.next_action(old_root, "adaptive_restart_interrupted", ID,
                                  goal=dict(offer, wall_seconds=seconds) if seconds else offer)
    mark = adaptive.marker(prepared.attachment_comparison)
    ledger, state, context = adaptive._context(mark)
    assert ledger != old_ledger and prepared.study_directory != old_root
    assert state.contract["probe_profile"] == policy.ITERATIVE_PROBES
    assert state.contract["wall_seconds"] == seconds
    assert state.spent == state.held == 0 and state.remaining == 600
    assert context["seed_reference"] == action.seed
    assert context["feedback"]["regions"] == marks
    if edited:
        assert measured and state.baseline["red_errors"] == {"R0": 13.}
    assert not action.launches and not prepared.visual_reviews
    assert prepared.candidates[0].status == "pending" and prepared.candidates[0].attempts == 0
    assert policy.load_ledger(old_ledger).held == 100
    assert all(path.read_bytes() == data for path, data in old_files.items())
    pointer = json.loads((old_root / "fit-search-latest.json").read_bytes())
    assert Path(pointer["directory"]) == prepared.study_directory
    journal = study._load_events(old_root)
    assert journal[:-1] == saved and journal[-1]["event"] == "guided_pilot_decision"
    assert not journal[-1]["optimizer_started"] and not journal[-1]["anatomical_approval_created"]
    with pytest.raises(ValueError):
        guided.next_action(old_root, "adaptive_restart_interrupted", ID, goal=offer)
    assert len(action.args_seen) == 2


@pytest.mark.parametrize("change", [
    "new_edit", "stale_offer", "wrong_id", "cleared", "only_fixed", "status", "binding", "attempt",
])
def test_stale_interrupted_selection_cannot_start_a_successor(
    action, interrupted, change, monkeypatch,
):
    from diffeoforge import pilot_interrupted_correction as restart

    saved = _save(interrupted, action.seed, action.marks)
    offer = restart.preview(saved, ID)
    assert offer and "blocked_reason" not in offer
    identifier = ID
    if change == "new_edit":
        changed = deepcopy(action.marks)
        changed[0]["radius"] *= 1.5
        _save(saved, action.seed, changed)
    elif change == "stale_offer":
        offer = dict(offer, unexpected="changed")
    elif change == "wrong_id":
        identifier = "guided-current"
    elif change == "status":
        saved.candidates[0].status = "completed"
    elif change == "attempt":
        saved.candidates[0].attempts += 1
    elif change == "binding":
        monkeypatch.setattr(adaptive, "_child_binding", lambda *_: {"wrong": "child"})
    else:
        _save(saved, action.seed, [] if change == "cleared" else [action.marks[1]])
        assert restart.preview(saved, ID)["blocked_reason"]
    with pytest.raises(ValueError):
        guided.next_action(saved.study_directory, "adaptive_restart_interrupted", identifier,
                           goal=offer)
    assert not (saved.study_directory / "fit-search-latest.json").exists()
    assert not action.launches and len(action.args_seen) == 1
