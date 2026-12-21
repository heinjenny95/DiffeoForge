"""Synthetic loading-subspace checks in the fitted deformation metric."""

from dataclasses import replace

import numpy as np
import pytest

from diffeoforge.analysis import compare_pca_stability, momenta_pca
from diffeoforge.analysis.shape_space import (
    _legacy_lddmm_metric_momenta_pca,
    lddmm_metric_momenta_pca,
    metric_principal_component_analysis,
)

# The two off-diagonal entries of the unit-width Gaussian kernel are 1/2.
CONTROLS = np.array([[0.0, 0.0, 0.0], [np.sqrt(np.log(2.0)), 0.0, 0.0]])


def _samples(second=1.0):
    fields = np.zeros((3, 2, 3))
    fields[:, :, 0] = np.outer([0.0, 1.0, 3.0], [1.0, second])
    return fields


def _fit(second=1.0, *, controls=CONTROLS, width=1.0):
    return lddmm_metric_momenta_pca(
        _samples(second),
        controls,
        deformation_kernel_width=width,
        n_components=1,
    )


def test_identical_lddmm_axes_have_zero_angle_even_after_sign_flip():
    fit = _fit()
    np.testing.assert_allclose(fit.components[0, ::3], np.ones(2) / np.sqrt(3.0))
    reversed_axis = replace(
        fit,
        scores=-fit.scores,
        components=-fit.components,
        projection_components=-fit.projection_components,
    )
    for other in (fit, reversed_axis):
        evidence = compare_pca_stability(fit, other)
        assert evidence.principal_angles_degrees == (0.0,)
        assert evidence.minimum_principal_cosine == 1.0
        assert evidence.rms_principal_sine == 0.0


@pytest.mark.parametrize(("second", "angle"), [(0.0, 30.0), (-1.0, 90.0)])
def test_known_lddmm_angles(second, angle):
    first, other = _fit(), _fit(second)
    for left, right in ((first, other), (other, first)):
        evidence = compare_pca_stability(left, right)
        assert evidence.principal_angles_degrees == pytest.approx((angle,), abs=1e-10)
        assert evidence.minimum_principal_cosine == pytest.approx(np.cos(np.deg2rad(angle)))
        assert evidence.rms_principal_sine == pytest.approx(np.sin(np.deg2rad(angle)))


def test_cartesian_momenta_keep_euclidean_angle():
    first, other = (momenta_pca(_samples(x)) for x in (1.0, 0.0))
    assert compare_pca_stability(first, other).principal_angles_degrees == pytest.approx((45.0,))


def test_lddmm_tied_plane_is_invariant_to_rotating_its_axes():
    xy = np.array([[1.0, 0, 0], [-1.0, 0, 0], [0, 1.0, 0], [0, -1.0, 0]])
    fit = lddmm_metric_momenta_pca(
        np.repeat(xy[:, None], 2, axis=1),
        CONTROLS,
        deformation_kernel_width=1,
        n_components=2,
    )
    assert fit.tied_component_groups == ((0, 1),)
    rotation = np.array([[0.6, -0.8], [0.8, 0.6]])
    rotated = replace(
        fit,
        components=rotation @ fit.components,
        scores=fit.scores @ rotation.T,
        projection_components=rotation @ fit.projection_components,
    )
    assert compare_pca_stability(fit, rotated).principal_angles_degrees == (0.0, 0.0)


def test_lddmm_angles_match_independent_dense_whitened_svd():
    random = np.random.default_rng(42)
    controls = random.normal(size=(6, 3))
    width = 1.7
    delta = controls[:, None] - controls[None, :]
    kernel = np.exp(-np.sum(delta**2, axis=2) / width**2)
    root = np.linalg.cholesky(np.kron(kernel, np.eye(3)))
    axes, fits = [], []
    for _ in range(2):
        fields = random.normal(size=(8, 6, 3))
        centered = fields.reshape(8, -1) - fields.reshape(8, -1).mean(axis=0)
        axes.append(np.linalg.svd(centered @ root, full_matrices=False)[2][:3])
        fits.append(lddmm_metric_momenta_pca(fields, controls, deformation_kernel_width=width))
    expected_cosines = np.linalg.svd(axes[0] @ axes[1].T, compute_uv=False)
    actual = compare_pca_stability(*fits, component_count=3)
    np.testing.assert_allclose(
        actual.principal_angles_degrees, np.degrees(np.arccos(expected_cosines)), atol=1e-10, rtol=0
    )


@pytest.mark.parametrize(
    "change",
    [
        "width",
        "grid",
        "order",
        "labels",
        "method",
        "convention",
        "units",
        "unbound",
        "projection",
    ],
)
def test_metric_mismatch_retains_only_score_evidence(change):
    first = _fit()
    other = {
        "width": _fit(width=2.0),
        "grid": _fit(controls=CONTROLS + 1.0),
        "order": _fit(controls=CONTROLS[::-1]),
        "labels": replace(first, feature_labels=first.feature_labels[::-1]),
        "method": replace(first, method="different"),
        "convention": replace(
            first, metric_identity=replace(first.metric_identity, convention="x")
        ),
        "units": replace(first, coordinate_units="mm"),
        "unbound": replace(first, metric_identity=None),
        "projection": replace(first, projection_components=None),
    }[change]
    evidence = compare_pca_stability(first, other)
    assert evidence.score_linear_cka == pytest.approx(1.0)
    assert evidence.score_distance_rank_correlation == pytest.approx(1.0)
    assert not evidence.feature_subspace_available
    assert evidence.feature_subspace_unavailable_reason
    assert evidence.principal_angles_degrees == ()
    assert evidence.minimum_principal_cosine is evidence.rms_principal_sine is None


def test_generic_dense_metric_must_match():
    def fit(scale):
        return metric_principal_component_analysis(
            _samples().reshape(3, -1),
            scale * np.eye(6),
            feature_space="test",
            method="dense",
        )

    assert compare_pca_stability(fit(2), fit(2)).principal_angles_degrees == (0.0,)
    assert not compare_pca_stability(fit(2), fit(3)).feature_subspace_available


def test_legacy_and_current_lddmm_fits_share_the_same_metric():
    legacy = _legacy_lddmm_metric_momenta_pca(
        _samples(),
        CONTROLS,
        deformation_kernel_width=1,
        n_components=1,
    )
    assert compare_pca_stability(legacy, _fit(0)).principal_angles_degrees == pytest.approx((30,))
