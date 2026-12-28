"""Reopening an archived result must distinguish lost outputs from invalid inputs."""

import shutil
import subprocess
import sys

import pytest
from test_reference_calibration_study import _afk_runner, _approve_for_test
from test_study_report_recovery import _study, holdout, template, validation

from diffeoforge import cli
from diffeoforge import reference_calibration_study as calibration
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

COMMAND = "reference-calibration-study-run"


@pytest.fixture(scope="module")
def completed(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        runner = _afk_runner(tmp_path_factory.mktemp("pilot"), patch)
        for _ in range(4):
            stage = runner.run_current_stage()
            choice = stage.candidates[0].candidate_id
            _approve_for_test(stage.study_directory, choice)
            final, _ = calibration.record_reference_calibration_stage_review(
                stage.study_directory, visual_approvals={choice: True},
                selected_candidate_id=choice,
            )
    assert final.status == "completed"
    return final.study_directory


@pytest.mark.parametrize("flags", [[], ["--complete"]])
def test_reopening_complete_calibration_checks_outputs_without_relaunch(
    completed, flags, monkeypatch, capsys,
):
    def forbidden(*args):
        pytest.fail("A completed calibration must not start another batch")

    monkeypatch.setattr(cli, "ReferenceCalibrationStudyRunner", forbidden)
    assert cli.main([COMMAND, str(completed), *flags]) == 0
    assert "pilot-calibration-report.html" in capsys.readouterr().out


def _run_then_followup(root, marker):
    result = subprocess.run(
        [sys.executable, "-m", "diffeoforge", COMMAND, str(root), "--complete"],
        capture_output=True, timeout=90, **hidden_windows_process_kwargs(),
    )
    if result.returncode == 0:
        subprocess.run(
            [sys.executable, "-c", "import pathlib, sys; pathlib.Path(sys.argv[1]).touch()",
             str(marker)],
            check=True, timeout=30, **hidden_windows_process_kwargs(),
        )
    return result


def test_real_cli_allows_followup_only_while_final_configuration_matches(completed, tmp_path):
    root = shutil.copytree(completed, tmp_path / "study")
    marker = tmp_path / "followup"
    assert _run_then_followup(root, marker).returncode == 0
    assert marker.is_file()
    marker.unlink()
    calibration.load_reference_calibration_study(root).final_config_path.write_bytes(b"{}")
    assert _run_then_followup(root, marker).returncode == 1
    assert not marker.exists()


@pytest.mark.parametrize("name", [
    calibration.CALIBRATION_REPORT_HTML, calibration.CALIBRATION_REPORT_JSON,
])
@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_real_cli_blocks_followup_before_first_event(completed, tmp_path, name, damage):
    root = shutil.copytree(completed, tmp_path / "study")
    output = root / name
    if damage == "missing":
        output.unlink()
    else:
        output.write_bytes(b"truncated")
    ledger = root / calibration.STUDY_EVENTS
    original = ledger.read_bytes()
    marker = tmp_path / "followup"
    result = _run_then_followup(root, marker)
    assert not marker.exists()
    assert result.returncode == 1, result.stderr
    assert b"report" in result.stderr.lower() and b"Traceback" not in result.stderr
    assert ledger.read_bytes() == original
    if damage == "missing":
        assert not output.exists()
    else:
        assert output.read_bytes() == b"truncated"


@pytest.mark.parametrize("filename", ["result.json", "output-inventory.json"])
def test_complete_calibration_still_checks_selected_result_bindings(
    completed, tmp_path, filename,
):
    root = shutil.copytree(completed, tmp_path / "study")
    final = calibration.load_reference_calibration_study(root)
    chosen = final.selected_candidate_ids["timepoints"]
    run = next(
        root / event["run_directory"] for event in calibration._load_events(root)
        if event["event"] == "candidate_completed" and event["candidate_id"] == chosen
    )
    (run / filename).write_bytes(b"modified")
    assert cli.main([COMMAND, str(root), "--complete"]) == 1


@pytest.mark.parametrize("filename", ["result.json", "output-inventory.json"])
def test_reviewed_result_hash_mismatch_is_a_technical_failure(
    tmp_path, monkeypatch, capsys, filename,
):
    stage = _afk_runner(tmp_path, monkeypatch).run_current_stage()
    candidate = stage.candidates[0]
    _approve_for_test(stage.study_directory, candidate.candidate_id)
    (candidate.run_directory / filename).write_bytes(b"changed")
    assert cli.main([COMMAND, str(stage.study_directory)]) == 1
    assert "evidence changed" in capsys.readouterr().err


def test_invalid_calibration_input_still_returns_two(tmp_path, monkeypatch):
    root = _afk_runner(tmp_path, monkeypatch).study_directory
    (root / calibration.STUDY_MANIFEST).write_bytes(b"{}")
    assert cli.main([COMMAND, str(root)]) == 2
    assert cli.main([COMMAND, str(tmp_path)]) == 2


@pytest.mark.parametrize(("module", "command"), [
    (validation, "reference-validation-study-run"),
    (holdout, "reference-holdout-study-run"),
    (template, "reference-template-robustness-run"),
])
def test_other_studies_reject_changed_report_before_dispatch(
    tmp_path, monkeypatch, module, command,
):
    final = _study(module, tmp_path, monkeypatch).run_all()
    assert final.status == "completed"
    if module is holdout:
        inventory = final.runs[0].run_directory / "output-inventory.json"
        original = inventory.read_bytes()
        inventory.write_bytes(b"{}")
        assert cli.main([command, str(final.study_directory)]) == 1
        inventory.write_bytes(original)
    final.report_json_path.write_bytes(b"{}")
    assert cli.main([command, str(final.study_directory)]) == 1
    assert final.report_json_path.read_bytes() == b"{}"
