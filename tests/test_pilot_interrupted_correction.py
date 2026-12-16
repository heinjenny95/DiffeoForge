"""A saved selection after interruption prepares a separate action without fitting."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_pilot_adaptive_run import action as action

from diffeoforge import guided_feedback, pilot_recovery, pilot_regions
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_interrupted_correction as restart
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_guided_pilot as guided
from diffeoforge.pilot_execution_recovery import LOCK
from diffeoforge.pilot_multiscale_failure import EXECUTION_CANCELLED

ID = "guided-varifold"
TARGET = "target.vtk"


@pytest.fixture
def interrupted(action, monkeypatch, request):
    """Use a real reserved ledger and real journal, with a synthetic interrupted worker."""
    for row in action.marks:
        row.update(version=pilot_regions.EDIT_VERSION, source_sha256="b" * 64,
                   space="original_mesh_coordinates")
    automatic = getattr(request, "param", False)
    if automatic:
        action.arguments["strategy"]["automatic_regions"] = dict(
            version="automatic-surface-discrepancies-v1", trigger="needs_improvement",
            review_head="a" * 64, source_sha256="b" * 64, reconstruction_sha256="c" * 64,
            marks_sha256=policy.digest(action.marks))
        first = action.prepare_iterative(action.arguments)
    else:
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
    held = policy.load_ledger(adaptive.marker(stopped.attachment_comparison)["ledger"]).held
    assert held == (adaptive.ORDINARY_WARM_ITERATIONS if automatic else 100)
    monkeypatch.setattr(adaptive, "prepare", action.prepare_iterative)
    return stopped


def _save(stopped, seed, marks):
    decision = dict(reference=seed, inspected_subjects=[TARGET], display_scopes={TARGET: "preview"},
                    problem_regions={TARGET: marks} if marks else {})
    return guided.next_action(stopped.study_directory, "adaptive_working_start", ID, goal=decision)


@pytest.mark.parametrize("interrupted", [False, True], indirect=True, ids=["manual", "auto"])
@pytest.mark.parametrize("edited", [False, True])
def test_interrupted_save_prepare_reopens_new_action(action, interrupted, monkeypatch, edited):
    assert restart.preview(interrupted, ID) is None
    original = adaptive.marker(interrupted.attachment_comparison)
    declaration = deepcopy(guided.record(interrupted)["strategy"].get("automatic_regions"))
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
    assert state.contract["probe_profile"] == policy.WIDTH_PROBES
    assert state.contract["wall_seconds"] == seconds
    assert state.spent == state.held == 0 and state.remaining == 600
    assert context["seed_reference"] == action.seed
    assert context["feedback"]["regions"] == marks
    expected = None if edited else declaration
    assert context["strategy"].get("automatic_regions") == expected
    assert guided.record(prepared)["strategy"].get("automatic_regions") == expected
    assert guided.record(interrupted)["strategy"].get("automatic_regions") == declaration
    if edited:
        assert measured and state.baseline["red_errors"] == {"R0": 13.}
    assert not action.launches and not prepared.visual_reviews
    assert prepared.candidates[0].status == "pending" and prepared.candidates[0].attempts == 0
    assert policy.load_ledger(old_ledger).held == original["plan"]["iterations"]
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


@pytest.fixture
def warm(action, tmp_path, monkeypatch):
    """A cancelled legacy checkpoint, no ledger and no result to inspect."""
    root = tmp_path / "cancelled"
    root.mkdir()
    origin = str(action.base.study_directory)
    action.base.attachment_comparison["guided"] = dict(origin=origin)
    action.base.plan.pilot_subject_count = 1
    config = action.base.study_directory / "config.json"
    config.write_text(json.dumps(dict(project={}, optimization=dict(
        method="gradient_ascent", freeze_template=True, freeze_control_points=True,
        max_iterations=120))))
    action.base.candidates[0].config_path = config
    output = tmp_path / "ordinary"
    (output / "logs").mkdir(parents=True)
    (output / "manifest.json").write_text("{}")
    (output / "output-inventory.json").write_text("{}")
    (output / "result.json").write_text(json.dumps(dict(status="completed", return_code=0)))
    (output / "logs/deformetrica.log").write_text("Iteration: 120")
    action.base.candidates[0].run_directory = output
    action.marks[:] = [dict(action.marks[0], center=[i, 0, 0],
                            **({"reconstruction": {"index": i}} if i else {})) for i in range(3)]
    feedback = dict(action.arguments["feedback"], regions_cleared=False, baseline=[
        dict(region=deepcopy(mark), repeats=[dict(original_to_fit_p95=10., fit_to_original_p95=8.)])
        for mark in action.marks])
    recipe = dict(action.arguments["strategy"]["regional_recipe"], version="protected-local-v7",
                  phase="initial_warm", residual=False, protection_reference=action.seed,
                  review_checkpoint=dict(version="regional-review-checkpoint-v1",
                                         first_iterations=120, total_iterations=600))
    strategy = dict(action.arguments["strategy"], regional_recipe=recipe)
    info = dict(version=guided.ADAPTIVE_VERSION, origin=origin, phase="refine", goal="regional",
                target=TARGET, strategy=strategy, feedback=feedback, approved=[], history=[],
                screen_trials_spent=3)
    record = dict(guided=info, iterations=120, source_directory=origin,
                  source_manifest_sha256=action.seed["manifest_sha256"], methods={ID: "varifold"},
                  regional_objective={"version": 1}, refinement=dict(reference=action.seed))
    (root / study.STUDY_MANIFEST).write_text(json.dumps(dict(attachment_comparison=record)))
    stage = dict(candidate_id=ID, stage_id="attachment", attempt=1, run_directory="runs/01")
    study._append_event(root, "study_created", {"fixture": True})
    study._append_event(root, "candidate_started", dict(
        stage, iteration_offset=0, qualification_only=False))
    study._append_event(root, "candidate_interrupted", dict(stage, error=EXECUTION_CANCELLED))
    candidate = SimpleNamespace(candidate_id=ID, status="interrupted", attempts=1,
                                run_directory=root / stage["run_directory"])
    snapshot = SimpleNamespace(
        study_directory=root, attachment_comparison=record, candidates=[candidate],
        plan=SimpleNamespace(pilot_subject_count=1), visual_reviews={},
        current_stage=SimpleNamespace(order=1, stage_id="attachment"))
    action.states[root] = snapshot
    monkeypatch.setattr(adaptive, "prepare", action.prepare_iterative)
    return snapshot


def test_cancelled_initial_warm_prepares_new_search_from_saved_marks(action, warm, monkeypatch):
    root = warm.study_directory
    original = deepcopy(guided.record(warm))
    saved = study._load_events(root)
    manifest = (root / study.STUDY_MANIFEST).read_bytes()
    offer = restart.preview(warm, ID)
    assert offer["kind"] == "cancelled_initial_warm"
    assert offer["marks_sha256"] == policy.digest(action.marks)
    measured = []

    def capture(parent, identifier, target, *, regions):
        assert parent is action.base and identifier == ID and target == TARGET
        assert regions == action.marks
        measured.append(regions)
        refreshed = deepcopy(original["feedback"])
        refreshed["baseline"][0]["repeats"][0]["original_to_fit_p95"] = 13.
        return refreshed

    def inspect(parent, identifier, recipe):
        assert parent is action.base and native.ordinary_warm_recipe(recipe)
        return dict(action.field(parent, identifier), reviewed_ordinary_export=True)

    baseline = native.baseline_receipt
    monkeypatch.setattr(native, "baseline_receipt",
                        lambda *a, **kw: dict(baseline(*a, **kw), green_errors={}))
    monkeypatch.setattr(native, "inspect_start", inspect)
    monkeypatch.setattr(pilot_recovery, "capture", capture)
    prepared = guided.next_action(root, "adaptive_restart_interrupted", ID, goal=offer)
    mark = adaptive.marker(prepared.attachment_comparison)
    _, state, context = adaptive._context(mark)
    assert measured == [action.marks] and context["seed_reference"] == action.seed
    assert state.baseline["red_errors"] == {"R0": 13., "R1": 10., "R2": 10.}
    assert state.spent == state.held == 0 and state.remaining == 600
    assert mark["plan"]["iterations"] == 40
    assert "review_checkpoint" not in context["strategy"]["regional_recipe"]
    assert not action.launches and not prepared.visual_reviews
    assert guided.record(warm) == original
    assert (root / study.STUDY_MANIFEST).read_bytes() == manifest
    assert study._load_events(root)[:-1] == saved
    assert restart.preview(warm, ID) is None


@pytest.mark.parametrize("change", [
    "checks", "different_error", "lock", "other_attempt", "selection", "changed_marks",
    "not_ordinary", "wrong_seed", "malformed_ledger", "residual", "other_run", "nonregional",
])
def test_cancelled_initial_warm_rechecks_exact_attempt_and_seed(action, warm, change):
    root = warm.study_directory
    offer = restart.preview(warm, ID)
    assert offer["kind"] == "cancelled_initial_warm"
    info = guided.record(warm)
    strategy = info["strategy"]
    if change in {"checks", "different_error"}:
        stage = dict(candidate_id=ID, stage_id="attachment", attempt=1, run_directory="runs/01")
        study._append_event(root, "candidate_started", dict(
            stage, iteration_offset=0, qualification_only=False))
        stop = (dict(error=EXECUTION_CANCELLED, phase="qualification") if change == "checks"
                else dict(error="A worker went away."))
        study._append_event(root, "candidate_interrupted", dict(stage, **stop))
    elif change == "lock":
        (root / LOCK).mkdir()
    elif change == "other_attempt":
        warm.candidates[0].attempts += 1
    elif change == "other_run":
        warm.candidates[0].run_directory = root / "runs/02"
    elif change == "selection":
        study._append_event(root, "guided_starting_fit_selected", {"reference": action.seed})
    elif change == "changed_marks":
        info["feedback"]["regions"][0]["radius"] += 1
    elif change == "not_ordinary":
        action.base.attachment_comparison["regional_objective"] = {"version": 1}
    elif change == "wrong_seed":
        strategy["anchor"] = dict(action.seed, candidate_id="other")
    elif change == "malformed_ledger":
        strategy["adaptive_fit"] = None
    elif change == "residual":
        strategy["regional_recipe"]["residual"] = True
    elif change == "nonregional":
        info["goal"] = "global"
    with pytest.raises(ValueError):
        restart.plan(warm, ID, offer)
    assert not action.launches and not action.args_seen
    assert not (root / "fit-search-latest.json").exists()
