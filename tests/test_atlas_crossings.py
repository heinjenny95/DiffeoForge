"""Crossings, edge contacts and visual review on synthetic material surfaces."""

import itertools
import json
from dataclasses import replace

import numpy as np
import pytest
from test_reference_pca import _completed_reference_run

from diffeoforge import atlas_crossings as geometry
from diffeoforge.desktop import reference_result_review as results
from diffeoforge.desktop.atlas_qc import WORKFLOW, measurement_text
from diffeoforge.desktop.registration_release import (
    inspection_binding,
    registration_inspection_plan,
    release_registration_results,
)
from diffeoforge.desktop.result_review import ModernResultReviewError
from diffeoforge.mesh import TriangleMesh, sha256_file

TRIANGLE = [(0, 0, 0), (4, 0, 0), (0, 4, 0)]


@pytest.mark.parametrize(("other", "crossing"), [
    ([(1, 1, -1), (1, 1, 1), (2, 1, 1)], True),
    ([(0, 0, 0), (1, 1, -1), (1, 1, 1)], True),
    ([(0, 0, 0), (-1, -1, -1), (-1, -1, 1)], False),
    ([(0, 0, 0), (4, 0, 0), (1, 1, 1)], False),
    ([(1, 1, 0), (2, 1, 0), (1, 2, 0)], False),
    ([(1, 1, 0), (2, 1, 0), (1, 2, 1)], False),
    ([(4, 0, 0), (4, 1, -1), (4, 1, 1)], False),
    ([(1, 1, -5e-324), (1, 1, 5e-324), (2, 1, 5e-324)], True),
])
def test_strict_interior_only_even_at_a_shared_vertex(other, crossing):
    points = np.array(TRIANGLE + other, dtype=float)
    a, b = [0, 1, 2], [3, 4, 5]
    for first, second in itertools.product(itertools.permutations(a), itertools.permutations(b)):
        faces = np.array([first, second])
        expect = {(0, 1)} if crossing else set()
        assert geometry._pairs(points, faces) == expect
        for original in a:
            for extra in b:
                if np.array_equal(points[original], points[extra]):
                    faces[faces == extra] = original
        assert geometry._pairs(points, faces) == expect


def test_pruning_matches_all_pairs_and_odd_leaf_counts(monkeypatch):
    monkeypatch.setattr(geometry, "_BATCH", 5)
    rng = np.random.default_rng(411)
    for count in (1, 3, 14, 25):
        points = rng.normal(size=(count + 5, 3))
        faces = np.array([rng.choice(len(points), 3, replace=False) for _ in range(count)])
        expected = {
            (i, j) for i, j in itertools.combinations(range(count), 2)
            if geometry._crosses(points[faces[[i, j]]])
        }
        assert geometry._pairs(points, faces) == expected
        points[:, 2] *= 1e-50
        assert geometry._pairs(points, faces) == expected


def test_replaced_crossings_and_bounded_failure(monkeypatch):
    a = [(1, 1, -1), (1, 1, 1), (2, 1, 1)]
    b = [(7, 7, -1), (7, 7, 1), (8, 7, 1)]
    faces = tuple(map(tuple, np.arange(9).reshape(3, 3)))
    template = TriangleMesh(tuple(TRIANGLE + a + b), faces)
    fit = TriangleMesh(tuple(TRIANGLE + b + a), faces)
    screen = geometry.CrossingScreen(template, "a" * 64)
    row = screen.measure(fit, "b" * 64)
    assert row["template_pairs"] == row["reconstruction_pairs"] == 1
    assert row["resolved_pairs"] == row["additional_pairs"] == 1
    assert row["additional_pair_examples_zero_based"] == [[0, 2]]
    assert row["additional_faces"] == 2
    assert screen.measure(template, "a" * 64)["additional_pairs"] == 0
    with pytest.raises(ValueError, match="connectivity"):
        screen.measure(replace(fit, triangles=faces[::-1]), "b" * 64)
    monkeypatch.setattr(geometry, "_PAIR_LIMIT", 0)
    with pytest.raises(ValueError, match="Too many crossings"):
        screen.measure(fit, "b" * 64)
    with pytest.raises(RuntimeError, match="interrupted"):
        screen.measure(fit, "b" * 64, progress=lambda: _interrupt())


def _interrupt():
    raise RuntimeError("interrupted")


def test_excessive_overlap_or_exact_fallback_never_produces_a_partial_screen(monkeypatch):
    duplicate = np.repeat(np.array([TRIANGLE], dtype=float), 2000, axis=0)
    with pytest.raises(ValueError, match="Too many overlapping boxes"):
        list(geometry._candidate_pairs(duplicate, None))
    monkeypatch.setattr(geometry, "_EXACT_LIMIT", 0)
    with pytest.raises(ValueError, match="Too many ambiguous"):
        geometry._pairs(duplicate[:2].reshape(-1, 3), np.arange(6).reshape(2, 3))


def test_crossing_without_p95_outlier_blocks_automatic_pca(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path, three_components=True)
    # Seal a different synthetic endpoint. Moving one vertex through the
    # opposite wall creates multiple crossing pairs in a single region.
    inventory = run / "output-inventory.json"
    manifest = json.loads(inventory.read_bytes())
    rec = next(row for row in manifest["files"] if "__Reconstruction__" in row["path"])
    path = run / "output" / rec["path"]
    lines = path.read_text().splitlines()
    lines[5] = "0.5 -1 0.1"
    path.write_text("\n".join(lines) + "\n")
    rec.update(bytes=path.stat().st_size, sha256=sha256_file(path))
    inventory.write_text(json.dumps(manifest))
    result = run / "result.json"
    meta = json.loads(result.read_bytes())
    meta["outputs"].update(
        inventory_sha256=sha256_file(inventory),
        total_bytes=sum(row["bytes"] for row in manifest["files"]),
    )
    result.write_text(json.dumps(meta))
    # Isolate the topology rule with identical distances.
    from diffeoforge import atlas_surface_qc

    monkeypatch.setattr(
        atlas_surface_qc, "_summarize", lambda *_: dict(
            p95=1.0, p95_percent=1.0, target_to_reconstruction_p95=1.0,
            reconstruction_to_target_p95=1.0,
        )
    )
    review = results.review_desktop_reference_result(run)
    assert review.pca_pending and review.registration_geometry == geometry.VERSION
    assert not list(run.glob("analysis/reference-pca-*"))
    plan = registration_inspection_plan(review)
    assert plan["threshold"] == 1.0
    name, = plan["flagged_subjects"]
    issue = review.registration_qc_item(name)
    assert issue.surface_qc["crossings"]["additional_pairs"] > 0
    assert "crossing triangle pairs" in plan["flagged_subjects"][name]
    assert "estimated template" in measurement_text(issue)
    with pytest.raises(ModernResultReviewError, match="inspect"):
        release_registration_results(review, {}, {})
    clear = replace(issue, surface_qc={"p95": 1.0})
    invalid = replace(review, registration_qc=(clear,))
    with pytest.raises(ModernResultReviewError, match="crossing evidence"):
        registration_inspection_plan(invalid)
    decisions = {name: "uncertain"}
    inspections = {name: inspection_binding(review, name)}
    results.save_registration_qc_draft(review, decisions, visual_inspections=inspections)
    release_registration_results(review, decisions, inspections)
    complete = results.review_desktop_reference_result(run)
    assert not complete.pca_pending and complete.pca_excluded_subjects == ()
    marker = run / "reviews" / WORKFLOW
    saved = json.loads(marker.read_bytes())
    saved["screening"]["surface_qc"][name]["crossings"]["additional_pairs"] = 0
    marker.write_text(json.dumps(saved))
    with pytest.raises(ModernResultReviewError, match="different evidence"):
        results.review_desktop_reference_result(run)


def test_failed_crossing_check_never_masquerades_as_zero(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path)
    monkeypatch.setattr(geometry, "_pairs", lambda *_: _interrupt())
    review = results.review_desktop_reference_result(run)
    assert review.pca_pending and not review.registration_qc
    assert "interrupted" in review.pca_blocked_reason
    assert not (run / "reviews" / WORKFLOW).exists()


def test_v2_distance_only_review_keeps_its_original_scope(tmp_path, monkeypatch):
    run = _completed_reference_run(tmp_path, three_components=True)
    review = results.review_reference_result(run, _distance_only=True, qc_only=True)
    draft = results.save_registration_qc_draft(review, {})
    original = draft.read_bytes()
    monkeypatch.setattr(geometry, "_pairs", lambda *_: pytest.fail("Historical scope changed"))
    reopened = results.review_desktop_reference_result(run)
    assert reopened.registration_geometry is None
    assert draft.read_bytes() == original
    assert json.loads((run / "reviews" / WORKFLOW).read_bytes())["version"] == 2


def test_stale_geometry_cannot_be_published_or_accepted_after_export(tmp_path):
    from test_reference_pca import _reference_run_with_pca

    from diffeoforge.scientific_report import (
        ScientificReportError,
        collect_scientific_atlas_report,
        verify_scientific_atlas_report,
        write_scientific_atlas_report,
    )

    run = _reference_run_with_pca(tmp_path, created_at="2026-08-30T12:00:00+00:00")
    report = collect_scientific_atlas_report(run)
    saved = write_scientific_atlas_report(report, tmp_path / "report")
    assert verify_scientific_atlas_report(saved.directory).directory == saved.directory
    mesh = report.review.artifact("estimated-template").path
    mesh.write_bytes(mesh.read_bytes() + b"\n")
    with pytest.raises(ScientificReportError, match="changed"):
        write_scientific_atlas_report(report, tmp_path / "stale")
    assert not (tmp_path / "stale").exists()
    with pytest.raises(ScientificReportError):
        verify_scientific_atlas_report(saved.directory)


def test_desktop_cancels_nested_review_before_pca_or_export(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop.widgets import (
        _PublicationBundleWorker,
        _ResultReviewWorker,
        _ScientificReportWorker,
    )
    from diffeoforge.mesh_filter_worker import current_cancellation

    app = QApplication.instance() or QApplication(["desktop-geometry-cancel"])
    run = _completed_reference_run(tmp_path)
    destination = tmp_path / "unpublished"
    for worker in (
        _ResultReviewWorker(run, reference=True, announce_result=True),
        _ResultReviewWorker(run, reference=True),
        _ScientificReportWorker(run, destination),
        _PublicationBundleWorker(run, destination),
    ):
        errors, done = [], []
        worker.signals.failed.connect(errors.append)
        worker.signals.succeeded.connect(done.append)
        worker.request_cancel()
        worker.run()
        app.processEvents()
        assert not done and errors and "cancelled" in errors[0].lower()
        assert current_cancellation() is None
        assert not destination.exists()
        assert not (run / "reviews" / WORKFLOW).exists()


def test_cancel_nested_geometry_reverification_keeps_publication_private(tmp_path, monkeypatch):
    from test_reference_pca import _reference_run_with_pca

    from diffeoforge import publication_bundle

    run = _reference_run_with_pca(tmp_path, created_at="2026-08-30T12:00:00+00:00")
    destination = tmp_path / "publication"

    def interrupt(_):
        raise InterruptedError("Cancelled on source reopen")

    monkeypatch.setattr(publication_bundle, "verify_scientific_atlas_report", interrupt)
    with pytest.raises(InterruptedError, match="Cancelled on source reopen"):
        publication_bundle.write_publication_bundle(run, destination)
    assert not destination.exists()
    assert not list(tmp_path.glob(".publication.tmp-*"))


def test_rehashed_csv_cannot_relabel_a_crossing_count(tmp_path):
    from test_reference_pca import _reference_run_with_pca

    import diffeoforge.scientific_report as reports

    run = _reference_run_with_pca(tmp_path, created_at="2026-08-30T12:00:00+00:00")
    root = tmp_path / "report"
    reports.write_scientific_atlas_report(reports.collect_scientific_atlas_report(run), root)
    csv = root / reports.SCIENTIFIC_SUBJECTS_CSV
    header, row, rest = csv.read_bytes().split(b"\n", 2)
    assert header.endswith(b"additional_pairs,additional_faces")
    csv.write_bytes(header + b"\n" + row.rsplit(b",", 2)[0] + b",111,222\n" + rest)
    manifest = root / reports.SCIENTIFIC_REPORT_MANIFEST
    fields = json.loads(manifest.read_bytes())
    record = next(item for item in fields["artifacts"] if item["path"] == csv.name)
    record.update(bytes=csv.stat().st_size, sha256=sha256_file(csv))
    manifest.write_text(json.dumps(fields), encoding="utf-8")
    (root / reports.SCIENTIFIC_REPORT_SIDECAR).write_text(sha256_file(manifest), encoding="ascii")
    with pytest.raises(reports.ScientificReportError, match="QC table differs"):
        reports.verify_scientific_atlas_report(root)
