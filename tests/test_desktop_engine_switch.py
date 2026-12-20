"""A saved pilot can continue from project review and environment checks."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from diffeoforge.desktop.project_setup import DesktopEngine
from diffeoforge.desktop.widgets import (
    DiffeoForgeWindow,
    _ReferenceReadinessWorker,
)


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("DIFFEOFORGE_STATE_HOME", str(tmp_path / "desktop-state"))
    application = QApplication.instance() or QApplication(["pilot-project-test"])
    instance = DiffeoForgeWindow()
    yield instance
    instance._worker = None
    instance.close()
    application.processEvents()


def test_pilot_continues_project_review_and_readiness(window, monkeypatch, tmp_path):
    reference = DesktopEngine.DEFORMETRICA_REFERENCE
    monkeypatch.setattr(window, "_reference_calibration_plan_matches_current_inputs", lambda: True)
    monkeypatch.setattr(window, "_reference_calibration_context", lambda: None)
    window._reference_calibration_plan = SimpleNamespace(pilot_subject_count=3, stages=())
    window._result = SimpleNamespace(engine=reference, config_path=tmp_path / "atlas.yaml")
    calls = []
    monkeypatch.setattr(window, "_review_project", lambda: calls.append("review"))
    monkeypatch.setattr(
        window, "_create_project", lambda: pytest.fail("Existing project recreated")
    )
    window._prepare_or_open_reference_calibration()
    assert calls == ["review"]
    assert "Reviewing" in window.reference_calibration_execution_status.text()

    window._review = SimpleNamespace(engine=reference)
    queued = []
    window._thread_pool = SimpleNamespace(start=queued.append)
    window._prepare_or_open_reference_calibration()
    assert len(queued) == 1
    assert isinstance(queued[0], _ReferenceReadinessWorker)
    assert "Checking" in window.reference_calibration_execution_status.text()
    assert not window.open_reference_calibration_button.isEnabled()


def test_pilot_opens_ready_existing_context_without_recreating(window, monkeypatch, tmp_path):
    reference = DesktopEngine.DEFORMETRICA_REFERENCE
    monkeypatch.setattr(window, "_reference_calibration_plan_matches_current_inputs", lambda: True)
    monkeypatch.setattr(window, "_reference_calibration_context", lambda: (object(), tmp_path))
    window._result = SimpleNamespace(engine=reference)
    window._review = SimpleNamespace(engine=reference)
    window._reference_readiness = SimpleNamespace(ready=True)
    calls = []
    monkeypatch.setattr(window, "_open_reference_calibration", lambda: calls.append("open"))
    monkeypatch.setattr(
        window, "_create_project", lambda: pytest.fail("Existing project recreated")
    )
    window._prepare_or_open_reference_calibration()
    assert calls == ["open"]


def test_readiness_without_reference_review_explains_required_action(window):
    window._review = None
    window._guided_reference_calibration_requested = True
    window._check_reference_readiness()
    assert window._worker is None
    assert not window._guided_reference_calibration_requested
    assert "Create and review a Deformetrica project" in window.status_label.text()
    assert "Checking" not in window.reference_calibration_execution_status.text()
