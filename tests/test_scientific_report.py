from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from test_reference_pca import _completed_reference_run, _reference_run_with_pca  # noqa: E402

from diffeoforge.cli import main  # noqa: E402
from diffeoforge.scientific_report import (  # noqa: E402
    SCIENTIFIC_CLAIMS_CSV,
    SCIENTIFIC_METHODS_TEXT,
    SCIENTIFIC_REPORT_HTML,
    SCIENTIFIC_REPORT_JSON,
    SCIENTIFIC_SUBJECTS_CSV,
    ScientificReportError,
    collect_scientific_atlas_report,
    verify_scientific_atlas_report,
    write_scientific_atlas_report,
)

FIXED_TIME = "2026-08-30T12:00:00+00:00"


def test_missing_pca_scores_block_publication(tmp_path: Path) -> None:
    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    report = collect_scientific_atlas_report(run)
    report.review.artifact("pca-scores").path.unlink()
    output = tmp_path / "report"
    with pytest.raises(ScientificReportError):
        write_scientific_atlas_report(report, output)
    assert not output.exists()


@pytest.mark.parametrize(
    "case,expected",
    [
        ("pass", "supported"),
        ("reordered", "supported"),
        ("missing", "partial"),
        ("unreviewed", "partial"),
        ("fail", "not_supported"),
        ("uncertain", "partial"),
        ("substituted", "unknown subject"),
        ("extra", "unknown subject"),
        ("duplicate", "duplicate subject"),
    ],
)
def test_explicit_decisions_are_matched_to_verified_subjects(
    tmp_path: Path, case: str, expected: str,
) -> None:
    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    atlas = collect_scientific_atlas_report(run)
    rows = [{"subject_name": s.subject, "decision": "pass"} for s in atlas.subjects]
    if case == "reordered":
        rows.reverse()
    elif case == "missing":
        rows.pop()
    elif case == "substituted":
        rows[-1]["subject_name"] = "foreign"
    elif case == "extra":
        rows.append({"subject_name": "foreign", "decision": "pass"})
    elif case == "duplicate":
        rows[-1] = rows[0]
    else:
        rows[-1]["decision"] = case
    path = tmp_path / "decisions.json"
    path.write_text(
        json.dumps({
            "source": atlas.review.registration_source,
            "distance_definition": atlas.review.registration_qc_definition,
            "subjects": rows,
        }),
        encoding="utf-8",
    )
    if case in {"substituted", "extra", "duplicate"}:
        with pytest.raises(ScientificReportError, match=expected):
            collect_scientific_atlas_report(run, decision_review=path)
        if case == "substituted":
            output = tmp_path / "report"
            assert main([
                "scientific-report", str(run), "--decision-review", str(path),
                "--output", str(output),
            ]) == 2
            assert not output.exists()
        return
    report = collect_scientific_atlas_report(run, decision_review=path)
    claim = next(c for c in report.claims if c.claim_id == "registration_quality")
    assert claim.status == expected
    qc = report.as_manifest()["registration_qc"]
    missing = int(case in {"missing", "unreviewed"})
    assert qc["unreviewed_count"] == missing
    assert qc["researcher_reviewed_count"] == len(atlas.subjects) - missing
    if missing:
        assert report.subjects[-1].researcher_decision == "unreviewed"


def test_scientific_report_is_bounded_complete_and_source_verified(tmp_path: Path) -> None:
    from diffeoforge.atlas_surface_qc import definition
    from diffeoforge.desktop.atlas_qc import SURFACE_COLUMNS, SURFACE_LABEL

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)

    report = collect_scientific_atlas_report(run, created_at=FIXED_TIME)

    assert report.engine_label == "Deformetrica reference"
    assert len(report.subjects) == 5
    assert [item.rank for item in report.subjects] == list(range(1, 6))
    assert all(item.researcher_decision == "unreviewed" for item in report.subjects)
    statuses = {claim.claim_id: claim.status for claim in report.claims}
    assert statuses["execution_integrity"] == "supported"
    assert statuses["optimizer_convergence"] == "partial"
    assert statuses["parameter_sensitivity"] == "not_assessed"
    assert statuses["template_robustness"] == "not_assessed"
    assert statuses["biological_validity"] == "not_assessed"
    assert "not used as an atlas attachment term" in report.methods_text

    artifact = write_scientific_atlas_report(report, tmp_path / "scientific")
    assert verify_scientific_atlas_report(artifact.directory).directory == artifact.directory
    assert {
        SCIENTIFIC_REPORT_JSON,
        SCIENTIFIC_REPORT_HTML,
        SCIENTIFIC_METHODS_TEXT,
        SCIENTIFIC_SUBJECTS_CSV,
        SCIENTIFIC_CLAIMS_CSV,
    } <= {path.name for path in artifact.directory.iterdir()}
    payload = json.loads((artifact.directory / SCIENTIFIC_REPORT_JSON).read_text("utf-8"))
    assert payload["registration_qc"]["subject_count"] == 5
    qc = payload["registration_qc"]
    assert qc["metric"] == SURFACE_LABEL
    assert qc["distance_definition"] == definition()
    assert "8192" in report.methods_text and "nearest-vertex" not in report.methods_text
    with (artifact.directory / SCIENTIFIC_SUBJECTS_CSV).open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    for row, item in zip(rows, qc["subjects"], strict=True):
        assert row["metric"] == SURFACE_LABEL
        assert row["metric_version"] == definition()["version"]
        assert row["subject"] == item["subject"]
        assert item["residual"] == item["surface_qc"]["p95"]
        assert len(item["surface_qc"]["repeats"]) == 2
        for column in SURFACE_COLUMNS:
            assert float(row[column]) == item["surface_qc"][column]
    assert payload["claim_matrix"][-1]["claim_id"] == "biological_validity"
    rendered = (artifact.directory / SCIENTIFIC_REPORT_HTML).read_text("utf-8")
    assert "data:image/svg+xml;base64," in rendered
    assert "GPA landmarks and downstream measurements" in rendered
    assert SURFACE_LABEL in rendered and "P95 (% of diagonal)" in rendered


def test_scientific_report_preserves_historical_atlas_screen(tmp_path: Path) -> None:
    from diffeoforge.desktop.atlas_qc import VERTEX_LABEL
    from diffeoforge.desktop.reference_result_review import (
        review_reference_result,
        save_registration_qc_draft,
    )
    from diffeoforge.scientific_report import _load_decisions

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    legacy = review_reference_result(run, create_pca_if_missing=False, legacy_qc=True)
    draft = save_registration_qc_draft(legacy, {})
    historical = json.loads(draft.read_text("utf-8"))
    historical.pop("distance_definition")
    draft.write_text(json.dumps(historical), encoding="utf-8")
    report = collect_scientific_atlas_report(run, created_at=FIXED_TIME)
    qc = report.as_manifest()["registration_qc"]
    assert qc["metric"] == VERTEX_LABEL
    assert qc["distance_definition"]["method"] == "nearest-vertex"
    assert "nearest-vertex" in report.methods_text
    assert all("surface_qc" not in item for item in qc["subjects"])
    artifact = write_scientific_atlas_report(report, tmp_path / "historical")
    with (artifact.directory / SCIENTIFIC_SUBJECTS_CSV).open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert all(row["metric"] == VERTEX_LABEL and not row["p95_percent"] for row in rows)
    assert draft.read_text(encoding="utf-8") == json.dumps(historical)
    mixed = tmp_path / "conflicting-review.json"
    mixed.write_text(json.dumps({
        "source": {
            **legacy.registration_source, "registration_metric": "atlas-point-to-surface-v1",
        },
        "subjects": [],
    }), encoding="utf-8")
    with pytest.raises(ScientificReportError, match="different atlas evidence"):
        _load_decisions(legacy, mixed, expected_subjects={s.subject for s in report.subjects})


def test_reverification_rejects_relabelled_stop_even_with_updated_file_hashes(tmp_path):
    from diffeoforge.mesh import sha256_file
    from diffeoforge.scientific_report import (
        SCIENTIFIC_REPORT_JSON,
        SCIENTIFIC_REPORT_MANIFEST,
        SCIENTIFIC_REPORT_SIDECAR,
    )

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    root = write_scientific_atlas_report(collect_scientific_atlas_report(run)).directory
    path = root / SCIENTIFIC_REPORT_JSON
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["technical_summary"]["termination_reason"] = "changed"
    path.write_text(json.dumps(payload), encoding="utf-8")
    manifest_path = root / SCIENTIFIC_REPORT_MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    item = next(row for row in manifest["artifacts"] if row["path"] == path.name)
    item.update(bytes=path.stat().st_size, sha256=sha256_file(path))
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (root / SCIENTIFIC_REPORT_SIDECAR).write_text(sha256_file(manifest_path), encoding="ascii")

    with pytest.raises(ScientificReportError, match="stop evidence differs"):
        verify_scientific_atlas_report(root)


def test_verification_replays_v01_qc_and_rejects_relabelled_residual(tmp_path: Path) -> None:
    from diffeoforge.desktop.reference_result_review import (
        review_reference_result,
        save_registration_qc_draft,
    )
    from diffeoforge.mesh import sha256_file
    from diffeoforge.scientific_report import SCIENTIFIC_REPORT_MANIFEST, SCIENTIFIC_REPORT_SIDECAR

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    legacy = review_reference_result(run, create_pca_if_missing=False, legacy_qc=True)
    save_registration_qc_draft(legacy, {})
    report = collect_scientific_atlas_report(run, created_at=FIXED_TIME)
    root = write_scientific_atlas_report(report, tmp_path / "v01").directory
    path = root / SCIENTIFIC_REPORT_JSON
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["report_version"] = "0.1"
    qc = payload["registration_qc"]
    qc["metric"] = "symmetric nearest-vertex residual p95"
    del qc["distance_definition"], qc["review_required_count"]
    for row in qc["subjects"]:
        del row["review_required"]
    manifest_path = root / SCIENTIFIC_REPORT_MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifact_version"] = "0.1"
    del manifest["source"]["distance_definition"]

    def write_fixture():
        path.write_text(json.dumps(payload), encoding="utf-8")
        item = next(row for row in manifest["artifacts"] if row["path"] == path.name)
        item.update(bytes=path.stat().st_size, sha256=sha256_file(path))
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (root / SCIENTIFIC_REPORT_SIDECAR).write_text(sha256_file(manifest_path), encoding="ascii")

    write_fixture()
    assert verify_scientific_atlas_report(root).directory == root
    qc["subjects"][0]["residual"] += 1
    write_fixture()
    with pytest.raises(ScientificReportError, match="claims or evidence differ"):
        verify_scientific_atlas_report(root)


def test_scientific_report_refuses_overwrite_and_detects_tampering(tmp_path: Path) -> None:
    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    report = collect_scientific_atlas_report(run, created_at=FIXED_TIME)
    destination = tmp_path / "scientific"
    artifact = write_scientific_atlas_report(report, destination)

    with pytest.raises(ScientificReportError, match="already exists"):
        write_scientific_atlas_report(report, destination)

    report_json = artifact.directory / SCIENTIFIC_REPORT_JSON
    report_json.write_bytes(report_json.read_bytes() + b"\n")
    with pytest.raises(ScientificReportError, match="artifact changed"):
        verify_scientific_atlas_report(artifact.directory)


def test_scientific_report_verify_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    report = collect_scientific_atlas_report(run, created_at=FIXED_TIME)
    artifact = write_scientific_atlas_report(report, tmp_path / "scientific")

    assert main(["scientific-report-verify", str(artifact.directory)]) == 0
    assert "Scientific report verified" in capsys.readouterr().out


@pytest.mark.parametrize("decision,status", [("fail", "not_supported"), ("uncertain", "partial")])
def test_review_completion_does_not_claim_plausibility(tmp_path: Path, decision, status) -> None:
    from diffeoforge.desktop.reference_result_review import finalize_registration_qc_review
    from diffeoforge.scientific_report import render_scientific_report_html

    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)
    initial = collect_scientific_atlas_report(run, created_at=FIXED_TIME)
    decisions = {item.subject: "pass" for item in initial.subjects}
    decisions[initial.subjects[0].subject] = decision
    finalize_registration_qc_review(initial.review, decisions)
    report = collect_scientific_atlas_report(run, created_at=FIXED_TIME)
    assert next(c.status for c in report.claims if c.claim_id == "registration_quality") == status
    assert len(report.subjects) == len(initial.subjects)
    assert "Exploratory results" in render_scientific_report_html(report)
    assert "All specimens remain included" in render_scientific_report_html(report)


def test_publication_uses_reviewed_reference_cohort_and_preserves_legacy_report(
    tmp_path: Path,
) -> None:
    from diffeoforge.desktop.reference_result_review import (
        review_desktop_reference_result,
        review_reference_result,
        save_registration_qc_draft,
    )
    from diffeoforge.desktop.registration_release import (
        inspection_binding,
        release_registration_results,
    )
    from diffeoforge.publication_bundle import write_publication_bundle

    run = _completed_reference_run(tmp_path)
    legacy = review_reference_result(run)
    legacy_report = write_scientific_atlas_report(
        collect_scientific_atlas_report(run, created_at=FIXED_TIME), tmp_path / "legacy-report"
    )
    review = review_desktop_reference_result(run)
    all_names = [item.subject_name for item in review.registration_qc]
    excluded, uncertain = all_names[:2]
    decisions = dict.fromkeys(all_names, "pass")
    decisions.update({excluded: "fail", uncertain: "uncertain"})
    visual = {name: inspection_binding(review, name) for name in decisions}
    save_registration_qc_draft(review, decisions, visual_inspections=visual)
    release_registration_results(review, decisions, visual)
    selected = review_desktop_reference_result(run)

    destination = tmp_path / "reviewed-publication"
    publication = write_publication_bundle(run, destination, created_at=FIXED_TIME)
    payload = json.loads(
        (destination / "scientific-report" / SCIENTIFIC_REPORT_JSON).read_text("utf-8")
    )
    method = payload["shape_space_method"]
    assert method["atlas_subject_count"] == len(all_names)
    assert method["pca_subject_count"] == len(all_names) - 1
    assert method["qc_cohort"]["excluded_subjects"] == [excluded]
    assert uncertain in method["qc_cohort"]["included_subjects"]
    assert next(
        c["status"] for c in payload["claim_matrix"] if c["claim_id"] == "registration_quality"
    ) == "not_supported"
    assert payload["registration_qc"]["subject_count"] == len(all_names)
    projected = destination / "tables-and-evidence" / "pca-scores.csv"
    assert projected.read_bytes() == selected.artifact("pca-scores").path.read_bytes()
    assert publication.manifest["source"]["analysis_manifest_sha256"] == (
        selected.bundle_manifest_sha256
    )
    verified_legacy = verify_scientific_atlas_report(legacy_report.directory)
    assert verified_legacy.directory == legacy_report.directory
    assert legacy.bundle_directory.is_dir()

    decisions[excluded] = "pass"
    save_registration_qc_draft(selected, decisions, visual_inspections=visual)
    with pytest.raises(ScientificReportError, match="saved release no longer matches"):
        collect_scientific_atlas_report(run)
