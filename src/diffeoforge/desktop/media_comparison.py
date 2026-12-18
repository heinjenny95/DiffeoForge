"""Side-by-side media without recomputing analysis or blocking the GUI."""

from PySide6.QtCore import QRect, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtMultimedia import QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtWidgets import QGridLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from diffeoforge.desktop.appearance import canvas_palette
from diffeoforge.desktop.media_preview import themed_plate


class MoviePreview(QWidget):
    """Keep the original frame for theme switches and resizing while paused."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._source = QImage()

    def clear(self):
        self._source = QImage()
        self.update()

    @Slot(QVideoFrame)
    def set_frame(self, frame):
        if frame.isValid():
            image = frame.toImage()
            if not image.isNull():
                self._source = image
                self.update()

    def paintEvent(self, event):  # noqa: N802
        palette = canvas_palette(self)
        painter = QPainter(self)
        painter.fillRect(self.rect(), palette.base())
        if self._source.isNull():
            return
        image = themed_plate(self._source, palette, kind="movie")
        target = QRect()
        target.setSize(image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio))
        target.moveCenter(self.rect().center())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(target, image)


class ComparisonGrid(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setMinimumHeight(320)
        self.reset()

    def reset(self):
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        self.cells = []
        page = QWidget()
        self.grid = QGridLayout(page)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)
        self.setWidget(page)

    def add(self, title, content):
        cell = QWidget()
        cell.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        label = QLabel(title)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        layout.addWidget(content, 1)
        self.cells.append(content)
        self._arrange()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        if not self.cells:
            return
        # Keep each title adjacent to its 3:2 movie and wrap on narrower screens.
        available = self.maximumViewportSize()
        columns = min(len(self.cells), 3, max(1, available.width() // 420))
        cell_width = (available.width() - (columns - 1) * self.grid.spacing()) // columns
        height = round(cell_width * 2 / 3)
        if columns == len(self.cells):
            height = min(height, available.height() - self.fontMetrics().height() - 8)
        for index, content in enumerate(self.cells):
            cell = content.parentWidget()
            content.setFixedHeight(max(160, height))
            self.grid.removeWidget(cell)
            self.grid.addWidget(cell, *divmod(index, columns))


class VideoComparison(ComparisonGrid):
    position_changed = Signal(int)
    playback_changed = Signal()
    duration_changed = Signal(int)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.players = []
        self.clock = QTimer(self)
        self.clock.setInterval(100)
        self.clock.timeout.connect(self._sync)

    def clear(self):
        self.clock.stop()
        for player in self.players:
            player.stop()
            player.setSource(QUrl())
            player.deleteLater()
        self.players = []
        self.reset()

    def load(self, entries):
        self.clear()
        for title, path in entries:
            image = MoviePreview()
            self.add(title, image)
            player = QMediaPlayer(self)
            player.setLoops(QMediaPlayer.Loops.Infinite)
            sink = QVideoSink(player)
            player.setVideoSink(sink)

            sink.videoFrameChanged.connect(image.set_frame)
            player.errorOccurred.connect(lambda _code, text: self.failed.emit(text))
            self.players.append(player)
            if len(self.players) == 1:
                player.playbackStateChanged.connect(lambda _state: self.playback_changed.emit())
                player.positionChanged.connect(self.position_changed.emit)
                player.durationChanged.connect(self.duration_changed.emit)
            player.setSource(QUrl.fromLocalFile(str(path)))
            player.pause()  # Decode the initial frame without starting playback.

    def seek(self, position):
        for player in self.players:
            player.setPosition(position)

    def pause(self):
        self.clock.stop()
        for player in self.players:
            player.pause()

    def toggle(self):
        if not self.players:
            return
        if self.players[0].playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.pause()
        else:
            self.seek(self.players[0].position())
            for player in self.players:
                player.play()
            self.clock.start()

    def _sync(self):
        if not self.players:
            return
        position = self.players[0].position()
        for player in self.players[1:]:
            if abs(player.position() - position) > 120:
                player.setPosition(position)
