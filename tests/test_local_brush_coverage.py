"""Live feedback and saved-review recovery for interactive local brushes."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from diffeoforge.mesh import sha256_file, write_vtk_polydata
from diffeoforge.pilot_auto_regions import BrushCoverageError, bind_manual


@pytest.fixture
def editor(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from test_full_review_geometry import wait
    from test_marked_area_diagnosis import plane

    from diffeoforge.desktop.region_feedback_dialog import RegionFeedbackDialog
    from diffeoforge.desktop.region_marking_geometry import load_region_marking_mesh

    app = QApplication.instance() or QApplication([])
    original, fit = tmp_path / "input.vtk", tmp_path / "fit.vtk"
    write_vtk_polydata(original, *plane(0, 40), title="Original")
    write_vtk_polydata(fit, *plane(.15, 40), title="Reconstruction")
    shapes = [load_region_marking_mesh(p, sha256_file(p)) for p in (original, fit)]
    dialog = RegionFeedbackDialog(shapes[0], fit_preview=shapes[1].model)
    dialog.show()
    try:
        wait(app, lambda: dialog._fit_marking is not None)
        yield dialog
    finally:
        dialog.close()
        app.processEvents()


def _bind(ui):
    original, fit = ui.model, ui._fit_marking.model
    return bind_manual(original, fit, ui._rows, source_sha256=original.sha256,
                       reconstruction_sha256=fit.sha256)


def test_original_tips_highlight_only_empty_fit_patches_and_recheck_after_edits(editor):
    ui = editor
    ui._picked([-.18, 0, 0])
    ui._picked([0, 0, 0])
    ui.size.setValue(15)
    ui._picked([.18, 0, 0])
    ui.size.setValue(8)
    assert ui.coverage_warning.isVisible()
    assert "A, C miss the reconstruction" in ui.coverage_warning.text()
    assert ui.canvas._marker_warnings == {"A", "C"}
    assert [ui.listing.item(i).font().bold() for i in range(3)] == [True, False, True]
    with pytest.raises(BrushCoverageError, match="A, C miss the reconstruction"):
        _bind(ui)
    assert not ui.coverage_confirmed
    before = deepcopy(ui._rows)
    ui.listing.setCurrentRow(0)
    ui.size.setValue(18)
    assert "C misses the reconstruction" in ui.coverage_warning.text()
    assert ui.canvas._marker_warnings == {"C"}
    assert ui._rows[1:] == before[1:]
    ui.listing.setCurrentRow(2)
    ui.size.setValue(16)
    assert "16%" in ui.size_label.text()
    assert ui.coverage_warning.isHidden() and not ui.coverage_warning.text()
    assert ui.coverage_confirmed and not ui.canvas._marker_warnings
    assert len(_bind(ui)) == 3
    ui.size.setValue(8)
    ui.listing.setCurrentRow(1)
    ui._remove()
    assert ui.canvas._marker_warnings == {"B"}
    ui.move.setChecked(True)
    ui._picked([0, .1, 0])
    assert "B misses the reconstruction" in ui.coverage_warning.text()
    ui.size.setValue(14)
    assert ui.coverage_confirmed and len(_bind(ui)) == 2
    ui.save.click()
    assert ui.regions == ui._rows


def test_one_sided_mark_still_allowed_for_standard_correction(editor):
    ui = editor
    ui.pick_surface.setCurrentIndex(ui.pick_surface.findData("reconstruction"))
    ui._picked([0, 0, .15])
    assert "A misses the original" in ui.coverage_warning.text()
    assert ui.save.isEnabled() and not ui.coverage_confirmed
    with pytest.raises(BrushCoverageError, match="A misses the original"):
        _bind(ui)
    ui.shape.setCurrentIndex(ui.shape.findData("box"))
    assert ui.coverage_warning.isHidden() and not ui.coverage_confirmed
    ui.shape.setCurrentIndex(ui.shape.findData("sphere"))
    assert ui.canvas._marker_warnings == {"A"}
    ui._save()
    assert ui.regions[0]["reconstruction"]["face_ids"]


def test_protected_areas_do_not_need_reconstruction_support(editor):
    ui = editor
    ui._set_click_mode("fixed")
    ui._picked([0, 0, 0])
    assert ui.coverage_warning.isHidden() and ui.save.isEnabled()
    assert not ui.coverage_confirmed


def test_pending_fit_does_not_confirm_or_silently_save_unverified_brush(editor):
    ui = editor
    fit = ui._fit_marking
    ui._fit_marking = None
    ui._picked([0, 0, 0])
    assert not ui.save.isEnabled() and not ui.coverage_confirmed
    ui._fit_ready(fit.model.sha256, fit)
    assert ui.coverage_warning.isVisible() and not ui.coverage_confirmed
    assert ui.save.isEnabled()  # Standard correction is still available.
    ui.size.setValue(20)
    assert ui.coverage_confirmed


def test_only_confirmed_persisted_review_of_same_fit_dismisses_brush_failure(
        tmp_path, monkeypatch):
    from pilot_view_helpers import close_pilot_dialog
    from test_pilot_auto_correction import ARM, _rejected
    from test_pilot_dead_end_journeys import dialog_for

    snapshot = _rejected(tmp_path, monkeypatch, marked=True)
    app, window = dialog_for(snapshot, monkeypatch)
    try:
        root = snapshot.study_directory
        target, = snapshot.problem_regions[ARM]
        ref = dict(directory=str(root), candidate_id=ARM, target=target)
        goal = dict(reference=ref, manual_marks_sha256="b" * 64)
        action = ("adaptive_auto_correction", ARM, goal)
        monkeypatch.setattr(window, "_render", lambda *_args, **_kw: None)
        monkeypatch.setattr(window, "_notify_review_ready", lambda **_kw: None)
        basic = (root, root, ARM, False, False, None, None)
        window._worker = SimpleNamespace(guided_action=action)
        rows = snapshot.problem_regions[ARM][target]
        valid = target, rows, ""
        window._failed("BrushCoverageError: A, B miss the reconstruction.")
        assert window.operation_error.isVisible()
        for key in [(*basic, None), (*basic, ("another.vtk", rows, "")),
                    (*basic, (target, [], "")), (*basic, (target, rows + rows, "")),
                    (root, root, "guided-current", False, False, None, None, valid)]:
            window._review_saved(key, snapshot)
            assert window.operation_error.isVisible()
        window._review_saved((*basic, (target, rows, "B misses the original.")), snapshot)
        assert window.operation_error.text() == "B misses the original."
        window._review_saved((*basic, valid), snapshot)
        assert window.operation_error.isHidden() and not window.operation_error.text()
        window._worker = SimpleNamespace(guided_action=action)
        window._failed("BrushCoverageError: A misses the reconstruction.")
        window.operation_error.setText("An unrelated error replaced the warning")
        window._review_saved((*basic, valid), snapshot)
        assert "unrelated" in window.operation_error.text()
        assert window.operation_error.isVisible()
        window._worker = SimpleNamespace(guided_action=action)
        window._failed("ValueError: Saved geometry changed")
        window._review_saved((*basic, valid), snapshot)
        assert "Saved geometry changed" in window.operation_error.text()
        assert window.operation_error.isVisible()
    finally:
        close_pilot_dialog(app, window)
