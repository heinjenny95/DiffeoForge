"""Saved plate and movie presentation is independent of the export bytes."""

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtWidgets import QApplication

from diffeoforge.desktop.appearance import Appearance, AppearanceController
from diffeoforge.desktop.media_comparison import MoviePreview, VideoComparison
from diffeoforge.desktop.media_preview import mesh_thumbnail, plate_coverage, themed_plate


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


def test_dark_map_caption_preserves_mesh_edges_and_colour_in_all_columns(qapp):
    source = QImage(1260, 840, QImage.Format.Format_ARGB32)
    source.fill(Qt.GlobalColor.white)
    mask = QImage(source.size(), QImage.Format.Format_Grayscale8)
    mask.fill(0)
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Base, QColor("#29292e"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f2f1f5"))
    for offset in (0, 420, 840):
        source.setPixelColor(offset + 20, 430, QColor("#3f5963"))
        source.setPixelColor(offset + 80, 430, QColor(127, 191, 191))
        mask.setPixelColor(offset + 80, 430, QColor(128, 128, 128))
        source.setPixelColor(offset + 81, 430, QColor("#008080"))
        mask.setPixelColor(offset + 81, 430, QColor("white"))
    original = source.copy()
    preview = themed_plate(source, palette, kind="map", coverage=mask)
    for offset in (0, 420, 840):
        assert preview.pixelColor(offset + 20, 430) == palette.text().color()
        assert preview.pixelColor(offset + 80, 430) == QColor(0, 128, 128, 128)
        assert preview.pixelColor(offset + 81, 430) == QColor("#008080")
        assert preview.pixelColor(offset + 82, 430).alpha() == 0
    assert source == original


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


@pytest.mark.parametrize("kind", ["shape", "map", "movie"])
def test_legacy_plate_removes_white_edges_around_surface_and_hole(qapp, kind):
    height = 590 if kind == "shape" else 840
    image = QImage(1260, height, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    with QPainter(image) as painter:
        # A quarter-covered teal edge, composited twice against white by old renders.
        painter.fillRect(100, 240, 100, 100, QColor("#eff7f7"))
        painter.fillRect(101, 241, 98, 98, QColor("#007f7f"))
        painter.fillRect(130, 270, 40, 40, QColor("#eff7f7"))
        painter.fillRect(131, 271, 38, 38, Qt.GlobalColor.white)
    saved = image.copy()
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Base, QColor("#29292e"))
    preview = themed_plate(image, palette, kind=kind)
    assert preview.pixelColor(101, 255) == QColor("#007f7f")
    for x, y in ((100, 255), (130, 280)):
        edge = preview.pixelColor(x, y)
        assert 0 < edge.alpha() < 30 and edge.red() < 5
    canvas = QImage(630, height // 2, QImage.Format.Format_RGB32)
    canvas.fill(palette.base().color())
    with QPainter(canvas) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(canvas.rect(), preview)
    assert canvas.pixelColor(50, 128).red() < 50
    assert canvas.pixelColor(65, 140).red() < 50
    assert image == saved


@pytest.mark.parametrize("background", ["#ffffff", "#29292e"])
def test_native_coverage_keeps_interior_and_recreates_true_alpha(qapp, background):
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Base, QColor(background))
    image = QImage(7, 5, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    mask = QImage(7, 5, QImage.Format.Format_Grayscale8)
    mask.fill(0)
    image.setPixelColor(2, 1, QColor(127, 191, 191))
    mask.setPixelColor(2, 1, QColor(128, 128, 128))
    image.setPixelColor(3, 1, QColor("#dddddd"))
    mask.setPixelColor(3, 1, QColor("white"))
    preview = themed_plate(image, palette, kind="map", coverage=mask)
    assert preview.pixelColor(0, 0).alpha() == 0
    assert preview.pixelColor(2, 1) == QColor(0, 128, 128, 128)
    assert preview.pixelColor(3, 1) == QColor("#dddddd")
    assert image.pixelColor(2, 1) == QColor(127, 191, 191)


def test_thumbnail_with_old_white_matte_is_restored_once(qapp):
    image = QImage(5, 5, QImage.Format.Format_RGBA8888)
    image.fill(QColor(255, 255, 255, 0))
    image.setPixelColor(1, 1, QColor(127, 191, 191, 128))
    image.setPixelColor(2, 1, QColor(0, 128, 128))
    restored = mesh_thumbnail(image)
    assert restored.pixelColor(1, 1) == QColor(0, 128, 128, 128)
    assert restored.pixelColor(2, 1) == image.pixelColor(2, 1)
    assert restored.pixel(0, 0) == 0
    assert mesh_thumbnail(restored) == restored
    assert image.pixelColor(1, 1) == QColor(127, 191, 191, 128)


def test_plate_coverage_requires_verified_mask(qapp, tmp_path):
    path = tmp_path / "PCA-Gallery/figures/PC1-SD.png"
    relative = "plate-coverage/PC1-SD.png"
    mask = tmp_path / relative
    mask.parent.mkdir()
    mask.write_bytes(b"bad")
    assert plate_coverage(path, {}) is None
    with pytest.raises(ValueError, match="coverage changed"):
        plate_coverage(path, {relative: {"bytes": 3, "sha256": "0" * 64}})
