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
    atlas_stop_choice,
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
    # New joint runs pin the v303 search policy in the prepared copy.
    # Every user-supplied optimizer value must still match the source.
    assert "line_search_profile" not in config["optimization"]
    assert effective["optimization"] == {
        **config["optimization"], "line_search_profile": "bounded-proposals-v1",
    }
    assert path.read_bytes() == original


@pytest.mark.parametrize("policy", [
    independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=True),
    independent_policy(MORPHOSPACE_STABILITY, unlimited_iterations=False),
    independent_policy(DEFORMETRICA_CONVERGENCE, tolerance=1e-4),
    independent_policy(DEFORMETRICA_CONVERGENCE, tolerance=1e-6),
    independent_policy(GRADIENT_CONVERGENCE),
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
    {"project_convergence_tolerance": 1e-4}, {"unlimited_iterations": True},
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
