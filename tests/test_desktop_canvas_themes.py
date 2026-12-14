"""Dark startup and live theme changes across the atlas and pilot previews."""

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QVBoxLayout
from surface_frame_helpers import wait_for_frame
from test_reference_calibration_dialog import _model

from diffeoforge.analysis import principal_component_analysis, write_pca_scores_svg
from diffeoforge.desktop.appearance import Appearance, AppearanceController
from diffeoforge.desktop.aspect_svg_widget import AspectRatioSvgWidget
from diffeoforge.desktop.live_optimizer_plot import LiveOptimizerPlot
from diffeoforge.desktop.pilot_live_preview import PilotLivePreviewPanel
from diffeoforge.desktop.widgets import _STYLE


@pytest.fixture
def dark_window(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    settings = QSettings(str(tmp_path / "appearance.ini"), QSettings.Format.IniFormat)
    settings.setValue("appearance/mode", "dark")
    appearance = AppearanceController(window, _STYLE, settings)
    yield app, window, appearance
    window.close()
    window.deleteLater()
    app.processEvents()


def test_atlas_and_settled_pilot_frame_follow_owner_theme(dark_window, tmp_path):
    app, window, appearance = dark_window
    plot = LiveOptimizerPlot(run_metrics=True)
    plot.add_sample(34, -12300, -12000, -300)
    plot.add_sample(35, -12100, -11850, -250)
    plot.attachment_checkbox.setChecked(True)
    plot.regularity_checkbox.setChecked(True)
    plot.ensurePolished()  # A child can be polished before joining the workflow.
    window.setCentralWidget(plot)
    window.show()
    dialog = QDialog(window)
    preview = PilotLivePreviewPanel()
    QVBoxLayout(dialog).addWidget(preview)
    canvas = preview.canvas
    canvas.setFixedSize(640, 300)
    canvas.set_models(_model(tmp_path / "target.vtk"), _model(tmp_path / "fit.vtk"))
    preview.show()
    dialog.show()
    wait_for_frame(app, lambda: canvas.comparison_ready, canvas)
    frames = canvas._frames.render_count
    for mode, color in (("dark", "#29292e"), ("light", "#ffffff"), ("dark", "#29292e")):
        if appearance.current.mode != mode:
            appearance.apply(Appearance(mode))
        app.processEvents()
        for widget in (plot.canvas, canvas):
            assert widget.grab().toImage().pixelColor(4, 4).name() == color
        assert canvas.comparison_ready
        assert canvas._frames.render_count == frames
        assert [row.iteration for row in plot.samples] == [34, 35]
    dialog.close()


def test_result_plot_theme_preserves_verified_svg_and_hover_labels(dark_window, tmp_path):
    import numpy as np

    app, window, appearance = dark_window
    pca = principal_component_analysis(
        np.array([[0., 0.], [1., 1.], [2., 0.]]),
        n_components=2,
        feature_space="synthetic",
        sample_labels=("specimen #17343a", "sample 2", "sample 3"),
    )
    path = write_pca_scores_svg(tmp_path / "scores.svg", pca)
    original = path.read_bytes()
    view = AspectRatioSvgWidget()
    window.setCentralWidget(view)
    view.load(str(path))
    window.show()
    for mode, color in (("dark", "#29292e"), ("light", "#ffffff")):
        appearance.apply(Appearance(mode))
        app.processEvents()
        image = view.grab().toImage()
        rect = view.fitted_target_rect()
        x = round((rect.left() + 4) * image.devicePixelRatio())
        y = round((rect.top() + 4) * image.devicePixelRatio())
        assert image.pixelColor(x, y).name() == color
        assert view.hover_point_count == 3
        assert "specimen #17343a" in view._hover_points[0].tooltip
    assert path.read_bytes() == original


def test_pilot_rating_contrast_survives_theme_and_accent_switches(
    dark_window, monkeypatch, tmp_path,
):
    from PySide6.QtGui import QColor

    from diffeoforge.desktop.appearance import _contrast
    from diffeoforge.desktop.fit_preference_dialog import FitPreferencePanel
    from diffeoforge.desktop.guided_feedback import GuidedFeedbackControls
    from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader

    app, window, appearance = dark_window
    monkeypatch.setattr(PreviewMeshLoader, "request_operation", lambda *_args: None)
    dialog = QDialog(window)
    layout = QVBoxLayout(dialog)
    guided = GuidedFeedbackControls({"comparison": {"method": "varifold"}, "choices": []})
    guided.set_ready(True)
    layout.addWidget(guided)
    preference = FitPreferencePanel(tmp_path)
    layout.addWidget(preference)
    dialog.show()
    for mode, accent in (("dark", ""), ("light", ""), ("dark", "#ffffff"), ("light", "#000000")):
        appearance.apply(Appearance(mode, accent))
        app.processEvents()
        backgrounds = set()
        for button in (*guided.buttons.buttons(), *preference.button_group.buttons()):
            button.setEnabled(True)
            button.setChecked(True)
            image = button.grab().toImage()
            inset = round(7 * image.devicePixelRatio())
            background = image.pixelColor(inset, image.height() // 2)
            backgrounds.add(background.name())
            # Sample actual glyphs away from the border, including checked QSS.
            pixels = {
                image.pixel(x, y)
                for x in range(inset, image.width() - inset)
                for y in range(inset, image.height() - inset)
            }
            assert max(_contrast(background, QColor(pixel)) for pixel in pixels) >= 4.5
        assert len(backgrounds) == 1
    dialog.close()
