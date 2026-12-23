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
from diffeoforge.pilot_multiscale_failure import EXECUTION_CANCELLED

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


@pytest.fixture
def prepared(action, monkeypatch):
    """A different correction action has been prepared, with no ledger reservations."""
    base = action.base
    root = base.study_directory
    study._append_event(root, "study_created", {"fixture": True})
    for row in action.marks:
        row.update(version=pilot_regions.EDIT_VERSION, source_sha256="b" * 64,
                   space="original_mesh_coordinates")
    previous = dict(directory=str(root), manifest_sha256=action.seed["manifest_sha256"])
    action.arguments["history"] = [dict(previous, outcome="adaptive_recover_start")]
    action.arguments["strategy"]["previous"] = previous
    child = adaptive.prepare(action.arguments)
    study._append_event(child.study_directory, "stage_prepared", {"stage_id": "attachment"})
    guided.record(child).update(origin=str(root), phase="refine")
    base.attachment_comparison.update(
        guided=dict(origin=str(root), phase="refine", target=TARGET, screen_trials_spent=2),
        methods={ID: "varifold"}, regional_objective=True)
    for snapshot in (base, child):
        snapshot.plan.pilot_subject_count = 1
        snapshot.plan.selected_pilot_subjects = (SimpleNamespace(filename=TARGET, sha256="b"*64),)
        snapshot.current_stage = SimpleNamespace(order=1, stage_id="attachment", candidates=(
            SimpleNamespace(candidate_id=ID, values=base.plan.effective_values),))
    base.region_edits = {}
    base.problem_regions = {}
    c = base.candidates[0]
    c.label = "Varifold"
    c.config_path = root / "study.json"
    c.run_directory = root / "runs" / "test"
    c.run_directory.mkdir(parents=True)
    for name in ("manifest", "result", "output-inventory"):
        (c.run_directory / (name + ".json")).write_text("{}")
    c.metrics = dict(completed=True, invalid_face_count=0, subject_reconstruction_count=1,
                     attachment_comparison=dict(subjects={TARGET: dict(regional_quality=dict(
                         numerical_selection_suitable=False, no_new_intersection_flags=False))}))

    def read(directory):
        row = action.states[Path(directory)]
        if row is base:
            row.visual_reviews = study._load_candidate_reviews(
                study._read_review_journal(root), "attachment", row.candidates)
        return row

    monkeypatch.setattr(study, "load_reference_calibration_study", read)
    monkeypatch.setattr(guided_feedback, "reference", lambda s, i, *args: adaptive._reference(s, i))
    study.record_reference_calibration_candidate_review(root, **review_payload(False))
    return child


def test_replacement_retains_unstarted_history_and_validates_every_link(prepared, action):
    root = prepared.study_directory
    before = adaptive._context(adaptive.marker(prepared.attachment_comparison))[1]
    link = dict(directory=str(root), manifest_sha256=completed.sha256_file(root / "study.json"))
    plan = dict(action.arguments, previous=prepared, spent=3,
                history=[*guided.record(prepared)["history"],
                         dict(link, outcome="adaptive_edit_prepared")],
                strategy=dict(action.arguments["strategy"], previous=link))
    child = adaptive.prepare(plan)
    study._append_event(child.study_directory, "stage_prepared", {"stage_id": "attachment"})
    guided.record(child).update(origin=str(action.base.study_directory), phase="refine")
    child.plan.pilot_subject_count = 1
    child.current_stage = prepared.current_stage
    assert completed.target(child)["trial_index"] == 2
    assert completed.load(child.study_directory, action.seed)[0] is action.base
    assert not action.launches and not before.spent and not before.held
    assert adaptive._context(adaptive.marker(prepared.attachment_comparison))[1].head == before.head
    prepared.candidates[0].attempts = 1
    with pytest.raises(ValueError, match="unused preparation"):
        completed.target(child)


@pytest.fixture
def cancelled_first(prepared, action):
    """Reserve and cancel the first fit. Its seed was rated Needs improvement."""
    class Cancelled(action.Runner):
        def run_current_stage(self, *, event_callback, candidate_ids):
            root = self.study_directory
            stage = dict(candidate_id=ID, stage_id="attachment", attempt=1,
                         run_directory="runs/pilot-attempt-01")
            study._append_event(root, "candidate_started", dict(
                stage, iteration_offset=0, qualification_only=False))
            study._append_event(root, "candidate_interrupted",
                                dict(stage, error=EXECUTION_CANCELLED))
            c = prepared.candidates[0]
            c.status, c.attempts = "interrupted", 1
            c.run_directory = root / stage["run_directory"]
            self.request_cancel()
            return prepared

    return adaptive.run(Cancelled(prepared.study_directory))


@pytest.mark.parametrize("edited", [False, True])
def test_cancelled_first_review_preserves_stop_and_advances_from_verified_seed(
        cancelled_first, action, monkeypatch, edited):
    from diffeoforge import pilot_form_progress

    child = cancelled_first
    root = child.study_directory
    mark = adaptive.marker(child.attachment_comparison)
    if edited:
        study._append_event(root, "guided_starting_fit_selected", dict(
            editing_candidate_id=ID, reference=action.seed))
    events = study._load_events(root)
    head = adaptive._context(mark)[1].head
    offer = completed.target(child)
    assert offer["initial_source"] and offer["approved"] is False
    assert offer["reference"] == action.seed and "intersection" in offer["warnings"][0]
    assert completed.load(root, action.seed)[0] is action.base
    with pytest.raises(ValueError, match="explicitly approve"):
        guided.next_action(root, "adaptive_use_completed", ID, goal=action.seed)
    completed.save(root, action.seed, review_payload())
    assert completed.target(child)["approved"] is True
    assert not study._read_review_journal(root)
    assert [r["approved"] for r in study._read_review_journal(
        action.base.study_directory)] == [False, True]

    def prepare(current, key, *, starting_fit):
        assert starting_fit and key == ID and current is child
        assert (root / LOCK).exists() and (root / "guided-transition-active.lock").exists()
        assert pilot_form_progress._reviewed_source(current, key, True)[0] is action.base
        return "next"

    monkeypatch.setattr(pilot_form_progress, "transition", prepare)
    assert guided.next_action(root, "adaptive_use_completed", ID, goal=action.seed) == "next"
    assert study._load_events(root) == events and not action.launches
    state = adaptive._context(mark)[1]
    assert state.head == head and state.held == mark["plan"]["iterations"] and not state.spent
    assert adaptive.finished_reference(child) == action.seed


@pytest.mark.parametrize("problem", [
    "running", "lock", "other_run", "other_choice", "attempt", "started_checks",
    "unconfirmed", "receipt", "held", "field", "successor", "pointer", "pending_checks",
])
def test_cancelled_first_requires_verified_stop_and_unchanged_source(
        cancelled_first, action, monkeypatch, problem):
    child = cancelled_first
    root = child.study_directory
    parent = action.base.study_directory
    ref = completed.target(child)["reference"]
    before = study._read_review_journal(parent)
    if problem == "running":
        child.candidates[0].status = "running"
    elif problem == "lock":
        (root / LOCK).mkdir()
    elif problem == "other_run":
        child.candidates[0].run_directory = root / "other"
    elif problem == "other_choice":
        study._append_event(root, "guided_starting_fit_selected", dict(
            editing_candidate_id=ID, reference=dict(ref, target="other.vtk")))
    elif problem == "attempt":
        child.candidates[0].attempts += 1
    elif problem in {"receipt", "field"}:
        key = "native_receipt_sha256" if problem == "receipt" else "field_sha256"
        altered = {**action.field(action.base, ID), key: "a" * 64}
        monkeypatch.setattr(native, "inspect_start", lambda *_: altered)
    elif problem == "successor":
        (root / "fit-search-latest.json").write_text("{}")
    elif problem == "pointer":
        (parent / "fit-search-latest.json").write_text("{}")
    elif problem == "pending_checks":
        monkeypatch.setattr(completed, "pending", lambda _: {ID: {}})
    else:
        load_events = study._load_events
        events = load_events(root)
        if problem == "started_checks":
            events[2]["qualification_only"] = True
        elif problem == "unconfirmed":
            events[3]["error"] = "Could not verify shutdown"
        elif problem == "held":
            events[4]["held_iterations"] = 0
        monkeypatch.setattr(study, "_load_events",
                            lambda p: events if p == root else load_events(p))
    with pytest.raises((ValueError, study.ReferenceCalibrationStudyError)):
        completed.save(root, ref, review_payload())
    assert study._read_review_journal(parent) == before and not action.launches


def test_return_before_run_requires_fresh_approval_and_never_reserves_work(
        prepared, action, monkeypatch):
    from diffeoforge import pilot_form_progress

    root = prepared.study_directory
    previous = action.base.study_directory
    mark = adaptive.marker(prepared.attachment_comparison)
    head = adaptive._context(mark)[1].head
    events = study._load_events(root)
    pointer = (previous / "fit-search-latest.json").read_bytes()
    offer = completed.target(prepared)
    assert offer["trial_index"] == 2 and offer["approved"] is False
    assert "intersection" in offer["warnings"][0]
    assert completed.load(root, action.seed)[0] is action.base
    with pytest.raises(ValueError, match="explicitly approve"):
        guided.next_action(root, "adaptive_use_completed", ID, goal=action.seed)
    with pytest.raises(ValueError, match="current batch"):
        guided.next_action(root, "adaptive_confirm", ID)
    completed.save(root, action.seed, review_payload())
    assert completed.target(prepared)["approved"] is True
    assert [r["approved"] for r in study._read_review_journal(previous)] == [False, True]
    assert not study._read_review_journal(root)

    def prepare(current, key, *, starting_fit):
        assert starting_fit and key == ID and current is prepared
        assert (root / LOCK).exists() and (root / "guided-transition-active.lock").exists()
        assert pilot_form_progress._reviewed_source(current, key, True)[0] is action.base
        return "next"

    monkeypatch.setattr(pilot_form_progress, "transition", prepare)
    assert guided.next_action(root, "adaptive_use_completed", ID, goal=action.seed) == "next"
    assert study._load_events(root) == events and not action.launches
    assert (previous / "fit-search-latest.json").read_bytes() == pointer
    assert adaptive._context(mark)[1].head == head
    assert not (root / LOCK).exists() and not (root / "guided-transition-active.lock").exists()


@pytest.mark.parametrize("change", ["started", "attempt", "reserved", "field", "other",
                                    "successor", "pointer", "busy", "target", "review"])
def test_pending_return_rechecks_the_exact_unstarted_correction(
        prepared, action, change, monkeypatch):
    root = prepared.study_directory
    ref = completed.target(prepared)["reference"]
    if change == "started":
        study._append_event(root, "candidate_started", {"candidate_id": ID})
    elif change == "attempt":
        prepared.candidates[0].attempts = 1
    elif change == "reserved":
        adaptive.authorize_launch(root, study._verify_manifest(root), ID)
    elif change == "field":
        altered = dict(action.field(action.base, ID), field_sha256="0" * 64)
        monkeypatch.setattr(native, "inspect_start", lambda *_: altered)
    elif change == "other":
        ref = dict(ref, candidate_id="another")
    elif change == "successor":
        (root / "fit-search-latest.json").write_text("{}")
    elif change == "pointer":
        (action.base.study_directory / "fit-search-latest.json").write_text("{}")
    elif change == "busy":
        (root / LOCK).mkdir()
    elif change == "target":
        guided.record(prepared)["target"] = "another.vtk"
    elif change == "review":
        completed.save(root, ref, review_payload())
        completed.save(root, ref, review_payload(False))
    before = study._read_review_journal(action.base.study_directory)
    if change != "review":
        with pytest.raises((ValueError, study.ReferenceCalibrationStudyError)):
            completed.save(root, ref, review_payload())
    with pytest.raises((ValueError, study.ReferenceCalibrationStudyError)):
        guided.next_action(root, "adaptive_use_completed", ID, goal=ref)
    assert study._read_review_journal(action.base.study_directory) == before
    assert not action.launches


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
