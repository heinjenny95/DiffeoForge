"""Desktop first-stage review with real ledgers and synthetic native evidence."""

import json

import pytest
from test_adaptive_execution_profile import _seed
from test_adaptive_presentation import files
from test_pilot_adaptive_run import action as action

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import pilot_auto_correction as correction
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_qualification_resume as resume
from diffeoforge.reference_finite_accepted_guard import DECLARATION as GUARD
from diffeoforge.reference_varifold import LOCAL_PROFILE


def _desktop(action, first, token=None):
    runner = action.Runner(first.study_directory)
    runner.pause_after_first_adaptive_stage = True
    runner.adaptive_continuation = token
    return runner


def test_pause_survives_reopen_then_explicit_continue_uses_same_ledger(action):
    first = adaptive.prepare(action.arguments)
    prepared = adaptive.presentation(first)
    assert prepared["first_stage"] and not prepared["review_pause"]
    assert adaptive.run(_desktop(action, first)) is first
    before = files(first.study_directory.parent)
    view = adaptive.presentation(first)
    assert view["review_pause"] and view["first_stage"] and not view["closed"]
    assert view["next_stage"]["purpose"] == "baseline_probe"
    assert view["next_stage"]["iterations"] == 40
    assert view["spent"] == 100 and not view["held"] and not first.visual_reviews
    assert not adaptive._has_successor(first.study_directory)
    assert adaptive.run(_desktop(action, first)) is first
    assert files(first.study_directory.parent) == before
    assert action.launches == [100] and len(action.args_seen) == 1
    first.visual_reviews[first.candidates[0].candidate_id] = False
    review = adaptive.presentation(first)
    assert review["review_pause"]
    done = adaptive.run(_desktop(action, first, review["next_stage"]))
    assert action.launches == [100, 40, 40, 40, 100, 100, 100, 80]
    assert adaptive.presentation(done)["spent"] == 600
    assert not adaptive.presentation(done)["first_stage"]
    assert not adaptive.presentation(first)["review_pause"]
    with pytest.raises(ValueError, match="review has changed"):
        adaptive.run(_desktop(action, first, review["next_stage"]))
    assert sum(action.launches) == 600


@pytest.mark.parametrize("reason", ["approved", "expired", "new_review", "journal", "wrong_ledger"])
def test_stale_review_cannot_start_next_child(action, monkeypatch, reason):
    first = adaptive.prepare(action.arguments)
    adaptive.run(_desktop(action, first))
    view = adaptive.presentation(first)
    token = view["next_stage"].copy()
    if reason == "approved":
        first.visual_reviews[first.candidates[0].candidate_id] = True
        assert not adaptive.presentation(first)["review_pause"]
    elif reason == "expired":
        monkeypatch.setattr(policy.time, "time", lambda: view["deadline_unix"] + 1)
        assert not adaptive.presentation(first)["review_pause"]
    elif reason == "new_review":
        study._append_event(first.study_directory, "guided_fit_feedback", {"fixture": True})
        assert adaptive.presentation(first)["next_stage"] != token
    elif reason == "journal":
        monkeypatch.setattr(study, "_read_review_journal", lambda _: ({"event_hash": "1"*64},))
        assert adaptive.presentation(first)["next_stage"] != token
    else:
        token["ledger_head"] = "0" * 64
    with pytest.raises(ValueError, match="review has changed"):
        adaptive.run(_desktop(action, first, token))
    assert action.launches == [100] and len(action.args_seen) == 1


def test_terminal_first_stage_needs_no_continuation(action):
    action.errors[0] = 0.0001
    first = adaptive.prepare(action.arguments)
    adaptive.run(_desktop(action, first))
    view = adaptive.presentation(first)
    assert view["closed"] and not view["review_pause"] and view["next_stage"] is None
    assert action.launches == [100] and not first.visual_reviews


def test_stale_continue_cannot_dispatch_an_unrelated_ordinary_fit(action, monkeypatch):
    first = adaptive.prepare(action.arguments)
    adaptive.run(_desktop(action, first))
    runner = study.ReferenceCalibrationStudyRunner(first.study_directory)
    runner.pause_after_first_adaptive_stage = True
    runner.adaptive_continuation = adaptive.presentation(first)["next_stage"]
    monkeypatch.setattr(study, "_read_json", lambda *_: dict(
        source_config={"copy": first.candidates[0].config_path}, attachment_comparison={}))
    monkeypatch.setattr(study, "load_config", lambda path: json.loads(path.read_bytes()))
    with pytest.raises(ValueError, match="no longer matches the review"):
        runner.run_current_stage()
    assert action.launches == [100]


def test_first_stage_qualification_retry_pauses_without_refitting(action, monkeypatch):
    first = adaptive.prepare(action.arguments)
    runner = _desktop(action, first)
    launch = runner.run_current_stage
    candidate, = first.candidates
    seal = dict(version=resume.VERSION, optimizer_restart=False, anatomical_approval=False)
    monkeypatch.setattr(resume, "binding", lambda *_: dict(seal))

    def dispatch(*, event_callback, candidate_ids):
        checks = getattr(runner, "_recovered_checks_only", False)
        first.current_stage.stage_id = "one"
        common = dict(stage_id="one", candidate_id=candidate.candidate_id,
                      attempt=candidate.attempts + 1, run_directory="runs/native")
        started = dict(common, qualification_only=checks, iteration_offset=0)
        if checks:
            started.update(adaptive_checks_resume=runner._adaptive_checks_resume,
                           phase="qualification", completed_native_fit=dict(seal))
        study._append_event(first.study_directory, "candidate_started", started)
        if checks:
            candidate.status = "completed"
            candidate.attempts += 1
        else:
            launch(event_callback=event_callback, candidate_ids=candidate_ids)
            candidate.status = "failed"
            candidate.run_directory = first.study_directory / common["run_directory"]
        study._append_event(first.study_directory, "candidate_" + candidate.status,
                            dict(common, phase="qualification", completed_native_fit=dict(seal)))
        return first

    monkeypatch.setattr(runner, "run_current_stage", dispatch)
    adaptive.run(runner)
    held = adaptive.presentation(first)
    assert held["resume_checks"] and held["first_stage"] and not held["review_pause"]
    assert held["held"] == 100 and not held["spent"]
    adaptive.run(runner)
    view = adaptive.presentation(first)
    assert view["review_pause"] and not view["resume_checks"]
    assert view["spent"] == 100 and not view["held"] and action.launches == [100]
    assert not adaptive._has_successor(first.study_directory)


def test_local_automatic_profile_pauses_after_40_with_whole_surface_guards(action, monkeypatch):
    _seed(monkeypatch)
    action.marks.pop()
    feedback = action.arguments["feedback"]
    feedback["global_baseline"] = dict(repeats=[dict(p95=1.2, p99=2.), dict(p95=1., p99=2.2)])
    limits = native.global_tails(feedback["global_baseline"])
    for name in ("baseline_receipt", "stage_receipt"):
        original = getattr(native, name)

        def measured(*args, original=original, **kwargs):
            return dict(original(*args, **kwargs), green_errors={}, global_tails=limits)

        monkeypatch.setattr(native, name, measured)
    action.arguments["strategy"]["automatic_regions"] = dict(
        version=correction.VERSION, trigger="needs_improvement", local_residual=True,
        marks_sha256=policy.digest(action.marks))
    first = action.prepare_iterative(action.arguments)
    path = first.candidates[0].config_path
    config = json.loads(path.read_bytes())
    config["project"]["parameter_provenance"].update(
        execution_profile=LOCAL_PROFILE, finite_accepted_guard=GUARD, regional_fit={"test": True})
    config["runtime"].update(device="cuda", kernel_backend="keops")
    config["model"] = dict(attachment=dict(type="varifold"))
    config["optimization"]["method"] = "lbfgs"
    path.write_text(json.dumps(config))
    assert adaptive.run(_desktop(action, first)) is first
    view = adaptive.presentation(first)
    assert view["review_pause"] and view["spent"] == 40 and not view["held"]
    assert view["next_stage"]["purpose"] == "cp_probe"
    assert action.launches == [40] and not first.visual_reviews
