"""Use public synthetic pilots and fake controllers. Never launch an optimizer."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_pilot_adaptive_run import action as action
from test_reference_attachment_comparison import _runner
from test_reference_calibration_study import _CompletedController, _review_ready_stage
from test_reference_control_density import _source

from diffeoforge import _qualification_cache, mesh_filter_probe
from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge import pilot_adaptive_run as adaptive
from diffeoforge import reference_calibration_study as study
from diffeoforge import reference_control_density as density
from diffeoforge import reference_fit_search as search
from diffeoforge.mesh_filter_worker import current_cancellation


@pytest.fixture
def probe(monkeypatch):
    verify = Mock(side_effect=RuntimeError("Missing MeshLab plugin. Reinstall DiffeoForge."))
    monkeypatch.setattr(study, "_filter_preflight", None)
    monkeypatch.setattr(_qualification_cache, "_worker_identity", lambda: ("version", "worker"))
    monkeypatch.setattr(mesh_filter_probe, "verify_mesh_filters", verify)
    return verify


def test_missing_plugin_blocks_before_attempt_and_retries_once_for_batch(
    tmp_path, monkeypatch, probe
):
    controller = Mock(side_effect=_CompletedController)
    runner, _ = _runner(tmp_path, monkeypatch, controller=controller)
    with pytest.raises(RuntimeError, match="Missing MeshLab plugin.*Reinstall"):
        runner.run_current_stage()
    controller.assert_not_called()
    prepared = study.load_reference_calibration_study(runner.study_directory)
    assert all(c.status == "pending" and c.attempts == 0 for c in prepared.candidates)
    events = study._load_events(runner.study_directory)
    assert not any(e["event"] == "candidate_started" for e in events)
    probe.side_effect = None
    probe.return_value = {}
    result = runner.run_current_stage()
    assert probe.call_count == 2
    assert controller.call_count == len(result.candidates) > 1
    assert all(c.status == "completed" and c.attempts == 1 for c in result.candidates)


def test_desktop_worker_reports_native_plugin_failure_before_fit(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from diffeoforge.desktop.reference_calibration_dialog import _CalibrationStageWorker

    controller = Mock(side_effect=_CompletedController)
    runner, _ = _runner(tmp_path, monkeypatch, controller=controller)
    monkeypatch.setattr(study, "_filter_preflight", None)
    missing = Mock(side_effect=RuntimeError("Missing filter_sampling"))
    monkeypatch.setattr(mesh_filter_probe, "run_mesh_filter", missing)
    worker = _CalibrationStageWorker(runner)
    errors = []
    worker.signals.failed.connect(errors.append)
    worker.run()
    controller.assert_not_called()
    assert len(errors) == 1
    assert "fit did not start" in errors[0] and "filter_sampling" in errors[0]
    assert "Reinstall DiffeoForge" in errors[0] and "diffeoforge[desktop]" in errors[0]


@pytest.mark.parametrize("kind", ["fit_search", "control_density"])
def test_surface_measurement_needs_plugins_but_ordinary_calibration_does_not(
    tmp_path, monkeypatch, probe, kind
):
    if kind == "fit_search":
        _, source = _review_ready_stage(tmp_path, monkeypatch)
        child = search.create_search(source.study_directory)
    else:
        _, source = _source(tmp_path, monkeypatch)
        child = density.prepare(source.study_directory)
    probe.assert_not_called()
    journal = child.study_directory / study.STUDY_EVENTS
    before = journal.read_bytes()
    controller = Mock(side_effect=_CompletedController)
    runner = study.ReferenceCalibrationStudyRunner(
        child.study_directory, controller_factory=controller
    )
    with pytest.raises(RuntimeError, match="Missing MeshLab plugin.*Reinstall"):
        runner.run_current_stage(candidate_ids={child.candidates[0].candidate_id})
    controller.assert_not_called()
    assert journal.read_bytes() == before


def test_missing_plugin_does_not_reserve_an_adaptive_budget(action, probe):
    child = adaptive.prepare(action.arguments)
    ledger = adaptive.marker(child.attachment_comparison)["ledger"]
    before = policy.load_ledger(ledger)
    probe.assert_not_called()
    with pytest.raises(RuntimeError, match="Missing MeshLab plugin.*Reinstall"):
        adaptive.run(action.Runner(child.study_directory))
    after = policy.load_ledger(ledger)
    assert before.head == after.head and after.held == 0 and not action.launches


def test_cancel_during_probe_stops_before_a_candidate_is_started(tmp_path, monkeypatch, probe):
    controller = Mock(side_effect=_CompletedController)
    runner, _ = _runner(tmp_path, monkeypatch, controller=controller)

    def cancel(*, include_architecture):
        assert include_architecture is False
        runner.request_cancel()
        assert current_cancellation()()
        raise InterruptedError("Cancelled")

    probe.side_effect = cancel
    result = runner.run_current_stage()
    controller.assert_not_called()
    assert all(c.attempts == 0 and c.status == "pending" for c in result.candidates)


def test_success_expires_and_worker_or_metadata_changes_force_a_live_check(
    tmp_path, monkeypatch, probe
):
    runner = study.ReferenceCalibrationStudyRunner(tmp_path)
    clock = Mock(return_value=100)
    monkeypatch.setattr(study, "time", SimpleNamespace(monotonic=clock))
    probe.side_effect = None
    probe.return_value = {}
    assert study._mesh_filters_ready(runner)
    assert study._mesh_filters_ready(runner)
    probe.assert_called_once_with(include_architecture=False)
    clock.return_value += study._FILTER_PREFLIGHT_SECONDS
    assert study._mesh_filters_ready(runner)
    assert probe.call_count == 2
    monkeypatch.setattr(_qualification_cache, "_worker_identity", lambda: ("version", "new"))
    assert study._mesh_filters_ready(runner)
    assert probe.call_count == 3
    monkeypatch.setattr(_qualification_cache, "_worker_identity", Mock(side_effect=ImportError))
    probe.side_effect = RuntimeError("Reinstall DiffeoForge")
    with pytest.raises(RuntimeError, match="Reinstall DiffeoForge"):
        study._mesh_filters_ready(runner)


def test_cancel_after_last_filter_does_not_cache_success(tmp_path, probe):
    runner = study.ReferenceCalibrationStudyRunner(tmp_path)
    probe.side_effect = lambda **kwargs: runner.request_cancel()
    assert not study._mesh_filters_ready(runner)
    probe.side_effect = RuntimeError("Reinstall DiffeoForge")
    with pytest.raises(RuntimeError, match="Reinstall DiffeoForge"):
        study._mesh_filters_ready(study.ReferenceCalibrationStudyRunner(tmp_path))


def test_missing_plugin_invalidates_recent_success_without_version_change(
    tmp_path, monkeypatch, probe,
):
    from diffeoforge import _mesh_filter_location as location

    plugin = tmp_path / "pymeshlab/lib/plugins/filter_sampling.dll"
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b"synthetic")
    monkeypatch.setattr(location, "sys", SimpleNamespace(
        frozen=True, platform="win32", _MEIPASS=str(tmp_path),
    ))
    runner = study.ReferenceCalibrationStudyRunner(tmp_path)
    probe.side_effect = None
    assert study._mesh_filters_ready(runner)
    plugin.unlink()
    probe.side_effect = RuntimeError("Missing filter_sampling")
    with pytest.raises(RuntimeError, match="Missing filter_sampling"):
        study._mesh_filters_ready(runner)
    assert probe.call_count == 2
