"""Synthetic cancellation at study launch, between attempts and during desktop shutdown."""

import pickle
import shutil
import threading
from types import SimpleNamespace

import pytest
from test_reference_validation import _calibrated_project, _completed_parent_validation
from test_runs import abandon_prepared_run
from test_scientific_provenance import _SyntheticController
from test_study_orphan_recovery import _SyntheticBackend
from test_validation_progress import pump

from diffeoforge import reference_holdout_study as holdout
from diffeoforge import reference_template_robustness as templates
from diffeoforge import reference_validation_study as validation
from diffeoforge.mesh import sha256_file
from diffeoforge.reference_validation import ValidationRunEvidence
from diffeoforge.runs import prepare_run, recover_run


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    return _calibrated_project(tmp_path_factory.mktemp("cancel-source"))


@pytest.fixture(scope="module")
def frozen_holdout(tmp_path_factory):
    def artifacts(run):
        mesh = run / "trained-model" / "estimated-template.vtk"
        points = run / "trained-model" / "estimated-control-points.txt"
        return mesh, sha256_file(mesh), points, sha256_file(points), mesh.name, points.name

    with pytest.MonkeyPatch.context() as patch:
        parent = _completed_parent_validation(tmp_path_factory.mktemp("cancel-parent"), patch)
        patch.setattr(holdout, "_trained_model_artifacts", artifacts)
        return holdout.create_reference_holdout_study(parent.study_directory).study_directory


@pytest.fixture(params=[validation, holdout, templates], ids=["validation", "holdout", "template"])
def study(request, source, tmp_path):
    root = tmp_path / "study"
    if request.param is validation:
        validation.create_reference_validation_study(source, root, resample_count=1)
        runner = validation.ReferenceValidationStudyRunner
    elif request.param is holdout:
        shutil.copytree(request.getfixturevalue("frozen_holdout"), root)
        runner = holdout.ReferenceHoldoutStudyRunner
    else:
        templates.create_reference_template_robustness_study(source, root, start_count=2)
        runner = templates.ReferenceTemplateRobustnessRunner
    return SimpleNamespace(module=request.param, runner=runner, root=root)


def test_cancel_before_start_or_during_request_binding(study, monkeypatch):
    def forbidden(request):
        pytest.fail("A cancelled study must not dispatch another controller")

    runner = study.runner(study.root, controller_factory=forbidden)
    assert runner.request_cancel()
    assert not runner.request_cancel()
    assert all(not run.attempts for run in runner.run_all().runs)

    original = study.module._launch_request

    def bind(*args):
        request = original(*args)
        assert runner.request_cancel()
        return request

    runner = study.runner(study.root, controller_factory=forbidden)
    monkeypatch.setattr(study.module, "_launch_request", bind)
    assert all(not run.attempts for run in runner.run_all().runs)


@pytest.mark.parametrize("when", ["run_started", "worker_event"])
def test_cancel_at_start_forwards_once_and_stops_the_study(study, when):
    calls = []
    events = []

    class Controller:
        def __init__(self, request):
            calls.append("registered")

        def request_cancel(self):
            calls.append("cancelled")
            return True

        def run(self, *, event_callback):
            calls.append("launched")
            event_callback(SimpleNamespace(as_dict=lambda: {"kind": "activity"}))
            return SimpleNamespace(completed=False, outcome="stopped_before_prepare")

    def receive(event):
        events.append(event["event"])
        if event["event"] == when:
            assert runner.request_cancel()
            assert not runner.request_cancel()

    runner = study.runner(study.root, controller_factory=Controller)
    snapshot = runner.run_all(event_callback=receive)
    launched = when == "worker_event"
    assert calls == ["registered", *(["launched"] if launched else []), "cancelled"]
    assert events == ["run_started", *(["worker_event"] if launched else []), "run_interrupted"]
    assert snapshot.runs[0].run_directory is None
    assert snapshot.runs[0].attempts == 1
    assert all(run.status == "pending" for run in snapshot.runs[1:])
    assert snapshot.assessment is None


def test_cancel_between_runs_keeps_finished_evidence(study, monkeypatch):
    def collect(path, *, run_id, finalist_id, cohort_id, expected_subjects=()):
        return ValidationRunEvidence(
            run_id, finalist_id, cohort_id, True, True, 0, 0.1, 0.1, 1.0,
            subject_residual_p95=tuple((name, 0.1) for name in expected_subjects),
        )

    class Controller:
        def __init__(self, request):
            self.request = request

        def run(self, **kwargs):
            if study.module is holdout:
                return _SyntheticBackend(self.request).run(**kwargs)
            if study.module is templates:
                return _SyntheticController(self.request).run(**kwargs)
            self.request.destination.mkdir(parents=True)
            return SimpleNamespace(completed=True)

        def request_cancel(self):
            pytest.fail("Completed controllers must be detached")

    def receive(event):
        if event["event"] == "run_completed":
            assert runner.request_cancel()

    if study.module is validation:
        monkeypatch.setattr(study.module, "collect_reference_validation_run_evidence", collect)
    runner = study.runner(study.root, controller_factory=Controller)
    snapshot = runner.run_all(event_callback=receive)
    assert snapshot.runs[0].evidence is not None
    assert all(run.status == "pending" for run in snapshot.runs[1:])
    assert snapshot.assessment is None


def test_cancel_on_resume_keeps_previous_checkpoint(study):
    requests = []

    class Controller:
        def __init__(self, request):
            requests.append(request)

        def request_cancel(self):
            return True

        def run(self, **kwargs):
            if len(requests) != 1:
                pytest.fail("A cancelled resume must never reach the backend")
            request = requests[0]
            run = prepare_run(request.config_path, run_id=request.run_id)
            abandon_prepared_run(run, checkpoint=pickle.dumps({"current_iteration": 3}))
            recover_run(run, reason="synthetic interruption", confirm_process_stopped=True)
            return SimpleNamespace(completed=False, outcome="interrupted")

    def receive(event):
        if event["event"] == "run_started":
            assert runner.request_cancel()

    first = study.runner(study.root, controller_factory=Controller).run_all().runs[0]
    checkpoint = first.run_directory / "output" / "deformetrica-state.p"
    digest = sha256_file(checkpoint)
    for attempt in (2, 3):
        runner = study.runner(study.root, controller_factory=Controller)
        snapshot = runner.run_all(event_callback=receive)
        assert snapshot.runs[0].attempts == attempt
        assert len(requests) == attempt
        assert study.module._load_events(study.root)[-1]["event"] == "run_interrupted"
        assert requests[-1].resume_source == first.run_directory
        assert requests[-1].additional_iterations == 0
        assert not requests[-1].destination.exists()
        assert sha256_file(checkpoint) == digest


def test_dialog_stays_busy_and_visible_until_cancelled_controller_returns(
    source, tmp_path, monkeypatch,
):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    from diffeoforge.desktop import reference_validation_dialog as ui

    entered, cancelled, release = threading.Event(), threading.Event(), threading.Event()

    class Controller:
        def __init__(self, request):
            pass

        def request_cancel(self):
            cancelled.set()
            return True

        def run(self, **kwargs):
            entered.set()
            assert release.wait(10)
            return SimpleNamespace(completed=False, outcome="stopped_before_prepare")

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "notify", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    snapshot = validation.create_reference_validation_study(
        source, tmp_path / "study", resample_count=1,
    )
    runner = validation.ReferenceValidationStudyRunner(
        snapshot.study_directory, controller_factory=Controller,
    )
    dialog = ui.ReferenceValidationDialog(snapshot.study_directory)
    dialog.show()
    try:
        pump(app, lambda: dialog._worker is None)
        dialog._prepared((snapshot, None, (runner, "training", "")))
        pump(app, entered.is_set)
        dialog.cancel_button.click()
        assert cancelled.is_set()
        dialog._event({"event": "run_started", "run_id": snapshot.runs[0].run_id})
        assert not dialog.close()
        dialog.reject()  # Escape bypasses closeEvent in QDialog.
        assert dialog.isVisible()
        assert "cancel" in dialog.status_label.text().lower()
        assert not dialog.cancel_button.isEnabled()
        assert not dialog.run_button.isEnabled()
        assert not dialog.close_button.isEnabled()
        release.set()
        pump(app, lambda: dialog._worker is None)
        assert dialog.run_button.isEnabled()
        assert dialog.close_button.isEnabled()
        assert not dialog._cancel_requested
    finally:
        release.set()
        pump(app, lambda: dialog._worker is None)
        dialog.close()
