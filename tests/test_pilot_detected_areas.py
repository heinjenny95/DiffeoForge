"""Camera and source identity checks for read-only pilot search overlays."""

from copy import deepcopy

import numpy as np
import pytest
from test_pilot_live_preview import app as app
from test_pilot_live_preview import wait
from test_reference_calibration_dialog import _model

from diffeoforge import pilot_auto_correction, pilot_regions
from diffeoforge.pilot_adaptive_fit import digest


@pytest.fixture
def info():
    regions = [
        dict(version=pilot_regions.EDIT_VERSION, source_sha256="a" * 64, purpose="problem",
             symptom="detail", space="original_mesh_coordinates", center=[x, 0.1, 0.2],
             radius=0.1, reconstruction=dict(sha256="b" * 64, topology_sha256="c" * 64,
                                              face_ids=[900 + i]))
        for i, x in enumerate((0.3, -0.5, 0.0))
    ]
    source = dict(version=pilot_auto_correction.VERSION, source_sha256="a" * 64,
                  marks_sha256=digest(regions), reconstruction_sha256="b" * 64)
    return dict(strategy=dict(automatic_regions=source), target="original.vtk",
                feedback=dict(target="original.vtk", regions=regions))


def _areas(info):
    from diffeoforge.desktop.pilot_detected_areas import detected_areas

    return detected_areas(info, target="original.vtk", source_sha256="a" * 64)


@pytest.mark.parametrize("bad", [
    "moved", "target", "source", "mixed", "cleared", "seed", "radius", "version", "empty",
])
def test_no_guessing_or_partial_renumbering_when_identity_changes(info, bad):
    source = info["strategy"]["automatic_regions"]
    rows = info["feedback"]["regions"]
    if bad == "moved":
        rows.reverse()
    elif bad == "target":
        info["feedback"]["target"] = "other.vtk"
    elif bad == "source":
        source["source_sha256"] = "3" * 64
    elif bad == "mixed":
        info["strategy"]["matched_manual_regions"] = dict(local_residual=True)
    elif bad == "cleared":
        info["feedback"]["regions_cleared"] = True
    elif bad == "seed":
        source["reconstruction_sha256"] = "d" * 64
    elif bad == "radius":
        rows[1]["radius"] = -0.1
        source["marks_sha256"] = digest(rows)
    elif bad == "version":
        source["version"] = "unknown"
    else:
        info.pop("feedback")
    assert _areas(info) == ()


def test_overlay_tracks_camera_and_clears_on_rebind_without_changing_review(
    info, app, tmp_path, monkeypatch,
):
    from diffeoforge.desktop import calibration_comparison_widget as canvas_module

    before = deepcopy(info)
    brushes = _areas(info)
    assert [b.center[0] for b in brushes] == [0.3, -0.5, 0.0] and info == before
    model = _model(tmp_path / "original.vtk")
    fit = _model(tmp_path / "fit.vtk")
    canvas = canvas_module.CalibrationComparisonCanvas3D(fit_review_viewport=True)
    canvas.resize(690, 480)
    canvas.set_models(model, fit)
    canvas.show()
    calls = []
    draw = canvas_module.draw_detected_areas

    def capture(painter, centers, radii):
        calls.append((centers, radii))
        draw(painter, centers, radii)

    monkeypatch.setattr(canvas_module, "draw_detected_areas", capture)
    try:
        wait(app, lambda: canvas.comparison_ready)
        clear = canvas.grab().toImage()
        canvas.set_detected_areas(brushes)
        assert canvas.comparison_ready and canvas.grab().toImage() != clear
        initial_radii = np.asarray(calls[-1][1])
        canvas.set_detected_areas(())
        assert canvas.comparison_ready and canvas.grab().toImage() == clear
        canvas.set_detected_areas(brushes)
        canvas.set_linked_camera((1.1, -0.5, 1.4, (7, -19), False))
        wait(app, lambda: canvas.comparison_ready)
        canvas.grab()
        positions, radii = calls[-1]
        centers = np.asarray([b.center for b in brushes])
        _, projected = canvas._project(centers)
        np.testing.assert_allclose(positions, projected)
        np.testing.assert_allclose(radii, initial_radii * 1.4)
        calls.clear()
        canvas.set_show_original(False)
        canvas.grab()
        assert not calls and not canvas.comparison_ready
        canvas.set_models(model, fit, keep_viewport=True)
        assert canvas._detected_areas == ()
        canvas.set_detected_areas(brushes)
        canvas.clear()
        assert canvas._detected_areas == ()
    finally:
        canvas.close()
        app.processEvents()
