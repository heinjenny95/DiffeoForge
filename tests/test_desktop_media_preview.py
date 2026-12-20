"""Saved plate and movie presentation is independent of the export bytes."""

import pytest

pytest.importorskip("PySide6")
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtWidgets import QApplication

from diffeoforge.desktop.appearance import Appearance, AppearanceController
from diffeoforge.desktop.media_comparison import MoviePreview, VideoComparison
from diffeoforge.desktop.media_preview import themed_plate


@pytest.fixture
def qapp(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("kind,height", [("shape", 440), ("shape", 590), ("map", 840)])
def test_dark_plate_keeps_surface_colors_scale_and_original_bytes(qapp, kind, height):
    source = QImage(1260, height, QImage.Format.Format_ARGB32)
    source.fill(QColor("white"))
    source.setPixelColor(26, 22, QColor("#243c47"))
    source.setPixelColor(120, 310, QColor("#336e97"))
    if height == 590:
        source.setPixelColor(65, 108, QColor("#1a756b"))
        source.setPixelColor(220, 184, QColor("#a74619"))
    if kind == "map":
        source.setPixelColor(440, 433, QColor("#3f5963"))
        source.setPixelColor(930, 805, QColor("#dddddd"))
        source.setPixelColor(670, 825, QColor("#3f5963"))
    original = source.copy()
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Base, QColor("#29292e"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f2f1f5"))
    dark = themed_plate(source, palette, kind=kind)
    assert dark.pixelColor(20, 250) == palette.base().color()
    assert dark.pixelColor(26, 22) == palette.text().color()
    assert dark.pixelColor(120, 310) == source.pixelColor(120, 310)
    if height == 590:
        assert dark.pixelColor(65, 108).green() > dark.pixelColor(65, 108).red()
        assert dark.pixelColor(220, 184).red() > dark.pixelColor(220, 184).green()
    if kind == "map":
        assert dark.pixelColor(440, 433) == dark.pixelColor(670, 825) == palette.text().color()
        assert dark.pixelColor(930, 805) == source.pixelColor(930, 805)
    assert source == original
    palette.setColor(QPalette.ColorRole.Base, QColor("white"))
    assert themed_plate(source, palette, kind=kind) == original


def test_paused_movies_follow_theme_and_wrap_without_losing_their_frames(qapp):
    comparison = VideoComparison()
    appearance = AppearanceController(comparison, "")
    frame = QImage(1260, 840, QImage.Format.Format_ARGB32)
    frame.fill(QColor("#fdfdfd"))
    for pc in range(3):
        preview = MoviePreview()
        comparison.add(f"PC{pc + 1}", preview)
        preview.set_frame(QVideoFrame(frame))
    comparison.resize(1600, 650)
    comparison.show()
    appearance.apply(Appearance("dark"))
    qapp.processEvents()
    cells = comparison.cells
    assert len({preview.parentWidget().y() for preview in cells}) == 1
    for preview in cells:
        assert preview.grab().toImage().pixelColor(100, 100) == QColor("#29292e")
    comparison.resize(520, 460)
    appearance.apply(Appearance("light"))
    qapp.processEvents()
    assert comparison.horizontalScrollBar().maximum() == 0
    assert len({preview.parentWidget().y() for preview in cells}) == 3
    assert cells[0].grab().toImage().pixelColor(100, 100) == QColor("#fdfdfd")
    cells[0].clear()
    assert cells[0].grab().toImage().pixelColor(100, 100) == QColor("white")
    comparison.close()
