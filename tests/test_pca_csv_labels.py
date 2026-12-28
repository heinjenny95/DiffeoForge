"""Regression coverage for reversible PCA identities using public synthetic data."""

import csv
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml
from test_r_export import _unpack
from test_reference_pca import _completed_reference_run

from diffeoforge.analysis.pca import principal_component_analysis
from diffeoforge.analysis.pca_artifacts import write_pca_artifacts
from diffeoforge.desktop.reference_result_review import review_reference_result
from diffeoforge.mesh import sha256_file
from diffeoforge.r_export import export_pca_to_r
from diffeoforge.reference_pca import (
    REFERENCE_PCA_MANIFEST,
    REFERENCE_PCA_SIDECAR,
    ReferencePCAError,
    verify_reference_pca_bundle,
    write_reference_pca_bundle,
)

SUBJECTS = ["'-A.vtk", "-A.vtk", "other.vtk"]


def _rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def test_saved_pca_rows_recover_exact_labels_and_values(tmp_path):
    samples = ["-A.vtk", "'-A.vtk", "''-A.vtk", 'Ä, "two".vtk']
    features = ["=x", "'=x", "''=x", "left\rright", "'plain"]
    pca = principal_component_analysis(
        np.array([[1, 4, -2, 1, 0], [3, 0, 7, 6, 1], [1, 2, 5, 1, 4], [4, -2, 0, 2, 4]], float),
        feature_space="synthetic",
        sample_labels=samples,
        feature_labels=features,
        n_components=2,
    )
    paths = write_pca_artifacts(tmp_path, pca)
    for key, column, labels, expected in (
        ("scores_path", "subject_label", samples, pca.scores),
        ("loadings_path", "feature_label", features, pca.components.T),
        ("mean_path", "feature_label", features, pca.mean[:, None]),
    ):
        rows = _rows(tmp_path / paths[key])
        assert [row[column].removeprefix("'") for row in rows] == labels
        assert rows[0][column] == "'" + labels[0]
        fields = ["mean"] if key == "mean_path" else ["PC1", "PC2"]
        np.testing.assert_array_equal([[float(row[k]) for k in fields] for row in rows], expected)
    summary = json.loads((tmp_path / paths["summary_path"]).read_bytes())
    assert summary["csv_text_encoding"] == "apostrophe-v2"
    assert summary["sample_labels"] == samples
    assert summary["feature_labels"] == features


@pytest.fixture
def reference_run(tmp_path):
    examples = Path(__file__).parents[1] / "examples"
    meshes = examples / "synthetic/meshes"
    subjects = tmp_path / "subjects"
    subjects.mkdir()
    for index, name in enumerate(SUBJECTS, 1):
        shutil.copyfile(meshes / f"subject-{index:02}.vtk", subjects / name)
    config = yaml.safe_load((examples / "minimal-atlas.yaml").read_text(encoding="utf-8"))
    config["input"].update(
        directory=str(subjects), template=str(meshes / "template.vtk"), subject_pattern="*.vtk"
    )
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return _completed_reference_run(tmp_path, config_path=path)


def _rehash(bundle):
    manifest_path = bundle / REFERENCE_PCA_MANIFEST
    manifest = json.loads(manifest_path.read_bytes())
    for record in manifest["artifacts"]:
        path = bundle / record["path"]
        record.update(bytes=path.stat().st_size, sha256=sha256_file(path))
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (bundle / REFERENCE_PCA_SIDECAR).write_text(sha256_file(manifest_path) + "\n", encoding="ascii")


@pytest.mark.parametrize("legacy", [False, True], ids=["current", "archived"])
def test_reference_csv_encoding_is_bound_to_summary(reference_run, tmp_path, legacy):
    bundle = write_reference_pca_bundle(reference_run)
    scores = bundle / "analysis/pca-scores.csv"
    momenta = bundle / "parameters/momenta.csv"
    summary = bundle / "analysis/pca-summary.json"
    expected = ["''-A.vtk", "'-A.vtk", "other.vtk"]
    if legacy:
        # Archived tables used the same spelling for the first two subjects.
        document = json.loads(summary.read_bytes())
        document.pop("csv_text_encoding", None)
        summary.write_text(json.dumps(document), encoding="utf-8")
        for path in (scores, momenta):
            data = path.read_bytes().replace(b"''-A.vtk", b"'-A.vtk")
            path.write_bytes(data.replace(b"\r\n", b"\n"))
        _rehash(bundle)
        expected[0] = expected[1]

    saved = _rows(scores)
    assert [r["subject_label"] for r in saved] == expected
    assert [r["subject_label"] for r in _rows(momenta)] == [s for s in expected for _ in range(2)]
    verified = verify_reference_pca_bundle(bundle, source_run=reference_run)
    assert list(verified.pca.sample_labels) == SUBJECTS

    review = review_reference_result(reference_run, create_pca_if_missing=False)
    _unpack(export_pca_to_r(review, tmp_path / "pca.zip"), tmp_path / "R")
    assert [r["subject_label"] for r in _rows(tmp_path / "R/specimens.csv")] == SUBJECTS
    assert _rows(tmp_path / "R/scores.csv") == [
        {**row, "subject_label": label} for row, label in zip(saved, SUBJECTS, strict=True)
    ]

    # Substituting the other encoding must fail even with a matching inventory.
    original = b"'-A.vtk" if legacy else b"''-A.vtk"
    replacement = b"''-A.vtk" if legacy else b"'-A.vtk"
    scores.write_bytes(scores.read_bytes().replace(original, replacement, 1))
    _rehash(bundle)
    with pytest.raises(ReferencePCAError, match="PCA scores identity"):
        verify_reference_pca_bundle(bundle, source_run=reference_run)


@pytest.mark.parametrize("encoding", [None, "unknown"])
def test_explicit_invalid_encoding_cannot_select_legacy(reference_run, encoding):
    bundle = write_reference_pca_bundle(reference_run)
    summary = bundle / "analysis/pca-summary.json"
    document = json.loads(summary.read_bytes())
    document["csv_text_encoding"] = encoding
    summary.write_text(json.dumps(document), encoding="utf-8")
    _rehash(bundle)
    with pytest.raises(ReferencePCAError, match="CSV text encoding"):
        verify_reference_pca_bundle(bundle)


def test_rehashed_momenta_cannot_collapse_subjects(reference_run):
    bundle = write_reference_pca_bundle(reference_run)
    momenta = bundle / "parameters/momenta.csv"
    momenta.write_bytes(momenta.read_bytes().replace(b"''-A.vtk", b"'-A.vtk"))
    _rehash(bundle)
    with pytest.raises(ReferencePCAError, match="Momenta CSV"):
        verify_reference_pca_bundle(bundle)
