from __future__ import annotations

import csv
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import diffeoforge.atlas_comparison as comparison_module
from diffeoforge.analysis.pca import principal_component_analysis
from diffeoforge.analysis.pca_stability import compare_pca_stability
from diffeoforge.atlas_comparison import (
    AtlasComparisonError,
    verify_atlas_comparison,
    write_atlas_comparison,
)
from diffeoforge.cli import main
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata

ROOT = Path(__file__).parents[1]
TEMPLATE = ROOT / "examples" / "synthetic" / "meshes" / "template.vtk"


def _sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    qc_selected: bool = False,
    units=("millimeter", "millimeter"),
    engines=("deformetrica_reference", "deformetrica_reference"),
):
    labels = tuple(f"subject-{index:02d}.vtk" for index in range(6))
    features = np.asarray(
        [(index, index**2 * 0.1, (-1) ** index * 0.2) for index in range(6)],
        dtype=np.float64,
    )
    pcas = {
        "first": principal_component_analysis(
            features,
            feature_space="momenta:test",
            sample_labels=labels,
        ),
        "second": principal_component_analysis(
            (features[1:] if qc_selected else features) * 1.02,
            feature_space="momenta:test",
            sample_labels=labels[1:] if qc_selected else labels,
        ),
    }
    mesh = read_vtk_polydata(TEMPLATE)
    reviews = {}
    atlas_by_run = {}
    for source_index, name in enumerate(("first", "second")):
        run = (tmp_path / name).resolve()
        bundle = run / (
            f"reference-pca-qc-{'0' * 64}" if qc_selected and name == "second" else "bundle"
        )
        bundle.mkdir(parents=True)
        atlas = run / "atlas.vtk"
        write_vtk_polydata(
            atlas,
            tuple(
                (x + source_index * 0.002, y, z)
                for x, y, z in mesh.vertices
            ),
            mesh.triangles,
        )
        reviews[run] = SimpleNamespace(
            run_directory=run,
            project_name=name,
            engine_route=engines[source_index],
            units=units[source_index],
            workflow_manifest_path=run / "workflow.json",
            workflow_manifest_sha256=("a" if name == "first" else "b") * 64,
            bundle_directory=bundle,
            bundle_manifest_path=bundle / "manifest.json",
            bundle_manifest_sha256=("c" if name == "first" else "d") * 64,
            optimizer_converged=True,
            optimizer_termination_reason="criterion_met",
            optimizer_cycles_completed=12,
            optimizer_max_cycles=50,
            execution_duration_seconds=100.0 + source_index,
            registration_qc=tuple(
                SimpleNamespace(
                    subject_name=label,
                    residual_p95=0.1 + index * 0.01 + source_index * 0.002,
                )
                for index, label in enumerate(labels)
            ),
        )
        atlas_by_run[run] = atlas

    monkeypatch.setattr(
        comparison_module,
        "_review",
        lambda path: reviews[Path(path).resolve()],
    )
    monkeypatch.setattr(
        comparison_module,
        "_review_recorded_source",
        lambda source: reviews[Path(source["run_directory"]).resolve()],
    )
    monkeypatch.setattr(
        comparison_module,
        "_pca",
        lambda review: replace(pcas[review.project_name], coordinate_units=review.units),
    )
    monkeypatch.setattr(
        comparison_module,
        "verify_result_artifact",
        lambda review, key: atlas_by_run[review.run_directory],
    )
    return reviews


def test_atlas_comparison_reports_templates_residuals_outliers_and_pca(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reviews = _sources(tmp_path, monkeypatch)
    destination = tmp_path / "comparison"

    write_atlas_comparison(
        tmp_path / "first",
        tmp_path / "second",
        destination,
        first_label="Deformetrica baseline",
        second_label="Deformetrica more-local",
        created_at="2026-08-30T14:00:00+00:00",
    )
    report = verify_atlas_comparison(destination)

    assert report["estimated_template_distance"]["available"] is True
    assert report["estimated_template_distance"]["ordered_vertex_p95"] == pytest.approx(
        0.002
    )
    assert report["registration_residuals"]["paired"]["subject_count"] == 6
    assert report["high_residual_subject_overlap"]["jaccard"] == pytest.approx(1.0)
    assert report["pca_stability"]["score_linear_cka"] == pytest.approx(1.0)
    assert "does not select" in report["scientific_boundary"]
    assert set(report["sources"]) == {"first", "second"}
    assert len(reviews) == 2


def test_comparison_keeps_full_atlas_residuals_but_requires_matching_pca_cohorts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sources(tmp_path, monkeypatch, qc_selected=True)
    destination = tmp_path / "comparison"
    write_atlas_comparison(tmp_path / "first", tmp_path / "second", destination)
    report = verify_atlas_comparison(destination)

    assert report["registration_residuals"]["paired"]["subject_count"] == 6
    assert report["pca_stability"]["available"] is False
    assert report["pca_cohorts"]["second"]["pca_subject_count"] == 5
    assert report["pca_cohorts"]["second"]["excluded_from_pca"] == ["subject-00.vtk"]


def test_atlas_comparison_rejects_changed_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sources(tmp_path, monkeypatch)
    destination = tmp_path / "comparison"
    write_atlas_comparison(tmp_path / "first", tmp_path / "second", destination)
    html_path = destination / "atlas-comparison.html"
    html_path.write_text(html_path.read_text(encoding="utf-8") + "changed", encoding="utf-8")

    with pytest.raises(AtlasComparisonError, match="artifact changed"):
        verify_atlas_comparison(destination)


@pytest.mark.parametrize("reverse", [False, True])
def test_paired_residual_counts_are_disjoint_at_roundoff(tmp_path, monkeypatch, reverse):
    first, second = _sources(tmp_path, monkeypatch).values()
    for row in first.registration_qc:
        row.residual_p95 = 0.1
    for row, value in zip(
        second.registration_qc,
        (0.1, np.nextafter(0.1, 0), np.nextafter(0.1, 1), 0.1 + 9e-16, 0.1 - 2e-15, 0.2),
        strict=True,
    ):
        row.residual_p95 = value
    left, right = (second, first) if reverse else (first, second)
    target = write_atlas_comparison(left.run_directory, right.run_directory, tmp_path / "pair")
    paired = verify_atlas_comparison(target)["registration_residuals"]["paired"]
    assert paired["equal_count"] == 4
    assert paired["first_lower_count"] == paired["second_lower_count"] == 1
    assert sum(paired[k] for k in ("equal_count", "first_lower_count", "second_lower_count")) == 6


def test_atlas_comparison_cli_makes_no_automatic_winner_claim(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _sources(tmp_path, monkeypatch)
    destination = tmp_path / "cli-comparison"

    assert (
        main(
            [
                "atlas-compare",
                str(tmp_path / "first"),
                str(tmp_path / "second"),
                "--output",
                str(destination),
                "--first-label",
                "Sobolev",
                "--second-label",
                "Euclidean",
            ]
        )
        == 0
    )
    assert "No automatic winner was selected" in capsys.readouterr().out
    assert main(["atlas-compare-verify", str(destination)]) == 0
    assert "exactly recomputed" in capsys.readouterr().out


def _csv_rows(target):
    with (target / comparison_module.ATLAS_COMPARISON_SUBJECTS).open(
        encoding="utf-8", newline=""
    ) as stream:
        return list(csv.reader(stream, strict=True))


def test_atlas_csv_keeps_signed_differences_numeric_and_text_safe(tmp_path, monkeypatch):
    first, second = _sources(tmp_path, monkeypatch).values()
    for review in (first, second):
        review.registration_qc[0].subject_name = "-001"
    second.registration_qc[1].residual_p95 = 0.06
    target = write_atlas_comparison(
        first.run_directory, second.run_directory, tmp_path / "pair",
        first_label="=first", second_label="+second",
    )
    header, *rows = _csv_rows(target)
    for row, left, right in zip(rows, first.registration_qc, second.registration_qc, strict=True):
        assert float(row[3]) == left.residual_p95 - right.residual_p95
        assert float(row[1]) == left.residual_p95
        assert float(row[2]) == right.residual_p95
    assert rows[0][0] == "'-001"
    assert header[1:3] == ["'=first", "'+second"]


@pytest.mark.parametrize(("controls", "units"), [("b", "mm"), ("a", "cm")])
def test_cartesian_atlas_angles_require_matching_controls_and_units(
    tmp_path, monkeypatch, controls, units,
):
    pca = principal_component_analysis(
        np.array([[0.0], [1.0], [3.0]]), feature_space="test",
    )

    def verified_bundle(directory):
        manifest = {"inputs": {"control_points": {"sha256": directory.name * 64}}}
        return SimpleNamespace(manifest=manifest, pca=pca)

    monkeypatch.setattr(comparison_module, "verify_reference_pca_bundle", verified_bundle)

    def fit(control_hash, unit):
        path = tmp_path / f"{unit}.json"
        path.write_text(json.dumps({"effective_config": {"input": {"units": unit}}}))
        review = SimpleNamespace(
            engine_route="deformetrica_reference",
            workflow_manifest_path=path,
            workflow_manifest_sha256=sha256_file(path),
            bundle_directory=tmp_path / control_hash,
        )
        return comparison_module._pca(review)

    evidence = compare_pca_stability(fit("a", "mm"), fit(controls, units))
    assert evidence.score_linear_cka == pytest.approx(1.0)
    assert not evidence.feature_subspace_available
    assert evidence.principal_angles_degrees == ()
