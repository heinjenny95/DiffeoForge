"""A stopped probe must not hide an earlier, fully checked adaptive result."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_pilot_adaptive_run import action as action

from diffeoforge import guided_feedback, pilot_regions
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_completed_review as completed
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.pilot_execution_recovery import LOCK

ID = "guided-varifold"
TARGET = "target.vtk"
_verify_reference = guided_feedback.verify_reference


@pytest.fixture
def stopped_after_completed(action, monkeypatch, request):
    """Run a synthetic warm stage with warnings, then interrupt the first probe."""
    status = getattr(request, "param", "interrupted")
    receipt = native.stage_receipt

    def warning(*args):
        return dict(receipt(*args), accepted=False,
                    quality_warnings=["no_new_intersection_flags", "spatial_resolution_sufficient"])

    monkeypatch.setattr(native, "stage_receipt", warning)
    for row in action.marks:
        row.update(version=pilot_regions.EDIT_VERSION, source_sha256="b" * 64,
                   space="original_mesh_coordinates")
    action.arguments["spent"] = 5
    first = adaptive.prepare(action.arguments)
    origin = str(action.base.study_directory)
    action.base.attachment_comparison["guided"] = dict(origin=origin)

    class Stopped(action.Runner):
        def run_current_stage(self, *, event_callback, candidate_ids):
            current = action.states[self.study_directory]
            guided.record(current).update(phase="refine", origin=origin, approved=[])
            current.attachment_comparison["regional_objective"] = True
            current.current_stage.stage_id = "attachment"
            current.current_stage.candidates = (
                SimpleNamespace(candidate_id=ID, values=current.plan.effective_values),)
            current.plan.pilot_subject_count = 1
            current.plan.selected_pilot_subjects = (
                SimpleNamespace(filename=TARGET, sha256="b" * 64),)
            stage = dict(candidate_id=ID, stage_id="attachment", attempt=1,
                         run_directory="runs/test")
            study._append_event(self.study_directory, "candidate_started", dict(
                stage, iteration_offset=0, qualification_only=False))
            c = current.candidates[0]
            c.label = "Varifold"
            c.run_directory = self.study_directory / stage["run_directory"]
            if current is first:
                c.run_directory.mkdir(parents=True)
                for name in ("manifest", "result", "output-inventory"):
                    (c.run_directory / (name + ".json")).write_text("{}")
                quality = dict(no_new_intersection_flags=False, spatial_resolution_sufficient=False,
                               numerical_selection_suitable=False)
                c.metrics = dict(completed=True, invalid_face_count=0,
                                 subject_reconstruction_count=1,
                                 attachment_comparison=dict(subjects={
                                     TARGET: dict(regional_quality=quality)}))
                study._append_event(self.study_directory, "candidate_completed", stage)
                return super().run_current_stage(event_callback=event_callback,
                                                 candidate_ids=candidate_ids)
            study._append_event(self.study_directory, "candidate_" + status, dict(
                stage, error="Candidate execution was stopped."))
            c.status = status
            c.attempts = 1
            self.request_cancel()
            return current

    stopped = adaptive.run(Stopped(first.study_directory))
    assert stopped is not first and adaptive.finished_reference(stopped) == action.seed
    # Restore the actual human-inspection gate and read the actual separate review
    # journal, while keeping the synthetic fixture's run and manifest identities.
    monkeypatch.setattr(guided_feedback, "verify_reference", _verify_reference)
    monkeypatch.setattr(guided_feedback, "reference", lambda s, i, *args: adaptive._reference(s, i))

    def read(directory):
        row = action.states[Path(directory)]
        if row is first:
            row.visual_reviews = study._load_candidate_reviews(
                study._read_review_journal(row.study_directory), "attachment", row.candidates)
        return row

    monkeypatch.setattr(study, "load_reference_calibration_study", read)
    return stopped


def review_payload(approved=True):
    return dict(candidate_id=ID, approved=approved, reviewed_subjects=(TARGET,),
                subject_decisions={TARGET: "pass" if approved else "fail"},
                display_scopes={TARGET: "preview"})


@pytest.mark.parametrize("stopped_after_completed", ["failed", "interrupted"], indirect=True)
@pytest.mark.parametrize("approved", [True, False])
def test_review_changes_only_the_completed_child_journal(action, stopped_after_completed, approved):
    stopped = stopped_after_completed
    root = stopped.study_directory
    offer = completed.target(stopped)
    ref = offer["reference"]
    assert offer["trial_index"] == 6 and offer["approved"] is None and len(offer["warnings"]) == 2
    parent, candidate = completed.load(root, ref)
    assert candidate.status == "completed" and not adaptive.trusted_reference(parent, ref)
    with pytest.raises(ValueError, match="inspection"):
        guided_feedback.verify_reference(ref)
    original = {p: p.read_bytes() for p in root.parent.rglob("*") if p.is_file()}
    returned = completed.save(root, ref, review_payload(approved))
    assert returned.study_directory == root and not returned.visual_reviews
    assert all(p.read_bytes() == old for p, old in original.items())
    assert not (root / "fit-search-latest.json").exists()
    assert completed.target(returned)["approved"] is approved
    assert not adaptive.trusted_reference(parent, ref)
    journal, = study._read_review_journal(parent.study_directory)
    assert journal["display_scopes"] == {TARGET: "preview"} and journal["approved"] is approved
    assert adaptive.finished_reference(returned) == action.seed
    assert action.launches == [100]
    if approved:
        selected = guided.next_action(root, "adaptive_select_start", ID, goal=ref)
        assert guided_feedback.selection(selected, ID) == ref
        assert not (root / "fit-search-latest.json").exists()


@pytest.mark.parametrize("problem", [
    "pointer", "latest", "active", "transition", "receipt", "reference", "display",
    "candidate", "approved_without_pass", "pending", "no_finish", "incomplete", "binding",
])
def test_stale_review_cannot_write(stopped_after_completed, monkeypatch, problem):
    stopped = stopped_after_completed
    root = stopped.study_directory
    ref = deepcopy(completed.target(stopped)["reference"])
    parent = Path(ref["directory"])
    review = review_payload()
    if problem == "pointer":
        (parent / "fit-search-latest.json").write_text("{}")
    elif problem == "latest":
        (root / "fit-search-latest.json").write_text("{}")
    elif problem == "active":
        (root / LOCK).mkdir()
    elif problem == "transition":
        (root / "guided-transition-active.lock").mkdir()
    elif problem == "receipt":
        original = native.stage_receipt
        monkeypatch.setattr(native, "stage_receipt", lambda *a: dict(original(*a), evaluations=97))
    elif problem == "reference":
        ref["target"] = "other.vtk"
    elif problem == "display":
        review.pop("display_scopes")
    elif problem == "candidate":
        review["candidate_id"] = "different"
    elif problem == "approved_without_pass":
        review["subject_decisions"][TARGET] = "uncertain"
    elif problem == "pending":
        monkeypatch.setattr(completed, "pending", lambda s: {ID: {}})
    elif problem == "no_finish":
        monkeypatch.setattr(adaptive, "_current_finish", lambda events: None)
    elif problem == "incomplete":
        study.load_reference_calibration_study(parent).candidates[0].status = "interrupted"
    elif problem == "binding":
        stopped.plan.effective_values["deformation_kernel_width"] = 0.1
    with pytest.raises((ValueError, study.ReferenceCalibrationStudyError)):
        completed.save(root, ref, review)
    assert not study._read_review_journal(root) and not study._read_review_journal(parent)
    assert (root / LOCK).exists() is (problem == "active")
    assert (root / "guided-transition-active.lock").exists() is (problem == "transition")


@pytest.mark.parametrize("decision", [
    "approved", "rejected", "unseen", "stale", "wrong_id", "newer", "revised",
])
def test_advance_requires_a_freshly_verified_explicit_approval(
        action, stopped_after_completed, monkeypatch, decision):
    from diffeoforge import pilot_form_progress

    stopped = stopped_after_completed
    root = stopped.study_directory
    ref = completed.target(stopped)["reference"]
    if decision != "unseen":
        completed.save(root, ref, review_payload(approved=decision != "rejected"))
    if decision == "revised":
        completed.save(root, ref, review_payload(approved=False))
    if decision == "newer":
        (root / "fit-search-latest.json").write_text("{}")
    expected = dict(ref, manifest_sha256="b" * 64) if decision == "stale" else ref
    identifier = "another" if decision == "wrong_id" else ID
    before = study._load_events(root)
    calls = []

    def prepare(current, key, *, starting_fit):
        assert current.study_directory == root and starting_fit and key == ID
        parent, candidate_id = pilot_form_progress._reviewed_source(current, key, starting_fit)
        assert parent.study_directory == Path(ref["directory"]) and candidate_id == ID
        assert parent.visual_reviews[ID] is True
        calls.append(key)
        return "prepared"

    monkeypatch.setattr(pilot_form_progress, "transition", prepare)
    if decision == "approved":
        assert guided.next_action(root, "adaptive_use_completed", ID, goal=ref) == "prepared"
        assert calls == [ID]
        assert guided_feedback.selection(stopped, ID) == ref
    else:
        with pytest.raises(ValueError):
            guided.next_action(root, "adaptive_use_completed", identifier, goal=expected)
        assert calls == [] and study._load_events(root) == before
    assert action.launches == [100] and not (root / "guided-transition-active.lock").exists()
