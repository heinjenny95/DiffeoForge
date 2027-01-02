"""Joint choices must not change the settings of any earlier optimization."""

import pytest
import yaml
from test_runs import write_run_config

from diffeoforge.config import ConfigurationError, load_config, validate_schema
from diffeoforge.reference_atlas_stop import (
    DEFORMETRICA_CONVERGENCE,
    GRADIENT_CONVERGENCE,
    ITERATION_TARGET,
    MORPHOSPACE_STABILITY,
    MORPHOSPACE_STABILITY_UNLIMITED,
    OPTIMIZER_CONVERGENCE,
    UNLIMITED_CHOICES,
    atlas_iteration_limit,
    atlas_stop_choice,
    base_mode,
    choose_atlas_stop,
    independent,
    independent_policy,
    stop_policy,
    validate_atlas_stop,
    validate_independent_policy,
)


def _production(tmp_path):
    source = write_run_config(tmp_path)
    config = load_config(source)
    config["runtime"].update(production_profile="surface-f64-v1", precision="float64")
    config["optimization"]["convergence_tolerance"] = 3e-5
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    return source


def test_implicit_cli_plan_and_api_leave_general_budget_and_input_untouched(tmp_path):
    from diffeoforge.cli import main
    from diffeoforge.reference_atlas_stop import atlas_iteration_limit
    from diffeoforge.reference_preparation_plan import plan_reference_preparation
    from diffeoforge.runs import verify_prepared_run

    path = _production(tmp_path)
    original = path.read_bytes()
    config = load_config(path)
    plan = plan_reference_preparation(path, run_id="implicit")
    assert "atlas_stop" not in config["project"]
    assert main(["prepare", str(path), "--run-id", "implicit"]) == 0
    effective = verify_prepared_run(plan["run"]["destination"])["effective_config"]
    assert plan["effective_config"] == effective
    assert effective["project"]["atlas_stop"] == {
        "version": 3, "monitor": True, "mode": "morphospace_stability",
        "check_interval": 25, "window_iterations": 200, "long_window_iterations": 400,
        "cohort_threshold_percent": 1.0, "specimen_threshold_percent": 2.0,
        "unlimited_iterations": True,
    }
    assert atlas_iteration_limit(effective) is None
    # New joint runs pin the loss screen in the prepared copy.
    # Every user-supplied optimizer value must still match the source.
    assert "line_search_profile" not in config["optimization"]
    assert effective["optimization"] == {
        **config["optimization"], "line_search_profile": "loss-screened-proposals-v1",
    }
    assert path.read_bytes() == original


@pytest.mark.parametrize("policy", [
    independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=True),
    independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=False),
    independent_policy(DEFORMETRICA_CONVERGENCE, tolerance=1e-4),
    independent_policy(DEFORMETRICA_CONVERGENCE, unlimited_iterations=True),
    independent_policy(DEFORMETRICA_CONVERGENCE, tolerance=1e-6),
    independent_policy(GRADIENT_CONVERGENCE),
    independent_policy(GRADIENT_CONVERGENCE, tolerance=8e-7, unlimited_iterations=True),
    independent_policy(GRADIENT_CONVERGENCE, tolerance=8e-7),
    independent_policy(ITERATION_TARGET, monitor=False),
    stop_policy(OPTIMIZER_CONVERGENCE),
])
def test_preparation_preserves_recorded_policy_and_source(tmp_path, policy):
    from diffeoforge.runs import prepare_run, verify_prepared_run

    source = _production(tmp_path)
    config = load_config(source)
    config["project"]["atlas_stop"] = policy
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    saved = source.read_bytes()
    run = prepare_run(source, run_id="preserved")
    assert verify_prepared_run(run)["effective_config"]["project"]["atlas_stop"] == policy
    assert source.read_bytes() == saved
    if independent(policy):
        assert choose_atlas_stop(source, policy["mode"]) == source
        assert choose_atlas_stop(
            source, policy["mode"], tolerance=policy.get("tolerance"),
            unlimited_iterations=policy.get("unlimited_iterations", False),
        ) == source


@pytest.mark.parametrize("mode,tolerance", [
    (DEFORMETRICA_CONVERGENCE, 1e-4),
    (DEFORMETRICA_CONVERGENCE, 1e-6),
    (GRADIENT_CONVERGENCE, 7e-7),
])
def test_linked_caps_keep_the_rule_tolerance_and_individual_budget(tmp_path, mode, tolerance):
    from diffeoforge.reference_production import fingerprint, implementation

    source = _production(tmp_path)
    original = load_config(source)["optimization"]
    bounded = choose_atlas_stop(source, mode, tolerance=tolerance)
    before = load_config(bounded)
    assert atlas_iteration_limit(before) == original["max_iterations"]
    assert atlas_stop_choice(before) == mode
    unlimited = choose_atlas_stop(bounded, mode, unlimited_iterations=True)
    after = load_config(unlimited)
    assert atlas_iteration_limit(after) is None
    assert atlas_stop_choice(after) == UNLIMITED_CHOICES[mode]
    assert base_mode(atlas_stop_choice(after)) == mode
    assert after["project"]["atlas_stop"] == {
        **before["project"]["atlas_stop"], "unlimited_iterations": True,
    }
    assert after["optimization"] == before["optimization"] == original
    assert implementation(before) == implementation(after)
    assert fingerprint(before) != fingerprint(after)
    assert choose_atlas_stop(unlimited, mode) == unlimited
    assert choose_atlas_stop(unlimited, mode, unlimited_iterations=False) == bounded
    target = choose_atlas_stop(source, ITERATION_TARGET)
    assert choose_atlas_stop(unlimited, ITERATION_TARGET) == target


def test_fixed_target_requires_a_limit_even_on_direct_policy_input(tmp_path):
    with pytest.raises(ConfigurationError):
        independent_policy(ITERATION_TARGET, unlimited_iterations=True)
    config = load_config(_production(tmp_path))
    config["project"]["atlas_stop"] = dict(
        independent_policy(ITERATION_TARGET), unlimited_iterations=True,
    )
    with pytest.raises(ConfigurationError):
        validate_schema(config)
    with pytest.raises(ConfigurationError):
        validate_atlas_stop(config)
    with pytest.raises(ConfigurationError):
        atlas_iteration_limit(config)


@pytest.mark.parametrize("source", [DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE])
@pytest.mark.parametrize("mode", [
    DEFORMETRICA_CONVERGENCE, GRADIENT_CONVERGENCE, MORPHOSPACE_STABILITY, ITERATION_TARGET,
])
def test_unlimited_checkpoint_can_change_rules_and_reintroduce_a_cap(
    tmp_path, monkeypatch, source, mode,
):
    import json
    from importlib.resources import files

    import jsonschema

    from diffeoforge import reference_quality_continuation as continuation
    from diffeoforge.reference_atlas_stop import policy_choice

    config = load_config(_production(tmp_path))
    config["project"]["atlas_stop"] = independent_policy(source, unlimited_iterations=True)
    manifest = {"effective_config": config}
    monkeypatch.setattr(continuation, "completed_atlas_checkpoint",
                        lambda *a, **k: (476, "native_tolerance", "a" * 64))
    policy = independent_policy(mode, unlimited_iterations=mode != ITERATION_TARGET)
    limit = 500 if mode == ITERATION_TARGET else None
    plan = continuation.quality_continuation_plan(
        tmp_path, manifest, None, "b" * 64, policy_choice(policy),
        joint_policy=policy, iteration_limit=limit,
    )
    assert plan.source_maximum_iterations is None
    assert plan.maximum_iterations == limit
    assert plan.source_mode == source
    assert plan.resume_options() == {"iteration_limit": limit, "joint_policy": policy}
    assert continuation.QualityContinuation(**plan.record()) == plan
    mismatch = dict(plan.record(), additional_iterations=None if limit else 1)
    with pytest.raises(ConfigurationError):
        continuation.QualityContinuation(**mismatch)
    for name in ("resume-v0.1.json", "desktop-reference-launch-request-v0.8.json"):
        schema = json.loads(files("diffeoforge.schema").joinpath(name).read_text("utf-8"))
        validator = jsonschema.Draft202012Validator(schema).evolve(
            schema=schema["properties"]["quality_continuation"],
        )
        validator.validate(plan.record())
        assert not validator.is_valid(mismatch)


def test_linked_tolerances_preserve_optimizer_and_separate_equal_numbers(tmp_path):
    source = _production(tmp_path)
    original = source.read_bytes()
    current = source
    choices = (
        (DEFORMETRICA_CONVERGENCE, 1e-4),
        (DEFORMETRICA_CONVERGENCE, 1e-6),
        (GRADIENT_CONVERGENCE, 1e-6),
        (GRADIENT_CONVERGENCE, 3.141592653589793e-9),
        (GRADIENT_CONVERGENCE, 3.141592653589794e-9),
        (MORPHOSPACE_STABILITY, None),
        (ITERATION_TARGET, None),
    )
    saved = {}
    for mode, value in choices:
        current = choose_atlas_stop(current, mode, tolerance=value)
        assert current not in saved
        assert choose_atlas_stop(source, mode, tolerance=value) == current
        saved[current] = current.read_bytes()
        config = load_config(current)
        policy = config["project"]["atlas_stop"]
        assert policy["version"] == 3 and policy["monitor"] is True
        expected = MORPHOSPACE_STABILITY_UNLIMITED if mode == MORPHOSPACE_STABILITY else mode
        assert atlas_stop_choice(config) == expected and policy.get("tolerance") == value
        assert config["optimization"] == load_config(source)["optimization"]
        validate_atlas_stop(config, subject_count=2)
    assert source.read_bytes() == original
    assert all(path.read_bytes() == content for path, content in saved.items())


def test_old_production_preset_must_not_relabel_a_gradient_as_deformetrica(tmp_path):
    source = _production(tmp_path)
    config = load_config(source)
    policy = stop_policy(OPTIMIZER_CONVERGENCE)
    policy["project_convergence_tolerance"] = 3e-5
    config["project"]["atlas_stop"] = policy
    config["optimization"]["convergence_tolerance"] = 1e-4
    source.write_text(yaml.safe_dump(config), encoding="utf-8")
    previous = source.read_bytes()
    with pytest.raises(ConfigurationError):
        choose_atlas_stop(source, "deformetrica_tolerance")
    path = choose_atlas_stop(source, DEFORMETRICA_CONVERGENCE)
    successor = load_config(path)
    assert successor["project"]["atlas_stop"] == independent_policy(DEFORMETRICA_CONVERGENCE)
    assert successor["optimization"]["convergence_tolerance"] == 3e-5
    assert not independent(load_config(source)["project"]["atlas_stop"])
    assert previous == source.read_bytes()


@pytest.mark.parametrize("override", [
    {"version": 1}, {"version": None}, {"mode": OPTIMIZER_CONVERGENCE},
    {"mode": ITERATION_TARGET}, {"mode": MORPHOSPACE_STABILITY},
    {"monitor": 1}, {"monitor": None}, {"tolerance": True}, {"tolerance": None},
    {"tolerance": 1e-5}, {"tolerance": 0}, {"tolerance": float("inf")},
    {"project_convergence_tolerance": 1e-4}, {"unlimited_iterations": False},
    {"unlimited_iterations": 1},
    {"long_window_iterations": 200},
])
def test_reject_ambiguous_stopping_settings(tmp_path, override):
    config = load_config(_production(tmp_path))
    policy = independent_policy(DEFORMETRICA_CONVERGENCE)
    policy.update(override)
    for key in override:
        if override[key] is None:
            del policy[key]
    config["project"]["atlas_stop"] = policy
    with pytest.raises(ConfigurationError):
        validate_schema(config)
    with pytest.raises(ConfigurationError):
        validate_independent_policy(policy)


def test_reject_incompatible_profile_and_single_specimen(tmp_path):
    config = load_config(write_run_config(tmp_path))
    config["project"]["atlas_stop"] = independent_policy(GRADIENT_CONVERGENCE)
    with pytest.raises(ConfigurationError):
        validate_schema(config)
    with pytest.raises(ConfigurationError):
        validate_atlas_stop(config)
    config["runtime"].update(production_profile="surface-f64-v1", precision="float64")
    with pytest.raises(ConfigurationError):
        validate_atlas_stop(config, subject_count=1)
