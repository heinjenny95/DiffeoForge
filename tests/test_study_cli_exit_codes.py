"""Execution exit codes describe technical success independently of scientific findings."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from diffeoforge import cli
from diffeoforge import reference_template_robustness as templates
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

CONFIG = Path(__file__).parents[1] / "examples" / "minimal-atlas.yaml"
TEMPLATE = "reference-template-robustness-run"
CALIBRATION = "reference-calibration-study-run"
STUDIES = {
    TEMPLATE: ("load_reference_template_robustness_study", "ReferenceTemplateRobustnessRunner"),
    "reference-validation-study-run": (
        "load_reference_validation_study", "ReferenceValidationStudyRunner",
    ),
    "reference-holdout-study-run": ("load_reference_holdout_study", "ReferenceHoldoutStudyRunner"),
}


@pytest.mark.parametrize("command", [*STUDIES, CALIBRATION])
def test_bad_study_input_is_a_configuration_error(command, tmp_path):
    assert cli.main([command, str(tmp_path / "absent")]) == 2


@pytest.mark.parametrize("command", STUDIES)
@pytest.mark.parametrize(
    "state,expected",
    [
        ("completed", 0), ("failed", 1), ("ready_to_retry", 1), ("awaiting_report", 1),
        ("incomplete", 1), ("missing_report", 1), ("backend_error", 1),
        ("cancelled", 130), ("interrupt", 130),
    ],
)
def test_study_cli_distinguishes_technical_failure_from_scientific_outcome(
    tmp_path, monkeypatch, capsys, command, state, expected
):
    loader, runner = STUDIES[command]
    runs = [SimpleNamespace(arm_id="one", run_id="one")]
    monkeypatch.setattr(cli, loader, lambda root: SimpleNamespace(runs=runs))
    summary = tmp_path / "report.json"
    page = tmp_path / "report.html"
    summary.write_text("{}")
    if state != "missing_report":
        page.write_text("report")

    def execute(*, event_callback):
        if state == "interrupt":
            raise KeyboardInterrupt
        if state == "backend_error":
            event_callback({"event": "run_started"})
            raise RuntimeError("backend stopped")
        if state == "cancelled":
            event_callback({"event": "run_interrupted", "error": "cancelled"})
        completed = state in {"completed", "incomplete", "missing_report"}
        assessment = (
            {"status": "failed_validity_gate"}
            if command == TEMPLATE else SimpleNamespace(
                confidence="ambiguous", recommended_finalist_id=None,
                status="ambiguous_on_holdout", preferred_finalist_id=None,
            )
        )
        status = "ready_to_retry" if state == "cancelled" else state
        return SimpleNamespace(
            status="completed" if completed else status,
            completed_run_count=int(completed and state != "incomplete"),
            runs=runs, assessment=assessment if completed else None,
            report_json_path=summary, report_html_path=page,
        )

    monkeypatch.setattr(cli, runner, lambda root: SimpleNamespace(run_all=execute))
    try:
        code = cli.main([command, str(tmp_path)])
    except KeyboardInterrupt:
        pytest.fail("The CLI must translate Ctrl+C to exit code 130")
    assert code == expected
    output = capsys.readouterr()
    if state == "completed":
        assert "Evidence:" in output.out
    elif expected == 1:
        assert output.err


@pytest.mark.parametrize(
    "candidate,expected",
    [("completed", 0), ("failed", 1), ("screen_failed", 1), ("interrupted", 130)],
)
def test_calibration_review_pause_succeeds_only_after_a_finished_stage(
    tmp_path, monkeypatch, capsys, candidate, expected
):
    snapshot = SimpleNamespace(
        status="awaiting_review", current_stage="stage",
        candidates=[
            SimpleNamespace(candidate_id="a", status="completed"),
            SimpleNamespace(candidate_id="b", status=candidate),
        ],
    )
    monkeypatch.setattr(cli, "load_reference_calibration_study", lambda root: snapshot)

    def stage(*, event_callback):
        if candidate == "interrupted":
            event_callback({"event": "candidate_interrupted", "error": "cancelled"})
        return snapshot

    monkeypatch.setattr(
        cli, "ReferenceCalibrationStudyRunner",
        lambda root: SimpleNamespace(run_current_stage=stage, run_complete_automatic_pilot=stage),
    )
    for flags in ([], ["--complete"]):
        assert cli.main([CALIBRATION, str(tmp_path), *flags]) == expected
        if expected == 0:
            assert "record visual QC for each pilot specimen" in capsys.readouterr().out


@pytest.mark.parametrize("outcome", ["failed", "missing", "cancelled"])
def test_failed_study_blocks_followup_and_preserves_retry_status(tmp_path, outcome):
    root, marker = tmp_path / "study", tmp_path / "followup"
    templates.create_reference_template_robustness_study(CONFIG, root, start_count=2)
    # Use the real runner and study journal. Only the numerical process is synthetic.
    script = """
import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from diffeoforge import cli

class Controller:
    def __init__(self, request):
        self.request = request

    def run(self, **kwargs):
        if sys.argv[3] == 'failed':
            raise RuntimeError('backend failed')
        if sys.argv[3] == 'cancelled':
            return SimpleNamespace(completed=False, outcome='stopped_before_prepare')
        self.request.destination.mkdir(parents=True)
        return SimpleNamespace(completed=True)  # No result.json was produced.

cli.ReferenceTemplateRobustnessRunner = partial(
    cli.ReferenceTemplateRobustnessRunner, controller_factory=Controller
)
code = cli.main(['reference-template-robustness-run', sys.argv[1]])
if code == 0:
    Path(sys.argv[2]).touch()
sys.exit(code)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(root), str(marker), outcome],
        capture_output=True, timeout=90, **hidden_windows_process_kwargs(),
    )
    assert result.returncode == (130 if outcome == "cancelled" else 1), result.stderr
    assert b"ready_to_retry" in result.stdout
    assert not marker.exists()
    assert cli.main(["reference-template-robustness-status", str(root)]) == 0
    assert not (root / templates.TEMPLATE_ROBUSTNESS_REPORT_HTML).exists()
