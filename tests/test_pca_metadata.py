from __future__ import annotations

import csv
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from test_reference_pca import _completed_reference_run

import diffeoforge.pca_metadata as metadata_module
from diffeoforge.analysis.pca import principal_component_analysis
from diffeoforge.cli import main
from diffeoforge.pca_metadata import (
    PCAMetadataError,
    verify_pca_metadata_analysis,
    write_pca_metadata_analysis,
)
from diffeoforge.reference_pca import verify_reference_pca_bundle, write_reference_pca_bundle


def _source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    labels = tuple(f"subject-{index:02d}.vtk" for index in range(6))
    features = np.asarray(
        [
            (index * 0.4, index**2 * 0.1 + 0.2, (-1) ** index * 0.3 + index * 0.1)
            for index in range(6)
        ],
        dtype=np.float64,
    )
    pca = principal_component_analysis(
        features,
        feature_space="test-shape-features",
        sample_labels=labels,
    )
    bundle = tmp_path / "verified-pca"
    bundle.mkdir()
    source = {
        "kind": "test_pca",
        "directory": str(bundle.resolve()),
        "manifest_name": "test.json",
        "manifest_sha256": "a" * 64,
    }
    monkeypatch.setattr(metadata_module, "_source_bundle", lambda path: (pca, source))
    return labels, bundle


def _metadata(path: Path, labels: tuple[str, ...]) -> Path:
    rows = ["subject,sex,body_size,location,specimen_label"]
    for index, label in enumerate(labels):
        rows.append(
            f"{label},{'female' if index % 2 else 'male'},"
            f"{10 + index * 0.5},{'north' if index < 2 else 'south' if index < 4 else 'west'},"
            f"voucher-{index:03d}"
        )
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_metadata_is_joined_after_pca_and_exports_descriptive_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    source = _metadata(tmp_path / "metadata.csv", labels)

    artifact = write_pca_metadata_analysis(
        bundle,
        source,
        tmp_path / "metadata-analysis",
        created_at="2026-08-30T12:00:00+00:00",
    )

    analysis = artifact.manifest["analysis"]
    kinds = {item["name"]: item["kind"] for item in analysis["metadata"]["columns"]}
    assert kinds == {
        "sex": "categorical",
        "body_size": "continuous",
        "location": "categorical",
        "specimen_label": "identifier_or_high_cardinality",
    }
    assert analysis["metadata"]["subject_count"] == 6
    assert analysis["categorical_group_summaries"]
    assert analysis["continuous_pc_associations"]
    assert "do not force" in analysis["scientific_boundary"]
    assert (artifact.artifact_directory / "joined-pca-metadata.csv").is_file()
    assert len(tuple((artifact.artifact_directory / "plots").glob("*.svg"))) == 3
    assert verify_pca_metadata_analysis(artifact.artifact_directory) == artifact


def test_metadata_requires_exact_subject_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    source = _metadata(tmp_path / "metadata.csv", labels[:-1])

    with pytest.raises(PCAMetadataError, match="exactly match"):
        write_pca_metadata_analysis(bundle, source, tmp_path / "analysis")


def _read_table(directory: Path, name: str) -> list[dict[str, str]]:
    with (directory / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


@pytest.mark.parametrize("id_column", ["subject", "PC1", "metadata:PC1"])
def test_joined_metadata_preserves_every_identity_score_and_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, id_column: str
) -> None:
    _, bundle = _source(tmp_path, monkeypatch)
    original, source = metadata_module._source_bundle(bundle)
    labels = ("-A.vtk", "'-A.vtk", "''-A.vtk", "Müller,杏", 'a"b', "c\rd")
    pca = replace(original, sample_labels=labels)
    monkeypatch.setattr(metadata_module, "_source_bundle", lambda path: (pca, source))
    columns = [
        name for name in (
            "PC1", "PC2", "subject_id", "metadata:PC1", "metadata:metadata:PC1",
            "=variable", "'=variable", 'Länge, "mm"',
        )
        if name != id_column
    ]
    path = tmp_path / "input.csv"
    records = {
        label: [-100 * (i + 1) - j for j in range(len(columns))]
        for i, label in enumerate(labels)
    }
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([id_column, *columns])
        for label in reversed(labels):
            writer.writerow([label, *records[label]])

    root = tmp_path / "report"
    report = write_pca_metadata_analysis(bundle, path, root, id_column=id_column, component_limit=1)
    assert verify_pca_metadata_analysis(root) == report
    with (root / metadata_module.PCA_METADATA_JOINED).open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        assert len(set(reader.fieldnames)) == 1 + pca.number_of_components + len(columns)
        result = list(reader)
    mapping = report.manifest["analysis"]["metadata"]["joined_csv_headers"]
    assert set(mapping) == {id_column, *columns}
    assert mapping["subject_id"].startswith("metadata:")
    assert mapping["PC2"].startswith("metadata:")
    assert mapping["=variable"] == "'=variable"
    assert mapping["'=variable"] == "''=variable"
    assert len({row[mapping[id_column]] for row in result}) == len(labels)
    for i, (row, label) in enumerate(zip(result, labels, strict=True)):
        assert row[mapping[id_column]].removeprefix("'") == label
        assert None not in row and None not in row.values()
        assert [float(row[mapping[name]]) for name in columns] == records[label]
        for j, value in enumerate(pca.scores[i], start=1):
            assert float(row[f"PC{j}"]) == value
    priorities = _read_table(root, metadata_module.PCA_METADATA_OUTLIERS)
    assert {row["subject"].removeprefix("'") for row in priorities} == set(labels)


def test_whitespace_in_distinct_identifiers_headers_and_categories_survives_the_join(
    tmp_path, monkeypatch
):
    _, bundle = _source(tmp_path, monkeypatch)
    original, source = metadata_module._source_bundle(bundle)
    labels = ("A", "\tA", "A ", " B", "B", "B ")
    pca = replace(original, sample_labels=labels)
    monkeypatch.setattr(metadata_module, "_source_bundle", lambda path: (pca, source))
    path = tmp_path / "source.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["subject", "group", "\tgroup"])
        for label in labels:
            writer.writerow([label, label, "\tother"])
    root = tmp_path / "report"
    write_pca_metadata_analysis(bundle, path, root)
    joined = _read_table(root, metadata_module.PCA_METADATA_JOINED)
    assert [row["subject"].removeprefix("'") for row in joined] == list(labels)
    assert [row["group"] for row in joined] == [row["subject"] for row in joined]
    assert all(row["'\tgroup"] == "'\tother" for row in joined)


def test_v03_metadata_verifies_with_its_original_escaping_without_rewriting(tmp_path, monkeypatch):
    labels, bundle = _source(tmp_path, monkeypatch)
    source = tmp_path / "source.csv"
    source.write_text(
        "subject,group\n" + "".join(f"{label},'-A\n" for label in labels), encoding="utf-8"
    )
    target = tmp_path / "archive"
    with monkeypatch.context() as old:
        old.setattr(metadata_module, "PCA_METADATA_VERSION", "0.3")
        artifact = write_pca_metadata_analysis(bundle, source, target)
    before = _metadata_bytes(target)
    assert _read_table(target, metadata_module.PCA_METADATA_JOINED)[0]["group"] == "'-A"
    assert verify_pca_metadata_analysis(target) == artifact
    assert _metadata_bytes(target) == before


def test_metadata_category_order_survives_independent_processes(tmp_path: Path) -> None:
    run = _completed_reference_run(tmp_path, three_components=True)
    bundle = write_reference_pca_bundle(run, pca_components=2)
    labels = verify_reference_pca_bundle(bundle).pca.sample_labels
    expected = {
        "letter": ["A", "a", "B"],
        "category": ["GROUP", "Group"],
        "street": ["STRASSE", "Straße"],
        "fruit": ["Äpfel", "äpfel"],
    }
    source = tmp_path / "source.csv"
    rows = [
        (label, *(values[-1 - i % len(values)] for values in expected.values()))
        for i, label in enumerate(labels)
    ]

    def write_rows(records):
        with source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("subject", *expected))
            writer.writerows(records)

    write_rows(rows)
    script = """
import sys
from diffeoforge.pca_metadata import write_pca_metadata_analysis, verify_pca_metadata_analysis
bundle, source, target, original = sys.argv[1:]
if original:
    verify_pca_metadata_analysis(original)
write_pca_metadata_analysis(bundle, source, target, created_at="2026-09-01T10:00:00+00:00")
"""
    original = tmp_path / "seed-1"
    for seed in ("1", "4", "43"):
        target = tmp_path / f"seed-{seed}"
        subprocess.run(
            [sys.executable, "-c", script, bundle, source, target, original if seed != "1" else ""],
            env={**os.environ, "PYTHONHASHSEED": seed},
            check=True,
        )
        if target != original:
            assert _metadata_bytes(target) == _metadata_bytes(original)

    artifact = verify_pca_metadata_analysis(original)
    summaries = artifact.manifest["analysis"]["categorical_group_summaries"]
    groups = _read_table(original, metadata_module.PCA_METADATA_GROUPS)
    for column, categories in expected.items():
        assert [row["group"] for row in summaries if row["variable"] == column] == categories
        assert [
            row["group"] for row in groups
            if row["variable"] == column and row["component"] == "1"
        ] == categories
        plot = original / "plots" / f"{metadata_module._slug(column)}.svg"
        legend = ET.parse(plot).findall(".//{*}g/{*}text")
        assert [node.text for node in legend] == categories

    # Reordering the CSV changes its bound digest, but not the joined data or figures.
    write_rows(reversed(rows))
    reordered = tmp_path / "reordered"
    other = write_pca_metadata_analysis(bundle, source, reordered)
    original_digest = artifact.manifest["metadata_source"]["sha256"]
    assert other.manifest["metadata_source"]["sha256"] != original_digest
    assert other.manifest["analysis"]["categorical_group_summaries"] == summaries
    for name, content in _metadata_bytes(original).items():
        if name.endswith((".csv", ".svg", ".html")):
            assert (reordered / name).read_bytes() == content


def _metadata_bytes(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file()
    }


@pytest.mark.parametrize("version", ["0.1", "0.2", "0.3"])
def test_metadata_only_archived_versions_can_replay_casefold_ties(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    source = tmp_path / "source.csv"
    source.write_text(
        "subject,group\n" + "".join(
            f"{label},{group}\n"
            for label, group in zip(labels, ["a", "A", "B"] * 2, strict=True)
        ),
        encoding="utf-8",
    )
    target = tmp_path / "archive"
    with monkeypatch.context() as old:
        # Reproduce a historical writer that encountered lowercase 'a' before 'A'.
        old.setattr(metadata_module, "PCA_METADATA_VERSION", version)
        old.setattr(metadata_module, "ordered_labels", lambda *args, **kwargs: ["a", "A", "B"])
        artifact = write_pca_metadata_analysis(bundle, source, target)
    before = _metadata_bytes(target)
    if version == "0.3":
        with pytest.raises(PCAMetadataError, match="analysis differs"):
            verify_pca_metadata_analysis(target)
    else:
        assert verify_pca_metadata_analysis(target) == artifact
    assert _metadata_bytes(target) == before

    # Even a fully rehashed archive cannot change the order of unrelated groups.
    with monkeypatch.context() as old:
        old.setattr(metadata_module, "PCA_METADATA_VERSION", version)
        old.setattr(metadata_module, "ordered_labels", lambda *args, **kwargs: ["B", "a", "A"])
        write_pca_metadata_analysis(bundle, source, tmp_path / "invalid")
    with pytest.raises(PCAMetadataError, match="analysis differs"):
        verify_pca_metadata_analysis(tmp_path / "invalid")


def test_metadata_csv_preserves_numeric_scores_groups_and_correlations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    pca, _ = metadata_module._source_bundle(bundle)
    source = tmp_path / "metadata.csv"
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("subject", "=group", "inverse_pc1", "height", "identifier"))
        for index, label in enumerate(labels):
            writer.writerow(
                (
                    label,
                    "-group" if index == 0 else "+other",
                    -pca.scores[index, 0],
                    ("-0.2500", "", "+2.500", "-1e-12", "0", "7")[index],
                    ("-001", "+id", "@tag", "=abc", "plain", "other")[index],
                )
            )
    root = tmp_path / "analysis"
    artifact = write_pca_metadata_analysis(bundle, source, root)
    assert verify_pca_metadata_analysis(root) == artifact
    joined = _read_table(root, metadata_module.PCA_METADATA_JOINED)
    assert [row["subject"] for row in joined] == list(labels)
    assert joined[0]["'=group"] == "'-group"
    assert joined[1]["'=group"] == "'+other"
    assert [row["identifier"] for row in joined] == [
        "'-001", "'+id", "'@tag", "'=abc", "plain", "other",
    ]
    assert np.min(pca.scores) < 0 < np.max(pca.scores)
    for row, scores in zip(joined, pca.scores, strict=True):
        assert [float(row[f"PC{i + 1}"]) for i in range(len(scores))] == list(scores)
        assert float(row["inverse_pc1"]) == -scores[0]
    assert [float(row["height"]) if row["height"] else None for row in joined] == [
        -0.25, None, 2.5, -1e-12, 0.0, 7.0,
    ]
    groups = _read_table(root, metadata_module.PCA_METADATA_GROUPS)
    means = []
    for row in groups:
        assert row["variable"] == "'=group"
        scores = pca.scores[:1] if row["group"] == "'-group" else pca.scores[1:]
        component = int(row["component"]) - 1
        means.append(float(row["mean"]))
        assert means[-1] == np.mean(scores[:, component])
        assert int(row["count"]) == len(scores)
        if len(scores) == 1:
            assert row["standard_deviation"] == ""
        else:
            assert float(row["standard_deviation"]) == np.std(scores[:, component], ddof=1)
    assert min(means) < 0 < max(means)
    associations = _read_table(root, metadata_module.PCA_METADATA_CONTINUOUS)
    inverse = next(
        row for row in associations
        if row["variable"] == "inverse_pc1" and row["component"] == "1"
    )
    assert float(inverse["pearson_correlation"]) == pytest.approx(-1)
    assert float(inverse["spearman_rank_correlation"]) == pytest.approx(-1)
    for row, expected in zip(
        associations, artifact.manifest["analysis"]["continuous_pc_associations"], strict=True
    ):
        for field in ("pearson_correlation", "spearman_rank_correlation"):
            assert float(row[field]) == expected[field]


def test_legacy_pca_metadata_csv_verifies_without_rewriting_old_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    source = _metadata(tmp_path / "metadata.csv", labels)
    source.write_text(
        source.read_text(encoding="utf-8").replace(",10.0,", ",-0.5000,"),
        encoding="utf-8",
    )
    root = tmp_path / "legacy"
    with monkeypatch.context() as legacy:
        legacy.setattr(metadata_module, "PCA_METADATA_VERSION", "0.1")
        artifact = write_pca_metadata_analysis(bundle, source, root)
    joined = _read_table(root, metadata_module.PCA_METADATA_JOINED)
    assert joined[0]["body_size"] == "'-0.5000"
    assert any(row["PC1"].startswith("'-") for row in joined)
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert verify_pca_metadata_analysis(root) == artifact
    assert all(path.read_bytes() == contents for path, contents in before.items())
    path = root / metadata_module.PCA_METADATA_JOINED
    path.write_bytes(before[path].replace(b"'-", b"-"))
    with pytest.raises(PCAMetadataError, match="artifact changed"):
        verify_pca_metadata_analysis(root)


def test_metadata_verifier_catches_broken_numeric_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    source = _metadata(tmp_path / "metadata.csv", labels)
    root = tmp_path / "analysis"
    write_pca_metadata_analysis(bundle, source, root)
    format_number = metadata_module.csv_number_cell
    monkeypatch.setattr(
        metadata_module,
        "csv_number_cell",
        lambda value: metadata_module.csv_text_cell(format_number(value)),
    )
    with pytest.raises(PCAMetadataError, match="numeric round-trip"):
        verify_pca_metadata_analysis(root)
    with pytest.raises(PCAMetadataError, match="numeric round-trip"):
        write_pca_metadata_analysis(bundle, source, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_metadata_verification_rejects_changed_source_csv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    source = _metadata(tmp_path / "metadata.csv", labels)
    artifact = write_pca_metadata_analysis(bundle, source, tmp_path / "analysis")
    source.write_text(source.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(PCAMetadataError, match="source CSV changed"):
        verify_pca_metadata_analysis(artifact.artifact_directory)


def test_pca_metadata_cli_states_post_pca_boundary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    source = _metadata(tmp_path / "metadata.csv", labels)
    destination = tmp_path / "cli-analysis"

    assert (
        main(
            [
                "pca-metadata",
                str(bundle),
                str(source),
                "--output",
                str(destination),
            ]
        )
        == 0
    )
    assert "joined after PCA" in capsys.readouterr().out
    assert main(["pca-metadata-verify", str(destination)]) == 0
    assert "figures, tables, and hashes match" in capsys.readouterr().out


@pytest.mark.parametrize(("count", "components"), [(2, None), (6, 1)])
def test_metadata_svg_omitted_for_one_component_with_tables_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int, components: int | None
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    _, source = metadata_module._source_bundle(bundle)
    labels = labels[:count]
    x = np.arange(count, dtype=np.float64)
    pca = principal_component_analysis(
        np.column_stack((x, x**2)),
        feature_space="test-shape-features",
        sample_labels=labels,
        n_components=components,
    )
    assert pca.number_of_components == 1
    monkeypatch.setattr(metadata_module, "_source_bundle", lambda path: (pca, source))
    root = tmp_path / "analysis"
    metadata = _metadata(tmp_path / "metadata.csv", labels)
    artifact = write_pca_metadata_analysis(bundle, metadata, root)
    assert verify_pca_metadata_analysis(root) == artifact
    assert not list(root.rglob("*.svg"))
    assert not any(item["path"].endswith(".svg") for item in artifact.manifest["artifacts"])
    report = (root / metadata_module.PCA_METADATA_HTML).read_text(encoding="utf-8").lower()
    assert "<img" not in report and ".svg" not in report
    assert "only one principal component" in report

    joined = _read_table(root, metadata_module.PCA_METADATA_JOINED)
    assert [row["subject"] for row in joined] == list(labels)
    assert [float(row["PC1"]) for row in joined] == list(pca.scores[:, 0])
    assert "PC2" not in joined[0]
    groups = _read_table(root, metadata_module.PCA_METADATA_GROUPS)
    assert {row["component"] for row in groups} == {"1"}
    assert {row["group"] for row in groups if row["variable"] == "sex"} == {"female", "male"}
    (association,) = _read_table(root, metadata_module.PCA_METADATA_CONTINUOUS)
    assert association["variable"] == "body_size"
    assert association["component"] == "1"
    assert int(association["complete_case_count"]) == count
    assert float(association["pearson_correlation"]) == pytest.approx(
        np.corrcoef(x, pca.scores[:, 0])[0, 1]
    )


@pytest.mark.parametrize("component_limit", [1, 10])
def test_metadata_svg_references_match_drawable_plots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, component_limit: int
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    root = tmp_path / "analysis"
    metadata = _metadata(tmp_path / "metadata.csv", labels)
    artifact = write_pca_metadata_analysis(bundle, metadata, root, component_limit=component_limit)
    assert verify_pca_metadata_analysis(root) == artifact
    report = (root / metadata_module.PCA_METADATA_HTML).read_text(encoding="utf-8")
    references = re.findall(r'<img\b[^>]*\bsrc="([^"]+)"', report)
    plots = [
        item["path"] for item in artifact.manifest["artifacts"] if item["path"].endswith(".svg")
    ]
    assert len(plots) == 3
    assert sorted(references) == sorted(plots)
    svg = "{http://www.w3.org/2000/svg}"
    for relative in references:
        chart = ET.parse(root / relative).getroot()
        assert chart.tag == f"{svg}svg"
        points = chart.findall(f".//{svg}circle[{svg}title]")
        assert [point.findtext(f"{svg}title").split(" | ")[0] for point in points] == list(labels)
        for point in points:
            assert float(point.attrib["r"]) > 0
            assert np.isfinite([float(point.attrib[key]) for key in ("cx", "cy")]).all()


@pytest.mark.parametrize(
    "invalid_plot",
    ["", "<svg", '<svg xmlns="http://www.w3.org/2000/svg"><title>PC1 PC2</title></svg>'],
    ids=["empty", "malformed", "no-points"],
)
def test_metadata_svg_invalid_renderer_prevents_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid_plot: str
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    metadata = _metadata(tmp_path / "metadata.csv", labels)
    root = tmp_path / "analysis"
    monkeypatch.setattr(metadata_module, "_scatter_svg", lambda *args, **kwargs: invalid_plot)
    with pytest.raises(PCAMetadataError, match=r"(?i)svg|plot"):
        write_pca_metadata_analysis(bundle, metadata, root)
    assert not root.exists()


@pytest.mark.parametrize(("field", "value"), [("cx", "NaN"), ("cy", "inf"), ("r", "0")])
def test_metadata_svg_rejects_undrawable_subject_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    metadata = _metadata(tmp_path / "metadata.csv", labels)
    render = metadata_module._scatter_svg

    def broken_point(*args, **kwargs):
        svg = render(*args, **kwargs)
        return re.sub(rf'\b{field}="[^"]+"', f'{field}="{value}"', svg, count=1)

    monkeypatch.setattr(metadata_module, "_scatter_svg", broken_point)
    with pytest.raises(PCAMetadataError, match="invalid point"):
        write_pca_metadata_analysis(bundle, metadata, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def _refresh_metadata_inventory(root: Path, manifest: dict) -> None:
    sidecar_path = root / metadata_module.PCA_METADATA_SIDECAR
    manifest_path = root / metadata_module.PCA_METADATA_MANIFEST
    manifest["artifacts"] = [
        {
            "path": path.relative_to(root).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": metadata_module.sha256_file(path),
        }
        for path in sorted(root.rglob("*"))
        if path.is_file() and path not in {manifest_path, sidecar_path}
    ]
    manifest_path.write_bytes(metadata_module._canonical_json(manifest).encode("utf-8"))
    sidecar_path.write_bytes((metadata_module.sha256_file(manifest_path) + "\n").encode("ascii"))


@pytest.mark.parametrize("remove", [False, True], ids=["empty", "missing"])
@pytest.mark.parametrize("rehash", [False, True], ids=["original", "updated"])
def test_metadata_svg_verification_rejects_broken_references(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, remove: bool, rehash: bool
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    metadata = _metadata(tmp_path / "metadata.csv", labels)
    root = tmp_path / "analysis"
    artifact = write_pca_metadata_analysis(bundle, metadata, root)
    report = (root / metadata_module.PCA_METADATA_HTML).read_text(encoding="utf-8")
    plot = next((root / "plots").glob("*.svg"))
    assert plot.relative_to(root).as_posix() in report
    if remove:
        plot.unlink()
    else:
        plot.write_bytes(b"")
    if rehash:
        _refresh_metadata_inventory(root, artifact.manifest)
    with pytest.raises(PCAMetadataError, match=r"(?i)svg|plot|inventory"):
        verify_pca_metadata_analysis(root)


def test_metadata_svg_legacy_empty_plots_require_separate_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labels, bundle = _source(tmp_path, monkeypatch)
    metadata = _metadata(tmp_path / "metadata.csv", labels)
    # Version 0.2 used the same report links regardless of retained dimensions.
    template = tmp_path / "two-dimensional"
    write_pca_metadata_analysis(bundle, metadata, template)
    pca, source = metadata_module._source_bundle(bundle)
    single = principal_component_analysis(
        pca.scores, feature_space=pca.feature_space, sample_labels=labels, n_components=1
    )
    monkeypatch.setattr(metadata_module, "_source_bundle", lambda path: (single, source))
    root = tmp_path / "archived"
    manifest = write_pca_metadata_analysis(bundle, metadata, root).manifest
    manifest["artifact_version"] = manifest["analysis"]["analysis_version"] = "0.2"
    del manifest["analysis"]["metadata"]["joined_csv_headers"]
    (root / metadata_module.PCA_METADATA_ANALYSIS).write_bytes(
        metadata_module._canonical_json(manifest["analysis"]).encode("utf-8")
    )
    report = metadata_module.PCA_METADATA_HTML
    (root / report).write_bytes((template / report).read_bytes())
    (root / "plots").mkdir(exist_ok=True)
    for plot in (template / "plots").glob("*.svg"):
        (root / "plots" / plot.name).write_bytes(b"")
    _refresh_metadata_inventory(root, manifest)
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises(PCAMetadataError, match=r"(?i)empty.*(?:separate|new)"):
        verify_pca_metadata_analysis(root)
    assert before == {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
