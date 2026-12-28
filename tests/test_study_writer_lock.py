"""Study writers exclude a second runner and release ownership on process death."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from diffeoforge import reference_template_robustness as templates
from diffeoforge.cli import main
from diffeoforge.reference_validation_study import (
    ReferenceValidationStudyError,
    validation_study_writer_lock,
)
from diffeoforge.subprocess_policy import hidden_windows_process_kwargs

CONFIG = Path(__file__).parents[1] / "examples" / "minimal-atlas.yaml"


@pytest.fixture
def study(tmp_path):
    root = tmp_path / "study"
    templates.create_reference_template_robustness_study(CONFIG, root, start_count=2)
    return root


class StopBeforePrepare:
    def __init__(self, request):
        self.request = request

    def request_cancel(self):
        return True

    def run(self, *, event_callback=None):
        return SimpleNamespace(completed=False, outcome="stopped_before_prepare")


def _runner(root):
    return templates.ReferenceTemplateRobustnessRunner(
        root, controller_factory=StopBeforePrepare,
    )


def _chain(root, expected):
    events = templates._load_events(root)  # verifies every digest and previous_hash
    assert [item["sequence"] for item in events] == list(range(len(expected)))
    assert [item["event"] for item in events] == expected


def test_template_run_excludes_cli_and_recovery_through_terminal_callback(
    study, monkeypatch, capsys,
):
    def unexpected(*_args, **_kwargs):
        pytest.fail("A concurrent command reached the backend launch path")

    observed = []

    def competing_writer(event):
        if event["event"] not in {"run_started", "run_interrupted"}:
            return
        observed.append(event["event"])
        prefix = (study / "events.jsonl").read_bytes()
        with monkeypatch.context() as patch:
            patch.setattr(templates, "_launch_request", unexpected)
            assert main(["reference-template-robustness-run", str(study)]) == 2
            assert "writer" in capsys.readouterr().err
        with pytest.raises(ReferenceValidationStudyError, match="writer"):
            with validation_study_writer_lock(study):
                pytest.fail("Recovery entered an active study")
        assert (study / "events.jsonl").read_bytes() == prefix

    _runner(study).run_all(event_callback=competing_writer)
    assert observed == ["run_started", "run_interrupted"]
    _chain(study, ["study_created", *observed])


def test_template_run_is_exclusive_before_loading_state(study, monkeypatch):
    def unexpected(*_args):
        pytest.fail("Study state was read before acquiring the writer lock")

    with validation_study_writer_lock(study):
        monkeypatch.setattr(templates, "load_reference_template_robustness_study", unexpected)
        with pytest.raises(templates.ReferenceTemplateRobustnessError, match="writer"):
            _runner(study).run_all()
    _chain(study, ["study_created"])


def test_legacy_marker_is_preserved_and_excludes_new_writers(study):
    marker = study / ".validation-writer.lock"
    marker.write_bytes(b"old-version writer")
    with pytest.raises(templates.ReferenceTemplateRobustnessError, match="writer"):
        _runner(study).run_all()
    assert marker.read_bytes() == b"old-version writer"
    _chain(study, ["study_created"])


def test_second_process_is_excluded_and_orphan_can_resume_after_owner_death(study):
    # The child stops at the durable start event. No optimizer process is launched.
    code = """
import os
import sys
from diffeoforge.reference_template_robustness import ReferenceTemplateRobustnessRunner

def pause(event):
    if event["event"] == "run_started":
        print("started", flush=True)
        sys.stdin.readline()
        os._exit(47)

class NeverExecute:
    def __init__(self, request):
        pass
    def run(self, **kwargs):
        os._exit(49)

ReferenceTemplateRobustnessRunner(sys.argv[1], controller_factory=NeverExecute).run_all(
    event_callback=pause,
)
"""
    with subprocess.Popen(
        [sys.executable, "-c", code, str(study)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        text=True, **hidden_windows_process_kwargs(),
    ) as owner:
        try:
            assert owner.stdout.readline().strip() == "started"
            _chain(study, ["study_created", "run_started"])
            with pytest.raises(templates.ReferenceTemplateRobustnessError, match="writer"):
                _runner(study).run_all()
            _chain(study, ["study_created", "run_started"])
        finally:
            owner.communicate(input="exit\n", timeout=30)
        assert owner.returncode == 47

    assert not (study / ".validation-writer.lock").exists()
    snapshot = _runner(study).run_all()
    assert [state.attempts for state in snapshot.runs] == [2, 0]
    _chain(study, ["study_created", "run_started", "run_started", "run_interrupted"])
    assert [event["attempt"] for event in templates._load_events(study)[1:]] == [1, 2, 2]
