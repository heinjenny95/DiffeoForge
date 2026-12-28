"""Interactive views of the sealed score table for the selected atlas."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.analysis.pca_artifacts import legacy_pca_csv, pca_csv_label
from diffeoforge.desktop.appearance import canvas_palette, readable_accent
from diffeoforge.desktop.media_export import export_media
from diffeoforge.desktop.result_review import ModernResultReviewError, verify_result_artifact


class ScorePlot(QWidget):
    selected = Signal(int)

    def __init__(self, scree=False):
        super().__init__()
        self.scree = scree
        self.setMinimumHeight(285)
        self.setMouseTracking(True)
        self.setAccessibleName("Explained variance" if scree else "Specimen scores")
        self.labels = []
        self.rows = []
        self.ratios = []
        self.axes = (0, 0)
        self.active = -1
        self._points = []

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = canvas_palette(self)
        painter.fillRect(self.rect(), palette.base())
        painter.setPen(palette.text().color())
        self._points = []
        if not self.rows:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No PCA scores loaded")
            return
        frame = QRectF(76, 24, max(1, self.width() - 112), max(1, self.height() - 88))
        if self.scree:
            xs = list(range(1, len(self.ratios) + 1))
            ys = [value * 100 for value in self.ratios]
            x_min, x_max = 0.5, len(xs) + 0.5
            y_min, y_max = 0.0, max(ys, default=0.0) * 1.08 or 1.0
            x_title, y_title = "Principal component", "Explained variance (%)"
        else:
            a, b = self.axes
            xs = [row[a] for row in self.rows]
            ys = [row[b] if b != a else 0.0 for row in self.rows]
            x_title = f"PC{a + 1} ({self.ratios[a]:.1%})"
            y_title = f"PC{b + 1} ({self.ratios[b]:.1%})" if b != a else ""
            scale = (
                max((max(xs) - min(xs)) / frame.width(), (max(ys) - min(ys)) / frame.height())
                * 1.14
                or 1.0
            )
            x_mid, y_mid = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
            x_min, x_max = x_mid - scale * frame.width() / 2, x_mid + scale * frame.width() / 2
            y_min, y_max = y_mid - scale * frame.height() / 2, y_mid + scale * frame.height() / 2

        def point(x, y):
            return QPointF(
                frame.left() + frame.width() * (x - x_min) / (x_max - x_min),
                frame.bottom() - frame.height() * (y - y_min) / (y_max - y_min),
            )

        grid = palette.text().color()
        grid.setAlpha(42)
        for tick in range(5):
            frac = tick / 4
            x_value = x_min + (x_max - x_min) * frac
            y_value = y_min + (y_max - y_min) * frac
            pos = point(x_value, y_value)
            painter.setPen(grid)
            painter.drawLine(QPointF(frame.left(), pos.y()), QPointF(frame.right(), pos.y()))
            if not self.scree:
                painter.drawLine(QPointF(pos.x(), frame.top()), QPointF(pos.x(), frame.bottom()))
            painter.setPen(palette.text().color())
            if y_title:
                painter.drawText(
                    QRectF(10, pos.y() - 10, 60, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    f"{y_value:.3g}",
                )
            if not self.scree:
                painter.drawText(
                    QRectF(pos.x() - 40, frame.bottom() + 3, 80, 20),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{x_value:.3g}",
                )
        painter.drawText(
            QRectF(frame.left(), frame.bottom() + 28, frame.width(), 23),
            Qt.AlignmentFlag.AlignCenter,
            x_title,
        )
        painter.save()
        painter.translate(12, frame.center().y())
        painter.rotate(-90)
        painter.drawText(
            QRectF(-frame.height() / 2, -10, frame.height(), 20),
            Qt.AlignmentFlag.AlignCenter,
            y_title,
        )
        painter.restore()
        accent = readable_accent(
            palette.highlight().color(), palette.base().color().lightnessF() < 0.5
        )
        for index, (x, y) in enumerate(zip(xs, ys, strict=True)):
            pos = point(x, y)
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            if self.scree:
                half = frame.width() / len(xs) * 0.3
                painter.drawRect(
                    QRectF(pos.x() - half, pos.y(), half * 2, frame.bottom() - pos.y())
                )
                if len(xs) <= 16 or index in (0, len(xs) - 1):
                    painter.setPen(palette.text().color())
                    painter.drawText(
                        QRectF(pos.x() - 20, frame.bottom() + 3, 40, 20),
                        Qt.AlignmentFlag.AlignCenter,
                        str(index + 1),
                    )
            else:
                self._points.append(pos)
                if self.active == index:
                    painter.setPen(QPen(palette.text().color(), 2))
                radius = 7 if self.active == index else 5
                painter.drawEllipse(pos, radius, radius)

    def _near(self, pos):
        if not self._points:
            return -1
        index = min(
            range(len(self._points)), key=lambda i: (self._points[i] - pos).manhattanLength()
        )
        return index if (self._points[index] - pos).manhattanLength() <= 15 else -1

    def mousePressEvent(self, event):  # noqa: N802
        index = self._near(event.position())
        if event.button() == Qt.MouseButton.LeftButton and index >= 0:
            self.selected.emit(index)

    def mouseMoveEvent(self, event):  # noqa: N802
        index = self._near(event.position())
        self.setToolTip(self.labels[index] if index >= 0 else "")


class ResultsExplorer(QWidget):
    inspect_requested = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.review = None
        self.plot = ScorePlot()
        self.scree = ScorePlot(scree=True)
        self.tabs = QTabWidget()
        scores = QWidget()
        score_layout = QVBoxLayout(scores)
        axes = QHBoxLayout()
        self.x_axis, self.y_axis = QComboBox(), QComboBox()
        for title, combo in (("X axis", self.x_axis), ("Y axis", self.y_axis)):
            axes.addWidget(QLabel(title))
            axes.addWidget(combo)
            combo.currentIndexChanged.connect(self._axes_changed)
        axes.addStretch()
        score_layout.addLayout(axes)
        score_layout.addWidget(self.plot, 1)
        self.tabs.addTab(scores, "Morphospace")
        self.tabs.addTab(self.scree, "Explained variance")
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.tabs.addTab(self.table, "Scores")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel("Open a reviewed atlas to see its PCA.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addWidget(self.tabs)
        self.inspect = QPushButton("Inspect fit")
        self.inspect.setEnabled(False)
        self.inspect.clicked.connect(self._inspect)
        self.details = QWidget()
        details = QVBoxLayout(self.details)
        details.setContentsMargins(0, 0, 0, 0)
        details.addWidget(QLabel("Specimen"))
        self.specimen = QComboBox()
        self.specimen.setMinimumContentsLength(8)
        self.specimen.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        details.addWidget(self.specimen)
        self.detail_text = QLabel()
        self.detail_text.setWordWrap(True)
        details.addWidget(self.detail_text)
        details.addWidget(self.inspect)
        self.export = QPushButton("Export scores (CSV)")
        self.export.setEnabled(False)
        self.export.clicked.connect(self._export_scores)
        details.addWidget(self.export)
        self.plot.selected.connect(self.specimen.setCurrentIndex)
        self.table.currentCellChanged.connect(lambda row, *_: self.specimen.setCurrentIndex(row))
        self.specimen.currentIndexChanged.connect(self._select)

    def _axes_changed(self):
        x, y = self.x_axis.currentIndex(), self.y_axis.currentIndex()
        if x < 0 or y < 0:
            return
        if x == y and self.x_axis.count() > 1:
            other = self.x_axis if self.sender() is self.y_axis else self.y_axis
            other.setCurrentIndex((x + 1) % other.count())
            return
        self.plot.axes = x, y
        self.plot.update()
        self._select(self.specimen.currentIndex())

    def _select(self, row):
        if row < 0 or row >= len(self.plot.rows) or self.review is None:
            self.inspect.setEnabled(False)
            self.detail_text.clear()
            return
        self.plot.active = row
        self.plot.update()
        self.table.blockSignals(True)
        self.table.selectRow(row)
        self.table.blockSignals(False)
        self.detail_text.setText(
            "\n".join(
                f"PC{axis + 1}     {self.plot.rows[row][axis]:.5g}"
                for axis in dict.fromkeys(self.plot.axes)
            )
        )
        self.inspect.setEnabled(
            any(
                item.subject_name == self.specimen.currentText()
                for item in self.review.registration_qc
            )
        )

    def _inspect(self):
        if self.review and self.inspect.isEnabled():
            self.inspect_requested.emit(self.specimen.currentText(), self.review.run_directory)

    def _export_scores(self):
        review = self.review
        if review is None:
            return
        destination, _ = QFileDialog.getSaveFileName(
            self, "Export scores", "pca-scores.csv", "CSV (*.csv)"
        )
        # A background reload can replace the reviewed cohort during the modal dialog.
        if not destination or self.review is not review:
            return
        try:
            source = verify_result_artifact(review, "pca-scores")
            target = Path(destination)
            explicit_suffix = bool(target.suffix)
            if not explicit_suffix:
                target = target.with_suffix(".csv")
            artifact = review.artifact("pca-scores")
            protected = (review.run_directory, *(a.path for a in review.artifacts))
            export_media(
                target,
                source=source,
                expected={"bytes": artifact.bytes, "sha256": artifact.sha256},
                protected=protected,
                replace_existing=explicit_suffix,
            )
            self.status.setText(f"Exported {target.name}")
        except (OSError, ValueError, ModernResultReviewError) as error:
            self.status.setText(str(error))
        self.status.show()

    def set_review(self, review):
        self.review = None
        for combo in (self.x_axis, self.y_axis, self.specimen):
            combo.blockSignals(True)
            combo.clear()
        self.table.blockSignals(True)
        self.table.clear()
        self.table.setRowCount(0)
        self.table.setColumnCount(0)
        for plot in (self.plot, self.scree):
            plot.labels, plot.rows, plot.ratios = [], [], []
            plot.axes, plot.active = (0, 0), -1
            plot._points.clear()
            plot.setToolTip("")
            plot.update()
        self.detail_text.clear()
        self.export.setEnabled(False)
        self.inspect.setEnabled(False)
        self.status.show()
        self.tabs.setEnabled(False)
        try:
            if review is None or review.pca_pending:
                self.status.setText("PCA is available after the required quality review.")
                return
            with verify_result_artifact(review, "pca-scores").open(
                encoding="utf-8-sig", newline=""
            ) as stream:
                header, *records = csv.reader(stream)
            summary = json.loads(
                verify_result_artifact(review, "pca-summary").read_text(encoding="utf-8")
            )
            ratios = [float(v) for v in summary["explained_variance_ratio"]]
            axes = [f"PC{i + 1}" for i in range(len(ratios))]
            if (
                not axes
                or header[1:] != axes
                or not records
                or not all(math.isfinite(v) for v in ratios)
            ):
                raise ValueError("Score columns and explained variance do not agree.")
            labels = summary.get("sample_labels") or [record[0] for record in records]
            legacy = legacy_pca_csv(summary)
            if len(labels) != len(records) or any(
                row[0] != pca_csv_label(name, legacy=legacy) and not (legacy and row[0] == name)
                for row, name in zip(records, labels, strict=True)
            ):
                raise ValueError("Specimen labels do not match the saved scores.")
            rows = [[float(v) for v in record[1:]] for record in records]
            if any(len(row) != len(axes) or not all(math.isfinite(v) for v in row) for row in rows):
                raise ValueError("Invalid PCA scores.")
            self.review = review
            for plot in (self.plot, self.scree):
                plot.labels, plot.rows, plot.ratios = labels, rows, ratios
            for combo in (self.x_axis, self.y_axis):
                combo.addItems(axes)
            self.y_axis.setCurrentIndex(min(1, len(axes) - 1))
            self.y_axis.setEnabled(len(axes) > 1)
            self.table.setColumnCount(len(header))
            self.table.setHorizontalHeaderLabels(["Specimen", *axes])
            self.table.setRowCount(len(records))
            for i, record in enumerate(records):
                for j, value in enumerate([labels[i], *record[1:]]):
                    self.table.setItem(i, j, QTableWidgetItem(value))
            self.table.resizeColumnsToContents()
            self.specimen.addItems(labels)
            self._axes_changed()
            self.export.setEnabled(True)
            self.tabs.setEnabled(True)
            self.status.hide()
        except (
            KeyError,
            OSError,
            TypeError,
            IndexError,
            ValueError,
            ModernResultReviewError,
            csv.Error,
        ) as error:
            self.status.setText(f"Score table unavailable · {error}")
        finally:
            self.table.blockSignals(False)
            for combo in (self.x_axis, self.y_axis, self.specimen):
                combo.blockSignals(False)
