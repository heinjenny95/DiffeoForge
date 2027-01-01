"""Loss of storage and memory must not damage a study or launch more work."""

import errno
import os
from pathlib import Path

import pytest
import yaml
from test_reference_validation import _calibrated_project
from test_stopping_evidence import _native_cohort
from test_study_orphan_recovery import _holdout

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_study as study
from diffeoforge.config import load_config
from diffeoforge.desktop.reference_result_review import review_desktop_reference_result
from diffeoforge.reference_atlas_stop import ITERATION_TARGET, independent_policy
from diffeoforge.reference_validation import ReferenceValidationError
from diffeoforge.reference_validation_metrics import collect_reference_validation_run_evidence
from diffeoforge.runs import execute_run, prepare_run


@pytest.mark.parametrize("metric", ["current", "varifold"])
def test_lab_and_atlas_measure_the_same_native_surfaces(tmp_path, metric):
    path = _native_cohort(tmp_path, metric)
    cfg = load_config(path)
    cfg["project"]["atlas_stop"] = independent_policy(ITERATION_TARGET, unlimited_iterations=False)
    cfg["optimization"]["max_iterations"] = 4
    path.write_text(yaml.safe_dump(cfg))
    run = prepare_run(path, run_id="desktop-ref-parity")
    assert execute_run(run) == 0
    evidence = collect_reference_validation_run_evidence(
        run, run_id=run.name, finalist_id="finalist", cohort_id="cohort",
    )
    atlas = review_desktop_reference_result(run)
    actual = {x.subject_name: x.residual_p95 for x in atlas.registration_qc}
    assert evidence.completed and len(actual) == 2 and max(actual.values()) > 0
    assert actual == dict(evidence.subject_residual_p95)


def test_short_write_rolls_back_even_after_restoring_a_ledger_without_trailing_lf(
    tmp_path, monkeypatch,
):
    study._append_event(tmp_path, "study_created", {"name": "a\u2028b"})
    path = tmp_path / study.VALIDATION_EVENTS
    before = path.read_bytes().rstrip(b"\n")
    path.write_bytes(before)
    original = Path.open

    def short_write(self, mode="r", *args, **kwargs):
        stream = original(self, mode, *args, **kwargs)
        if self == path and mode == "r+b":
            write = stream.write
            stream.write = lambda data: write(data[:len(data) // 2])
        return stream

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", short_write)
        with pytest.raises(study.ReferenceValidationStudyError, match="Short"):
            study._append_event(tmp_path, "run_started", {"run_id": "trial"})
    assert path.read_bytes() == before
    study._append_event(tmp_path, "run_started", {"run_id": "trial"})
    assert [r["event"] for r in study._load_events(tmp_path)] == ["study_created", "run_started"]


def test_failed_journal_sync_leaves_exact_prior_history_and_lease(tmp_path, monkeypatch):
    study._append_event(tmp_path, "study_created", {})
    path = tmp_path / study.VALIDATION_EVENTS
    before = path.read_bytes()
    sync = os.fsync

    def full(_fd):
        monkeypatch.setattr(os, "fsync", sync)
        raise OSError(errno.ENOSPC, "disk full")

    with study.validation_study_writer_lock(tmp_path):
        monkeypatch.setattr(os, "fsync", full)
        with pytest.raises(study.ReferenceValidationStudyError, match="disk full"):
            study._append_event(tmp_path, "run_started", {"run_id": "trial"})
        assert path.read_bytes() == before
        with pytest.raises(study.ReferenceValidationStudyError, match="Another validation writer"):
            with study.validation_study_writer_lock(tmp_path):
                pytest.fail("lost exclusive journal lease")
        study._append_event(tmp_path, "run_started", {"run_id": "trial"})
        assert len(study._load_events(tmp_path)) == 2


@pytest.mark.parametrize("test_holdout", [False, True])
@pytest.mark.parametrize("exc", [MemoryError, lambda: OSError(errno.ENOSPC, "disk full")])
def test_resource_failure_stops_queue(tmp_path, monkeypatch, test_holdout, exc):
    if test_holdout:
        snapshot = _holdout(tmp_path, monkeypatch)
        runner = holdout.ReferenceHoldoutStudyRunner
    else:
        snapshot = study.create_reference_validation_study(
            _calibrated_project(tmp_path), tmp_path / "study", resample_count=1,
        )
        runner = study.ReferenceValidationStudyRunner
    launched = []

    class NoSpace:
        def __init__(self, request):
            launched.append(request.run_id)

        def run(self, **kw):
            raise exc()

    root = snapshot.study_directory
    assert len(snapshot.runs) > 1
    with pytest.raises(ReferenceValidationError, match="memory|disk full"):
        runner(root, controller_factory=NoSpace).run_all()
    assert len(launched) == 1
    assert not (root / "report").exists()
    assert study._load_events(root)[-1]["event"] == "run_failed"


@pytest.mark.parametrize("action", ["report", "publication"])
def test_export_workers_release_ui_if_out_of_memory(tmp_path, monkeypatch, action):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop import widgets

    app = QApplication.instance() or QApplication(["desktop-low-memory"])

    def fail(*args, **kwargs):
        raise MemoryError()

    if action == "report":
        monkeypatch.setattr(widgets, "collect_scientific_atlas_report", fail)
        worker = widgets._ScientificReportWorker(tmp_path, tmp_path / "report")
    else:
        monkeypatch.setattr(widgets, "write_publication_bundle", fail)
        worker = widgets._PublicationBundleWorker(tmp_path, tmp_path / "publication")
    errors, successes = [], []
    worker.signals.failed.connect(errors.append)
    worker.signals.succeeded.connect(successes.append)
    worker.run()
    app.processEvents()
    assert len(errors) == 1 and "memory" in errors[0].lower()
    assert not successes
    assert not list(tmp_path.iterdir())
