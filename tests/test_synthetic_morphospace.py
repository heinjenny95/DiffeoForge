"""Known orthogonal contrasts and binary separations, synthetic truth v1."""

import math

import numpy as np
import pytest
from synthetic_truth_v1 import OFFSET, ROTATION, WIDTH, fields

from diffeoforge._atlas_distance_metric import (
    compare_distances,
    distance_matrix,
    distance_matrix_legacy,
)
from diffeoforge.analysis.shape_space import (
    lddmm_metric_momenta_pca,
    lddmm_momenta_squared_distances,
    rbf_kernel_pca,
)
from diffeoforge.reference_shape_space_comparison import (
    _nearest_neighbor_overlap,
    _squared_distances,
)


def _distances(rows):
    return np.array([[math.dist(a, b) for b in rows] for a in rows])


def _neighbors(distances, k=1):
    """Exclude the diagonal by index and allow all ties at the kth distance."""
    tolerance = 1e-12 * distances.max()
    result = []
    for i, row in enumerate(distances):
        ordered = sorted((v, j) for j, v in enumerate(row) if i != j)
        result.append({j for v, j in ordered if v <= ordered[k - 1][0] + tolerance})
    return result


def _check(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-10)
    return float(np.max(np.abs(np.asarray(actual) - expected)))


@pytest.mark.parametrize("count", (1, 1025))
def test_close_fields_far_from_the_origin_and_distant_subject(count):
    q = np.zeros((count, 3))
    q[:, 0] = np.arange(count)
    p = np.zeros((5, count, 3))
    p[:, 0, 0] = [2, 1, 1 + 2**-30, 1 + 3 * 2**-30, 1]
    expected = _distances(p[:, 0])
    measured = (
        distance_matrix(p, q, WIDTH),
        np.sqrt(lddmm_momenta_squared_distances(p, q, deformation_kernel_width=WIDTH)),
        np.sqrt(_squared_distances(p[:, 0, :1])),
    )
    for result in measured:
        np.testing.assert_allclose(result, expected, rtol=1e-10, atol=0)
        assert _neighbors(result) == _neighbors(expected)

    # A historical replay must preserve its original numerical results.
    assert distance_matrix_legacy(p, q, WIDTH)[1, 2] == 0
    assert lddmm_momenta_squared_distances(
        p, q, deformation_kernel_width=WIDTH, legacy=True,
    )[1, 2] == 0


@pytest.mark.parametrize("tied", [False, True])
@pytest.mark.parametrize("orientation", ["original", "rigid", "reordered"])
def test_known_metric_modes(tied, orientation):
    q, p, scores, variances, modes = fields(tied=tied)
    if orientation == "rigid":
        q = q @ ROTATION + OFFSET
        p = p @ ROTATION
        modes = modes @ ROTATION
    if orientation == "reordered":
        order = [4, 7, 0, 2, 6, 3, 5, 1]
        p, scores = p[order], scores[order]
    fit = lddmm_metric_momenta_pca(p, q, deformation_kernel_width=WIDTH, n_components=3)
    repeat = lddmm_metric_momenta_pca(p, q, deformation_kernel_width=WIDTH, n_components=3)
    assert fit.numerical_rank == 3
    assert fit.tied_component_groups == (((0, 1),) if tied else ())
    reference = _distances(scores)
    actual = distance_matrix(p, q, WIDTH)
    analysis = np.sqrt(lddmm_momenta_squared_distances(p, q, deformation_kernel_width=WIDTH))
    projected = np.sqrt(_squared_distances(fit.scores))
    records = {
        "atlas": _check(actual, reference),
        "analysis": _check(analysis, reference),
        "score_distances": _check(projected, reference),
        "eigenvalues": _check(fit.explained_variance, variances),
        "ratios": _check(fit.explained_variance_ratio, variances / variances.sum()),
        "reconstruction": _check(fit.reconstruct_training_data(), p.reshape(len(p), -1)),
        "projection": _check(fit.transform(p.reshape(len(p), -1)), fit.scores),
        "repeat_gram": _check(repeat.scores @ repeat.scores.T, fit.scores @ fit.scores.T),
    }
    for result in (actual, analysis, projected):
        assert _neighbors(result) == _neighbors(reference)
    metric = np.kron([[1, math.exp(-1)], [math.exp(-1), 1]], np.eye(3))
    for block in ([(0, 1), (2,)] if tied else [(0,), (1,), (2,)]):
        idx = list(block)
        observed = fit.scores[:, idx]
        target = scores[:, idx]
        if len(idx) == 1:
            sign = 1 if np.sum(observed * target) > 0 else -1
            records[f"scores{block}"] = _check(observed * sign, target)
        records[f"gram{block}"] = _check(observed @ observed.T, target @ target.T)
        basis = modes[idx].reshape(len(idx), -1)
        projector = fit.components[idx].T @ fit.projection_components[idx]
        records[f"projector{block}"] = _check(projector, basis.T @ basis @ metric)
    print(orientation, tied, records)


def test_coincident_controls_have_one_effective_field_and_no_false_variance():
    q = np.zeros((2, 3))
    _, _, scores, variances, _ = fields()
    # Add a cancelling nuisance direction to the two equal kernel rows.
    p = np.stack([scores + OFFSET, np.broadcast_to(-OFFSET, scores.shape)], axis=1)
    _check(distance_matrix(p, q, WIDTH), _distances(scores))
    fit = lddmm_metric_momenta_pca(p, q, deformation_kernel_width=WIDTH)
    _check(fit.explained_variance, variances)
    reconstructed = fit.reconstruct_training_data().reshape(p.shape)
    _check(reconstructed.sum(axis=1), scores)
    with pytest.raises(ValueError):
        lddmm_metric_momenta_pca(np.ones_like(p), q, deformation_kernel_width=WIDTH)
    p[0, 0, 0] = np.nan
    with pytest.raises(ValueError):
        distance_matrix(p, q, WIDTH)
    with pytest.raises(ValueError):
        lddmm_metric_momenta_pca(p, q, deformation_kernel_width=WIDTH)


@pytest.mark.parametrize("shift", [0.125, 0.5])
def test_subject_and_cohort_percentages_and_neighbour_overlap(shift):
    q, p, scores, _, modes = fields()
    changed = p.copy()
    changed[0] += shift * modes[0]
    target = scores.copy()
    target[0, 0] += shift
    old, new = _distances(scores), _distances(target)
    a, b = distance_matrix(p, q, WIDTH), distance_matrix(changed, q, WIDTH)
    result = compare_distances(a, b, tuple("ABCDEFGH"))
    upper = np.triu_indices(8, 1)

    def percent(before, after):
        return 100 * math.dist(before, after) / math.hypot(*before)

    cohort = percent(old[upper], new[upper])
    subjects = [percent(x, y) for x, y in zip(old, new, strict=True)]
    _check(result["subject_percent"], subjects)
    _check(result["max_subject_percent"], max(subjects))
    _check(result["cohort_percent"], cohort)
    assert result["stable"] == (cohort < 1 and max(subjects) < 2)
    for k in (1, 5):
        original, moved = _neighbors(old, k), _neighbors(new, k)
        assert all(len(group) == k for group in original + moved)
        count = sum(len(x & y) for x, y in zip(original, moved, strict=True))
        overlap = _nearest_neighbor_overlap(a**2, b**2, neighbors=k)
        assert round(overlap * k * len(a)) == count
        _check(overlap * k * len(a), count)
        print(k, count, k * len(a))


def test_nonzero_rbf_kernel_distances_survive_a_shared_offset():
    # A preset gamma resolves each of these binary separations in kernel space.
    coordinates = np.array([0., 1., 3., 6.])[:, None]
    features = 1. + coordinates * 2**-30
    fit = rbf_kernel_pca(features, gamma=2.**60)
    gaussian = np.exp(-_distances(coordinates)**2)
    center = np.eye(4) - 0.25
    _check(fit.centered_kernel, center @ gaussian @ center)
