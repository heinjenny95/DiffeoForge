"""Theme changes, responsive comparisons and safe saved-media fallback."""

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QMainWindow

from diffeoforge.desktop.appearance import Appearance, AppearanceController
from diffeoforge.desktop.visualization_panel import VisualizationPanel
from diffeoforge.desktop.widgets import _STYLE


@pytest.fixture
def gallery(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("appearance/mode", "dark")
    controller = AppearanceController(window, _STYLE, settings)
    panel = VisualizationPanel()
    window.setCentralWidget(panel)
    window.resize(850, 700)
    window.show()
    app.processEvents()
    panel.directory = tmp_path
    yield app, window, controller, panel
    panel.clear()
    window.close()
    window.deleteLater()
    app.processEvents()


def _plate(path, color):
    image = QImage(300, 180, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    image.setPixelColor(80, 90, QColor(color))
    assert image.save(str(path))
    return path


def test_plate_reflow_and_palette_changes_preserve_sources_and_export(gallery, tmp_path):
    app, window, controller, panel = gallery
    view = panel.sd_view
    for pc in range(1, 4):
        path = _plate(tmp_path / f"PC{pc}-SD.png", "teal")
        panel.sd_combo.addItem(f"PC{pc}", path)
    panel.sd_combo.addItem("All components", "all")
    panel.tabs.setCurrentIndex(1)
    panel.sd_combo.setCurrentIndex(3)
    app.processEvents()
    assert len({item.y() for item, _ in view._plates}) == 3
    assert view.verticalScrollBar().maximum() > 0
    exported = view.export_plates()
    assert exported.width() == 3600
    assert exported.pixelColor(0, 0) == QColor("white")
    for mode, color in (("dark", "#29292e"), ("light", "#ffffff"), ("dark", "#29292e")):
        if controller.current.mode != mode:
            controller.apply(Appearance(mode))
        app.processEvents()
        for item, original in view._plates:
            sample = item.pixmap().toImage()
            assert sample.pixelColor(0, 0).name() == color
            assert sample.pixelColor(80, 90) == QColor("teal")
            assert original.pixelColor(0, 0) == QColor("white")
    window.resize(2500, 900)
    app.processEvents()
    assert len({item.x() for item, _ in view._plates}) == 3
    assert view.export_plates() == exported
    assert panel.sd_combo.currentData() == "all"


def test_failed_interactive_map_keeps_the_requested_component_and_signs(
    gallery, tmp_path, monkeypatch
):
    app, _, _, panel = gallery
    for pc in (1, 2):
        panel.map_pc.addItem(f"PC{pc}", pc)
        for side in ("minus", "plus"):
            for kind in ("displacement", "normal-displacement"):
                name = f"PC{pc}-{side}-{kind}"
                panel.heat_combo.addItem(name, _plate(tmp_path / f"{name}.png", "navy"))
    panel.heat_combo.addItem("All maps", "all")
    panel._records = dict.fromkeys(
        ["native-display-samples/samples.json", "rendering.json", "proxy-source-vertex-ids.npy"]
    )
    panel._map_sources = [{"path": name} for name in (
        "mean-momenta.vtk", "pc-0002-plus.vtk", "pc-0002-minus.vtk"
    )]
    monkeypatch.setattr(panel.map_pair, "load_map",
                        lambda *_: panel.map_pair.failed.emit("Ambiguous mapping"))
    panel.map_pc.setCurrentIndex(1)
    panel.map_type.setCurrentIndex(1)
    panel.status.setText("Project status")
    panel.tabs.setCurrentIndex(2)
    app.processEvents()
    assert panel.map_notice.isVisible()
    assert panel.map_notice.toolTip() == "Ambiguous mapping"
    assert [item.toolTip() for item, _ in panel.heat_view._plates] == [
        "PC2-minus-normal-displacement", "PC2-plus-normal-displacement"
    ]
    assert panel.export_current.isEnabled()
    panel.tabs.setCurrentIndex(0)
    assert panel.status.text() == "Project status"
    assert not panel.map_notice.isVisible()
    panel.tabs.setCurrentIndex(2)
    panel._show_all_heatmaps()
    assert not panel.map_notice.isVisible()
    assert len(panel.heat_view._plates) == 8
    panel.heat_combo.setCurrentIndex(0)
    assert len(panel.heat_view._plates) == 1


def test_all_score_pairs_reflow_without_changing_plot_exports(gallery):
    app, window, _, panel = gallery
    panel._items = [{"id": 1, "scores": [-2, 1, 2]}, {"id": 2, "scores": [2, 3, 1]}]
    mesh = QPixmap(32, 32)
    mesh.fill(QColor("teal"))
    panel._thumbnails = {1: mesh, 2: mesh}
    panel.plot_combo.setCurrentIndex(3)
    app.processEvents()
    assert panel.plot_view.fit_width
    assert panel.plot_view.verticalScrollBar().maximum() > 0
    export = panel._export_plot()
    window.resize(2000, 840)
    app.processEvents()
    assert not panel.plot_view.fit_width
    assert panel._export_plot() == export
    assert sum(i.data(1) == 2 for i in panel.plot_view.scene().items()) == 3
