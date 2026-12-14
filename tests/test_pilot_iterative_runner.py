"""Use the real action journal and isolated runner seams. No native jobs."""

from pathlib import Path

import pytest
from test_pilot_adaptive_run import action as action

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_native as native
from diffeoforge import pilot_adaptive_run as runner
from diffeoforge import pilot_recovery, regional_joint_surface
from diffeoforge import reference_guided_pilot as guided


def _two_surfaces(action, monkeypatch, *, wall_seconds=None, stall=False, material=False):
    """A is near its target, B is protected and C still needs improvement."""
    action.marks.append(dict(action.marks[0], center=[8, 0, 0]))
    recipe = action.arguments["strategy"]["regional_recipe"]
    feedback = action.arguments["feedback"]
    measurements = [
        dict(region=action.marks[i], repeats=[
            dict(original_to_fit_p95=error, fit_to_original_p95=error)])
        for i, error in ((0, .75), (2, 10.))
    ]

    def capture(*args, regions, joint_surface):
        assert joint_surface and regions == action.marks
        return dict(feedback, joint_measurements=measurements)

    if material:
        for i in (0, 2):
            action.marks[i]["reconstruction"] = dict(material_index=i)
        feedback["baseline"] = measurements
        monkeypatch.setattr(
            pilot_recovery, "capture",
            lambda *a, **kwargs: pytest.fail("Changed a bound reconstruction measurement"),
        )
    else:
        recipe["joint_surface"] = regional_joint_surface.VERSION
        monkeypatch.setattr(pilot_recovery, "capture", capture)
    action.errors[:] = [9., 8., 7.5, 7., 6., 5.5, 5., 4.5, 4., 3.5, 3., 2.5, 2., 1.5, 1.]
    scalar = native.stage_receipt

    def measured(snapshot, identifier, contract):
        result = scalar(snapshot, identifier, contract)
        plan = runner.marker(snapshot.attachment_comparison)["plan"]
        error = result["red_errors"]["R0"]
        if stall and plan["purpose"] == "continue" and plan["round_index"] == 1:
            error = plan["seed"]["red_errors"]["R2"]
        return dict(result, red_errors=dict(R0=.75, R2=error))

    monkeypatch.setattr(native, "stage_receipt", measured)
    return action.prepare_iterative(action.arguments, wall_seconds=wall_seconds)


@pytest.mark.parametrize("material", [False, True])
def test_stalled_continuation_reopens_new_round_on_the_winning_weighted_field(
    action, monkeypatch, material
):
    first = _two_surfaces(action, monkeypatch, stall=True, material=material)
    events = []
    pending = []
    prepare = runner._next_child

    class ClosedBetweenRounds(Exception):
        pass

    def close_at_second_round(current, ledger, state, context, decision):
        child = prepare(current, ledger, state, context, decision)
        if decision["round_index"] == 2 and decision["purpose"] in policy.EXTRA_PROBES:
            pending.append(child)
            raise ClosedBetweenRounds
        return child

    with monkeypatch.context() as patch:
        patch.setattr(runner, "_next_child", close_at_second_round)
        with pytest.raises(ClosedBetweenRounds):
            runner.run(action.Runner(first.study_directory), events.append)
    proposed = runner.presentation(pending[0])
    assert proposed["iterative"] and proposed["round_index"] == 2 and proposed["strategy_note"]
    assert proposed["spent"] == sum(action.launches) and not proposed["held"]
    assert not proposed["closed"] and not proposed["retained_settings"]
    result = runner.run(action.Runner(pending[0].study_directory), events.append)
    state = policy.load_ledger(runner.marker(result.attachment_comparison)["ledger"])
    stages = state.stages
    if material:
        assert state.contract["evaluation_sha256"] == policy.digest(dict(
            version="adaptive-original-roi-p95-v1", directions="maximum",
            repeats="maximum", units="native_coordinates"))
        for args in action.args_seen:
            assert args["feedback"] == action.arguments["feedback"]
            assert not args["strategy"]["regional_recipe"].get("joint_surface")
    stall = next(s for s in stages if s["plan"]["purpose"] == "continue")
    second = [s for s in stages if s["plan"]["round_index"] == 2]
    reference = second[0]["plan"]["seed"]
    assert reference == stall["plan"]["seed"] and reference != stall["receipt"]
    assert reference["red_weights"] == {"R0": 1., "R2": 4.}
    assert second[0]["plan"]["purpose"] == "baseline_probe"
    assert second[0]["binding"]["red_weights"] == reference["red_weights"]
    for row in second:
        if row["plan"]["purpose"] in policy.EXTRA_PROBES:
            assert row["plan"]["seed"] == reference
            assert row["binding"]["prefix_sha256"] == reference["field_sha256"]
            snapshot = action.states[Path(row["binding"]["study_directory"])]
            basis = runner.marker(snapshot.attachment_comparison)["basis_source"]
            assert Path(basis["path"]).parent == Path(second[0]["binding"]["study_directory"])
    live = [e for e in events if e["event"] == "bounded_adaptive_progress"]
    assert len(live) == len(stages) == len(action.launches)
    for event, row in zip(live, stages, strict=True):
        assert event["round_index"] == row["plan"]["round_index"]
        assert event["red_weights"] == row["receipt"]["red_weights"]
        assert event["strategy_note"] == row["plan"]["reason"]
    assert state.spent == sum(action.launches) <= 600 and not state.held
    assert not result.visual_reviews


@pytest.mark.parametrize("material", [False, True])
def test_iterative_extension_preserves_exact_individual_weights_and_deadline_choice(
    action, monkeypatch, material
):
    first = _two_surfaces(action, monkeypatch, wall_seconds=3600, material=material)
    result = runner.run(action.Runner(first.study_directory))
    view = runner.presentation(result)
    assert view["spent"] == 600 and view["retained_settings"]
    assert view["red_weights"] == {"R0": 1., "R2": 4.}
    assert not view["strategy_note"] and view["extension"]["iterations"] == 300
    extra = guided.next_action(result.study_directory, "adaptive_extend_bounded",
                               "guided-varifold", goal=view["extension"])
    assert sum(action.launches) == 600
    child = runner.marker(extra.attachment_comparison)
    assert child["contract"]["wall_seconds"] == 3600 and child["contract"]["separate_weights"]
    assert child["contract"]["evaluation_sha256"] == runner.marker(
        result.attachment_comparison)["contract"]["evaluation_sha256"]
    assert child["plan"]["red_weights"] == view["red_weights"]
    final = runner.run(action.Runner(extra.study_directory))
    assert sum(action.launches) == 900 and action.launches[-1] == 300
    assert not runner.presentation(final)["extension"] and not final.visual_reviews


def test_iterative_cancel_keeps_earlier_recommendation_and_its_own_settings(action, monkeypatch):
    first = _two_surfaces(action, monkeypatch)
    session = action.Runner(first.study_directory)
    prepare = runner._next_child

    def cancel_after_preparation(current, ledger, state, context, decision):
        child = prepare(current, ledger, state, context, decision)
        if decision["purpose"] == "refine_probe":
            session.request_cancel()
        return child

    monkeypatch.setattr(runner, "_next_child", cancel_after_preparation)
    result = runner.run(session)
    view = runner.presentation(result)
    assert "cancel" in view["reason"].lower() and view["retained_settings"]
    assert view["spent"] == sum(action.launches) and view["held"] == 0
    assert view["red_weights"] == {"R0": 1., "R2": 2.}
    assert runner.marker(result.attachment_comparison)["plan"]["red_weights"]["R2"] == 4.
    assert view["recommendation"]["directory"] != str(result.study_directory)
    assert not result.visual_reviews


def test_only_independent_reconstruction_requests_enable_separate_material_terms():
    red = dict(purpose="problem", symptom="detail")
    material = dict(red, reconstruction=dict(material_index=0))
    fixed = dict(material, purpose="fixed")
    eligible = runner.supports_material_terms
    assert eligible({}, [red, fixed, material])
    assert not eligible({}, [red, fixed, red])
    assert not eligible({}, [material, fixed])
    for edit in (dict(symptom="gap"), dict(symptom="position"), dict(purpose="guide")):
        assert not eligible({}, [red, material, dict(red, **edit)])
    for change in (dict(guide_noise=.1), dict(previous_focus_regions=[red]),
                   dict(symptom="gap"), dict(joint_widths=[1., 1.]),
                   dict(joint_surface=regional_joint_surface.VERSION),
                   dict(protected_capture=True)):
        assert not eligible(change, [red, fixed, material])
