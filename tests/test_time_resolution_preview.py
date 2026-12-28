"""Observer-only progress for the fixed-state grid check."""

from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
from pilot_view_helpers import wait_pilot_view
from test_pilot_live_frames import _mesh
from test_pilot_live_preview import app as _app
from test_pilot_live_preview import wait
from test_reference_calibration_study import _project

from diffeoforge.mesh import write_vtk_polydata
from diffeoforge.time_resolution_preview import publish

app = _app


def _samples(root, *, n=5):
    labels = ("Zeta.vtk", "Alpha.vtk")
    counts = (7, 13, 25)
    vertices, faces = _mesh(n)
    grids, samples = {}, []
    for i, count in enumerate(counts):
        grids[count] = {}
        for j, label in enumerate(labels):
            path = root / f"{i}-{j}.vtk"
            write_vtk_polydata(path, vertices + [0.0, 0.1 * j, 0.02 * i], faces)
            grids[count][label] = path
        publish(samples.append, root, "saved-A", counts, labels, grids)
    return samples


def test_same_material_sampling_rejects_replaced_or_incompatible_grids(app, tmp_path):
    from diffeoforge.desktop.time_resolution_preview import _load
    from diffeoforge.time_resolution_preview import Endpoint

    a, b, c = _samples(tmp_path, n=65)[-1].endpoints
    sampling, first = _load(tmp_path, a[0], None)
    _, second = _load(tmp_path, b[0], sampling)
    assert 0 < first.triangle_count <= 6000 < first.source_triangle_count
    assert first.triangles == second.triangles
    delta = np.asarray(second.vertices) - first.vertices
    assert np.allclose(delta, [0.0, 0.0, 0.02])
    with pytest.raises(ValueError, match="changed"):
        _load(tmp_path / "different", a[0], sampling)
    c[0].path.unlink()
    write_vtk_polydata(c[0].path, *_mesh(8))
    with pytest.raises(ValueError, match="changed"):
        _load(tmp_path, c[0], sampling)
    with pytest.raises(ValueError, match="topology"):
        _load(tmp_path, Endpoint.capture(c[0].path), sampling)


def test_native_shooting_5_1_decoding_matches_the_verified_grid(app, tmp_path):
    from diffeoforge.desktop.time_resolution_preview import _endpoint_arrays, _load
    from diffeoforge.mesh import read_vtk_polydata
    from diffeoforge.regional_fit import _save
    from diffeoforge.time_resolution_preview import Endpoint

    path = tmp_path / "Shooting_0__endpoint.vtk"
    _save(path, *_mesh(32))
    expected = read_vtk_polydata(path)
    xyz, triangles = _endpoint_arrays(path, path.read_bytes())
    assert np.array_equal(expected.vertices, xyz)
    assert np.array_equal(expected.triangles, triangles)
    with pytest.raises(ValueError, match="receipt"):
        _load(tmp_path, Endpoint.capture(path, "0" * 64), None)


def test_checked_stage_four_reopens_correct_cached_grids_without_optimization(
    app, tmp_path, monkeypatch
):
    from test_resolution_adoption import _setup

    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog

    _, checked, selected, calls = _setup(tmp_path, monkeypatch)
    dialog = ReferenceCalibrationDialog(checked.study_directory)
    dialog.resize(980, 740)
    dialog.show()
    wait_pilot_view(dialog)
    try:
        dialog.selection_combo.setCurrentIndex(dialog.selection_combo.findData(selected))
        dialog._dispatch_pilot(qualification=True, qualification_source=selected)
        wait(app, lambda: dialog._worker is None)
        wait_pilot_view(dialog)
        panel = dialog._time_preview
        wait(app, lambda: panel is not None and len(panel._models) == 3)
        assert panel.isVisible() and panel._sample.candidate_id == selected
        assert len(calls) == 3
        assert all(m.sha256 == slot[0].verified_sha256
                   for m, slot in zip(panel._models, panel._sample.endpoints, strict=True))
        dialog.selection_combo.setCurrentIndex(0)
        assert panel.isHidden()
    finally:
        dialog.close()
        app.processEvents()


def test_progress_tracks_subject_and_linked_view_without_another_fit(app, tmp_path):
    from diffeoforge.desktop.reference_calibration_dialog import ReferenceCalibrationDialog
    from diffeoforge.reference_calibration_study import create_reference_calibration_study

    snapshot = create_reference_calibration_study(_project(tmp_path), tmp_path / "pilot")
    dialog = ReferenceCalibrationDialog(snapshot.study_directory)
    dialog.resize(940, 700)
    dialog.show()
    wait_pilot_view(dialog)
    worker = SimpleNamespace(runner=SimpleNamespace(_cancel_requested=False))
    worker.request_cancel = lambda: True
    dialog._worker = worker
    first, second, last = _samples(snapshot.study_directory)

    def send(sample):
        dialog._event(dict(event="time_resolution_preview", sample=sample))

    try:
        send(first)
        panel = dialog._time_preview
        wait(app, lambda: len(panel._models) == 1)
        assert panel.specimen.currentText() == first.labels[0]
        assert panel.canvases[0].isVisible() and panel.canvases[1].isHidden()
        assert [label.text() for label in panel.captions] == ["7 time points", "13 time points",
                                                            "25 time points"]
        panel.canvases[0].set_view_preset("front")
        send(second)
        send(last)
        wait(app, lambda: len(panel._models) == 3)
        assert all(canvas.isVisible() for canvas in panel.canvases)
        assert len({canvas._scale for canvas in panel.canvases}) == 1
        assert all(canvas.camera_state() == panel.canvases[0].camera_state()
                   for canvas in panel.canvases)
        panel.overlay.click()
        assert all(canvas._show_original for canvas in panel.canvases[1:])
        assert not panel.canvases[0]._show_original
        panel.specimen.setCurrentIndex(1)
        wait(app, lambda: len(panel._models) == 3)
        assert [model.path for model in panel._models] == [r[1].path for r in last.endpoints]
        send(first)
        assert len(panel._models) == 3
        dialog._cancel()
        worker.runner._cancel_requested = True
        send(last)
        assert panel.isHidden()
        assert all(canvas.reconstruction_model is None for canvas in panel.canvases)
    finally:
        dialog._worker = None
        dialog.close()
        app.processEvents()


def test_hidden_or_disabled_view_skips_work_and_rejects_late_subject(app, tmp_path, monkeypatch):
    from diffeoforge.desktop import time_resolution_preview as preview

    real = preview._load
    entered, finish = Event(), Event()
    reads = []

    def delayed(root, endpoint, sampling):
        reads.append(endpoint.path)
        entered.set()
        assert finish.wait(5)
        return real(root, endpoint, sampling)

    monkeypatch.setattr(preview, "_load", delayed)
    sample = _samples(tmp_path)[-1]
    owner = preview.QWidget()
    panel = preview.TimeResolutionPreview(owner)
    panel.resize(700, 300)
    try:
        panel.present(sample)
        app.processEvents()
        assert not reads
        panel.toggle.click()
        owner.resize(720, 340)
        owner.show()
        app.processEvents()
        panel._next()
        assert not reads
        panel.toggle.click()
        wait(app, entered.is_set)
        panel.specimen.setCurrentIndex(1)
        finish.set()
        wait(app, lambda: len(panel._models) == 3)
        assert reads == [sample.endpoints[0][0].path] + [e[1].path for e in sample.endpoints]
        assert panel.canvases[0].reconstruction_model.path == sample.endpoints[0][1].path
        panel.retain_for(tmp_path, "saved-A")
        assert panel.isVisible()
        panel.retain_for(tmp_path, "saved-B")
        assert panel.isHidden()
    finally:
        finish.set()
        panel.clear()
        owner.close()
        app.processEvents()
