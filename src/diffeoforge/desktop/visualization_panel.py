"""In-app cached mesh morphospace, SD views, heatmaps and six-view video playback."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.appearance import canvas_palette
from diffeoforge.desktop.axis_movie_data import SCORES
from diffeoforge.desktop.axis_movie_view import AxisMovieView
from diffeoforge.desktop.axis_shape_view import AxisShapeView, project_axis_source
from diffeoforge.desktop.info_disclosure import InfoDisclosure
from diffeoforge.desktop.media_comparison import MoviePreview, VideoComparison
from diffeoforge.desktop.media_export import export_media
from diffeoforge.desktop.media_preview import mesh_thumbnail, plate_coverage, themed_plate
from diffeoforge.desktop.mesh_view import MeshViewController, mesh_view_button
from diffeoforge.desktop.morphospace_3d import Morphospace3D
from diffeoforge.desktop.notifications import notify

_EXPORTS = ThreadPoolExecutor(max_workers=1, thread_name_prefix="media-export")


class MediaView(QGraphicsView):
    hovered = Signal(str)
    specimen_clicked = Signal(int)
    layout_changed = Signal()

    def __init__(self, parent=None, *, kind=None):
        super().__init__(parent)
        self._kind = kind
        self._plates = []
        self._coverage = []
        self._theme = None
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.auto_fit = True
        self.fit_width = False
        self.setMouseTracking(True)
        self._specimen_press = None

    def apply_palette(self):
        palette = canvas_palette(self)
        if self.scene() is None:
            return
        self.setBackgroundBrush(palette.base())
        theme = palette.base().color().rgb(), palette.text().color().rgb()
        if self._theme != theme:
            for (item, original), mask in zip(self._plates, self._coverage, strict=True):
                image = themed_plate(original, palette, kind=self._kind, coverage=mask)
                item.setPixmap(QPixmap.fromImage(image))
            self._theme = theme
        for item in self.scene().items():
            if isinstance(item, QGraphicsSimpleTextItem):
                item.setBrush(palette.text())
            elif isinstance(item, QGraphicsLineItem):
                item.setPen(QPen(palette.mid().color()))

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self.apply_palette()

    def mousePressEvent(self, event):  # noqa: N802
        self._specimen_press = None
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            item = self.itemAt(position)
            specimen = item.data(1) if item is not None else None
            if isinstance(specimen, int):
                self._specimen_press = (position, specimen)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        pressed = self._specimen_press
        self._specimen_press = None
        super().mouseReleaseEvent(event)
        if pressed is None or event.button() != Qt.MouseButton.LeftButton:
            return
        position, specimen = pressed
        end = event.position().toPoint()
        if (end - position).manhattanLength() < QApplication.startDragDistance():
            item = self.itemAt(end)
            if item is not None and item.data(1) == specimen:
                self.specimen_clicked.emit(specimen)

    def mouseMoveEvent(self, event):  # noqa: N802
        position = event.position().toPoint()
        if self._specimen_press is not None and (
            (position - self._specimen_press[0]).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._specimen_press = None
        super().mouseMoveEvent(event)
        item = self.itemAt(position)
        self.hovered.emit(str(item.data(0) or "") if item is not None else "")

    def leaveEvent(self, event):  # noqa: N802
        self.hovered.emit("")
        super().leaveEvent(event)

    def wheelEvent(self, event):  # noqa: N802
        if self.fit_width and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            super().wheelEvent(event)
            return
        self.auto_fit = False
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        if 0.05 < self.transform().m11() * factor < 30:
            self.scale(factor, factor)
        event.accept()

    def clear_images(self):
        self._plates.clear()
        self._coverage.clear()
        self._theme = None
        self.scene().clear()
        self.scene().setSceneRect(QRectF())

    def show_images(self, entries, *, records=None):
        self.clear_images()
        self.auto_fit = True
        self.fit_width = len(entries) > 1
        for title, path in entries:
            image = QImage(str(path))
            if image.isNull():
                self.clear_images()
                raise ValueError("Visualization image could not be decoded")
            mask = plate_coverage(path, records)
            item = self.scene().addPixmap(QPixmap())
            item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            item.setToolTip(title)
            self._plates.append((item, image))
            self._coverage.append(mask)
        self.apply_palette()
        self.fit_content()

    def _plate_rects(self, columns):
        row_top = row_height = x = 0
        for index, (_, image) in enumerate(self._plates):
            if index and index % columns == 0:
                row_top += row_height + 24
                x = row_height = 0
            yield QRectF(x, row_top, image.width(), image.height())
            x += image.width() + 24
            row_height = max(row_height, image.height())

    def export_plates(self):
        """Compose original gallery files independently of UI theme, zoom and wrapping."""
        rects = list(self._plate_rects(3))
        if not rects:
            raise ValueError("No saved images to export")
        width = max(r.right() for r in rects)
        height = max(r.bottom() for r in rects)
        factor = min(3600 / width, 6000 / height)
        result = QImage(round(width * factor), round(height * factor), QImage.Format.Format_RGB32)
        result.fill(Qt.GlobalColor.white)
        with QPainter(result) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.scale(factor, factor)
            for rect, (_, original) in zip(rects, self._plates, strict=True):
                painter.drawImage(rect, original)
        return result

    def fit_content(self):
        if self._plates:
            # Keep baked labels readable. A narrow window scrolls by row instead
            # of compressing every PC, endpoint and scale into a single strip.
            columns = min(len(self._plates), 3, max(1, (self.width() - 24) // 760))
            for (item, _), rect in zip(self._plates, self._plate_rects(columns), strict=True):
                item.setPos(rect.topLeft())
            self.scene().setSceneRect(self.scene().itemsBoundingRect())
        if self.fit_width and self.sceneRect().width() > 0:
            factor = max(0.05, (self.viewport().width() - 24) / self.sceneRect().width())
            self.setTransform(QTransform.fromScale(factor, factor))
            self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())
        else:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.apply_palette()
        if self.auto_fit and not self.sceneRect().isEmpty():
            self.fit_content()

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.auto_fit = True
            self.layout_changed.emit()
            self.fit_content()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if self.auto_fit and not self.sceneRect().isEmpty():
            self.layout_changed.emit()
            self.fit_content()


class ResponsiveMediaImage(QLabel):
    """Keep inline SD rows in the available card width at every window size/DPI."""

    def __init__(self, path, parent=None, *, records=None):
        super().__init__(parent)
        self.original = QImage(str(path))
        self._coverage = plate_coverage(path, records)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._refresh_image()

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._refresh_image()

    def _refresh_image(self):
        if self.original.isNull():
            return
        image = themed_plate(
            self.original, canvas_palette(self), kind="shape", coverage=self._coverage
        )
        scaled = image.scaledToWidth(
            max(1, self.width()), Qt.TransformationMode.SmoothTransformation
        )
        self.setPixmap(QPixmap.fromImage(scaled))
        self.setFixedHeight(scaled.height())


class VisualizationPanel(QWidget):
    retry_requested = Signal()
    cancel_requested = Signal()
    view_applied = Signal(object)
    mesh_images_applied = Signal(object, object, str, object)
    r_export_requested = Signal()
    specimen_comparison_requested = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.directory = None
        self.base_directory = None
        self._zip_record = None
        self._items = []
        self._specimen_labels = []
        self._source_run = None
        self.pca_view = None
        self._thumbnails = {}
        self.mesh_views = MeshViewController(self)
        self.mesh_views.all_media = True
        self.mesh_views.media_changed.connect(self._use_media)
        self.mesh_views.images_changed.connect(self._mesh_images_changed)
        self.mesh_views.busy_changed.connect(self._view_busy)
        self._records = {}
        self._axis_source = None
        self._map_sources = ()
        self._export_future = None
        self._view_preparing = False
        self._export_timer = QTimer(self)
        self._export_timer.setInterval(50)
        self._export_timer.timeout.connect(self._export_finished)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 16)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        title = QLabel("Visualization")
        title.setObjectName("title")
        heading.addWidget(title)
        heading.addStretch()
        layout.addLayout(heading)
        self.status = QLabel("Open a reviewed atlas result to view its PCA media.")
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.retry = QPushButton("Retry media preparation")
        self.retry.clicked.connect(self.retry_requested)
        self.retry.hide()
        self.cancel = QPushButton("Cancel preparation")
        self.cancel.clicked.connect(self.cancel_requested)
        self.cancel.hide()
        self.export = QPushButton("Export all media (ZIP)")
        self.export.setObjectName("secondary")
        self.export.setEnabled(False)
        self.export.clicked.connect(self._export)
        actions.addWidget(self.retry)
        actions.addWidget(self.cancel)
        actions.addStretch()
        self.export_current = QPushButton("Export view")
        self.export_current.setEnabled(False)
        self.export_current.clicked.connect(self._export_current)
        actions.addWidget(self.export_current)
        self.export_current.setObjectName("primary")
        self.workflow_details = QWidget()
        details = QVBoxLayout(self.workflow_details)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(9)
        self.export_r = QPushButton("Export for R / geomorph")
        self.export_r.setObjectName("secondary")
        self.export_r.clicked.connect(self.r_export_requested)
        self.view_description = QLabel()
        self.view_description.setWordWrap(True)
        self.view_description.setObjectName("visualizationViewHelp")
        details.addWidget(self.view_description)
        self.mesh_view_status = QLabel()
        self.mesh_view_status.setWordWrap(True)
        self.mesh_view_status.setTextFormat(Qt.TextFormat.PlainText)
        self.mesh_views.status_changed.connect(self.mesh_view_status.setText)
        details.addWidget(self.mesh_view_status)
        details.addSpacing(8)
        details.addWidget(self.export)
        details.addWidget(self.export_r)
        details.addWidget(
            InfoDisclosure(
                "How these views are made",
                (
                    "Mean and ±2 SD: native shooting. Movies: 17 native samples. "
                    "These show the same saved PCA, not separate PCA methods. "
                    "PC signs are conventional; ±2 SD shapes are model summaries, "
                    "not observed specimens or confidence intervals."
                ),
            )
        )
        self.tabs = QTabWidget()
        self.tabs.setObjectName("visualizationTabs")
        self.tabs.setUsesScrollButtons(True)
        self.mesh_view_controls = QWidget()
        self.show_mesh_edges = QCheckBox("Show mesh edges")
        self.show_mesh_edges.setToolTip(
            "Show the display triangles in all interactive PC views, or clear for smooth shading."
        )
        self.show_mesh_edges.setChecked(True)
        heading.addWidget(self.show_mesh_edges)
        view_controls = QHBoxLayout(self.mesh_view_controls)
        view_controls.setContentsMargins(0, 0, 0, 0)
        view_controls.addWidget(
            mesh_view_button(
                self.mesh_views,
                lambda: self._specimen_labels,
                self,
            )
        )
        details.addStretch()
        heading.addWidget(self.mesh_view_controls)
        self.mesh_size_label = QLabel("Mesh size")
        self.mesh_size = QSlider(Qt.Orientation.Horizontal)
        self.mesh_size.setRange(30, 180)
        self.mesh_size.setValue(90)
        self.mesh_size.setMaximumWidth(130)
        self.mesh_size.valueChanged.connect(self._show_plot)
        layout.addWidget(self.tabs, 1)
        self.plot_combo, self.plot_view, plot_tools = self._picture_tab("2D scores", "Axes")
        plot_tools.addStretch()
        plot_tools.addWidget(self.mesh_size_label)
        plot_tools.addWidget(self.mesh_size)
        self.mesh_size.setAccessibleName("Mesh size")
        self.plot_combo.addItem("PC1 / PC2", (0, 1))
        self.plot_combo.addItem("PC1 / PC3", (0, 2))
        self.plot_combo.addItem("PC2 / PC3", (1, 2))
        self.plot_combo.addItem("All pairs", "all")
        self.plot_combo.addItem("PC1 only", (0, None))
        self.plot_combo.currentIndexChanged.connect(self._show_plot)
        self.hover_label = QLabel()
        self.hover_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.hover_label.setTextFormat(Qt.TextFormat.PlainText)
        self.plot_view.parentWidget().layout().addWidget(self.hover_label)
        self.plot_view.hovered.connect(self.hover_label.setText)
        self.plot_view.hovered.connect(self.hover_label.setToolTip)
        self.plot_view.specimen_clicked.connect(self._open_specimen)
        self._plot_columns = 1
        self.plot_view.layout_changed.connect(self._reflow_plot)
        self.sd_combo, self.sd_view, shape_tools = self._picture_tab(
            "PC shapes", "Component", "shape"
        )
        self.sd_range_combo = QComboBox()
        self.sd_range_combo.addItem("±2 SD", "SD")
        self.sd_range_combo.addItem("Observed limits", "observed")
        self.sd_range_combo.setEnabled(False)
        self.sd_range_combo.currentIndexChanged.connect(self._show_pc_shapes)
        self._add_field(shape_tools, "Range", self.sd_range_combo)
        shape_tools.addStretch()
        self.interactive_shapes = QCheckBox("Interactive 3D")
        self.interactive_shapes.setToolTip(
            "Rotate shapes together. Clear to see the saved score distribution and endpoints."
        )
        self.interactive_shapes.setChecked(True)
        self.interactive_shapes.toggled.connect(self._show_pc_shapes)
        shape_tools.addWidget(self.interactive_shapes)
        self.axis_shapes = AxisShapeView()
        self.axis_shapes.hide()
        self.axis_shapes.failed.connect(self._shape_view_failed)
        self.axis_shapes.frame_changed.connect(self._update_export_state)
        self.sd_view.parentWidget().layout().addWidget(self.axis_shapes, 1)
        self.shape_notice = self._notice(self.sd_view.parentWidget().layout())
        self.heat_combo, self.heat_view, map_tools = self._picture_tab("Maps", "", "map")
        self.heat_combo.setAccessibleName("Saved map")
        maps_layout = self.heat_view.parentWidget().layout()
        self.interactive_maps = QCheckBox("Compare endpoints")
        self.interactive_maps.setChecked(True)
        self.interactive_maps.toggled.connect(self._show_map_pair)
        self.map_options = QWidget()
        map_options = QHBoxLayout(self.map_options)
        map_options.setContentsMargins(0, 0, 0, 0)
        self.map_pc, self.map_type = QComboBox(), QComboBox()
        self.map_type.addItem("Displacement", False)
        self.map_type.addItem("Signed normal", True)
        for label, combo in (("Component", self.map_pc), ("Map", self.map_type)):
            self._add_field(map_options, label, combo)
            combo.currentIndexChanged.connect(self._show_map_pair)
        map_tools.addWidget(self.map_options)
        self._map_tools = map_tools
        map_actions = QHBoxLayout()
        map_actions.addStretch()
        map_actions.addWidget(self.interactive_maps)
        map_tools.addLayout(map_actions)
        self.map_pair = AxisShapeView()
        self.map_pair.setAccessibleName("Displacement maps for the negative and positive endpoint")
        self.map_pair.failed.connect(self._map_view_failed)
        self.map_pair.frame_changed.connect(self._update_export_state)
        self.map_pair.hide()
        maps_layout.addWidget(self.map_pair, 1)
        self.heat_scale = QLabel()
        self.heat_scale.setWordWrap(True)
        self.heat_scale.setTextFormat(Qt.TextFormat.PlainText)
        self.heat_scale.setObjectName("muted")
        maps_layout.insertWidget(1, self.heat_scale)
        self.map_notice = self._notice(maps_layout)
        self._saved_map_pair = False
        self.all_heatmaps_button = QPushButton("All maps")
        self.all_heatmaps_button.setToolTip("Show all components, endpoints and map types.")
        self.all_heatmaps_button.setEnabled(False)
        self.all_heatmaps_button.clicked.connect(self._show_all_heatmaps)
        map_actions.addWidget(self.all_heatmaps_button)
        self.sd_combo.currentIndexChanged.connect(self._show_pc_shapes)
        self.heat_combo.currentIndexChanged.connect(
            lambda: self._show_image(self.heat_combo, self.heat_view)
        )
        video_page = QWidget()
        video_layout = QVBoxLayout(video_page)
        video_layout.setContentsMargins(0, 10, 0, 0)
        video_tools = QHBoxLayout()
        self.video_combo = QComboBox()
        self.video_combo.currentIndexChanged.connect(self._select_video)
        self._add_field(video_tools, "Component", self.video_combo)
        video_tools.addStretch()
        self.interactive_movies = QCheckBox("Interactive 3D")
        self.interactive_movies.setToolTip(
            "Rotate both views together and export the selected camera. "
            "Clear to play or export the saved six-view MP4."
        )
        self.interactive_movies.setChecked(True)
        self.interactive_movies.hide()
        self.interactive_movies.toggled.connect(self._select_video)
        video_tools.addWidget(self.interactive_movies)
        video_layout.addLayout(video_tools)
        self.video_notice = self._notice(video_layout)
        self.axis_movie = AxisMovieView()
        self.axis_movie.hide()
        video_layout.addWidget(self.axis_movie, 1)
        self.axis_movie.failed.connect(self._movie_view_failed)
        self.axis_movie.state_changed.connect(self._movie_state_changed)
        self.video = MoviePreview()
        self.video.setMinimumHeight(220)
        video_layout.addWidget(self.video, 1)
        self.video_comparison = VideoComparison()
        video_layout.addWidget(self.video_comparison, 1)
        self.video_comparison.hide()
        self.video_comparison.failed.connect(self._video_failed)
        # PCA movies have no audio track. Avoid initializing a device just to mute it.
        self.player = QMediaPlayer(self)
        self.player.setLoops(QMediaPlayer.Loops.Infinite)
        self.video_sink = QVideoSink(self)
        self.player.setVideoSink(self.video_sink)
        self.video_sink.videoFrameChanged.connect(self.video.set_frame)
        controls = QHBoxLayout()
        self.play = QPushButton("Play")
        self.player.playbackStateChanged.connect(self._playback_changed)
        self.video_comparison.playback_changed.connect(self._playback_changed)
        self.play.clicked.connect(self._play_pause)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.sliderMoved.connect(self._seek_video)
        self.slider.actionTriggered.connect(self._slider_action)
        self.axis_movie.position_changed.connect(self.slider.setValue)
        self.player.positionChanged.connect(
            lambda value: self.slider.setValue(value) if not self.video.isHidden() else None
        )
        self.player.durationChanged.connect(
            lambda value: self.slider.setRange(0, value) if not self.video.isHidden() else None
        )
        self.video_comparison.position_changed.connect(
            lambda value: self.slider.setValue(value)
            if not self.video_comparison.isHidden() else None
        )
        self.video_comparison.duration_changed.connect(
            lambda value: self.slider.setRange(0, value)
            if not self.video_comparison.isHidden() else None
        )
        self.player.errorOccurred.connect(
            lambda _error, text: self._video_failed(text)
        )
        controls.addWidget(self.play)
        controls.addWidget(self.slider, 1)
        video_layout.addLayout(controls)
        self.tabs.addTab(video_page, "Movies")
        self.tabs.currentChanged.connect(lambda index: self.player.pause() if index != 3 else None)
        self.tabs.currentChanged.connect(
            lambda index: self.video_comparison.pause() if index != 3 else None
        )
        self.morphospace = Morphospace3D()
        self.morphospace.canvas.setMinimumSize(220, 220)
        self.morphospace.ready_changed.connect(self._update_export_state)
        self.morphospace.canvas.specimen_clicked.connect(self._open_specimen_row)
        self.tabs.addTab(self.morphospace, "3D scores")
        for canvas in (self.axis_shapes, self.map_pair, self.axis_movie):
            self.show_mesh_edges.toggled.connect(canvas.set_mesh_edges)
        self.tabs.currentChanged.connect(self._tab_changed)
        layout.addLayout(actions)
        self._show_map_pair()
        self._tab_changed(0)

    @staticmethod
    def _notice(layout):
        notice = QLabel()
        notice.setWordWrap(True)
        notice.setTextFormat(Qt.TextFormat.PlainText)
        notice.hide()
        layout.insertWidget(1, notice)
        return notice

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._map_tools.setDirection(
            QBoxLayout.Direction.TopToBottom if self.width() < 720
            else QBoxLayout.Direction.LeftToRight
        )

    def _tab_changed(self, index):
        descriptions = (
            "Click a specimen to compare its original and reconstructed mesh.",
            "Compare the mean shape with the two endpoints of a component.",
            "Surface displacement from the mean, in model coordinate units.",
            "Follow one component from −2 SD through the mean to +2 SD. "
            "Drag to rotate both views. Clear Interactive 3D for the saved six views.",
            "Drag to rotate PC1–PC3. Click a specimen to compare its fit.",
        )
        self.view_description.setText(
            "Click a specimen on PC1 to compare its original and reconstructed mesh."
            if index == 0 and self._axis_count() == 1
            else descriptions[index] if 0 <= index < 5 else ""
        )
        self.mesh_size.setVisible(index == 0)
        self.mesh_size_label.setVisible(index == 0)
        labels = ("Export plot", "Export shapes", "Export map", "Export movie",
                  "Export 3D view")
        if 0 <= index < len(labels):
            self.export_current.setText(labels[index])
        if index == 2:
            self._show_map_pair()
        if index == 3 and not self.axis_movie.isHidden():
            self._load_axis_movie()
        else:
            self.axis_movie.pause()
        self._update_export_state()

    def _axis_count(self):
        return min((len(item["scores"]) for item in self._items), default=0)

    def _available_views(self):
        axes = self._axis_count()
        self.tabs.setTabText(0, "PC1 scores" if axes == 1 else "2D scores")
        self.plot_combo.blockSignals(True)
        first = None
        for index in range(self.plot_combo.count()):
            pair = self.plot_combo.itemData(index)
            available = axes >= 2 if pair == "all" else all(
                axis < axes for axis in pair if axis is not None)
            self.plot_combo.model().item(index).setEnabled(available)
            if available and first is None:
                first = index
        current = self.plot_combo.model().item(self.plot_combo.currentIndex())
        if first is not None and not current.isEnabled():
            self.plot_combo.setCurrentIndex(first)
        self.plot_combo.blockSignals(False)
        present = (True, self.sd_combo.count() > 0, self.heat_combo.count() > 0,
                   self.video_combo.count() > 0,
                   axes >= 3 and "morphospace-3d.npz" in self._records)
        for index, available in enumerate(present):
            if not available and self.tabs.currentIndex() == index:
                self.tabs.setCurrentIndex(0)
            self.tabs.setTabEnabled(index, available)
            self.tabs.setTabToolTip(index, "" if available else (
                "Requires three saved PC coordinates and prepared 3D display geometry."
                if index == 4 else "This result has no prepared media for this view."
            ))
        self._tab_changed(self.tabs.currentIndex())

    def _update_export_state(self, *_args):
        index = self.tabs.currentIndex()
        interactive = {1: self.axis_shapes, 2: self.map_pair, 3: self.axis_movie}
        self.show_mesh_edges.setVisible(index in interactive and not interactive[index].isHidden())
        enabled = (self.directory is not None and not self._view_preparing
                   and self._export_future is None)
        self.export.setEnabled(enabled and self._zip_record is not None)
        ready = False
        if enabled:
            if index == 0:
                ready = bool(self._items and self.plot_view.scene().items())
            elif index in (1, 2):
                view = self.sd_view if index == 1 else self.heat_view
                native_view = self.axis_shapes if index == 1 else self.map_pair
                ready = (native_view.ready if not native_view.isHidden()
                         else bool(view.scene().items()))
            elif index == 3:
                ready = (self.video_combo.currentData() is not None if self.axis_movie.isHidden()
                         else self.axis_movie.ready)
            elif index == 4:
                ready = self.morphospace.canvas.data is not None
        self.export_current.setEnabled(ready)
        self.export_current.setToolTip(
            "Save the selected view." if ready else "Wait for a saved view to finish loading."
        )

    @staticmethod
    def _add_field(row, title, combo):
        label = QLabel(title)
        label.setBuddy(combo)
        label.setObjectName("detailKey")
        combo.setAccessibleName(title)
        row.addWidget(label)
        row.addWidget(combo)

    def _picture_tab(self, title, field, kind=None):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        tools = QHBoxLayout()
        tools.setSpacing(9)
        combo, view = QComboBox(), MediaView(kind=kind)
        if field:
            self._add_field(tools, field, combo)
        else:
            tools.addWidget(combo)
        layout.addLayout(tools)
        layout.addWidget(view, 1)
        self.tabs.addTab(page, title)
        return combo, view, tools

    def set_busy(self, text):
        self.retry.hide()
        self.cancel.show()
        self.status.setText(text)

    def clear(self):
        self.cancel.hide()
        self.axis_movie.clear()
        self.axis_movie.hide()
        self.player.stop()
        self.player.setSource(QUrl())
        self.video_comparison.clear()
        self.directory = None
        self.video.clear()
        self.slider.setRange(0, 0)
        self.play.setText("Play")
        self.base_directory = None
        self._source_run = None
        self.pca_view = None
        self._zip_record = None
        self._items = []
        self._specimen_labels = []
        self._thumbnails.clear()
        self.mesh_views.clear()
        self.export.setEnabled(False)
        self.export_current.setEnabled(False)
        self._records = {}
        self._axis_source = None
        self._map_sources = ()
        self._saved_map_pair = False
        self.map_notice.hide()
        self.shape_notice.hide()
        self.video_notice.hide()
        self.map_pair.clear()
        self.map_pair.hide()
        self.map_pc.clear()
        self.all_heatmaps_button.setEnabled(False)
        self.axis_shapes.clear()
        self.axis_shapes.hide()
        self.sd_view.show()
        self.heat_scale.clear()
        self.morphospace.clear()
        for combo, view in ((self.sd_combo, self.sd_view), (self.heat_combo, self.heat_view)):
            combo.clear()
            view.clear_images()
        self.plot_view.scene().clear()
        self.hover_label.clear()
        self.video_combo.clear()
        self.status.setText("Open a reviewed atlas result to view its PCA media.")
        self._available_views()

    def load(self, directory: Path):
        # The background preparation worker has verified the complete inventory.
        # Switching pages never repeats mesh parsing, native Shooting or rendering.
        if self.base_directory == directory:
            return
        self.clear()
        self.base_directory = directory
        self._use_media(directory)
        if self.tabs.isTabEnabled(1):
            self.tabs.setCurrentIndex(1)
        self.mesh_views.load(
            directory, [item["scores"][:3] for item in self._items], self._full_images
        )

    def _use_media(self, directory):
        # Called only after every medium in the derivative has verified successfully.
        selections = [
            combo.currentText() for combo in (self.sd_combo, self.heat_combo, self.video_combo)
        ]
        selected_pc = self.map_pc.currentData()
        self.player.stop()
        self.player.setSource(QUrl())
        self.video_comparison.clear()
        for combo in (self.sd_combo, self.heat_combo, self.video_combo):
            combo.blockSignals(True)
            combo.clear()
        self._thumbnails.clear()
        self.directory = directory
        gallery = directory / "PCA-Gallery"
        metadata = json.loads((directory / "media.json").read_text(encoding="utf-8"))
        self._records = {r["path"]: r for r in metadata["files"]}
        # Only interactive geometry needs the original native samples. Keep all
        # plates, movies and gallery exports bound to the selected presentation.
        self._axis_source, rotation = project_axis_source(
            self.base_directory, directory, metadata, self._records
        ) or (None, None)
        self.axis_shapes.set_project_rotation(rotation)
        self.map_pair.set_project_rotation(rotation)
        self.axis_movie.set_project_rotation(rotation)
        self._source_run = Path(metadata["source_run"])
        self._map_sources = tuple(metadata.get("sources", ()))
        self._specimen_labels = metadata.get("specimen_labels", [])
        self._update_heatmap_scale(directory)
        self._zip_record = next(
            (r for r in metadata["files"] if r["path"] == "PCA-Gallery.zip"), None
        )
        if self._zip_record is None:
            raise ValueError("Verified sharing archive is not inventoried")
        self._items = json.loads((gallery / "mesh-pca.json").read_text())
        full_images = []
        for item in self._items:
            image = QImage()
            import base64

            image.loadFromData(base64.b64decode(item["image"].split(",", 1)[1]))
            if image.isNull():
                raise ValueError("Mesh PCA thumbnail could not be decoded")
            image = mesh_thumbnail(image)
            full_images.append(image)
            self._thumbnails[item["id"]] = QPixmap.fromImage(image)
        self._full_images = full_images
        for path in sorted((gallery / "figures").glob("*.png")):
            if path.stem.endswith("-SD"):
                self.sd_combo.addItem(path.stem.removesuffix("-SD"), path)
            elif "displacement" in path.stem:
                match = re.fullmatch(r"(PC\d+)-(minus|plus)-(normal-)?displacement", path.stem)
                label = path.stem.replace("-", " ")
                if match:
                    pc, side, normal = match.groups()
                    endpoint = "−2 SD" if side == "minus" else "+2 SD"
                    kind = "Signed normal" if normal else "Displacement"
                    label = f"{pc} · {endpoint} · {kind}"
                self.heat_combo.addItem(label, path)
        for path in sorted((gallery / "videos").glob("*.mp4")):
            self.video_combo.addItem(path.stem.removesuffix("-six-views"), path)
        self.map_pc.blockSignals(True)
        self.map_pc.clear()
        for i in range(self.sd_combo.count()):
            label = self.sd_combo.itemText(i)
            self.map_pc.addItem(label, int(label.removeprefix("PC")))
        if selected_pc is not None and (index := self.map_pc.findData(selected_pc)) >= 0:
            self.map_pc.setCurrentIndex(index)
        self.map_pc.blockSignals(False)
        for combo, selection in zip(
            (self.sd_combo, self.heat_combo, self.video_combo), selections, strict=True
        ):
            if combo.count() > 1:
                combo.addItem("All maps" if combo is self.heat_combo else "All components", "all")
            previous = combo.findText(selection)
            if previous >= 0:
                combo.setCurrentIndex(previous)
            combo.blockSignals(False)
        self._show_pc_shapes()
        self._saved_map_pair = False
        self.map_notice.hide()
        self._show_image(self.heat_combo, self.heat_view)
        self.all_heatmaps_button.setEnabled(self.heat_combo.findData("all") >= 0)
        self._select_video()
        self._available_views()
        self._show_plot()
        display_record = self._records.get("morphospace-3d.npz")
        self.morphospace.canvas.method_label = str(metadata["pca_method"])
        if display_record is not None and self._axis_count() >= 3:
            self.morphospace.load(
                directory / "morphospace-3d.npz",
                self._specimen_labels,
                expected=display_record,
                scores=[item["scores"][:3] for item in self._items],
                images=full_images,
            )
        else:
            self.morphospace.status.setText("Prepare media again to add a verified 3D view.")
        self.status.setText(f"{len(self._items)} specimens · {self._axis_count()} PCs")
        self._update_export_state()
        self.view_applied.emit(directory)
        view_label = metadata.get("mesh_view", {}).get("name", "Original mesh view")
        self.mesh_images_applied.emit(
            self._specimen_labels, full_images, view_label, self._source_run
        )

    def _view_busy(self, busy):
        self._view_preparing = busy
        self._update_export_state()

    def _mesh_images_changed(self, images):
        if len(images) != len(self._items):
            raise ValueError("Mesh views do not match the saved score rows")
        self._thumbnails = {
            item["id"]: QPixmap.fromImage(image)
            for item, image in zip(self._items, images, strict=True)
        }
        self.morphospace.set_images(images)
        self.morphospace.canvas.mesh_view_label = self.mesh_views.label
        self._show_plot()
        self.mesh_images_applied.emit(
            self._specimen_labels, images, self.mesh_views.label, self._source_run
        )

    def _score_columns(self):
        return min(3, max(1, self.plot_view.width() // 510))

    def _reflow_plot(self):
        if self.plot_combo.currentData() == "all" and self._score_columns() != self._plot_columns:
            self._show_plot()

    def _plot_pairs(self):
        selection = self.plot_combo.currentData()
        pairs = ([(0, 1), (0, 2), (1, 2)] if selection == "all" else [selection])
        axes = self._axis_count()
        return [pair for pair in pairs if pair is not None and all(
            axis < axes for axis in pair if axis is not None)]

    def _show_plot(self):
        scene = self.plot_view.scene()
        scene.clear()
        if not self._items:
            self._update_export_state()
            return
        pairs = self._plot_pairs()
        self.hover_label.clear()
        self.hover_label.setToolTip("")
        self._plot_columns = self._score_columns()
        columns = max(1, min(self._plot_columns, len(pairs)))
        for panel, pair in enumerate(pairs):
            self._draw_plot(scene, pair, panel, columns)
        self.plot_view.apply_palette()
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-48, -42, 60, 54))
        self.plot_view.auto_fit = True
        self.plot_view.fit_width = len(pairs) > columns
        self.plot_view.fit_content()
        self._update_export_state()

    def _draw_plot(self, scene, pair, panel, columns):
        x, y = pair
        if any(len(item["scores"]) <= max(axis for axis in pair if axis is not None)
               for item in self._items):
            return
        values = [(item["scores"][x], item["scores"][y] if y is not None else 0.)
                  for item in self._items]
        low = [min(p[k] for p in values) for k in (0, 1)]
        high = [max(p[k] for p in values) for k in (0, 1)]
        spans = [b-a if b > a else max(abs(a)*.01, 1.) for a, b in zip(low, high, strict=True)]
        # Pad the axis extent rather than moving any specimen away from its score.
        # Fixed-pixel mesh glyphs otherwise cover the outer tick labels and title.
        glyph_size = max(20, self.mesh_size.value() // columns)
        padding = .3 * glyph_size / 90
        low = [a-span*padding for a, span in zip(low, spans, strict=True)]
        high = [b+span*padding for b, span in zip(high, spans, strict=True)]
        ranges = [b-a for a, b in zip(low, high, strict=True)]
        row, col = divmod(panel, columns)
        left, top = col * 1280, row * 960
        offset_x = left - low[0] / ranges[0] * 1000
        offset_y = top + high[1] / ranges[1] * 700
        pen = QPen(canvas_palette(self.plot_view).mid().color())
        for j in range(6):
            scene.addLine(left + j * 200, top, left + j * 200, top + 700, pen)
            if y is not None:
                scene.addLine(left, top + j * 140, left + 1000, top + j * 140, pen)
            a = low[0] + ranges[0] * j / 5
            b = high[1] - ranges[1] * j / 5
            tx = scene.addSimpleText(f"{a:.3g}")
            tx.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            tx.setPos(left + j * 200 - 15, top + 725)
            if y is not None:
                ty = scene.addSimpleText(f"{b:.3g}")
                ty.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                ty.setPos(left - 130, top + j * 140 - 10)
        if y is None:
            scene.addLine(left, top+350, left+1000, top+350, pen)
        title = scene.addSimpleText(
            f"PC{x + 1} / PC{y + 1}" if y is not None else f"PC{x + 1} · one saved axis"
        )
        title.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        title.setPos(left + 440, top - 72)
        for item, (a, b) in zip(self._items, values, strict=True):
            pixmap = self._thumbnails[item["id"]].scaled(
                glyph_size,
                glyph_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            glyph = scene.addPixmap(pixmap)
            glyph.setOffset(-pixmap.width() / 2, -pixmap.height() / 2)
            glyph.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            glyph.setPos(
                offset_x + a / max(ranges[0], 1e-12) * 1000,
                offset_y - b / max(ranges[1], 1e-12) * 700,
            )
            label = (
                self._specimen_labels[item["id"] - 1]
                if len(self._specimen_labels) >= item["id"]
                else f"Mesh {item['id']}"
            )
            glyph.setToolTip(f"{label} · PC{x + 1}: {a:.6g}" + (
                f" · PC{y + 1}: {b:.6g}" if y is not None else ""))
            glyph.setData(0, glyph.toolTip())
            glyph.setData(1, item["id"])

    def _export_plot(self):
        pairs = self._plot_pairs()
        if not self._items or not pairs:
            raise ValueError("No plot is available for the selected components")
        # A compact window may stack the score panels. Keep a single row in the
        # export and identify the mesh orientation once for the complete figure.
        scene = QGraphicsScene()
        palette = canvas_palette(self.plot_view)
        for panel, pair in enumerate(pairs):
            self._draw_plot(scene, pair, panel, len(pairs))
        scene.addSimpleText(self.mesh_views.label).setPos(-130, -142)
        for item in scene.items():
            if isinstance(item, QGraphicsSimpleTextItem):
                item.setBrush(palette.text())
        bounds = scene.itemsBoundingRect().adjusted(-40, -30, 60, 50)
        width = 2400 if len(pairs) == 1 else 3600
        height = round(width * bounds.height() / bounds.width())
        image = QImage(width, height, QImage.Format.Format_RGB32)
        image.fill(palette.base().color())
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            scene.render(painter, QRectF(0, 0, width, height), bounds)
        return image

    def _open_specimen_row(self, row: int) -> None:
        if 0 <= row < len(self._items):
            self._open_specimen(self._items[row]["id"])

    def _open_specimen(self, specimen_id: int) -> None:
        if self._source_run is not None and 1 <= specimen_id <= len(self._specimen_labels):
            self.specimen_comparison_requested.emit(
                self._specimen_labels[specimen_id - 1], self._source_run,
            )

    def _update_heatmap_scale(self, directory: Path) -> None:
        fallback = "Maps show displacement from the mean in model units."
        self.pca_view = None
        if "rendering.json" not in self._records:
            self.heat_scale.setText(fallback)
            return
        try:
            render = json.loads((directory / "rendering.json").read_text(encoding="utf-8"))
            views = render.get("views", [])
            self.pca_view = views[0] if views else None
            low, high = (float(value) for value in render["displacement_range"])
            negative, positive = (float(value) for value in render["normal_component_range"])
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            self.heat_scale.setText(fallback)
            return
        self.heat_scale.setText(
            f"Shared scales across this atlas · Distance {low:.4g} to {high:.4g} · "
            f"Signed normal {negative:.4g} to {positive:.4g} (model units)"
        )

    def _show_pc_shapes(self):
        self.shape_notice.hide()
        entries = []
        for index in range(self.sd_combo.count()):
            path = self.sd_combo.itemData(index)
            if isinstance(path, Path):
                component = path.stem.partition("-")[0]
                entries.append((index, path, component))
        observed_ready = bool(entries) and all(
            f"PCA-Gallery/figures/{pc}-observed.png" in self._records
            for _, _, pc in entries
        )
        self.sd_range_combo.setEnabled(observed_ready)
        self.sd_range_combo.setToolTip(
            "Select the model shape scores to display."
            if observed_ready else "Open the reviewed result to prepare observed-limit shapes."
        )
        if observed_ready:
            suffix = self.sd_range_combo.currentData()
            for index, path, pc in entries:
                self.sd_combo.setItemData(index, path.with_name(f"{pc}-{suffix}.png"))
        self._show_image(self.sd_combo, self.sd_view)
        path = self.sd_combo.currentData()
        directory, records = self._axis_source or (self.directory, self._records)
        available = (isinstance(path, Path)
                     and "native-display-samples/samples.json" in records)
        self.interactive_shapes.setVisible(available)
        interactive = available and self.interactive_shapes.isChecked()
        self.axis_shapes.setVisible(interactive)
        self.sd_view.setVisible(not interactive)
        if interactive:
            pc = int(path.stem.split("-", 1)[0].removeprefix("PC"))
            self.axis_shapes.load(
                directory, records, pc, path.stem.endswith("-observed")
            )
        else:
            self.axis_shapes.clear()
        self._update_export_state()

    def _shape_view_failed(self, message):
        self.interactive_shapes.setChecked(False)
        self.shape_notice.setText("Showing saved shapes. Interactive rotation is unavailable.")
        self.shape_notice.setToolTip(message)
        self.shape_notice.show()

    def _show_all_heatmaps(self):
        index = self.heat_combo.findData("all")
        if index >= 0:
            self.interactive_maps.setChecked(False)
            self.heat_combo.setCurrentIndex(index)

    def _show_map_pair(self):
        directory, inventory = self._axis_source or (self.directory, self._records)
        names = {Path(source["path"]).name for source in self._map_sources}
        pc = self.map_pc.currentData()
        records = {
            "native-display-samples/samples.json", "rendering.json", "proxy-source-vertex-ids.npy"
        }
        available = (
            pc is not None
            and records <= inventory.keys()
            and {"mean-momenta.vtk", f"pc-{pc:04d}-plus.vtk", f"pc-{pc:04d}-minus.vtk"} <= names
        )
        self.interactive_maps.setVisible(available)
        active = available and self.interactive_maps.isChecked()
        self.map_notice.hide()
        self.map_options.setVisible(active)
        self.heat_combo.setVisible(not active)
        self.heat_view.setVisible(not active)
        self.map_pair.setVisible(active)
        if self._saved_map_pair and not active:
            self._saved_map_pair = False
            self._show_image(self.heat_combo, self.heat_view)
        if active and self.tabs.currentIndex() == 2:
            self._saved_map_pair = False
            self.map_pair.load_map(directory, inventory, self._source_run,
                                   self._map_sources, pc, self.map_type.currentData())
        else:
            self.map_pair.clear()
        self._update_export_state()

    def _map_view_failed(self, message):
        # A previous atlas may have valid gallery files but no one-to-one
        # correspondence for interactive coloring. Preserve the requested PC,
        # map type and both signs. Never infer a new vertex mapping.
        pc = self.map_pc.currentData()
        kind = "normal-displacement" if self.map_type.currentData() else "displacement"
        paths = {path.stem: (self.heat_combo.itemText(i), path)
                 for i in range(self.heat_combo.count())
                 if isinstance(path := self.heat_combo.itemData(i), Path)}
        entries = [paths[key] for side in ("minus", "plus")
                   if (key := f"PC{pc}-{side}-{kind}") in paths]
        if len(entries) == 2:
            self._saved_map_pair = True
            self.map_pair.hide()
            self.heat_view.show()
            self.heat_view.show_images(entries, records=self._records)
            self.map_notice.setText("Showing both saved maps. Interactive rotation is unavailable.")
        else:
            self.interactive_maps.setChecked(False)
            self.map_notice.setText("Interactive comparison unavailable. Choose a saved map.")
        self.map_notice.setToolTip(message)
        self.map_notice.show()
        self._update_export_state()

    def _show_image(self, combo, view):
        if combo.currentData() == "all":
            entries = [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())
                       if combo.itemData(i) not in (None, "all")]
            if combo is self.heat_combo:
                entries.sort(key=lambda entry: (entry[1].stem.split("-", 1)[-1], entry[1].stem))
            view.show_images(entries, records=self._records)
        elif combo.currentData() is not None:
            view.show_images([(combo.currentText(), combo.currentData())], records=self._records)
        else:
            view.clear_images()
        self._update_export_state()

    def _video_failed(self, message):
        if not self.axis_movie.isHidden():
            return
        self.video_notice.setText(f"Video unavailable · {message}")
        self.video_notice.show()

    def _movie_view_failed(self, message):
        self.interactive_movies.setChecked(False)
        self.video_notice.setToolTip(message)
        self.video_notice.setText("Interactive animation unavailable. Showing the saved six views.")
        self.video_notice.show()

    def _movie_state_changed(self):
        if not self.axis_movie.isHidden():
            self.play.setEnabled(self.axis_movie.ready)
            self.slider.setEnabled(self.axis_movie.ready)
            self._playback_changed()
            self._update_export_state()

    def _load_axis_movie(self):
        directory, records = self._axis_source or (self.directory, self._records)
        pc = int(self.video_combo.currentText().removeprefix("PC"))
        self.axis_movie.load(directory, records, self._source_run, self._map_sources, pc)
        self._movie_state_changed()

    def _select_video(self):
        self.video_notice.hide()
        self.video_notice.setToolTip("")
        self.player.stop()
        self.video.clear()
        path = self.video_combo.currentData()
        self.axis_movie.clear()
        _, records = self._axis_source or (self.directory, self._records)
        available = (
            isinstance(path, Path)
            and bool(re.fullmatch(r"PC[1-9]\d*", self.video_combo.currentText()))
            and "native-display-samples/samples.json" in records
            and "proxy-source-vertex-ids.npy" in records and "rendering.json" in records
        )
        self.interactive_movies.setVisible(available)
        active = available and self.interactive_movies.isChecked()
        self.axis_movie.setVisible(active)
        self.play.setEnabled(path is not None and not active)
        self.slider.setEnabled(path is not None and not active)
        all_videos = path == "all"
        self.video.setVisible(not all_videos and not active)
        self.video_comparison.setVisible(all_videos)
        self.slider.setRange(0, len(SCORES) - 1 if active else 0)
        self.slider.setValue(0)
        if active:
            self.player.setSource(QUrl())
            self.video_comparison.clear()
            if self.tabs.currentIndex() == 3:
                self._load_axis_movie()
            self._update_export_state()
            return
        if all_videos:
            self.player.setSource(QUrl())
            self.video_comparison.load(
                [
                    (self.video_combo.itemText(i), self.video_combo.itemData(i))
                    for i in range(self.video_combo.count() - 1)
                ]
            )
            self._update_export_state()
            return
        # A paused comparison still holds the old files open on Windows.
        self.video_comparison.clear()
        self.player.setSource(QUrl.fromLocalFile(str(path)) if path else QUrl())
        if path:
            self.player.pause()
        self._update_export_state()

    def _slider_action(self, action):
        if not self.axis_movie.isHidden() and action != QSlider.SliderAction.SliderMove.value:
            self.axis_movie.seek(self.slider.sliderPosition())

    def _seek_video(self, position):
        if not self.axis_movie.isHidden():
            self.axis_movie.seek(position)
        elif self.video_combo.currentData() == "all":
            self.video_comparison.seek(position)
        else:
            self.player.setPosition(position)

    def hideEvent(self, event):  # noqa: N802
        self.player.pause()
        self.video_comparison.pause()
        super().hideEvent(event)

    def _play_pause(self):
        if not self.axis_movie.isHidden():
            self.axis_movie.toggle()
            return
        if self.video_combo.currentData() == "all":
            self.video_comparison.toggle()
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _playback_changed(self):
        if not self.axis_movie.isHidden():
            self.play.setText("Pause" if self.axis_movie.playing else "Play")
            return
        players = self.video_comparison.players
        player = players[0] if players and self.video_combo.currentData() == "all" else self.player
        playing = player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.play.setText("Pause" if playing else "Play")

    def _export(self):
        if self.directory is None or self._view_preparing:
            return
        source = self.directory / "PCA-Gallery.zip"
        destination, _ = QFileDialog.getSaveFileName(
            self, "Export PCA gallery", "PCA-Gallery.zip", "ZIP (*.zip)"
        )
        if not destination:
            return
        target = Path(destination)
        explicit_suffix = bool(target.suffix)
        if not explicit_suffix:
            target = target.with_suffix(".zip")
        if self.mesh_views.selected is not None and not self.mesh_views.all_media:
            self._start_export(
                target,
                source=source,
                expected=self._zip_record,
                replace_existing=explicit_suffix,
                mesh_view={
                    "items": self._items,
                    "images": list(self.mesh_views.images),
                    "rotation": self.mesh_views.rotation.copy(),
                    "name": self.mesh_views.label,
                },
            )
        else:
            self._start_export(
                target, source=source, expected=self._zip_record, replace_existing=explicit_suffix
            )

    def _export_current(self):
        if self.directory is None or self._export_future is not None or self._view_preparing:
            return
        index = self.tabs.currentIndex()
        source = None
        image = None
        filters = "PNG (*.png);;JPEG (*.jpg *.jpeg)"
        name = "morphospace.png"
        try:
            if index == 3:
                if not self.axis_movie.isHidden():
                    self.axis_movie.pause()
                    options = self.axis_movie.export_options()
                    destination, _ = QFileDialog.getSaveFileName(
                        self, "Export animation", f"PC{options['movie'].pc}-mesh.mp4", "MP4 (*.mp4)"
                    )
                    if destination:
                        target = Path(destination)
                        self._start_export(
                            target if target.suffix else target.with_suffix(".mp4"),
                            animation=options, replace_existing=bool(target.suffix),
                        )
                    return
                source = self.video_combo.currentData()
                if source == "all":
                    return self._export_video_comparison()
                filters, name = "MP4 (*.mp4)", source.name if source else "movie.mp4"
            elif index == 4:
                image = self.morphospace.canvas.snapshot()
            elif index == 1 and not self.axis_shapes.isHidden():
                if not self.axis_shapes.ready:
                    return
                image = self.axis_shapes.grab().toImage()
                name = f"{self.sd_combo.currentText()}-shapes.png"
            elif index == 2 and not self.map_pair.isHidden():
                if not self.map_pair.ready:
                    return
                name = f"{self.map_pc.currentText()}-{self.map_type.currentText()}.png"
                image = self.map_pair.grab().toImage()
            elif index == 0:
                image = self._export_plot()
            else:
                combo = self.sd_combo if index == 1 else self.heat_combo
                source = combo.currentData()
                if source == "all" or (index == 2 and self._saved_map_pair):
                    view = self.sd_view if index == 1 else self.heat_view
                    image = view.export_plates()
                    name = "PC-shapes.png" if index == 1 else "displacement-maps.png"
                    source = None
                if source:
                    name = source.name
                    filters += ";;PDF (*.pdf)"
            if image is None and source is None:
                raise ValueError("No saved medium is selected")
            destination, selected = QFileDialog.getSaveFileName(
                self, "Export current medium", name, filters
            )
            if not destination:
                return
            target = Path(destination)
            if not target.suffix:
                target = target.with_suffix(
                    ".mp4"
                    if index == 3
                    else ".jpg"
                    if selected.startswith("JPEG")
                    else ".pdf"
                    if selected.startswith("PDF")
                    else ".png"
                )
            if source is not None and index != 3:
                if target.suffix.lower() == ".pdf":
                    source = source.with_suffix(".pdf")
            expected = (
                self._records.get(source.relative_to(self.directory).as_posix()) if source else None
            )
            if source is not None and expected is None:
                raise ValueError("The selected saved medium is not in the verified inventory")
            self._start_export(
                target, source=source, image=image, expected=expected,
                replace_existing=bool(Path(destination).suffix),
            )
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Export failed", str(error))

    def _start_export(self, target, **kwargs):
        if self._export_future is not None:
            return
        self.export.setEnabled(False)
        self.export_current.setEnabled(False)
        self.status.setText("Exporting…")
        self._export_source = self.directory
        protected = tuple(
            p for p in (self.base_directory, self.directory, self._source_run) if p is not None
        )
        selected_view = kwargs.pop("mesh_view", None)
        animation = kwargs.pop("animation", None)
        comparison = kwargs.pop("comparison", None)
        if animation is not None:
            from diffeoforge.desktop.axis_movie_export import export_axis_movie

            self._export_future = _EXPORTS.submit(
                export_axis_movie, target, protected=protected, **animation, **kwargs
            )
        elif comparison is not None:
            from diffeoforge.desktop.video_export import export_video_comparison

            self._export_future = _EXPORTS.submit(
                export_video_comparison,
                target,
                comparison,
                protected=protected,
                **kwargs,
            )
        elif selected_view is not None:
            from diffeoforge.desktop.mesh_view_export import export_oriented_gallery

            self._export_future = _EXPORTS.submit(
                export_oriented_gallery,
                target,
                protected=protected,
                **kwargs,
                **selected_view,
            )
        else:
            self._export_future = _EXPORTS.submit(
                export_media, target, protected=protected, **kwargs
            )
        self._export_timer.start()

    def _export_video_comparison(self):
        destination, _ = QFileDialog.getSaveFileName(
            self, "Export all videos", "PCs-side-by-side.mp4", "MP4 (*.mp4)"
        )
        if destination:
            target = Path(destination)
            if not target.suffix:
                target = target.with_suffix(".mp4")
            entries = []
            for i in range(self.video_combo.count() - 1):
                path = self.video_combo.itemData(i)
                entries.append((path, self._records[path.relative_to(self.directory).as_posix()]))
            self._start_export(
                target, comparison=entries, replace_existing=bool(Path(destination).suffix)
            )

    def _export_finished(self):
        if self._export_future is None or not self._export_future.done():
            return
        self._export_timer.stop()
        future, self._export_future = self._export_future, None
        try:
            target = future.result()
            notify(self, "Media export finished", "The exported file is ready.")
            if self.directory == self._export_source:
                self.status.setText(f"Exported: {target.name}")
        except (OSError, ValueError) as error:
            notify(self, "Media export needs attention", "Open the export for details.",
                   warning=True)
            QMessageBox.warning(self, "Export failed", str(error))
            if self.directory == self._export_source:
                self.status.setText(
                    "Export failed. Choose another destination or prepare media again."
                )
        self._view_busy(self._view_preparing)
