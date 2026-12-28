"""Damaged backend receipts cannot authorize recovery or another execution."""

import json
from pathlib import Path

import pytest
from test_reference_validation import _calibrated_project
from test_reference_validation_recovery import _hashes
from test_study_orphan_recovery import _crash_after_backend, _holdout, _SyntheticBackend

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_validation_study as validation
from diffeoforge.cli import main
from diffeoforge.validation_progress import backend_status


@pytest.mark.parametrize("data", [
    b"null", b"[]", b'"completed"', b"0", b"", b'{"status":', b"\xff", b"{}",
    b'{"return_code":0}', b'{"status":"completed"}', b'{"status":[],"return_code":0}',
    b'{"status":"completed","return_code":false}', b'{"status":"completed","return_code":0.0}',
    b'{"status":"completed","return_code":1}', b'{"status":"completed","return_code":null}',
    b'{"status":"completed","return_code":0,"execution_error":"failed"}',
    b'{"status":"failed","return_code":0}', b'{"status":"failed"}',
    b'{"status":"failed","status":"completed","return_code":0}',
    b'{"status":"completed","return_code":0,"duration_seconds":NaN}',
])
def test_invalid_receipt_cannot_signal_progress(tmp_path, data):
    (tmp_path / "result.json").write_bytes(data)
    assert backend_status(tmp_path, verified=False) == "unknown"


def test_missing_receipt_is_allowed_before_a_terminal_event(tmp_path):
    def observe():
        return backend_status(
            tmp_path, verified=False, error_type=validation.ReferenceValidationStudyError,
        )

    assert observe() == "unknown"
    journal = tmp_path / "events.jsonl"
    journal.write_bytes(b'{"event":"prepared"}\n{"event":"started"}\n')
    assert observe() == "unknown"
    (tmp_path / "result.json").write_bytes(b'{"status":')
    with pytest.raises(validation.ReferenceValidationStudyError, match=r"result\.json"):
        observe()


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    return _calibrated_project(tmp_path_factory.mktemp("result-source"))


@pytest.mark.parametrize("mode", ["training", "holdout"])
def test_orphan_receipt_must_be_readable_before_resume(
    source, tmp_path, monkeypatch, capsys, mode,
):
    if mode == "training":
        initial = validation.create_reference_validation_study(
            source, tmp_path / "study", resample_count=1,
        )
        runner = validation.ReferenceValidationStudyRunner
        load = validation.load_reference_validation_study
        error = validation.ReferenceValidationStudyError
        command = "reference-validation-study-status"
    else:
        initial = _holdout(tmp_path, monkeypatch)
        runner = holdout.ReferenceHoldoutStudyRunner
        load = holdout.load_reference_holdout_study
        error = holdout.ReferenceHoldoutStudyError
        command = "reference-holdout-study-status"
    root = initial.study_directory
    with pytest.raises(SystemExit, match="study writer died"):
        runner(root, controller_factory=_SyntheticBackend).run_all(
            event_callback=_crash_after_backend,
        )
    before = load(root)
    run = before.runs[0].run_directory
    path = run / "result.json"
    receipt = path.read_bytes()
    result = json.loads(receipt)

    def blocked():
        original = _hashes(root)
        with pytest.raises(error, match=r"result\.json"):
            load(root)
        with pytest.raises(error, match=r"result\.json"):
            runner(root, controller_factory=pytest.fail).run_all(event_callback=pytest.fail)
        assert _hashes(root) == original

    path.unlink()
    blocked()
    path.mkdir()
    blocked()
    path.rmdir()
    for data in (b"[]", b"null", b"", b"\xff", receipt[:-2], b"{}"):
        path.write_bytes(data)
        blocked()
    assert main([command, str(root)]) == 2
    assert "result.json" in capsys.readouterr().err
    for key in ("run_id", "result_version", "status", "return_code", "outputs"):
        path.write_text(json.dumps({k: v for k, v in result.items() if k != key}), encoding="utf-8")
        blocked()
    path.write_bytes(receipt)
    read = Path.read_bytes

    def denied(self, *args, **kwargs):
        if self == path:
            raise PermissionError("access denied")
        return read(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", denied)
        blocked()
    assert load(root) == before


def test_result_damaged_before_measurement_stops_with_one_failed_attempt(source, tmp_path):
    root = tmp_path / "study"
    validation.create_reference_validation_study(source, root, resample_count=1)
    launched = []

    class Broken(_SyntheticBackend):
        def run(self, **kwargs):
            launched.append(self.request)
            assert len(launched) == 1
            result = super().run(**kwargs)
            (self.request.destination / "result.json").write_bytes(b"[]")
            return result

    runner = validation.ReferenceValidationStudyRunner(root, controller_factory=Broken)
    with pytest.raises(validation.ReferenceValidationStudyError, match=r"result\.json"):
        runner.run_all()
    before = _hashes(root)
    assert [e["event"] for e in validation._load_events(root)] == [
        "study_created", "run_started", "run_failed",
    ]
    assert (launched[0].destination / "result.json").read_bytes() == b"[]"
    with pytest.raises(validation.ReferenceValidationStudyError, match=r"result\.json"):
        runner.run_all()
    assert _hashes(root) == before


def test_verified_training_run_rechecks_local_receipt_on_resume(source, tmp_path):
    root = tmp_path / "study"
    validation.create_reference_validation_study(source, root, resample_count=1)
    runner = validation.ReferenceValidationStudyRunner(root, controller_factory=_SyntheticBackend)

    def stop_after_one(event):
        if event["event"] == "run_completed":
            runner.request_cancel()

    partial = runner.run_all(event_callback=stop_after_one)
    assert partial.completed_run_count == 1
    path = partial.runs[0].run_directory / "result.json"
    result = json.loads(path.read_bytes())
    for damage in (
        {"return_code": False}, {"run_id": "another-attempt"}, {"resume": {"semantics": []}},
        {"outputs": []}, {"convergence_sha256": None},
    ):
        path.write_text(json.dumps({**result, **damage}), encoding="utf-8")
        before = _hashes(root)
        with pytest.raises(validation.ReferenceValidationStudyError, match=r"result\.json"):
            validation.ReferenceValidationStudyRunner(
                root, controller_factory=pytest.fail,
            ).run_all()
        assert _hashes(root) == before
