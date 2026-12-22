from __future__ import annotations

import numpy as np
import pytest

import diffeoforge.analysis.shape_space as shape_space
from diffeoforge.analysis.pca import principal_component_analysis
from diffeoforge.analysis.pca_stability import compare_pca_stability
from diffeoforge.analysis.shape_space import (
    DIFFUSION_MAP_METHOD,
    ISOMAP_METHOD,
    LDDMM_METRIC_PCA_METHOD,
    TANGENT_PCOA_METHOD,
    diffusion_map_from_squared_distances,
    gaussian_control_point_kernel,
    isomap_from_squared_distances,
    lddmm_metric_momenta_pca,
    lddmm_momenta_squared_distances,
    median_heuristic_gamma,
    metric_principal_component_analysis,
    principal_coordinates_analysis,
    rbf_kernel_pca,
    rbf_kernel_pca_from_squared_distances,
)


def _features() -> np.ndarray:
    return np.asarray(
        [
            [-2.0, -0.5, 0.0],
            [-1.0, 0.5, 0.2],
            [0.5, 1.0, -0.1],
            [2.5, -1.0, 0.4],
        ],
        dtype=np.float64,
    )


def _squared_distances(values: np.ndarray) -> np.ndarray:
    differences = values[:, None, :] - values[None, :, :]
    return np.asarray(
        np.einsum("ijk,ijk->ij", differences, differences),
        dtype=np.float64,
    )


def test_metric_pca_matches_cartesian_pca_for_identity_metric() -> None:
    values = _features()
    ordinary = principal_component_analysis(
        values,
        feature_space="test",
        sample_labels=("a", "b", "c", "d"),
    )
    metric = metric_principal_component_analysis(
        values,
        np.eye(values.shape[1], dtype=np.float64),
        feature_space="test_metric",
        method="identity metric PCA",
        sample_labels=("a", "b", "c", "d"),
    )

    np.testing.assert_allclose(metric.scores, ordinary.scores, atol=1e-12)
    np.testing.assert_allclose(metric.components, ordinary.components, atol=1e-12)
    np.testing.assert_allclose(metric.transform(values), metric.scores, atol=1e-12)
    np.testing.assert_allclose(
        metric.reconstruct_training_data(),
        ordinary.reconstruct_training_data(),
        atol=1e-12,
    )


def test_lddmm_metric_pca_is_metric_orthonormal_and_shootable() -> None:
    controls = np.asarray([[0.0, 0.0, 0.0], [0.4, 0.0, 0.0]], dtype=np.float64)
    momenta = np.asarray(
        [
            [[-1.0, 0.0, 0.2], [0.3, 0.1, 0.0]],
            [[-0.2, 0.4, 0.1], [0.8, -0.1, 0.2]],
            [[0.7, 0.2, -0.2], [-0.1, 0.5, 0.4]],
            [[1.2, -0.3, 0.3], [-0.6, 0.2, -0.1]],
        ],
        dtype=np.float64,
    )
    result = lddmm_metric_momenta_pca(
        momenta,
        controls,
        deformation_kernel_width=0.75,
        subject_labels=("a", "b", "c", "d"),
    )
    kernel = gaussian_control_point_kernel(controls, 0.75)
    feature_metric = np.kron(kernel, np.eye(3, dtype=np.float64))

    assert result.method == LDDMM_METRIC_PCA_METHOD
    assert result.projection_components is not None
    np.testing.assert_allclose(
        result.components @ feature_metric @ result.components.T,
        np.eye(result.number_of_components),
        atol=1e-10,
    )
    np.testing.assert_allclose(
        result.transform(momenta.reshape(4, -1)),
        result.scores,
        atol=1e-11,
    )
    assert result.reconstruct_training_data().shape == (4, 6)


@pytest.mark.parametrize("retained", [None, 2])
def test_lddmm_sample_gram_matches_dense_reference(retained, monkeypatch) -> None:
    rng = np.random.default_rng(116)
    controls = rng.normal(size=(11, 3))
    momenta = rng.normal(size=(8, 11, 3))
    metric = np.kron(gaussian_control_point_kernel(controls, 1.25), np.eye(3))
    dense = metric_principal_component_analysis(
        momenta.reshape(8, -1), metric, n_components=retained,
        feature_space="dense test", method="dense",
    )
    monkeypatch.setattr(shape_space, "_MAX_DIAGNOSTIC_KERNEL_ELEMENTS", 25)
    actual = lddmm_metric_momenta_pca(
        momenta, controls, deformation_kernel_width=1.25, n_components=retained,
    )
    for key in ("singular_values", "explained_variance", "explained_variance_ratio"):
        np.testing.assert_allclose(getattr(actual, key), getattr(dense, key), rtol=1e-11)
    assert actual.total_variance == pytest.approx(dense.total_variance, rel=1e-12)
    signs = np.sign(np.diag(actual.scores.T @ dense.scores))
    held_out = rng.normal(size=(3, 33))
    np.testing.assert_allclose(
        actual.transform(held_out) * signs, dense.transform(held_out), atol=1e-11,
    )
    np.testing.assert_allclose(
        actual.reconstruct_training_data(), dense.reconstruct_training_data(), atol=1e-11,
    )
    np.testing.assert_allclose(
        _squared_distances(actual.scores), _squared_distances(dense.scores), atol=1e-10,
    )
    np.testing.assert_allclose(
        actual.components @ metric @ actual.components.T,
        np.eye(actual.number_of_components), atol=1e-11,
    )
    if retained is None:
        np.testing.assert_allclose(
            _squared_distances(actual.scores),
            lddmm_momenta_squared_distances(momenta, controls, deformation_kernel_width=1.25),
            atol=1e-10,
        )


def test_lddmm_ties_and_rank_deficiency_preserve_the_metric_subspace() -> None:
    controls = np.zeros((1, 3))
    samples = np.array([[1., 0, 0], [-1., 0, 0], [0, 1., 0], [0, -1., 0]])
    result = lddmm_metric_momenta_pca(samples[:, None], controls, deformation_kernel_width=1)
    assert result.tied_component_groups == ((0, 1),)
    assert result.numerical_rank == 2
    assert result.zero_variance_components == (2,)
    np.testing.assert_allclose(
        result.components[:2].T @ result.components[:2], np.diag([1, 1, 0]), atol=1e-12,
    )
    np.testing.assert_allclose(result.components @ result.components.T, np.eye(3), atol=1e-12)
    np.testing.assert_allclose(result.reconstruct_training_data(), samples, atol=1e-12)
    np.testing.assert_allclose(result.transform(samples), result.scores, atol=1e-12)
    with pytest.raises(ValueError, match="positive total sample variance"):
        lddmm_metric_momenta_pca(
            np.full((7, 1, 3), 0.1), controls, deformation_kernel_width=1,
        )


def test_lddmm_small_independent_axis_survives_gram_roundoff() -> None:
    # Squaring the condition number in an unscaled Gram matrix can erase PC2.
    samples = np.array([[1., 0, 0], [-1., 0, 0], [0, 1.e-9, 0], [0, -1.e-9, 0]])
    result = lddmm_metric_momenta_pca(
        samples[:, None], np.zeros((1, 3)), deformation_kernel_width=1,
    )
    assert result.numerical_rank == 2
    np.testing.assert_allclose(result.singular_values[:2], np.sqrt(2) * np.array([1., 1.e-9]))
    np.testing.assert_allclose(result.transform(samples), result.scores, atol=1e-14)
    np.testing.assert_allclose(result.reconstruct_training_data(), samples, atol=1e-14)


def test_lddmm_coincident_controls_recover_minimum_norm_directions() -> None:
    controls = np.zeros((2, 3))
    data = np.random.default_rng(42).normal(size=(6, 2, 3))
    result = lddmm_metric_momenta_pca(data, controls, deformation_kernel_width=1)
    dense = metric_principal_component_analysis(
        data.reshape(6, -1), np.kron(np.ones((2, 2)), np.eye(3)),
        method="dense", feature_space="dense test",
    )
    assert result.numerical_rank == result.number_of_components == 3
    np.testing.assert_allclose(result.transform(data.reshape(6, -1)), result.scores, atol=1e-12)
    np.testing.assert_allclose(
        result.reconstruct_training_data(), dense.reconstruct_training_data(), atol=1e-12,
    )


def test_lddmm_large_grid_uses_bounded_kernel_blocks(monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected dense control-point or Kronecker matrix")

    monkeypatch.setattr(shape_space, "gaussian_control_point_kernel", forbidden)
    monkeypatch.setattr(np, "kron", forbidden)
    block_sizes = []
    original = shape_space._gaussian_block

    def measure(left, right, width):
        block_sizes.append(len(left) * len(right))
        return original(left, right, width)

    monkeypatch.setattr(shape_space, "_gaussian_block", measure)
    n = 2049
    controls = np.column_stack((np.arange(n, dtype=float), np.zeros((n, 2))))
    momenta = np.random.default_rng(25).normal(size=(4, n, 3))
    result = lddmm_metric_momenta_pca(momenta, controls, deformation_kernel_width=1)
    assert sum(block_sizes) == n * n
    assert max(block_sizes) <= shape_space._MAX_DIAGNOSTIC_KERNEL_ELEMENTS
    monkeypatch.setattr(shape_space, "_gaussian_block", forbidden)
    stability = compare_pca_stability(result, result, component_count=3)
    assert stability.principal_angles_degrees == (0.0, 0.0, 0.0)
    np.testing.assert_allclose(result.reconstruct_training_data(), momenta.reshape(4, -1),
                               atol=1e-11)


def test_lddmm_guard_rejects_oversized_sample_gram_before_computation(monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        pytest.fail("input mask or kernel allocation before memory check")

    monkeypatch.setattr(shape_space, "_momenta_and_controls", forbidden)
    with pytest.raises(ValueError, match="estimated .* MiB"):
        lddmm_metric_momenta_pca(
            np.broadcast_to(0., (5000, 2000, 3)), np.zeros((2000, 3)), deformation_kernel_width=1,
        )
    with pytest.raises(ValueError, match="estimated .* MiB"):
        shape_space._legacy_lddmm_metric_momenta_pca(
            np.zeros((2, 10000, 3)), np.zeros((10000, 3)), deformation_kernel_width=1,
        )
    with pytest.raises(ValueError, match="estimated .* MiB"):
        lddmm_momenta_squared_distances(
            np.zeros((50000, 1, 3)), np.zeros((1, 3)), deformation_kernel_width=1,
        )


def test_lddmm_pairwise_distances_match_direct_kernel_quadratic_form() -> None:
    controls = np.asarray([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float64)
    momenta = np.asarray(
        [
            [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]],
            [[1.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
            [[0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        ],
        dtype=np.float64,
    )
    observed = lddmm_momenta_squared_distances(
        momenta,
        controls,
        deformation_kernel_width=1.0,
    )
    kernel = gaussian_control_point_kernel(controls, 1.0)
    difference = momenta[0] - momenta[1]
    expected = float(np.einsum("ic,ij,jc->", difference, kernel, difference))

    assert observed[0, 1] == pytest.approx(expected)
    np.testing.assert_allclose(observed, observed.T)
    np.testing.assert_allclose(np.diag(observed), 0.0)


def test_rbf_kernel_pca_uses_declared_gamma_and_has_no_automatic_preimage() -> None:
    values = _features()
    squared = _squared_distances(values)
    gamma = median_heuristic_gamma(squared)
    direct = rbf_kernel_pca(values, gamma=gamma, n_components=2)
    precomputed = rbf_kernel_pca_from_squared_distances(
        squared,
        gamma=gamma,
        n_components=2,
    )

    assert direct.gamma == pytest.approx(gamma)
    assert direct.preimage_available is False
    np.testing.assert_allclose(direct.scores, precomputed.scores, atol=1e-12)
    np.testing.assert_allclose(np.sum(direct.centered_kernel, axis=0), 0.0, atol=1e-12)


def test_pcoa_recovers_euclidean_distances_and_reports_method() -> None:
    values = np.asarray([[0.0, 0.0], [1.0, 0.0], [1.0, 2.0], [0.0, 2.0]], dtype=np.float64)
    squared = _squared_distances(values)
    result = principal_coordinates_analysis(squared, n_components=2)

    assert result.method == TANGENT_PCOA_METHOD
    np.testing.assert_allclose(
        _squared_distances(result.coordinates),
        squared,
        atol=1e-11,
    )
    assert result.negative_eigenvalue_sum == pytest.approx(0.0, abs=1e-12)


def test_isomap_and_diffusion_maps_are_deterministic_exploratory_outputs() -> None:
    values = np.asarray(
        [[0.0, 0.0], [1.0, 0.2], [2.0, -0.1], [3.0, 0.1], [4.0, 0.0]],
        dtype=np.float64,
    )
    squared = _squared_distances(values)
    isomap = isomap_from_squared_distances(squared, n_neighbors=2, n_components=2)
    diffusion = diffusion_map_from_squared_distances(squared, n_components=2)
    repeated = diffusion_map_from_squared_distances(squared, n_components=2)

    assert isomap.method == ISOMAP_METHOD
    assert diffusion.method == DIFFUSION_MAP_METHOD
    np.testing.assert_allclose(diffusion.coordinates, repeated.coordinates, atol=1e-12)
    assert np.isfinite(isomap.coordinates).all()
    assert np.isfinite(diffusion.coordinates).all()


def test_shape_space_inputs_fail_closed() -> None:
    values = _features()
    squared = _squared_distances(values)
    squared[0, 1] = -1.0

    with pytest.raises(ValueError, match="nonnegative"):
        rbf_kernel_pca_from_squared_distances(squared)
    with pytest.raises(ValueError, match="positive semidefinite"):
        metric_principal_component_analysis(
            values,
            np.diag(np.asarray([1.0, 1.0, -1.0], dtype=np.float64)),
            feature_space="bad",
            method="bad",
        )
