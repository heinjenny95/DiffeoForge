"""Corrections use synthetic native receipts and real bounded journals."""

import pytest
from test_pilot_adaptive_run import action as action

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import pilot_correction_history as history
from diffeoforge.mesh import sha256_file


def _run(action, first):
    return runner.run(action.Runner(first.study_directory))


def _again(action, last):
    root = last.study_directory
    info = last.attachment_comparison["guided"]
    link = dict(directory=str(root), manifest_sha256=sha256_file(root / "study.json"))
    args = dict(action.arguments, previous=last, history=[*info["history"], link],
                spent=info["screen_trials_spent"],
                strategy=dict(action.arguments["strategy"], previous=link))
    return action.prepare_iterative(args)


def test_plateau_replays_across_actions_once(action):
    action.errors[:] = [10.] * 30
    first = action.prepare_iterative(action.arguments)
    assert history.summary(action.base) is None
    assert history.summary(first)["status"] == "pending"
    last = _run(action, first)
    info = history.summary(last)
    assert info["plateau"]
    assert info["areas"][0].startswith("A · retained P95")
    assert not info["repeated"]
    new = _again(action, last)
    preview = history.summary(new)
    assert preview["projected_repeat"]
    assert preview["starting_fit"] == runner.finished_reference(last)
    assert not preview["repeated"]
    other = _run(action, new)
    after = history.summary(other)
    assert after["actions"] == 2 and after["repeated"] > 0
    assert after["plateau"]
    marker = runner.marker(other.attachment_comparison)
    _, state, _ = runner._context(marker)
    assert after["repeated"] == len(history._flat_settings(state))
    assert history.summary(other) == after
    assert not other.visual_reviews
    (last.study_directory / "study.json").write_text("{}")
    isolated = history.summary(other)
    assert isolated["actions"] == 1 and isolated["plateau"]
    assert isolated["repeated"] == 0


@pytest.mark.parametrize("change", ["marks", "recipe"])
def test_changed_question_never_predicts_a_repeat(action, change):
    action.errors[:] = [10.] * 30
    last = _run(action, action.prepare_iterative(action.arguments))
    if change == "marks":
        action.marks[0]["radius"] = 3.0
    else:
        action.arguments["strategy"]["regional_recipe"]["focus_noise"] = .333
    new = _again(action, last)
    preview = history.summary(new)
    assert preview["status"] == "pending" and preview["actions"] == 1
    assert not preview["projected_repeat"] and not preview["repeated"]


@pytest.mark.parametrize("mode", ["held", "cancel", "checks"])
def test_missing_evidence_is_never_a_plateau(action, monkeypatch, mode):
    first = action.prepare_iterative(action.arguments)
    session = action.Runner(first.study_directory)

    def failed(**kwargs):
        first.candidates[0].status = "failed"
        first.candidates[0].attempts = 1
        return first

    if mode == "cancel":
        session.request_cancel()
    else:
        monkeypatch.setattr(session, "run_current_stage", failed)
        if mode == "checks":
            monkeypatch.setattr(runner, "_can_resume_checks", lambda *a: True)
    last = runner.run(session)
    result = history.summary(last)
    assert result["status"] == dict(held="technical_failure", cancel="interrupted",
                                    checks="checks_pending")[mode]
    assert not any(result[k] for k in ("exhausted", "plateau", "repeated", "areas"))
    assert not action.launches


@pytest.mark.parametrize("profile, error, step, expected, spent", [
    (policy.RESPONSE_PROBES, .8, 0, "target_met", 100),
    (policy.ITERATIVE_PROBES, 9., .1, "exhausted", 600),
    (policy.RESPONSE_PROBES, 9., .1, "progress", 580),
    (policy.RESPONSE_PROBES, 9., .3, "exhausted", 600),
])
def test_retained_distances_are_read_only(action, profile, error, step, expected, spent):
    action.errors[:] = [error - step * i for i in range(24)]
    last = _run(action, action.prepare_iterative(action.arguments, probe_profile=profile))
    root = action.base.study_directory.parent
    files = [p for p in root.rglob("*") if p.is_file()]
    before = {p: sha256_file(p) for p in files}
    result = history.summary(last)
    assert result["status"] == expected
    _, state, _, finish, _ = history._read_action(last.study_directory)
    assert state.spent == spent == sum(action.launches)
    assert state.remaining == 600 - spent
    assert result["exhausted"] is (spent == 600)
    assert finish["reason"] == policy.next_decision(state)["reason"]
    if expected == "progress":
        # A slow continuation left too little for a matched pair of new tests.
        assert finish["reason"].startswith("Too few iterations remain for a matched comparison")
    elif expected == "exhausted":
        assert finish["reason"] == policy.BUDGET_EXHAUSTED
    assert "controls" in result["areas"][0]
    assert before == {p: sha256_file(p) for p in root.rglob("*") if p.is_file()}
    assert not last.visual_reviews
    (last.study_directory.parent / "action.json").write_text("{}")
    assert history.summary(last)["status"] == "unverified"


def test_protection_failure_is_a_tradeoff(action, monkeypatch):
    from diffeoforge import pilot_adaptive_native as native

    original = native.stage_receipt

    def rejected(*args):
        return dict(original(*args), green_errors={"G1": 10.})

    monkeypatch.setattr(native, "stage_receipt", rejected)
    last = _run(action, runner.prepare(action.arguments))
    result = history.summary(last)
    assert result["status"] == "tradeoff"
    assert "exceeded protection limits" in result["areas"][0]
    assert not result["plateau"] and not result["repeated"]
