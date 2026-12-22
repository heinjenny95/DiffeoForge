"""Synthetic reference histories must agree before any scientific reuse."""

import json

import pytest
from test_reference_pca import _completed_export_recovery, _completed_reference_run
from test_runs import _finish_at_cap, abandon_prepared_run, write_run_config

from diffeoforge.config import ConfigurationError
from diffeoforge.desktop.reference_result_review import review_reference_result
from diffeoforge.desktop.result_review import ModernResultReviewError
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_calibration_metrics import collect_reference_calibration_run_metrics
from diffeoforge.reference_pca import (
    REFERENCE_PCA_MANIFEST,
    REFERENCE_PCA_SIDECAR,
    ReferencePCAError,
    verify_reference_pca_bundle,
    write_reference_pca_bundle,
)
from diffeoforge.result_report import collect_run_report
from diffeoforge.runs import prepare_run, recover_run
from diffeoforge.scientific_report import ScientificReportError, collect_scientific_atlas_report


@pytest.mark.parametrize("last", [
    "1,-8,-7.4,-9.6",  # regularity
    "1,-8,-7.5,-0.6",  # attachment
    "1,-9,-7.4,-0.6",  # log likelihood
    "2,-8,-7.4,-0.6",  # iteration
    "0,-10,-9.5,-0.5",  # duplicate
    "",  # missing
])
def test_legacy_csv_disagreement_blocks_all_consumers(tmp_path, last):
    run = _completed_reference_run(tmp_path)
    csv_path = run / "logs/convergence.csv"
    csv_path.write_text(csv_path.read_text().replace("1,-8,-7.4,-0.6", last))
    with pytest.raises(ConfigurationError, match="(?i)convergence"):
        collect_reference_calibration_run_metrics(run)
    with pytest.raises(ModernResultReviewError, match="(?i)convergence"):
        review_reference_result(run, qc_only=True)
    with pytest.raises(ReferencePCAError, match="(?i)convergence"):
        write_reference_pca_bundle(run)
    with pytest.raises(ScientificReportError, match="(?i)convergence"):
        collect_scientific_atlas_report(run)


@pytest.mark.parametrize("name", ["deformetrica.log", "convergence.csv", "process-output.log"])
def test_completed_run_rejects_changes_even_when_observations_match(tmp_path, monkeypatch, name):
    run = _finish_at_cap(tmp_path, monkeypatch)
    assert collect_run_report(run).final_iteration == 300
    path = run / "logs" / name
    if name.endswith(".log"):
        path.write_text(path.read_text() + "Tolerance threshold met.\n")
    else:
        path.write_text(path.read_text().replace("-2.0", "-2.00"))
    with pytest.raises(ConfigurationError, match="(?i)convergence"):
        collect_run_report(run)


def test_recovery_rejects_consistently_edited_orphan_pair(tmp_path):
    run = prepare_run(write_run_config(tmp_path), run_id="abandoned")
    abandon_prepared_run(run)
    recover_run(run, reason="synthetic", confirm_process_stopped=True)
    events = run / "events.jsonl"
    events.write_bytes(b"".join(events.read_bytes().splitlines(keepends=True)[:-1]))
    before = events.read_bytes()
    for name in ("convergence.csv", "deformetrica.log"):
        path = run / "logs" / name
        path.write_text(path.read_text().replace("-10", "-11"))
    with pytest.raises(ConfigurationError, match="(?i)convergence"):
        recover_run(run, reason="reconcile", confirm_process_stopped=True)
    assert events.read_bytes() == before


@pytest.mark.parametrize("recovered", [False, True])
def test_new_results_bind_both_files(tmp_path, monkeypatch, recovered):
    if recovered:
        run = prepare_run(write_run_config(tmp_path), run_id="abandoned")
        abandon_prepared_run(run)
        recover_run(run, reason="synthetic", confirm_process_stopped=True)
    else:
        run = _finish_at_cap(tmp_path, monkeypatch)
    result = json.loads((run / "result.json").read_text())
    assert result["result_version"] == "0.2"
    for name in ("logs/convergence.csv", "logs/deformetrica.log"):
        assert result["convergence_sha256"][name] == sha256_file(run / name)
    assert len(collect_run_report(run).convergence) == 1


@pytest.mark.parametrize("change", ["csv", "log", "missing_hash", "missing_file", "bad_schema"])
def test_new_results_require_complete_matching_evidence(tmp_path, monkeypatch, change):
    run = _finish_at_cap(tmp_path, monkeypatch)
    result_path = run / "result.json"
    result = json.loads(result_path.read_text())
    hashes = result["convergence_sha256"]
    if change in {"csv", "log"}:
        # Even a new matching file hash cannot make the CSV and log agree.
        name = "logs/convergence.csv" if change == "csv" else "logs/deformetrica.log"
        path = run / name
        path.write_text(path.read_text().replace("-10", "-11"))
        hashes[name] = sha256_file(path)
    elif change == "missing_hash":
        del hashes["logs/deformetrica.log"]
    elif change == "missing_file":
        (run / "logs/convergence.csv").unlink()
    else:
        del result["convergence_sha256"]
    result_path.write_text(json.dumps(result))
    with pytest.raises(ConfigurationError, match="(?i)convergence"):
        collect_run_report(run)


def test_legacy_replay_preserves_source_and_discloses_limits(tmp_path):
    run = _completed_reference_run(tmp_path)
    before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
    metrics = collect_reference_calibration_run_metrics(run)
    assert metrics.deformation_energy == 0.6
    assert metrics.attachment_objective_magnitude == 7.4
    assert any("without terminal convergence hashes" in note for note in metrics.notes)
    review = review_reference_result(run, qc_only=True)
    assert any("CSV agrees with the retained log" in note for note in review.scientific_boundaries)
    assert {p: p.read_bytes() for p in run.rglob("*") if p.is_file()} == before
    log = run / "logs/deformetrica.log"
    log.write_text("Tolerance threshold met.\n")
    assert any("cannot independently confirm" in n for n in collect_run_report(run).notices)
    log.write_text("# DiffeoForge paired convergence v1\nTolerance threshold met.\n")
    with pytest.raises(ConfigurationError, match="(?i)convergence"):
        collect_run_report(run)


def test_changed_log_during_calibration_blocks_stop_classification(tmp_path):
    run = _completed_reference_run(tmp_path)

    def alter_stop(done, total, _message):
        if done == total:
            log = run / "logs/deformetrica.log"
            log.write_text(log.read_text().replace("Tolerance threshold met.", "Unknown."))

    with pytest.raises(ConfigurationError, match="changed after report verification"):
        collect_reference_calibration_run_metrics(run, progress_callback=alter_stop)


def test_rehashed_standalone_bundle_still_requires_log_agreement(tmp_path):
    run = _completed_reference_run(tmp_path)
    bundle = write_reference_pca_bundle(run)
    manifest_path = bundle / REFERENCE_PCA_MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    record = manifest["optimization"]["terminal_log"]
    log = bundle / record["copied_path"]
    log.write_bytes(log.read_bytes().replace(b"regularity = -0.6", b"regularity = -9.6"))
    record["sha256"] = sha256_file(log)
    artifact = next(item for item in manifest["artifacts"] if item["path"] == record["copied_path"])
    artifact["sha256"] = record["sha256"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (bundle / REFERENCE_PCA_SIDECAR).write_text(sha256_file(manifest_path) + "\n")
    with pytest.raises(ReferencePCAError, match="differs from the retained Deformetrica log"):
        verify_reference_pca_bundle(bundle)


def test_export_recovery_checks_original_paired_log_and_native_history(tmp_path):
    from test_reference_pca import _reseal_export_fixture

    run, source = _completed_export_recovery(tmp_path)
    original_result = source / "result.json"
    result = json.loads(original_result.read_text())
    result["result_version"] = "0.2"
    result["convergence_sha256"] = {
        name: sha256_file(source / name)
        for name in ("logs/convergence.csv", "logs/deformetrica.log")
    }
    original_result.write_text(json.dumps(result))
    declaration_path = run / "resume/final-export-recovery.json"
    declaration = json.loads(declaration_path.read_text())
    declaration["source_result_sha256"] = sha256_file(original_result)
    declaration_path.write_text(json.dumps(declaration))
    _reseal_export_fixture(run)
    assert collect_reference_calibration_run_metrics(run).deformation_energy == 0.6
    paired = source / "logs/deformetrica.log"
    paired.write_text(paired.read_text() + "Additional stop marker.\n")
    with pytest.raises(ConfigurationError, match="(?i)convergence"):
        collect_reference_calibration_run_metrics(run)
