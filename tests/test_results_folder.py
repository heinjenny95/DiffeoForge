"""Readable desktop output is a convenience copy, never a new evidence source."""

import csv
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_atlas_qc_workflow import _manual_release
from test_reference_pca import _completed_reference_run

from diffeoforge.desktop import results_folder as folders
from diffeoforge.desktop.reference_result_review import review_desktop_reference_result
from diffeoforge.desktop.results_gallery import GalleryArtifact
from diffeoforge.reference_atlas_handoff import METHOD


def test_desktop_publishes_only_released_files_at_guided_project_root(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop import widgets

    app = QApplication.instance() or QApplication(["desktop-results"])
    project = tmp_path / "Study ä"
    selected = project / "calibration" / "guided-pilot-abc" / "selected"
    runs = selected / "runs"
    runs.mkdir(parents=True)
    (project / "atlas.yaml").write_text("project: {}")
    run = _completed_reference_run(runs, run_id="desktop-ref-example")
    pending = review_desktop_reference_result(run)
    assert folders.prepare_results_folder(replace(pending, pca_pending=True)).directory is None
    assert not (project / "Results").exists()
    _manual_release(pending)
    worker = widgets._ResultReviewWorker(run, reference=True)
    reviews, errors = [], []
    worker.signals.succeeded.connect(reviews.append)
    worker.signals.failed.connect(errors.append)
    worker.run()
    assert not errors and len(reviews) == 1
    review = reviews[0]
    directory = worker.results_folder.directory
    assert directory is not None, worker.results_folder.warning
    assert directory.parent == project / "Results"
    assert not (selected / "Results").exists()
    scores = review.artifact("pca-scores").path
    assert (directory / "PCA/Scores.csv").read_bytes() == scores.read_bytes()
    with (directory / "Quality control.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len(review.registration_qc)
    for row in rows:
        item = review.registration_qc_item(row["Specimen"])
        output = directory / row["Reconstruction"]
        original = review.artifact(item.reconstruction_artifact_key).path
        assert output.read_bytes() == original.read_bytes()
        assert not output.samefile(original)

    window = widgets.DiffeoForgeWindow()
    opened = []
    monkeypatch.setattr(widgets, "save_library_preference", lambda **kw: None)
    monkeypatch.setattr(
        widgets.QDesktopServices, "openUrl",
        lambda url: opened.append(Path(url.toLocalFile())) or True,
    )
    window._worker = worker
    window._run_result = SimpleNamespace(terminal_event=SimpleNamespace(
        payload={"destination": str(runs / "another")}
    ))
    window._result_review_succeeded(review)
    assert window._run_result is None and window.run_result_card.isHidden()
    assert not window.open_results_folder_button.isHidden()
    window.open_results_folder_button.click()
    assert opened == [directory]
    window._replace_result_review(None)
    assert window.open_results_folder_button.isHidden()
    assert window._results_folder.directory is None
    window.close()
    window.deleteLater()
    app.processEvents()


def test_exhausted_search_stays_incomplete_after_review_export_and_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop import widgets
    from diffeoforge.desktop.atlas_stop_text import reason_label
    from diffeoforge.reference_atlas_stop import ITERATION_TARGET, MORPHOSPACE_STABILITY

    app = QApplication.instance() or QApplication(["desktop-incomplete-atlas"])
    (tmp_path / "atlas.yaml").write_text("project: {}")
    runs = tmp_path / "runs"
    runs.mkdir()
    run = _completed_reference_run(runs, run_id="desktop-ref-stopped")
    pending = review_desktop_reference_result(run)
    _manual_release(pending)
    released = review_desktop_reference_result(run)
    assert not released.pca_pending
    reason = "line_search_exhausted"
    stop = dict(
        optimizer_termination_reason=reason,
        optimizer_cycles_completed=1,
        optimizer_last_logged_iteration=1,
        atlas_stop_mode=MORPHOSPACE_STABILITY,
        atlas_stop_label=reason_label(reason, MORPHOSPACE_STABILITY),
    )
    notices = []
    monkeypatch.setattr(widgets, "save_library_preference", lambda **kw: None)
    monkeypatch.setattr(
        widgets, "notify",
        lambda _w, title, text, **kw: notices.append((title, text, kw.get("warning"))),
    )
    window = widgets.DiffeoForgeWindow()
    monkeypatch.setattr(window, "_refresh_convergence_advice", lambda _source: None)
    tasks = []
    monkeypatch.setattr(window._thread_pool, "start", tasks.append)
    try:
        # A successfully written checkpoint must never announce a converged atlas.
        window._worker = widgets._ResultReviewWorker(run, reference=True, announce_result=True)
        window._result_review_succeeded(replace(pending, **stop))
        assert window.page_stack.currentIndex() == 4
        assert not window.atlas_stop_warning.isHidden()
        warning = window.atlas_stop_warning.text()
        assert "Atlas incomplete" in warning and "accepted iteration 1" in warning
        assert "morphospace stability unconfirmed" in warning
        assert "diagnosis only" in warning
        assert "saved pilot" in warning
        assert len(notices) == 1 and notices[0][0] == "Atlas incomplete"
        assert notices[0][2] and "Line search exhausted" in notices[0][1]
        assert "diagnostic" in window.result_qc_finalize_button.text()
        assert window.run_state_label.objectName() == "statusWarning"
        assert window.run_progress_bar.format() == "Optimization stopped"

        # Reopening an already released PCA must remain quiet and retain the warning.
        diagnostic = replace(released, **stop)
        window._worker = widgets._ResultReviewWorker(run, reference=True)
        window._result_review_succeeded(diagnostic)
        assert window.page_stack.currentIndex() == 5
        assert window.run_stage_label.text() == "Atlas incomplete"
        assert window.result_status_label.objectName() == "statusWarning"
        assert window.result_completion_label.objectName() == "statusWarning"
        assert window.registration_release_status_label.objectName() == "statusWarning"
        assert len(notices) == 1
        for index in (6, 4, 5):
            window.page_stack.setCurrentIndex(index)
            assert window.atlas_stop_warning.text() == warning
            assert not window.atlas_stop_warning.isHidden()
        window.show()
        app.processEvents()
        assert not tasks and window._worker is None
        window.page_stack.setCurrentIndex(6)
        assert window.visualization_panel.retry.isVisible()
        window.visualization_panel.retry.click()
        assert len(tasks) == 1
        assert isinstance(tasks[0], widgets._ReferencePCADeformationWorker)
        window._reference_pca_deformation_failed("test cancellation")
        window.hide()
        folder = folders.prepare_results_folder(diagnostic)
        assert folder.directory is not None, folder.warning
        assert "Incomplete" in folder.directory.name
        for name in ("Read me.txt", "Sources.txt"):
            assert (folder.directory / name).read_text(encoding="utf-8").startswith(warning)
        assert (folder.directory / "PCA/Scores.csv").read_bytes() == (
            released.artifact("pca-scores").path.read_bytes()
        )
        # A cap reached before the stability rule differs from an explicit fixed target.
        capped = replace(
            released, optimizer_termination_reason="iteration_limit",
            optimizer_last_logged_iteration=300, optimizer_cycles_completed=300,
            atlas_stop_mode=MORPHOSPACE_STABILITY,
            atlas_stop_label=reason_label("iteration_limit", MORPHOSPACE_STABILITY),
        )
        window._result_review_succeeded(capped)
        assert window.run_stage_label.text() == "Atlas incomplete"
        assert "stability criterion unmet" in window.atlas_stop_warning.text()
        assert "saved checkpoint" in window.atlas_stop_warning.text()
        assert "saved pilot" not in window.atlas_stop_warning.text()
        for mode, name in (
            ("deformetrica_convergence", "Deformetrica convergence criterion unmet"),
            ("gradient_convergence", "Gradient convergence criterion unmet"),
            ("optimizer_convergence", "optimizer tolerance criterion unmet"),
        ):
            limited = replace(
                capped, atlas_stop_mode=mode,
                atlas_stop_label=reason_label("iteration_limit", mode),
            )
            window._result_review_succeeded(limited)
            assert window.run_stage_label.text() == "Atlas incomplete"
            assert name in window.atlas_stop_warning.text()
            folder = folders.prepare_results_folder(limited)
            assert folder.directory is not None, folder.warning
            assert name in (folder.directory / "Read me.txt").read_text(encoding="utf-8")
        unknown = replace(
            capped, optimizer_termination_reason="unverified_stop",
            atlas_stop_label=None, optimizer_last_logged_iteration=None,
        )
        window._result_review_succeeded(unknown)
        assert window.run_stage_label.text() == "Atlas incomplete"
        assert "Atlas stop unverified" in window.atlas_stop_warning.text()
        folder = folders.prepare_results_folder(unknown)
        assert folder.directory is not None, folder.warning
        assert "Atlas stop unverified" in (folder.directory / "Read me.txt").read_text(
            encoding="utf-8",
        )
        window._result_review_succeeded(replace(
            capped, atlas_stop_mode=ITERATION_TARGET,
            atlas_stop_label=reason_label("iteration_limit", ITERATION_TARGET),
        ))
        assert window.atlas_stop_warning.isHidden()
        assert window.visualization_panel.retry.isHidden()
        assert window.run_stage_label.text() == "Atlas ready"
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.fixture
def released(tmp_path, monkeypatch):
    (tmp_path / "atlas.yaml").write_text("project: {}")
    run = tmp_path / "runs" / "desktop-ref-example"
    run.mkdir(parents=True)
    manifest = run / "manifest.json"
    manifest.write_text(json.dumps({"created_at": "2026-01-02T10:20:30Z"}))
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    review = SimpleNamespace(
        run_directory=run, workflow_manifest_path=manifest, workflow_manifest_sha256=digest,
        engine_route="deformetrica_reference", pca_pending=False, pca_review_sha256="b" * 64,
        bundle_manifest_sha256="c" * 64, optimizer_termination_reason="morphospace_stable",
        optimizer_last_logged_iteration=294, optimizer_cycles_completed=300,
    )
    monkeypatch.setattr(folders, "_check_release", lambda review: {})
    monkeypatch.setattr(folders, "result_files", lambda *_: {"PCA/Scores.csv": b"original\n"})
    monkeypatch.setattr(folders, "default_gallery_directory", lambda review: None)
    return review


@pytest.mark.parametrize("direct", [True, False])
def test_label_uses_verified_setup_instead_of_guessing_from_the_run_id(released, direct):
    plan = {"method": METHOD, "direct_joint_start": {"version": "v1"} if direct else None}
    config = {
        "project": {"parameter_provenance": {"recommendation": {
            "calibration_result": {"full_cohort_initialization": plan}
        }}},
        "optimization": {"convergence_tolerance": 1e-6},
    }
    manifest = {"created_at": "2026-01-02T10:20:30Z", "effective_config": config}
    released.optimizer_termination_reason = "native_tolerance"
    label = folders._folder_label(released, manifest)
    assert ("Direct start" if direct else "Individual fits") in label
    assert "Tolerance 1e-06" in label


def test_native_iteration_cap_without_adaptive_stop_is_identified(released):
    released.optimizer_termination_reason = "maximum_iterations"
    released.optimizer_last_logged_iteration = None
    result = folders.prepare_results_folder(released)
    assert "Iteration limit" in result.directory.name
    assert "iteration 300" not in result.directory.name


@pytest.mark.parametrize("name", ["Gradient", "Deformetrica"])
def test_result_name_and_published_summary_bind_the_joint_rule(released, monkeypatch, name):
    from diffeoforge.reference_atlas_stop import independent_policy

    policy = independent_policy(f"{name.lower()}_convergence", tolerance=1e-6)
    manifest = json.loads(released.workflow_manifest_path.read_bytes())
    manifest["effective_config"] = {
        "project": {"atlas_stop": policy}, "optimization": {"convergence_tolerance": 1e-4},
    }
    released.workflow_manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    released.workflow_manifest_sha256 = hashlib.sha256(
        released.workflow_manifest_path.read_bytes()
    ).hexdigest()
    released.optimizer_termination_reason = "native_tolerance"
    summary = "Atlas/Stopping criteria summary.csv"
    monkeypatch.setattr(folders, "result_files", lambda *_: {summary: b"original\n"})
    result = folders.prepare_results_folder(released)
    assert f"{name} 1e-06" in result.directory.name
    assert (result.directory / summary).read_bytes() == b"original\n"
    binding = (result.directory / "Sources.txt").read_text(encoding="utf-8")
    assert "Snapshot paths" in binding and "require separate review" in binding
    assert summary in binding


def test_existing_case_variant_does_not_block_republishing_edited_results(tmp_path, released):
    manifest = json.loads(released.workflow_manifest_path.read_bytes())
    label = folders._folder_label(released, manifest)
    lower = tmp_path / "Results" / label.lower()
    edited = lower / "PCA/Scores.csv"
    edited.parent.mkdir(parents=True)
    edited.write_bytes(b"edited")
    second = folders.prepare_results_folder(released)
    assert second.directory is not None, second.warning
    assert second.directory.name == label + " (2)"
    assert (second.directory / "PCA/Scores.csv").read_bytes() == b"original\n"
    assert edited.read_bytes() == b"edited"
    assert folders.prepare_results_folder(released) == second


def test_idempotent_copies_keep_manual_edits_other_runs_and_changed_reviews(released):
    first = folders.prepare_results_folder(released)
    assert first.directory.name == "2026-01-02 10-20-30 UTC - Morphospace stable - iteration 300"
    assert folders.prepare_results_folder(released) == first
    edited = first.directory / "PCA/Scores.csv"
    edited.write_bytes(b"edited")
    second = folders.prepare_results_folder(released)
    assert second.directory.name == first.directory.name + " (2)"
    assert edited.read_bytes() == b"edited"
    assert folders.prepare_results_folder(released) == second
    released.pca_review_sha256 = "d" * 64
    third = folders.prepare_results_folder(released)
    assert third.directory.name.endswith(" (3)")
    released.run_directory = released.run_directory.with_name("desktop-ref-another")
    released.run_directory.mkdir()
    fourth = folders.prepare_results_folder(released)
    assert fourth.directory.name.endswith(" (4)")
    assert folders.prepare_results_folder(released) == fourth


def test_media_can_arrive_later_without_replacing_tables(released, monkeypatch):
    before = folders.prepare_results_folder(released)
    table = before.directory / "PCA/Scores.csv"
    stamp = table.stat().st_mtime_ns
    media = released.run_directory.parent.parent / "visualizations"
    media.mkdir()
    image = media / "example.png"
    image.write_bytes(b"image")
    monkeypatch.setattr(folders, "default_gallery_directory", lambda review: media)
    entry = GalleryArtifact(image, 5, hashlib.sha256(image.read_bytes()).hexdigest())
    monkeypatch.setattr(folders, "gallery_files", lambda *_: {"Figures/PC1.png": entry})
    assert folders.prepare_results_folder(released) == before
    assert table.stat().st_mtime_ns == stamp
    assert (before.directory / "Visualizations/Figures/PC1.png").read_bytes() == b"image"
    image.write_bytes(b"changed")
    monkeypatch.setattr(folders, "gallery_files", lambda *_: {"Figures/PC2.png": entry})
    outcome = folders.prepare_results_folder(released)
    assert outcome.directory == before.directory and outcome.warning
    assert not (before.directory / "Visualizations (2)").exists()


@pytest.mark.parametrize("reason", ["disk", "qc", "source", "write", "destination"])
def test_failed_copy_never_publishes_partial_data_or_blocks_results(
    tmp_path, released, monkeypatch, reason
):
    def fail(*args):
        raise OSError("test failure")

    results = tmp_path / "Results"
    if reason == "disk":
        monkeypatch.setattr(folders.shutil, "disk_usage", lambda *_: SimpleNamespace(free=0))
    if reason == "qc":
        checks = iter((True, False))
        monkeypatch.setattr(folders, "_check_release", lambda *_: {} if next(checks) else fail())
    if reason == "source":
        item = GalleryArtifact(released.workflow_manifest_path, 3, "a" * 64)
        monkeypatch.setattr(folders, "result_files", lambda *_: {"Atlas/Template.vtk": item})
    if reason == "write":
        monkeypatch.setattr(folders, "publish_directory_exclusive", fail)
    if reason == "destination":
        results.write_text("owner file")
    outcome = folders.prepare_results_folder(released)
    assert outcome.directory is None and outcome.warning
    if reason == "destination":
        assert results.read_text() == "owner file"
    else:
        assert not results.exists() or not list(results.iterdir())


def test_unrecognized_project_and_linked_results_do_not_redirect_copies(tmp_path, released):
    assert folders.project_for_atlas(tmp_path / "runs/pilot-example") is None
    assert folders.project_for_atlas(tmp_path / "runs/continue-01-attempt-01") is None
    assert folders.project_for_atlas(tmp_path / "runs/attempt-01") is None
    assert folders.project_for_atlas(tmp_path / "runs/export-only-abc") == tmp_path
    assert folders.project_for_atlas(tmp_path / "calibration/test/runs/task") is None
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (tmp_path / "Results").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("No directory symlink support")
    assert folders.prepare_results_folder(released).warning
    assert not list(outside.iterdir())
