"""Exercise a sealed publisher, desktop reader and preview as one protocol."""

import json

import numpy as np
import pytest
from test_atlas_preview import _fake_estimator, _joint_run, _wait

from diffeoforge.atlas_preview_assets import GRID_ATLAS_SOURCE
from diffeoforge.pilot_live_frames import GRID_VERSION, prepare, read_frame, release


def _grid_run(path):
    vertices, runtime, publisher = _joint_run(path, version=GRID_VERSION, source=GRID_ATLAS_SOURCE)
    estimator, calls, _ = _fake_estimator(vertices, runtime, publisher)
    return vertices, publisher, estimator, calls


def _publish(publisher, estimator):
    publisher.next_frame = 0
    publisher._load()
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    _wait(publisher)


def test_joint_grid_roundtrip_preserves_every_selected_identity_and_retires_as_one(tmp_path):
    vertices, publisher, estimator, calls = _grid_run(tmp_path)
    binding = prepare(tmp_path, "a" * 32, grid=True)
    assert binding.grid_indices == (0, 1)
    assert publisher._request()["subject_indices"] == [0, 1]
    _publish(publisher, estimator)
    frame = read_frame(binding, -1)
    assert frame.iteration == 8 and frame.phase == "joint"
    assert calls == [0, 1]
    assert len(frame.specimens) == 2
    points = vertices[binding.indices] + 1
    np.testing.assert_array_equal(frame.template.vertices, points)
    for i, (name, target, fit, controls) in enumerate(frame.specimens):
        assert name == binding.subjects[i] == target.path.name
        assert target is binding.grid_targets[i]
        np.testing.assert_array_equal(fit.vertices, points + i + 10)
        np.testing.assert_array_equal(controls, np.full((128, 3), i))
    assert read_frame(binding, 8) is None
    other = prepare(tmp_path, "b" * 32, grid=True)
    assert read_frame(other, -1) is None
    release(binding)
    assert read_frame(binding, -1) is None
    assert publisher._request()["id"] == other.identifier


def test_first_accepted_step_and_later_slow_steps_do_not_require_extra_poll_steps(tmp_path):
    _, publisher, estimator, calls = _grid_run(tmp_path)
    binding = prepare(tmp_path, "a" * 32, grid=True)
    estimator.current_iteration = 0
    publisher._load()
    estimator._evaluate_model_fit(estimator.current_parameters, with_grad=True)
    assert read_frame(binding, -1) is None
    for iteration in (1, 2):
        publisher.next_frame = 0
        estimator._df_sg_pending = True
        trial = {"value": float(iteration)}
        estimator._evaluate_model_fit(trial, with_grad=True)
        assert read_frame(binding, iteration - 1) is None
        estimator.current_parameters = trial
        estimator.current_iteration = iteration
        estimator._df_sg_pending = False
        estimator._df_sg_preview()
        _wait(publisher)
        assert read_frame(binding, iteration - 1).iteration == iteration
    assert calls == [0, 1] * 3


@pytest.mark.parametrize("defect", [
    "swapped", "missing", "short", "unstacked", "bad_controls", "nan", "init", "extra",
])
def test_one_bad_member_invalidates_the_entire_snapshot(tmp_path, defect):
    _, publisher, estimator, _ = _grid_run(tmp_path)
    binding = prepare(tmp_path, "a" * 32, grid=True)
    _publish(publisher, estimator)
    path = binding.folder / "frame.npz"
    with np.load(path) as arrays:
        payload = dict(arrays)
    if defect == "swapped":
        payload["subject_indices"] = payload["subject_indices"][::-1]
    elif defect == "missing":
        del payload["subject_indices"]
    elif defect == "short":
        payload["points"] = payload["points"][:1]
    elif defect == "unstacked":
        payload["points"] = payload["points"][0]
    elif defect == "bad_controls":
        payload["controls"] = np.zeros((2, 129, 3))
    elif defect == "nan":
        payload["points"][1, 0, 0] = np.nan
    elif defect == "init":
        payload["phase"] = np.array("initialization", dtype="U16")
    elif defect == "extra":
        payload["unexpected"] = np.array(1)
    np.savez(path, **payload)
    assert read_frame(binding, -1) is None


def test_grid_does_not_replace_retired_demand_or_skip_target_checks(tmp_path):
    _grid_run(tmp_path)
    first = prepare(tmp_path, "a" * 32, subject_index=1)
    request = first.folder / "request.json"
    with pytest.raises(InterruptedError):
        prepare(tmp_path, "b" * 32, grid=True, cancelled=lambda: True)
    first.target.path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Protected"):
        prepare(tmp_path, "c" * 32, grid=True)
    assert json.loads(request.read_bytes())["id"] == first.identifier


def test_sealed_single_observer_does_not_receive_a_grid_request(tmp_path):
    vertices, runtime, publisher = _joint_run(tmp_path)
    estimator, _, _ = _fake_estimator(vertices, runtime, publisher)
    binding = prepare(tmp_path, "a" * 32, grid=True)
    assert not binding.grid_indices and "subject_indices" not in publisher._request()
    _publish(publisher, estimator)
    assert read_frame(binding, -1).target is binding.target


def test_joint_pilot_requests_one_snapshot_and_restores_single_options(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QComboBox
    from test_pilot_live_frames import _run
    from test_pilot_live_preview import wait

    from diffeoforge.desktop.pilot_live_preview import PilotLivePreviewPanel

    app = QApplication.instance() or QApplication([])
    _, publisher, estimator, calls = _grid_run(tmp_path)
    panel = PilotLivePreviewPanel(prefer_grid=True)
    panel.resize(910, 520)
    panel.resolution.setCurrentIndex(2)
    panel.set_run(tmp_path, "joint-pilot", iteration_offset=120)
    try:
        wait(app, lambda: panel._attempt.binding is not None and not panel._busy)
        assert publisher._request()["subject_indices"] == [0, 1]
        assert publisher._request()["face_budget"] == 6_000
        assert not any(w.isVisible() for w in panel.findChildren(QComboBox))
        _publish(publisher, estimator)
        panel.poll()
        wait(app, lambda: panel.grid is not None and panel.grid.isVisible())
        assert "iteration 128" in panel.status.text() and "2 specimens" in panel.status.text()
        assert panel.grid.template.accessibleName() == "Joint pilot template"
        assert calls == [0, 1]
        assert all(canvas.isVisible() for canvas in panel.grid.canvases[:2])
        assert not any(w.isVisible() for w in panel.findChildren(QComboBox))
        old, frame = panel._attempt, panel._frame
        panel.enabled.click()
        panel.enabled.click()
        wait(app, lambda: panel._attempt.binding is not None and not panel._busy)
        assert panel._attempt.binding.grid_indices == (0, 1)
        assert panel._attempt.display_id != old.display_id
        single = tmp_path / "next"
        single.mkdir()
        _run(single)
        panel.set_run(single, "single-pilot")
        wait(app, lambda: panel._attempt.binding is not None and not panel._busy)
        panel._loaded(old, frame)
        assert not panel.grid.isVisible() and panel._frame is None
        assert panel.resolution.isVisible() and not panel.subject.isVisible()
        assert panel.resolution.currentData() == 16_000
    finally:
        panel.clear()
        panel.close()
        app.processEvents()


def test_desktop_switches_from_fixed_target_to_one_grid_without_dropdowns(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QComboBox
    from test_pilot_live_preview import wait

    from diffeoforge.desktop.pilot_live_preview import PilotLivePreviewPanel

    app = QApplication.instance() or QApplication([])
    _, publisher, estimator, calls = _grid_run(tmp_path)
    full_dataset = estimator.dataset
    estimator.dataset = type(full_dataset)(
        subject_ids=full_dataset.subject_ids[1:],
        deformable_objects=full_dataset.deformable_objects[1:],
    )
    estimator._df_individual_initialization = True
    estimator.statistical_model.freeze_template = True
    estimator.statistical_model.freeze_control_points = True
    panel = PilotLivePreviewPanel(atlas=True)
    panel.resize(890, 500)
    panel.set_run(tmp_path, "desktop")
    try:
        panel.follow_initial_fit(1, 2)
        assert not panel._attempt.grid
        panel.enabled.click()
        panel.follow_initial_fit(2, 2)
        panel.enabled.click()
        assert panel._attempt.subject_index == 1
        wait(app, lambda: panel._attempt.binding is not None and not panel._busy)
        assert publisher._request()["subject_index"] == 1
        _publish(publisher, estimator)
        panel.poll()
        wait(app, lambda: "second.vtk" in panel.status.text())
        initial, previous = panel._attempt, panel._frame
        assert initial.binding.grid_indices == () and previous.phase == "initialization"
        assert not any(w.isVisible() for w in panel.findChildren(QComboBox))
        estimator._df_individual_initialization = False
        estimator.statistical_model.freeze_template = False
        estimator.dataset = full_dataset
        estimator.current_iteration = 1
        panel.joint_started()
        wait(app, lambda: panel._attempt.binding is not None and not panel._busy)
        assert panel._attempt.binding.grid_indices == (0, 1)
        _publish(publisher, estimator)
        panel.poll()
        wait(app, lambda: panel.grid is not None and panel.grid.isVisible())
        current = panel._attempt
        panel.joint_started()
        panel.follow_initial_fit(1, 2)
        panel._loaded(initial, previous)
        assert panel._attempt is current and panel._frame.iteration == 1
        assert "iteration 1" in panel.status.text() and "2 specimens" in panel.status.text()
        assert panel.grid.template.accessibleName() == "Atlas template"
        assert not panel.canvas.isVisible() and not panel.reference.isVisible()
        assert not any(w.isVisible() for w in panel.findChildren(QComboBox))
        panel.grid.enlarge[1].click()
        panel.control_points.click()
        assert panel.grid.canvases[1]._control_points is panel._frame.specimens[1][3]
        panel.grid.overlay.click()
        assert not any(canvas._show_original for canvas in panel.grid.canvases)
        assert publisher._request()["id"] == current.display_id
        assert calls == [1, 0, 1]
        panel.enabled.click()
        assert not panel.grid.isVisible() and panel._frame is None
        panel.enabled.click()
        wait(app, lambda: panel._attempt.binding is not None and not panel._busy)
        assert panel._attempt.binding.grid_indices == (0, 1)
        assert panel._attempt.display_id != current.display_id
        assert panel._frame is None
    finally:
        panel.clear()
        panel.close()
        app.processEvents()
