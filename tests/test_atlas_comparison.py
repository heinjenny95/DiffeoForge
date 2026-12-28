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
from diffeoforge.atlas_surface_qc import definition
from diffeoforge.cli import main
from diffeoforge.desktop.atlas_qc import SURFACE_LABEL, VERTEX_LABEL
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
            registration_qc_definition=None if engines[source_index] == "modern" else definition(),
            registration_qc_metric_label=(
                "attachment residual" if engines[source_index] == "modern" else SURFACE_LABEL
            ),
            registration_qc=tuple(
                SimpleNamespace(
                    subject_name=label,
                    residual_p95=0.1 + index * 0.01 + source_index * 0.002,
                    surface_qc={
                        "target_to_reconstruction_p95": 0.1 + index * 0.01 + source_index * 0.002,
                        "reconstruction_to_target_p95": 0.1,
                        "target_diagonal": 10.0,
                        "p95_percent": (0.1 + index * 0.01 + source_index * 0.002) * 10,
                    },
                )
                for index, label in enumerate(labels)
            ),
        )
        if engines[source_index] == "modern":
            for item in reviews[run].registration_qc:
                item.surface_qc = None
        atlas_by_run[run] = atlas

    monkeypatch.setattr(
        comparison_module,
        "_review",
        lambda path: reviews[Path(path).resolve()],
    )
    monkeypatch.setattr(
        comparison_module,
        "_review_recorded_source",
        lambda source, **kwargs: reviews[Path(source["run_directory"]).resolve()],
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

    assert report["comparison_version"] == "0.4"
    assert report["sources"]["first"]["registration_metric"] == definition()["version"]
    assert report["estimated_template_distance"]["available"] is True
    assert report["estimated_template_distance"]["ordered_vertex_p95"] == pytest.approx(
        0.002
    )
    assert report["registration_residuals"]["paired"]["subject_count"] == 6
    assert report["registration_residuals"]["first"]["distance_definition"] == definition()
    with (destination / "subject-residual-comparison.csv").open(encoding="utf-8") as file:
        row = next(csv.DictReader(file))
    assert float(row["first_minus_second"]) == pytest.approx(-0.002)
    assert float(row["first_p95_percent"]) == pytest.approx(1.0)
    assert row["first_metric_version"] == definition()["version"]
    assert row["first_metric"] == SURFACE_LABEL
    assert float(row["first_target_to_reconstruction_p95"]) == pytest.approx(0.1)
    assert float(row["second_reconstruction_to_target_p95"]) == pytest.approx(0.1)
    assert report["high_residual_subject_overlap"]["jaccard"] == pytest.approx(1.0)
    assert report["pca_stability"]["score_linear_cka"] == pytest.approx(1.0)
    assert "does not select" in report["scientific_boundary"]
    assert set(report["sources"]) == {"first", "second"}
    assert len(reviews) == 2


@pytest.mark.parametrize("old_engine", ["deformetrica_reference", "modern"])
def test_comparison_keeps_mixed_residuals_separate(tmp_path, monkeypatch, old_engine):
    reviews = _sources(tmp_path, monkeypatch)
    first = reviews[(tmp_path / "first").resolve()]
    first.engine_route = old_engine
    if old_engine == "modern":
        _set_attachment(first)
    first.registration_qc_metric_label = (
        VERTEX_LABEL if old_engine == "deformetrica_reference" else "attachment residual"
    )
    first.registration_qc_definition = None
    for item in first.registration_qc:
        item.surface_qc = None
    destination = tmp_path / "comparison"
    write_atlas_comparison(tmp_path / "first", tmp_path / "second", destination)
    report = verify_atlas_comparison(destination)
    residuals = report["registration_residuals"]
    assert not residuals["metrics_match"]
    assert residuals["paired"] is None
    assert report["high_residual_subject_overlap"] is None
    assert report["pca_stability"]["available"]
    with (destination / "subject-residual-comparison.csv").open(encoding="utf-8") as file:
        row = next(csv.DictReader(file))
    assert row["first_metric"] == first.registration_qc_metric_label
    assert row["second_metric"] == SURFACE_LABEL
    assert row["first_p95_percent"] == row["first_minus_second"] == ""
    text = (destination / "atlas-comparison.html").read_text(encoding="utf-8")
    assert first.registration_qc_metric_label in text and SURFACE_LABEL in text
    assert "Residual definitions differ" in text


def test_comparison_replays_original_v01_files(tmp_path, monkeypatch):
    reviews = _sources(tmp_path, monkeypatch)
    for review in reviews.values():
        review.registration_qc_metric_label = VERTEX_LABEL
        review.registration_qc_definition = None
        for item in review.registration_qc:
            item.surface_qc = None
    destination = tmp_path / "comparison"
    # Generate with the old schema and verify again under the current version.
    with monkeypatch.context() as legacy:
        legacy.setattr(comparison_module, "ATLAS_COMPARISON_VERSION", "0.1")
        write_atlas_comparison(tmp_path / "first", tmp_path / "second", destination)
    original = json.loads((destination / "atlas-comparison.json").read_text("utf-8"))
    assert "metrics_match" not in original["registration_residuals"]
    assert verify_atlas_comparison(destination) == original


@pytest.mark.parametrize("vertex", [False, True])
def test_comparison_replays_original_v02_files(tmp_path, monkeypatch, capsys, vertex):
    a, b = _sources(tmp_path, monkeypatch, units=("millimeter", "centimeter")).values()
    if vertex:
        a.registration_qc_metric_label = VERTEX_LABEL
        a.registration_qc_definition = None
        for row in a.registration_qc:
            row.surface_qc = None
    b.registration_qc[0].residual_p95 = np.nextafter(0.1, 1)
    with monkeypatch.context() as legacy:
        legacy.setattr(comparison_module, "ATLAS_COMPARISON_VERSION", "0.2")
        target = write_atlas_comparison(a.run_directory, b.run_directory, tmp_path / "old")
    original = {p: p.read_bytes() for p in target.iterdir()}
    report = verify_atlas_comparison(target)
    assert report["comparison_version"] == "0.2"
    assert report["sources"]["second"]["registration_metric"] == definition()["version"]
    residuals = report["registration_residuals"]
    assert "unit" not in residuals["first"]
    header, *rows = _csv_rows(target)
    assert "first_unit" not in header and "first_p95_percent" in header
    if vertex:
        assert report["sources"]["first"]["registration_metric"] == "nearest-vertex-v1"
        assert residuals["paired"] is None and rows[0][3] == ""
    else:
        assert residuals["paired"]["first_lower_count"] == 6
        assert residuals["paired"]["equal_count"] == 1
        assert float(rows[0][3]) == 0.1 - np.nextafter(0.1, 1)
    assert main(["atlas-compare-verify", str(target)]) == 0
    assert "Legacy v0.2" in capsys.readouterr().out
    assert original == {p: p.read_bytes() for p in target.iterdir()}


def test_mixed_metric_versions_block_pairing_even_with_identical_labels(tmp_path, monkeypatch):
    a, b = _sources(tmp_path, monkeypatch).values()
    b.registration_qc_definition = dict(definition(), version="future-surface-protocol")
    target = write_atlas_comparison(a.run_directory, b.run_directory, tmp_path / "pair")
    report = verify_atlas_comparison(target)
    assert report["registration_residuals"]["paired"] is None
    assert report["high_residual_subject_overlap"] is None
    assert all(row[3] == "" for row in _csv_rows(target)[1:])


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


def _set_fixture_csv(target, rows, *, rehash=True):
    """Optionally update the synthetic inventory so verification must recompute the rows."""
    path = target / comparison_module.ATLAS_COMPARISON_SUBJECTS
    manifest_path = target / comparison_module.ATLAS_COMPARISON_MANIFEST
    manifest = json.loads(manifest_path.read_bytes())
    ending = "\r\n" if manifest["artifact_version"] == "0.4" else "\n"
    with path.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream, lineterminator=ending).writerows(rows)
    if not rehash:
        return
    record = next(item for item in manifest["artifacts"] if item["path"] == path.name)
    record.update(bytes=path.stat().st_size, sha256=sha256_file(path))
    manifest_path.write_bytes(comparison_module._canonical_json(manifest).encode("utf-8"))
    sidecar = target / comparison_module.ATLAS_COMPARISON_SIDECAR
    sidecar.write_bytes((sha256_file(manifest_path) + "\n").encode("ascii"))


@pytest.mark.parametrize("version", ["0.1", "0.2", "0.3", "0.4"])
def test_unpaired_subject_casefold_ties_preserve_exact_csv(tmp_path, monkeypatch, version):
    first, second = _sources(tmp_path, monkeypatch).values()
    first.registration_qc[0].subject_name = "=A,one.vtk"
    second.registration_qc[0].subject_name = "=a,one.vtk"
    with monkeypatch.context() as fixture:
        if version != "0.4":
            fixture.setattr(comparison_module, "ATLAS_COMPARISON_VERSION", version)
        target = write_atlas_comparison(
            first.run_directory, second.run_directory, tmp_path / "pair"
        )
    report = verify_atlas_comparison(target)
    assert report["comparison_version"] == version
    assert report["registration_residuals"]["paired"] is None
    rows = _csv_rows(target)
    assert [row[0] for row in rows[1:3]] == ["'=A,one.vtk", "'=a,one.vtk"]
    assert rows[1][2:4] == ["", ""] and rows[2][1] == rows[2][3] == ""

    # Older exports could put the lower-case spelling first under another hash seed.
    rows[1], rows[2] = rows[2], rows[1]
    _set_fixture_csv(target, rows, rehash=False)
    with pytest.raises(AtlasComparisonError, match="inventory|artifact changed"):
        verify_atlas_comparison(target)
    _set_fixture_csv(target, rows)
    if version in ("0.3", "0.4"):
        with pytest.raises(AtlasComparisonError, match="inventory"):
            verify_atlas_comparison(target)
        return
    original = {p: p.read_bytes() for p in target.iterdir()}
    assert verify_atlas_comparison(target) == report
    assert original == {p: p.read_bytes() for p in target.iterdir()}

    rows[1], rows[3] = rows[3], rows[1]
    _set_fixture_csv(target, rows)
    with pytest.raises(AtlasComparisonError, match="subject CSV"):
        verify_atlas_comparison(target)
    rows[1], rows[3] = rows[3], rows[1]
    rows[1][2] = "99"
    _set_fixture_csv(target, rows)
    with pytest.raises(AtlasComparisonError, match="inventory"):
        verify_atlas_comparison(target)
    (target / comparison_module.ATLAS_COMPARISON_SUBJECTS).unlink()
    with pytest.raises(AtlasComparisonError, match="subject CSV"):
        verify_atlas_comparison(target)


@pytest.mark.parametrize(
    ("unit", "factor"), [("centimeter", 10.0), ("micrometer", 0.001), ("meter", 1000.0)]
)
def test_distances_use_the_first_atlas_unit(tmp_path, monkeypatch, unit, factor):
    a, b = _sources(tmp_path, monkeypatch, units=("millimeter", unit)).values()
    mesh = read_vtk_polydata(TEMPLATE)
    write_vtk_polydata(
        b.run_directory / "scaled.vtk",
        tuple(tuple(x / factor for x in vertex) for vertex in mesh.vertices),
        mesh.triangles,
    )
    (b.run_directory / "scaled.vtk").replace(b.run_directory / "atlas.vtk")
    for row in a.registration_qc:
        row.residual_p95 = 2.0
    for row in b.registration_qc:
        row.residual_p95 = 2.0 / factor
    b.registration_qc[-1].residual_p95 = 3.0 / factor
    target = write_atlas_comparison(a.run_directory, b.run_directory, tmp_path / "pair")
    report = verify_atlas_comparison(target)
    template = report["estimated_template_distance"]
    assert template["ordered_vertex_maximum"] == pytest.approx(0.0, abs=1e-12)
    assert template["unit"] == "millimeter"
    residuals = report["registration_residuals"]
    assert residuals["first"]["unit"] == "millimeter"
    assert residuals["second"]["unit"] == unit
    assert residuals["paired"]["equal_count"] == 5
    assert residuals["paired"]["first_lower_count"] == 1
    assert residuals["paired"]["second_to_first_factor"] == factor
    header, *rows = _csv_rows(target)
    assert float(rows[-1][2]) == 3.0 / factor
    assert float(rows[-1][3]) == -1.0
    assert rows[-1][header.index("difference_unit")] == "millimeter"
    assert all(float(row[3]) == 0 for row in rows[:-1])
    html = (target / comparison_module.ATLAS_COMPARISON_HTML).read_text(encoding="utf-8")
    assert "millimeter" in html and unit in html


@pytest.mark.parametrize(
    ("case", "geometry_available"),
    [
        ("cross_engine", True),
        ("different_subjects", True),
        ("unitless", False),
        ("unknown", False),
        ("both_unknown", False),
        ("missing", False),
    ],
)
def test_incompatible_residuals_are_unpaired_in_every_format(
    tmp_path, monkeypatch, case, geometry_available,
):
    a, b = _sources(tmp_path, monkeypatch).values()
    if case == "cross_engine":
        a.engine_route = "modern"
        a.registration_qc_definition = None
        a.registration_qc_metric_label = "attachment residual"
        for item in a.registration_qc:
            item.surface_qc = None
        _set_attachment(a)
    elif case == "different_subjects":
        b.registration_qc[-1].subject_name = "unmatched"
    elif case == "both_unknown":
        a.units = b.units = "unknown"
    else:
        b.units = None if case == "missing" else case
    target = write_atlas_comparison(a.run_directory, b.run_directory, tmp_path / "pair")
    report = verify_atlas_comparison(target)
    residuals = report["registration_residuals"]
    assert residuals["paired"] is None
    assert residuals["first"]["median"] is not None
    assert residuals["second"]["median"] is not None
    assert report["high_residual_subject_overlap"] is None
    assert report["estimated_template_distance"]["available"] is geometry_available
    assert report["pca_stability"]["available"]
    reason = residuals["unavailable_reason"]
    assert reason in (target / comparison_module.ATLAS_COMPARISON_HTML).read_text(encoding="utf-8")
    header, *rows = _csv_rows(target)
    assert all(row[3] == "" and row[header.index("unavailable_reason")] == reason for row in rows)


def _set_attachment(review, kind="varifold", width=1.5):
    model = {"attachment_type": kind, "attachment_kernel_width": width}
    review.bundle_manifest_path.write_text(json.dumps({"model": model}), encoding="utf-8")
    review.bundle_manifest_sha256 = sha256_file(review.bundle_manifest_path)


@pytest.mark.parametrize(
    ("kind", "width", "units", "available"),
    [
        ("varifold", 1.5, "millimeter", True),
        ("current", 1.5, "millimeter", False),
        ("varifold", 2.0, "millimeter", False),
        ("varifold", 1.5, "centimeter", False),
    ],
)
def test_archived_attachment_residuals_require_matching_model_and_scale(
    tmp_path, monkeypatch, kind, width, units, available,
):
    a, b = _sources(
        tmp_path, monkeypatch, engines=("modern", "modern"), units=("millimeter", units)
    ).values()
    _set_attachment(a)
    _set_attachment(b, kind, width)
    target = write_atlas_comparison(a.run_directory, b.run_directory, tmp_path / "pair")
    report = verify_atlas_comparison(target)
    assert (report["registration_residuals"]["paired"] is not None) is available
    assert report["estimated_template_distance"]["available"]
    assert all(bool(row[3]) is available for row in _csv_rows(target)[1:])
    b.bundle_manifest_path.write_text("{}", encoding="utf-8")
    with pytest.raises(AtlasComparisonError, match="manifest changed"):
        verify_atlas_comparison(target)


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


def test_atlas_csv_preserves_apostrophe_in_subjects_and_run_labels(tmp_path, monkeypatch):
    a, b = _sources(tmp_path, monkeypatch).values()
    for review in (a, b):
        review.registration_qc[0].subject_name = "-A.vtk"
        review.registration_qc[1].subject_name = "'-A.vtk"
    target = write_atlas_comparison(
        a.run_directory, b.run_directory, tmp_path / "pair", first_label="-A", second_label="'-A"
    )
    header, *rows = _csv_rows(target)
    assert header[1:3] == ["'-A", "''-A"]
    assert [row[0] for row in rows[:2]] == ["''-A.vtk", "'-A.vtk"]
    assert float(rows[0][1]) == a.registration_qc[1].residual_p95
    assert float(rows[1][1]) == a.registration_qc[0].residual_p95
    report = verify_atlas_comparison(target)
    assert report["comparison_version"] == "0.4"
    assert report["labels"] == {"first": "-A", "second": "'-A"}
    rows[0][0] = rows[1][0]
    _set_fixture_csv(target, [header, *rows])
    with pytest.raises(AtlasComparisonError, match="inventory"):
        verify_atlas_comparison(target)


def test_atlas_csv_quotes_embedded_carriage_returns(tmp_path, monkeypatch):
    a, b = _sources(tmp_path, monkeypatch).values()
    for review in (a, b):
        review.registration_qc[0].subject_name = "A\rB.vtk"
    target = write_atlas_comparison(
        a.run_directory, b.run_directory, tmp_path / "pair", first_label="first\rfit"
    )
    header, *rows = _csv_rows(target)
    assert header[1] == "first\rfit"
    assert rows[0][0] == "A\rB.vtk"
    assert len(rows) == 6


@pytest.mark.parametrize("heading", ["difference_unit", "first_metric", "second_p95_percent"])
def test_atlas_csv_distinguishes_run_labels_from_fixed_headings(tmp_path, monkeypatch, heading):
    a, b = _sources(tmp_path, monkeypatch).values()
    target = write_atlas_comparison(
        a.run_directory, b.run_directory, tmp_path / "pair",
        first_label="subject", second_label=heading,
    )
    header, *rows = _csv_rows(target)
    assert len(set(header)) == len(header)
    assert header[1:3] == ["first_residual[subject]", f"second_residual[{heading}]"]
    record = dict(zip(header, rows[0], strict=True))
    assert record["subject"] == a.registration_qc[0].subject_name
    assert float(record["first_residual[subject]"]) == a.registration_qc[0].residual_p95
    assert float(record[f"second_residual[{heading}]"]) == b.registration_qc[0].residual_p95
    assert record["difference_unit"] == "millimeter"
    assert verify_atlas_comparison(target)["labels"] == {
        "first": "subject", "second": heading,
    }


@pytest.mark.parametrize("version", ["0.1", "0.2", "0.3"])
def test_archived_csv_preserves_original_ambiguous_escaping(tmp_path, monkeypatch, version):
    a, b = _sources(tmp_path, monkeypatch).values()
    for review in (a, b):
        review.registration_qc[0].subject_name = "-A.vtk"
        review.registration_qc[1].subject_name = "'-A.vtk"
        # A casefold tie also exercises the original cell lookup in v0.1 and v0.2.
        review.registration_qc[2].subject_name = "-a.vtk"
    with monkeypatch.context() as fixture:
        fixture.setattr(comparison_module, "ATLAS_COMPARISON_VERSION", version)
        target = write_atlas_comparison(
            a.run_directory, b.run_directory, tmp_path / "old", first_label="-A", second_label="'-A"
        )
    original = {p: p.read_bytes() for p in target.iterdir()}
    header, *rows = _csv_rows(target)
    assert header[1:3] == (["'-A", "'-A"] if version == "0.3" else ["-A", "'-A"])
    assert [row[0] for row in rows[:3]] == ["'-A.vtk", "'-A.vtk", "'-a.vtk"]
    assert b"\r" not in original[target / comparison_module.ATLAS_COMPARISON_SUBJECTS]
    assert verify_atlas_comparison(target)["comparison_version"] == version
    assert original == {p: p.read_bytes() for p in target.iterdir()}


@pytest.mark.parametrize("vertex", [False, True])
def test_v03_keeps_units_and_surface_protocol_with_legacy_text(tmp_path, monkeypatch, vertex):
    a, b = _sources(tmp_path, monkeypatch, units=("millimeter", "centimeter")).values()
    for review in (a, b):
        review.registration_qc[0].subject_name = "'-A.vtk"
    if vertex:
        a.registration_qc_metric_label = VERTEX_LABEL
        a.registration_qc_definition = None
        for item in a.registration_qc:
            item.surface_qc = None
    with monkeypatch.context() as legacy:
        legacy.setattr(comparison_module, "ATLAS_COMPARISON_VERSION", "0.3")
        target = write_atlas_comparison(
            a.run_directory, b.run_directory, tmp_path / "old", first_label="'-old"
        )
    original = {p: p.read_bytes() for p in target.iterdir()}
    report = verify_atlas_comparison(target)
    header, *rows = _csv_rows(target)
    record = dict(zip(header, rows[0], strict=True))
    assert header[1] == "'-old" and record["subject"] == "'-A.vtk"
    assert record["first_unit"] == "millimeter" and record["second_unit"] == "centimeter"
    assert record["second_metric_version"] == definition()["version"]
    assert float(record["second_p95_percent"]) == pytest.approx(1.02)
    if vertex:
        assert report["registration_residuals"]["paired"] is None
        assert record["first_metric"] == VERTEX_LABEL
        assert record["first_minus_second"] == record["first_p95_percent"] == ""
        assert record["unavailable_reason"] == "Residual definitions differ."
    else:
        assert report["registration_residuals"]["paired"]["second_to_first_factor"] == 10
        assert float(record["first_minus_second"]) == pytest.approx(0.1 - 0.102 * 10)
    assert original == {p: p.read_bytes() for p in target.iterdir()}


def test_legacy_comparison_is_reverified_in_place_with_warning(tmp_path, monkeypatch, capsys):
    a, b = _sources(tmp_path, monkeypatch, engines=("modern", "deformetrica_reference")).values()
    b.registration_qc[0].residual_p95 = np.nextafter(0.1, 1)
    with monkeypatch.context() as legacy:
        legacy.setattr(comparison_module, "ATLAS_COMPARISON_VERSION", "0.1")
        target = write_atlas_comparison(a.run_directory, b.run_directory, tmp_path / "old")
    original = {p: p.read_bytes() for p in target.iterdir()}
    assert _csv_rows(target)[1][3].startswith("'-")
    old = verify_atlas_comparison(target)["registration_residuals"]["paired"]
    assert old["first_lower_count"] == 6 and old["equal_count"] == 1
    assert main(["atlas-compare-verify", str(target)]) == 0
    assert "Legacy v0.1" in capsys.readouterr().out
    assert original == {p: p.read_bytes() for p in target.iterdir()}
    csv_path = target / comparison_module.ATLAS_COMPARISON_SUBJECTS
    csv_path.write_bytes(original[csv_path].replace(b"'-", b"-"))
    with pytest.raises(AtlasComparisonError, match="artifact changed"):
        verify_atlas_comparison(target)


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
