"""Control density may change the parameter count, not the physical units."""

import numpy as np
import pytest
from test_reference_finite_accepted_guard import config_fixture as free_config
from test_regional_coordinates import config_fixture

from diffeoforge.config import ConfigurationError
from diffeoforge.pilot_adaptive_fit import STABLE_PROBES, VERSION
from diffeoforge.reference_finite_accepted_guard import mark_new_configuration
from diffeoforge.reference_python_child_isolation import mark
from diffeoforge.reference_surface_gather import mark_bounded
from diffeoforge.regional_coordinates import (
    _scaled_coordinates,
    _unit_field_gain,
    prepare_new,
    validate,
)


@pytest.mark.parametrize("count,width", [(25, .6), (225, .6), (225, .3)])
def test_unit_speed_on_dense_and_narrower_bases(count, width):
    rng = np.random.default_rng(16)
    points = rng.normal(0, .05, (count, 3))
    # A non-diagonal matrix exercises correlated directions along the patch.
    b = .03 * (np.eye(count) + np.ones((count, count)) / count)
    terms = [dict(id="focus", kernel_width=.3), dict(id="focus2", kernel_width=.18)]
    scaled = _scaled_coordinates(points, width, b, terms)
    assert np.linalg.eigvalsh(scaled)[0] > 0
    ratio = scaled[0, 0] / b[0, 0]
    np.testing.assert_allclose(scaled, b * ratio)
    assert 0 < ratio < 1
    limit = min(.18 / 4, width / 8)
    assert _unit_field_gain(points, width, scaled) == pytest.approx(limit)
    # Check the actual Gaussian interpolation away from the controls, too.
    samples = rng.uniform(-.12, .12, (100, 3))
    kernel = np.exp(-np.sum((samples[:, None] - points)**2, axis=2) / width**2)
    assert np.linalg.norm(kernel @ scaled, axis=1).max() <= limit * (1 + 1e-12)


def test_coordinate_step_never_amplifies_or_ignores_invalid_mark_scales():
    points = np.eye(3)
    original = np.eye(3) * .001
    term = dict(id="focus", kernel_width=.2)
    assert np.array_equal(_scaled_coordinates(points, .3, original, [term]), original)
    with pytest.raises(ConfigurationError, match="movement width"):
        _scaled_coordinates(points, 0., original, [term])
    with pytest.raises(ConfigurationError, match="patch widths"):
        _scaled_coordinates(points, .3, original, [term, dict(id="focus2", kernel_width=np.nan)])


@pytest.mark.parametrize("fixed", [True, False])
def test_stable_physical_scale_is_bound_to_matrix_with_or_without_green_marks(tmp_path, fixed):
    config = config_fixture(tmp_path) if fixed else free_config(tmp_path, warm=False)
    record = dict(guided=dict(strategy=dict(adaptive_fit=dict(
        version=VERSION, contract=dict(probe_profile=STABLE_PROBES)))))
    mark_new_configuration(config)
    mark(config, record)
    mark_bounded(config, record)
    prepare_new(config, tmp_path)
    coordinates = validate(config)
    deform = config["model"]["deformation"]
    points = np.loadtxt(deform["initial_control_points"], ndmin=2)
    assert _unit_field_gain(points, deform["kernel_width"], coordinates) <= .02500000001
    # Re-opening the sealed numerical stage must not scale the map again.
    prepare_new(config, tmp_path, same_objective=True)
    assert np.array_equal(validate(config), coordinates)
    del config["project"]["parameter_provenance"]["regional_conditioning"]
    with pytest.raises(ConfigurationError, match="optimizer coordinates"):
        prepare_new(config, tmp_path, same_objective=True)


def test_new_independent_terms_use_same_coordinate_scale_in_either_order(tmp_path, monkeypatch):
    from diffeoforge import regional_fit

    config = config_fixture(tmp_path)
    plan = regional_fit.read_plan(config)
    focus = next(o for o in plan["objects"] if o["id"] == "focus")
    second = dict(focus, id="focus2", noise_std=focus["noise_std"] / 2)
    plan["objects"].append(second)
    plan["red_weights"] = {"R0": 1., "R1": 4.}
    monkeypatch.setattr(regional_fit, "read_plan", lambda _: plan)
    results = []
    for order in ("first", "reversed"):
        (tmp_path / order).mkdir()
        prepare_new(config, tmp_path / order)
        results.append(validate(config))
        focus["noise_std"], second["noise_std"] = second["noise_std"], focus["noise_std"]
    assert np.array_equal(*results)
