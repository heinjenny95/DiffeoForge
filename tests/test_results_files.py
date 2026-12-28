"""The Explorer view must preserve the identity of each verified specimen."""

import csv
import json
from dataclasses import replace
from io import StringIO

import pytest
from test_reference_pca import _completed_reference_run

from diffeoforge.desktop.reference_result_review import review_reference_result
from diffeoforge.desktop.result_review import ModernResultReviewError
from diffeoforge.desktop.results_files import _reconstruction_names, result_files
from diffeoforge.reference_pca import load_reference_momenta, write_reference_pca_bundle
from diffeoforge.scientific_csv import decode_csv_text_cell


def _rows(payload):
    return list(csv.DictReader(StringIO(payload.decode(), newline="")))


def test_one_component_plot_names_only_the_axis_shown(tmp_path):
    run = _completed_reference_run(tmp_path)
    decisions = dict.fromkeys(load_reference_momenta(run).subject_labels[2:], "fail")
    bundle = write_reference_pca_bundle(
        run, run / "analysis" / "two-subjects",
        qc_cohort={"decisions": decisions, "review_sha256": "a" * 64},
    )
    review = review_reference_result(run, bundle_directory=bundle)
    files = result_files(review, decisions)
    assert files["PCA/PC1.svg"] is review.artifact("pca-score-plot")
    assert all("PC2" not in name for name in files)


def test_files_keep_full_atlas_but_export_only_the_actual_pca_cohort(tmp_path):
    run = _completed_reference_run(tmp_path)
    a, b, c, d, e = load_reference_momenta(run).subject_labels
    decisions = {b: "fail", c: "uncertain", d: "fail", e: "pass"}
    bundle = write_reference_pca_bundle(
        run,
        run / "analysis" / "reviewed-pca",
        qc_cohort={"decisions": decisions, "review_sha256": "a" * 64},
    )
    review = review_reference_result(run, bundle_directory=bundle)
    files = result_files(review, decisions)

    assert files["Atlas/Atlas template.vtk"] is review.artifact("estimated-template")
    assert files["Atlas/Momenta.csv"] is review.artifact("reference-momenta-table")
    assert files["Atlas/Control points.csv"] is review.artifact("reference-control-points-table")
    assert files["Atlas/Convergence.csv"] is review.artifact("reference-convergence")
    assert files["PCA/Scores.csv"] is review.artifact("pca-scores")
    assert files["PCA/Loadings.csv"] is review.artifact("pca-loadings")
    assert files["PCA/PC1 vs PC2.svg"] is review.artifact("pca-score-plot")
    assert "PCA/PC2 vs PC3.svg" not in files
    assert all(not name.endswith((".json", ".log", ".vtk.vtk")) for name in files)
    assert all(
        path not in files.values()
        for path in (
            review.artifact("reference-terminal-log"),
            review.artifact("subject-original-1"),
        )
    )
    table = {row["Specimen"]: row for row in _rows(files["Quality control.csv"])}
    assert [table[s]["Visual decision"] for s in (a, b, c, d, e)] == [
        "Unreviewed",
        "Implausible",
        "Uncertain",
        "Implausible",
        "Plausible",
    ]
    assert {s for s, row in table.items() if row["Included in PCA"] == "Yes"} == {a, c, e}
    for item in review.registration_qc:
        row = table[item.subject_name]
        assert row["Metric"] == review.registration_qc_metric_label
        assert float(row["P95"]) == item.residual_p95
        assert float(row["P95 (% of target diagonal)"]) == item.surface_qc["p95_percent"]
        assert files[row["Reconstruction"]] is review.artifact(item.reconstruction_artifact_key)
    summary = json.loads(review.artifact("pca-summary").path.read_bytes())
    rows = _rows(files["PCA/Explained variance.csv"])
    assert [row["Component"] for row in rows] == ["PC1", "PC2"]
    assert [float(row["Variance"]) for row in rows] == summary["explained_variance"]
    assert [float(row["Fraction explained"]) for row in rows] == summary["explained_variance_ratio"]
    text = files["Read me.txt"].decode()
    assert "3 of 5" in text and review.pca_method_label in text
    assert review.project_name in text and str(tmp_path) not in text
    assert "Last logged iteration" in text and "tolerance threshold" in text


def test_short_names_handle_reserved_devices_unicode_and_case_insensitive_collisions():
    ids = {
        "specimen.vtk",
        "Specimen.vtk.vtk",
        "SPECIMEN (2).vtk",
        "COM¹.aux.vtk",
        "NUL.vtk",
        "E\u0301té.vtk",
        "Été.vtk",
        "森林 01.vtk",
        "foo.. .vtk",
        r"..\a:b?",
        "index.vtk",
        "ındex.vtk",
        "...",
        "🦕" * 200 + "_12345.vtk",
        "MESH_01.vtk",
    }
    names = _reconstruction_names(ids)
    assert len({path.upper().casefold() for path in names.values()}) == len(ids)
    assert names["MESH_01.vtk"] == "Reconstructions/MESH_01.vtk"
    assert names["🦕" * 200 + "_12345.vtk"].endswith("_12345.vtk")
    assert names["森林 01.vtk"] == "Reconstructions/森林 01.vtk"
    assert names["NUL.vtk"] == "Reconstructions/_NUL.vtk"
    assert names["COM¹.aux.vtk"] == "Reconstructions/_COM¹.aux.vtk"
    for path in names.values():
        folder, name = path.split("/")
        assert folder == "Reconstructions"
        assert name.endswith(".vtk") and not name.lower().endswith(".vtk.vtk")
        assert len(name.encode()) < 256 and not name.startswith(".")
        assert not set(name).intersection('<>:"/\\|?*')


def test_review_changes_and_spreadsheet_labels(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path)
    write_reference_pca_bundle(run)
    review = review_reference_result(run, legacy_qc=True)
    with pytest.raises(ModernResultReviewError, match="completed"):
        result_files(replace(review, pca_pending=True), {})
    with pytest.raises(ModernResultReviewError, match="cohort"):
        result_files(review, {review.registration_qc[0].subject_name: "fail"})
    with pytest.raises(ModernResultReviewError, match="cohort"):
        result_files(review, {"unknown.vtk": "pass"})

    items = list(review.registration_qc)
    subjects = ["=A1.vtk", "'=A1.vtk", " @X.vtk"]
    for index, name in enumerate(subjects):
        items[index] = replace(items[index], subject_name=name)
    files = result_files(replace(review, registration_qc=tuple(items)), {})
    rows = _rows(files["Quality control.csv"])
    assert all("nearest-vertex" in row["Metric"] for row in rows)
    assert all(not row["P95 (% of target diagonal)"] for row in rows)
    identifiers = [row["Specimen"] for row in rows][:3]
    assert all(value.startswith("'") for value in identifiers)
    assert [decode_csv_text_cell(value) for value in identifiers] == subjects

    with monkeypatch.context() as legacy:
        legacy.setattr("diffeoforge.desktop.results_files.legacy_pca_csv", lambda _: True)
        with pytest.raises(ModernResultReviewError, match="incompatible CSV"):
            result_files(replace(review, registration_qc=tuple(items)), {})

    review.artifact("pca-summary").path.write_text("{}")
    with pytest.raises(ModernResultReviewError, match="changed"):
        result_files(review, {})
