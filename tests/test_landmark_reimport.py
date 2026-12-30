"""An alignment approval belongs to a particular landmark table, even at a reused path."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from test_landmark_io import _write_fcsv, _write_tagged_txt
from test_slicer_json import _markup, _write

from diffeoforge.analysis import import_landmark_json_folder
from diffeoforge.mesh import read_vtk_polydata, sha256_file

MESHES = Path(__file__).parents[1] / "examples" / "synthetic" / "meshes"


def _write_points(directory, mesh, kind, offset=0.0):
    vertices = read_vtk_polydata(mesh).vertices
    points = [list(vertices[i]) for i in (0, 40, 80)]
    points[0][0] += offset
    if kind == "json":
        markup = _markup()
        for item, point in zip(markup["controlPoints"], points, strict=True):
            item["position"] = point
        return _write(directory / (mesh.stem + ".mrk.json"), markup)
    writer = _write_fcsv if kind == "fcsv" else _write_tagged_txt
    return writer(directory / (mesh.stem + "." + kind), points)


@pytest.fixture
def setup_window(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

    from diffeoforge.desktop import widgets

    app = QApplication.instance() or QApplication(["landmark-reimport"])
    jobs = []
    notices = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: notices.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)

    class Review:
        def deleteLater(self):
            pass

        def __init__(self, preview, visual, parent):
            assert visual.fingerprint == preview.fingerprint
            self.previewInvalidated = SimpleNamespace(connect=lambda fn: None)
            self.reviewed_fingerprint = preview.fingerprint
            self.viewed_mesh_count = 3

        def exec(self):
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(widgets, "GpaAlignmentReviewDialog", Review)
    window = widgets.DiffeoForgeWindow()
    window._thread_pool = SimpleNamespace(start=jobs.append)
    window.mesh_edit.setText(str(MESHES))
    window.project_edit.setText(str(tmp_path / "project"))
    window.units_combo.setCurrentIndex(window.units_combo.findData("unitless"))

    def run(start):
        start()
        assert len(jobs) == 1
        jobs.pop().run()
        app.processEvents()

    try:
        yield window, run, notices
    finally:
        window.close()
        app.processEvents()


def _approved(window, run, directory, kind):
    for mesh in window._current_surface_cohort():
        _write_points(directory, mesh, kind)
    importer = getattr(window, f"_complete_landmark_{kind}_import")
    importer(directory)
    run(window._start_input_preflight)
    _review_and_analyze(window, run)
    return importer


def _review_and_analyze(window, run):
    run(window.preview_procrustes_button.click)
    run(window.review_procrustes_visual_button.click)
    window.approve_procrustes_check.setChecked(True)
    approved = window._approved_procrustes_fingerprint()
    assert approved
    run(window.analyze_reference_parameters_button.click)
    assert window._reference_recommendation.alignment_fingerprint == approved


def _assert_review_required(window):
    assert window._approved_procrustes_fingerprint() is None
    assert window._procrustes_preview is None
    assert window._procrustes_visual is None
    assert window._procrustes_visual_reviewed_fingerprint is None
    assert not window.approve_procrustes_check.isChecked()
    assert not window.analyze_reference_parameters_button.isEnabled()
    assert window._reference_recommendation is None
    with pytest.raises(ValueError, match="approve"):
        window._reference_alignment_context()


@pytest.mark.parametrize("kind", ["json", "fcsv", "txt"])
def test_overwriting_same_table_requires_new_review(setup_window, tmp_path, kind):
    window, run, _ = setup_window
    importer = _approved(window, run, tmp_path, kind)
    path = Path(window.landmarks_edit.text())
    old = window._procrustes_preview
    _write_points(tmp_path, MESHES / "subject-01.vtk", kind, offset=0.01)
    importer(tmp_path)
    assert window.landmarks_edit.text() == str(path)
    assert window.landmark_count_spin.value() == 3
    assert sha256_file(path) != old.landmark_sha256
    assert window._input_preflight is None
    _assert_review_required(window)
    run(window._start_input_preflight)
    _assert_review_required(window)
    _review_and_analyze(window, run)
    assert window._approved_procrustes_fingerprint() != old.fingerprint


@pytest.mark.parametrize("action", ["decline", "invalid"])
def test_unsuccessful_reimport_preserves_approval(setup_window, tmp_path, monkeypatch, action):
    from PySide6.QtWidgets import QMessageBox

    window, run, notices = setup_window
    importer = _approved(window, run, tmp_path, "json")
    old = window._procrustes_preview
    recommendation = window._reference_recommendation
    source = _write_points(tmp_path, MESHES / "subject-01.vtk", "json", offset=0.01)
    notices.clear()
    if action == "decline":
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    else:
        source.write_text("{}", encoding="utf-8")
    importer(tmp_path)
    assert bool(notices) == (action == "invalid")
    assert sha256_file(old.landmarks) == old.landmark_sha256
    assert window._approved_procrustes_fingerprint() == old.fingerprint
    assert window._reference_recommendation is recommendation


@pytest.mark.parametrize("check", ["preflight", "analysis", "during_analysis"])
def test_external_csv_edit_blocks_old_alignment(setup_window, tmp_path, monkeypatch, check):
    from diffeoforge.desktop import widgets

    window, run, _ = setup_window
    _approved(window, run, tmp_path, "json")
    preview = window._procrustes_preview
    cohort = window._current_surface_cohort()

    def edit_csv():
        _write_points(tmp_path, MESHES / "subject-01.vtk", "json", offset=0.01)
        import_landmark_json_folder(tmp_path, cohort, preview.landmarks, overwrite=True)

    if check == "during_analysis":
        recommend = widgets.recommend_reference_parameters

        def change_during_analysis(*args, **kwargs):
            result = recommend(*args, **kwargs)
            edit_csv()
            return result

        monkeypatch.setattr(widgets, "recommend_reference_parameters", change_during_analysis)
    else:
        edit_csv()
        monkeypatch.setattr(
            widgets, "recommend_reference_parameters",
            lambda *a, **k: pytest.fail("Must not analyze stale transforms"),
        )
    if check == "preflight":
        run(lambda: window._start_input_preflight(force_recheck=True))
        assert window._input_preflight.landmark_sha256 == sha256_file(preview.landmarks)
    else:
        run(window.analyze_reference_parameters_button.click)
        assert window._input_preflight is None
    assert sha256_file(preview.landmarks) != preview.landmark_sha256
    _assert_review_required(window)
