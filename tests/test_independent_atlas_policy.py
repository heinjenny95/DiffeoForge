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
        assert atlas_stop_choice(config) == mode and policy.get("tolerance") == value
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
