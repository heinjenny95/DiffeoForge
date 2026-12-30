"""The lab uses atlas QC per specimen, with independent channels at cohort level."""

import numpy as np
import pytest
from test_atlas_surface_qc import square

from diffeoforge import atlas_surface_qc as qc
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import TriangleMesh
from diffeoforge.reference_validation_metrics import (
    atlas_validation_residuals,
    metric_fields,
    study_metric_version,
)


def test_full_target_on_dense_surface_with_reordered_faces():
    # 8,000 disjoint triangles. Omission of a target triangle makes its
    # vertices at least one unit away from any remaining triangle.
    vertices = tuple(
        p for i in range(8000)
        for p in ((2. * i, 0., 0.), (2. * i + 1., 0., 0.), (2. * i, 1., 0.))
    )
    faces = tuple((i, i + 1, i + 2) for i in range(0, len(vertices), 3))
    mesh = TriangleMesh(vertices, faces)
    reordered = TriangleMesh(vertices, faces[::-1])
    pooled, rows = atlas_validation_residuals([
        ("self", mesh, mesh), ("reordered", mesh, reordered),
    ])
    assert max(pooled, *dict(rows).values()) < 1e-10


def test_one_sided_defect_and_two_different_replicates_match_atlas_exactly():
    original = square()
    extra = ((.1, .1, .25), (.5, .1, .25), (.1, .5, .25))
    missing = TriangleMesh(original.vertices + extra, (*original.triangles, (4, 5, 6)))
    sloped = square(split=True)
    sloped = TriangleMesh((*sloped.vertices[:-1], (.24, .4, .3)), sloped.triangles)
    for pair in [(original, missing), (missing, original), (original, sloped)]:
        expected = qc.surface_qc(*pair)
        score, rows = atlas_validation_residuals([("specimen", *pair)])
        assert score == dict(rows)["specimen"] == expected["p95"]
        if sloped is pair[1]:
            assert expected["repeats"][0]["p95"] != expected["repeats"][1]["p95"]
        else:
            assert score == 0.25


def test_cohort_quantiles_keep_directions_and_seeds_separate(monkeypatch):
    # Only the last direction of replicate 2 carries a signal. Pooling
    # directions or repeats dilutes it below 5%. A quantile of individual
    # scores also gives a different result from the pooled quantile.
    n = qc.SAMPLES
    zero = np.zeros(n)
    high = np.zeros(n)
    high[:n // 6] = 4.
    values = (zero, zero, high)

    def samples(pairs):
        for (index, _), v in zip(pairs, values, strict=True):
            assert values[index] is v
            yield 1., [zero, zero], [zero, v]

    monkeypatch.setattr(qc, "surface_distance_samples", samples)
    updates = []
    pooled, rows = atlas_validation_residuals(
        [(str(i), i, i) for i in range(3)], lambda *args: updates.append(args),
    )
    assert updates == [(str(i), i + 1, 3) for i in range(3)]
    assert rows == (("0", 0.), ("1", 0.), ("2", 4.))
    assert pooled == 4. == np.quantile(np.concatenate(values), .95)


def test_incomplete_measurement_cannot_fall_back_to_vertex_metric(monkeypatch):
    def incomplete(pairs):
        yield 1., [np.zeros(qc.SAMPLES)], [np.zeros(qc.SAMPLES)]

    monkeypatch.setattr(qc, "surface_distance_samples", incomplete)
    with pytest.raises(ConfigurationError, match="Incomplete"):
        atlas_validation_residuals([("x", square(), square())])


@pytest.mark.parametrize("key", ["study_version", "holdout_study_version"])
def test_study_protocol_cannot_change_mid_study(key):
    assert study_metric_version({key: "0.1"}, key) == "0.2"
    current = {key: "0.2", **metric_fields()}
    assert study_metric_version(current, key) == "0.3"
    changed = {key: "0.2", **metric_fields()}
    changed["surface_metric"]["specimen"]["seeds"][1] += 1
    for invalid in (
        {key: "0.2"}, {**current, key: "0.1"}, changed,
        {**current, "metric_version": "0.2"}, {key: "0.1", "metric_version": None},
    ):
        with pytest.raises(ConfigurationError, match="surface metric"):
            study_metric_version(invalid, key)
