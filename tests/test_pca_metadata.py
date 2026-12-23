from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

import diffeoforge.pca_metadata as metadata_module
from diffeoforge.analysis.pca import principal_component_analysis
from diffeoforge.cli import main
from diffeoforge.pca_metadata import (
    PCAMetadataError,
    verify_pca_metadata_analysis,
    write_pca_metadata_analysis,
)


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
