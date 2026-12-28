"""Sign- and rotation-invariant stability evidence for paired PCA results."""

from __future__ import annotations

import math
from dataclasses import dataclass
from numbers import Integral, Real

import numpy as np

from diffeoforge.analysis.pca import PCAResult

PCA_STABILITY_VERSION = "0.1"
METRIC_PCA_STABILITY_VERSION = "0.2"


def _unit_interval(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must be a real scalar")
    normalized = float(value)
    if not math.isfinite(normalized) or not 0 < normalized <= 1:
        raise ValueError(f"{name} must be finite and in (0, 1]")
    return normalized


def _selected_component_count(
    pca: PCAResult,
    *,
    variance_target: float,
    component_count: int | None,
) -> int:
    if component_count is not None:
        if isinstance(component_count, bool) or not isinstance(component_count, Integral):
            raise TypeError("component_count must be an integer")
        selected = int(component_count)
        if selected < 1 or selected > pca.number_of_components:
            raise ValueError(
                "component_count exceeds the components retained by one PCA result"
            )
    else:
        cumulative = np.cumsum(pca.explained_variance_ratio)
        reached = np.flatnonzero(cumulative >= variance_target - 1e-15)
        if reached.size == 0:
            raise ValueError(
                "one PCA result does not retain enough components to reach the "
                "declared variance_target"
            )
        selected = int(reached[0]) + 1
    if selected > pca.numerical_rank:
        raise ValueError("selected PCA components exceed one result's numerical rank")
    if any(index < selected for index in pca.zero_variance_components):
        raise ValueError("selected PCA components include a zero-variance direction")
    return selected


def _scaled_variation(values: np.ndarray, name: str) -> np.ndarray:
    peak = float(np.max(np.abs(values), initial=0.0))
    if not math.isfinite(peak):
        raise ValueError(f"{name} must be finite")
    # Check before subtracting the mean, which can round away from a constant.
    if peak == 0.0 or np.all(values == values[0]):
        raise ValueError(f"{name} contain no comparable variation")
    # A single power of two preserves relative axis weights and avoids adding
    # rounding error when replaying comparisons at ordinary float64 scales.
    return np.ldexp(values, -math.frexp(peak)[1])


def _rankdata(values: np.ndarray) -> np.ndarray:
    # Apply the absolute part of the tie tolerance in units of the largest
    # distance, independent of the scale of either set of scores.
    scale = float(np.max(np.abs(values), initial=0.0))
    if not math.isfinite(scale):
        raise ValueError("paired PCA score distances must be finite")
    if scale > 0.0 and scale != 1.0:
        values = values / scale
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(values.size, dtype=np.float64)
    position = 0
    while position < values.size:
        end = position + 1
        while end < values.size and math.isclose(
            float(values[order[end]]),
            float(values[order[position]]),
            rel_tol=1e-12,
            abs_tol=1e-15,
        ):
            end += 1
        ranks[order[position:end]] = 0.5 * (position + end - 1) + 1.0
        position = end
    return ranks


def _pairwise_distances(values: np.ndarray) -> np.ndarray:
    values = _scaled_variation(values, "paired PCA scores")
    rows, columns = np.triu_indices(values.shape[0], k=1)
    return np.linalg.norm(values[rows] - values[columns], axis=1)


def _correlation(left: np.ndarray, right: np.ndarray) -> float:
    left = _scaled_variation(left, "paired PCA score distances")
    right = _scaled_variation(right, "paired PCA score distances")
    centered_left = left - np.mean(left)
    centered_right = right - np.mean(right)
    denominator = float(
        np.linalg.norm(centered_left) * np.linalg.norm(centered_right)
    )
    if denominator <= 0.0 or not math.isfinite(denominator):
        raise ValueError("paired PCA score distances contain no comparable variation")
    value = float(np.dot(centered_left, centered_right) / denominator)
    if not math.isfinite(value):
        raise ValueError("paired PCA score distance correlation must be finite")
    return value


def _linear_cka(left: np.ndarray, right: np.ndarray) -> float:
    left = _scaled_variation(left, "paired PCA scores")
    right = _scaled_variation(right, "paired PCA scores")
    centered_left = left - np.mean(left, axis=0, keepdims=True)
    centered_right = right - np.mean(right, axis=0, keepdims=True)
    cross = centered_left.T @ centered_right
    left_gram = centered_left.T @ centered_left
    right_gram = centered_right.T @ centered_right
    denominator = float(np.linalg.norm(left_gram) * np.linalg.norm(right_gram))
    if denominator <= 0.0 or not math.isfinite(denominator):
        raise ValueError("paired PCA scores contain no comparable variation")
    value = float(np.linalg.norm(cross) ** 2 / denominator)
    if not math.isfinite(value):
        raise ValueError("paired PCA score linear CKA must be finite")
    return min(1.0, max(0.0, value))


def _subspace_mismatch(reference: PCAResult, comparison: PCAResult, *, metric: bool) -> str | None:
    if (
        reference.feature_space != comparison.feature_space
        or reference.control_points_sha256 != comparison.control_points_sha256
    ):
        return "PCA feature-space declarations differ"
    if reference.coordinate_units != comparison.coordinate_units:
        return "PCA coordinate units differ or are missing from one source"
    if reference.method != comparison.method:
        return "PCA methods differ"
    if metric:
        if any(
            fit.metric_identity is None or fit.projection_components is None
            for fit in (reference, comparison)
        ):
            return "PCA metric identity or projection is unavailable"
        if reference.metric_identity != comparison.metric_identity:
            return "PCA metrics differ (matrix, ordered controls, kernel convention or width)"
        if reference.feature_labels != comparison.feature_labels:
            return "Ordered metric PCA feature identities differ"
    elif set(reference.feature_labels) != set(comparison.feature_labels):
        return "PCA feature identities differ"
    return None


@dataclass(frozen=True)
class PCAStabilityEvidence:
    """Paired numerical evidence without a biological-validity claim."""

    version: str
    sample_labels: tuple[str, ...]
    selection_rule: str
    variance_target: float
    reference_component_count: int
    comparison_component_count: int
    reference_retained_variance: float
    comparison_retained_variance: float
    score_linear_cka: float
    score_distance_rank_correlation: float
    feature_subspace_available: bool
    feature_subspace_unavailable_reason: str | None
    principal_angles_degrees: tuple[float, ...]
    minimum_principal_cosine: float | None
    rms_principal_sine: float | None
    limitations: tuple[str, ...]

    def as_manifest(self) -> dict[str, object]:
        return {
            "version": self.version,
            "sample_labels": list(self.sample_labels),
            "selection_rule": self.selection_rule,
            "variance_target": self.variance_target,
            "reference_component_count": self.reference_component_count,
            "comparison_component_count": self.comparison_component_count,
            "reference_retained_variance": self.reference_retained_variance,
            "comparison_retained_variance": self.comparison_retained_variance,
            "score_linear_cka": self.score_linear_cka,
            "score_distance_rank_correlation": self.score_distance_rank_correlation,
            "feature_subspace_available": self.feature_subspace_available,
            "feature_subspace_unavailable_reason": (
                self.feature_subspace_unavailable_reason
            ),
            "principal_angles_degrees": list(self.principal_angles_degrees),
            "minimum_principal_cosine": self.minimum_principal_cosine,
            "rms_principal_sine": self.rms_principal_sine,
            "limitations": list(self.limitations),
        }


def compare_pca_stability(
    reference: PCAResult,
    comparison: PCAResult,
    *,
    variance_target: float = 0.90,
    component_count: int | None = None,
) -> PCAStabilityEvidence:
    """Compare paired PCA structure without depending on PC signs or rotations.

    Score evidence uses the same named specimens but permits different feature
    dimensions. Direct principal angles are emitted only for identical named
    feature spaces and equal selected subspace dimensions. Metric PCA requires
    identical ordered features and the same metric in both fits.
    """

    if not isinstance(reference, PCAResult) or not isinstance(comparison, PCAResult):
        raise TypeError("reference and comparison must be PCAResult instances")
    target = _unit_interval("variance_target", variance_target)
    if len(reference.sample_labels) < 3 or len(comparison.sample_labels) < 3:
        raise ValueError("PCA stability requires at least three paired samples")
    if set(reference.sample_labels) != set(comparison.sample_labels):
        raise ValueError("PCA results must contain exactly the same sample labels")
    comparison_sample_index = {
        label: index for index, label in enumerate(comparison.sample_labels)
    }
    comparison_order = np.asarray(
        [comparison_sample_index[label] for label in reference.sample_labels],
        dtype=np.int64,
    )
    reference_count = _selected_component_count(
        reference,
        variance_target=target,
        component_count=component_count,
    )
    comparison_count = _selected_component_count(
        comparison,
        variance_target=target,
        component_count=component_count,
    )
    reference_scores = reference.scores[:, :reference_count]
    comparison_scores = comparison.scores[comparison_order, :comparison_count]
    cka = _linear_cka(reference_scores, comparison_scores)
    distance_correlation = _correlation(
        _rankdata(_pairwise_distances(reference_scores)),
        _rankdata(_pairwise_distances(comparison_scores)),
    )

    metric = any(
        fit.projection_components is not None or fit.metric_identity is not None
        for fit in (reference, comparison)
    )
    feature_reason = _subspace_mismatch(reference, comparison, metric=metric)
    principal_angles: tuple[float, ...] = ()
    minimum_cosine: float | None = None
    rms_sine: float | None = None
    if feature_reason is None and reference_count != comparison_count:
        feature_reason = (
            "variance-target selection retained different subspace dimensions"
        )
    if feature_reason is None:
        # Reconstruction rows C are M-orthonormal. Their stored projection
        # rows C M give the metric cross-Gram without forming the feature metric.
        if reference.projection_components is not None:
            left = reference.projection_components[:reference_count]
            right = comparison.components[:comparison_count]
        else:
            left = reference.components[:reference_count]
            indices = {label: i for i, label in enumerate(comparison.feature_labels)}
            order = [indices[label] for label in reference.feature_labels]
            right = comparison.components[:comparison_count, order]
        singular_values = np.linalg.svd(left @ right.T, compute_uv=False)
        cosines = np.clip(singular_values, 0.0, 1.0)
        cosines[np.isclose(cosines, 1.0, rtol=0.0, atol=1e-12)] = 1.0
        principal_angles = tuple(
            float(value) for value in np.degrees(np.arccos(cosines))
        )
        minimum_cosine = float(np.min(cosines))
        rms_sine = float(np.sqrt(np.mean(1.0 - cosines**2)))

    selection_rule = (
        f"first {component_count} components"
        if component_count is not None
        else f"minimum components reaching {target:.6g} cumulative variance per PCA"
    )
    return PCAStabilityEvidence(
        version=METRIC_PCA_STABILITY_VERSION if metric else PCA_STABILITY_VERSION,
        sample_labels=reference.sample_labels,
        selection_rule=selection_rule,
        variance_target=target,
        reference_component_count=reference_count,
        comparison_component_count=comparison_count,
        reference_retained_variance=float(
            np.sum(reference.explained_variance_ratio[:reference_count])
        ),
        comparison_retained_variance=float(
            np.sum(comparison.explained_variance_ratio[:comparison_count])
        ),
        score_linear_cka=cka,
        score_distance_rank_correlation=distance_correlation,
        feature_subspace_available=feature_reason is None,
        feature_subspace_unavailable_reason=feature_reason,
        principal_angles_degrees=principal_angles,
        minimum_principal_cosine=minimum_cosine,
        rms_principal_sine=rms_sine,
        limitations=(
            "PCA stability describes reproducibility of the fitted numerical shape "
            "structure; it does not establish biological meaning or group separation.",
            "Linear CKA is invariant to orthogonal score rotations and isotropic "
            "scaling; distance-rank correlation is additionally insensitive to "
            "monotone changes in pairwise distance scale.",
            (
                "Principal angles require the same fitted metric, ordered features and "
                "selected dimension. Confirm common coordinate units independently when "
                "the sources do not declare them."
                if metric
                else "Principal angles are withheld unless named feature identity and selected "
                "subspace dimension are shared exactly."
            ),
        ),
    )
