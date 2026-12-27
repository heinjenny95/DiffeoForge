"""Regression tests for comparisons with fewer momenta features than subjects."""

import csv
import shutil
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import yaml
from test_reference_pca import _completed_reference_run

import diffeoforge.reference_shape_space_comparison as comparison
from diffeoforge.reference_pca import (
    CARTESIAN_REFERENCE_PCA_METHOD_ID,
    REFERENCE_PCA_METHOD_IDS,
    _reference_pca,
    load_reference_momenta,
)


@pytest.mark.parametrize(
    ("subjects", "points", "limit"),
    [(8, 2, 6), (20, 3, 9), (10, 10, 9), (2, 5, 1)],
)
def test_linear_comparison_matches_reference_pca(tmp_path, subjects, points, limit):
    rng = np.random.default_rng(42)
    inputs = replace(
        load_reference_momenta(_completed_reference_run(tmp_path)),
        subject_labels=tuple(f"subject-{i}" for i in range(subjects)),
        momenta=rng.normal(size=(subjects, points, 3)),
        control_points=rng.normal(size=(points, 3)),
    )
    manifest, scores = comparison._comparison_payload(
        inputs,
        created_at="2026-09-02T12:00:00+00:00",
        maximum_exported_components=subjects,
        method_ids=REFERENCE_PCA_METHOD_IDS,
    )
    assert manifest["analysis"]["full_dimensions"] == subjects - 1
    for method in manifest["methods"]:
        method_id = method["method_id"]
        pca, _ = _reference_pca(inputs, method_id=method_id, pca_components=None)
        assert method["available_dimensions"] == pca.number_of_components == limit
        np.testing.assert_allclose(scores[method_id], pca.scores)
        with pytest.raises(ValueError, match=f"between 1 and {limit}"):
            _reference_pca(inputs, method_id=method_id, pca_components=limit + 1)


@pytest.mark.parametrize(
    "selected",
    [(comparison.TANGENT_PCOA_METHOD_ID,), (CARTESIAN_REFERENCE_PCA_METHOD_ID,)],
)
def test_small_export_without_default_still_fits_metric_reference(tmp_path, selected):
    inputs = load_reference_momenta(_completed_reference_run(tmp_path))
    inputs = replace(
        inputs, momenta=inputs.momenta[:, :1], control_points=inputs.control_points[:1],
    )
    manifest, scores = comparison._comparison_payload(
        inputs,
        created_at="2026-09-02T12:00:00+00:00",
        maximum_exported_components=2,
        method_ids=selected,
    )
    assert tuple(scores) == selected
    assert scores[selected[0]].shape == (5, 2)
    assert manifest["default_decision"]["status"] == "selected_methods_completed"


def test_coincident_controls_allow_a_lower_metric_rank(tmp_path):
    inputs = load_reference_momenta(_completed_reference_run(tmp_path, three_components=True))
    inputs = replace(inputs, control_points=np.zeros_like(inputs.control_points))
    manifest, scores = comparison._comparison_payload(
        inputs,
        created_at="2026-09-02T12:00:00+00:00",
        maximum_exported_components=4,
        method_ids=(*comparison.QUICK_METHOD_IDS, CARTESIAN_REFERENCE_PCA_METHOD_ID),
    )
    assert scores[comparison.DEFAULT_METHOD_ID].shape == (5, 3)
    assert scores[CARTESIAN_REFERENCE_PCA_METHOD_ID].shape == (5, 4)
    assert manifest["default_decision"]["status"] == "validated_for_default"


@pytest.mark.parametrize("method_id", REFERENCE_PCA_METHOD_IDS)
def test_cache_with_valid_export_width_but_impossible_linear_dimension_is_rejected(
    tmp_path, method_id,
):
    inputs = load_reference_momenta(_completed_reference_run(tmp_path))
    options = {
        "created_at": "2026-09-02T12:00:00+00:00",
        "maximum_exported_components": 2,
        "method_ids": (method_id,),
    }
    manifest, scores = comparison._comparison_payload(inputs, **options)
    method = manifest["methods"][0]
    assert method["available_dimensions"] == 4
    assert scores[method_id].shape == (5, 2)
    fewer_features = replace(
        inputs, momenta=inputs.momenta[:, :1], control_points=inputs.control_points[:1],
    )
    with pytest.raises(comparison.ReferenceShapeSpaceComparisonError, match="dimension is invalid"):
        comparison._comparison_payload(
            fewer_features,
            cached_methods={method_id: (method, scores[method_id])},
            **options,
        )


def test_feature_limited_comparison_verifies_and_resumes_with_independent_ranks(
    tmp_path, monkeypatch,
):
    examples = Path(__file__).parents[1] / "examples"
    config = yaml.safe_load((examples / "minimal-atlas.yaml").read_text(encoding="utf-8"))
    meshes = tmp_path / "meshes"
    shutil.copytree(examples / "synthetic" / "meshes", meshes)
    for index in range(6, 9):
        shutil.copyfile(meshes / f"subject-0{index - 5}.vtk", meshes / f"subject-0{index}.vtk")
    config["input"].update(directory=str(meshes), template=str(meshes / "template.vtk"))
    config_path = tmp_path / "atlas.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    run = _completed_reference_run(tmp_path, config_path=config_path, three_components=True)
    expected = {
        comparison.DEFAULT_METHOD_ID: 6,
        comparison.TANGENT_PCOA_METHOD_ID: 3,
        CARTESIAN_REFERENCE_PCA_METHOD_ID: 6,
        "rbf_kpca_gamma_1": 7,
    }

    def compare(destination):
        path = comparison.write_reference_shape_space_comparison(
            run, tmp_path / destination, method_ids=tuple(expected),
        )
        return comparison.verify_reference_shape_space_comparison(path).manifest

    first = compare("fresh")
    assert first["analysis"]["exported_score_dimensions"] == 7
    assert first["default_decision"]["status"] == "validated_for_default"
    assert {m["method_id"]: m["available_dimensions"] for m in first["methods"]} == expected
    with (tmp_path / "fresh" / "scores.csv").open(encoding="utf-8", newline="") as stream:
        counts = Counter(row["method_id"] for row in csv.DictReader(stream))
    assert counts == {key: 8 * value for key, value in expected.items()}

    def no_refit(*args, **kwargs):
        pytest.fail("A completed comparison must reuse the cached method results")

    monkeypatch.setattr(comparison, "lddmm_metric_momenta_pca", no_refit)
    resumed = compare("resumed")
    assert resumed["methods"] == first["methods"]
    assert resumed["default_decision"] == first["default_decision"]
    assert resumed["agreement_analysis"] == first["agreement_analysis"]
