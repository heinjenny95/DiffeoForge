"""Lightweight observer of logged reference objectives; never controls the optimizer."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.appearance import canvas_palette
from diffeoforge.desktop.atlas_stop_text import change_percent, provisional

MAX_LIVE_SAMPLES = 5000
_OBJECTIVE_COLOR = "#147d70"
_ATTACHMENT_COLOR = "#c47d16"
_REGULARITY_COLOR = "#7057a3"


class MorphospaceWindows(QWidget):
    """Display actual joint-iteration comparisons emitted by the quality stop."""

    def __init__(self) -> None:
        super().__init__()
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 5, 0, 5)
        self.title = QLabel("Morphospace stability")
        self.title.setObjectName("sectionTitle")
        layout.addWidget(self.title, 0, 0, 1, 4)
        headings = ("Window", "Cohort < 1%", "Highest specimen < 2%", "Status")
        for column, heading in enumerate(headings):
            label = QLabel(heading)
            label.setObjectName("metricCaption")
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label, 1, column)
        self.rows = []
        for i in range(2):
            cells = []
            for col in range(4):
                cell = QLabel()
                cell.setTextFormat(Qt.TextFormat.PlainText)
                layout.addWidget(cell, i + 2, col)
                cells.append(cell)
            self.rows.append(cells)
        self.hide()

    def show_measurement(self, checkpoint, detail: str) -> None:
        self.title.setText(f"Morphospace stability · iteration {checkpoint['iteration']:,}" + (
            " · provisional" if provisional(checkpoint) else ""
        ))
        for required, row, cells in zip(
            (200, 400), (checkpoint, checkpoint["long_window"]), self.rows, strict=True,
        ):
            span = row["window_iterations"]
            values = [f"{span} / {required}", "—", "—", "Collecting"]
            if row["status"] == "measured":
                cohort, highest = row["cohort_percent"], row["max_subject_percent"]
                values[1:3] = [change_percent(cohort, 1), change_percent(highest, 2)]
                if span >= required:
                    if cohort > 1.0 or highest > 2.0:
                        values[3] = "Above limit"
                    elif cohort == 1.0 or highest == 2.0:
                        values[3] = "At limit"
                    else:
                        values[3] = "Within limits"
            elif span >= required:
                values[3] = "Unavailable"
            for cell, value in zip(cells, values, strict=True):
                cell.setText(value)
            cells[2].setToolTip(", ".join(row.get("worst_subjects", [])))
        self.setToolTip(detail)
        self.setAccessibleDescription(detail)
        self.show()


@dataclass(frozen=True)
class LiveOptimizerSample:
    iteration: int
    objective: float
    attachment: float
    regularity: float

    @property
    def weighted_fit_error(self) -> float:
        return -self.attachment


class LiveOptimizerPlot(QWidget):
    """Show only complete, finite, increasing-iteration worker observations."""

    def __init__(self, parent: QWidget | None = None, *, run_metrics: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("liveOptimizerPlot")
        self._samples: deque[LiveOptimizerSample] = deque(maxlen=MAX_LIVE_SAMPLES)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        self.metric_values = []
        if run_metrics:
            metrics = QHBoxLayout()
            for name in ("Latest logged iteration", "Elapsed time", "Latest logged objective"):
                column = QVBoxLayout()
                caption = QLabel(name)
                caption.setObjectName("metricCaption")
                value = QLabel("—")
                value.setObjectName("metricValue")
                value.setAccessibleName(name)
                column.addWidget(caption)
                column.addWidget(value)
                metrics.addLayout(column, 1)
                self.metric_values.append(value)
            layout.addLayout(metrics)
        legend = QHBoxLayout()
        objective = QLabel("Objective")
        legend.addWidget(objective)
        self.attachment_checkbox = QCheckBox("Weighted fit error")
        self.regularity_checkbox = QCheckBox("Regularity")
        self.regularity_checkbox.setToolTip("Shown below on its own vertical scale.")
        legend.addWidget(self.attachment_checkbox)
        legend.addWidget(self.regularity_checkbox)
        legend.addStretch()
        self.iteration_range = QComboBox()
        self.iteration_range.setAccessibleName("Objective chart iteration range")
        self.iteration_range.addItem("Last 400 iterations", 400)
        self.iteration_range.addItem("Last 200 iterations", 200)
        self.iteration_range.addItem("Full displayed history", None)
        if not run_metrics:
            self.iteration_range.setCurrentIndex(2)
        legend.addWidget(self.iteration_range)
        layout.addLayout(legend)
        self.canvas = _OptimizerCanvas(self)
        layout.addWidget(self.canvas)
        self.status_label = QLabel("Waiting for the first logged iteration.")
        self.status_label.setObjectName("reviewDetail")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.setToolTip(
            "Observed values from this session, with automatically scaled axes. "
            "Anatomical fit still needs visual review. Only the latest 5,000 "
            "observations are drawn; the full run log is unchanged."
        )
        self.attachment_checkbox.toggled.connect(self.canvas.update)
        self.regularity_checkbox.toggled.connect(self._change_panels)
        self.iteration_range.currentIndexChanged.connect(lambda _index: self.canvas.update())

    @property
    def samples(self) -> tuple[LiveOptimizerSample, ...]:
        return tuple(self._samples)

    def chart_samples(self) -> tuple[LiveOptimizerSample, ...]:
        window = self.iteration_range.currentData()
        if window is None or not self._samples:
            return self.samples
        start = self._samples[-1].iteration - window
        return tuple(sample for sample in self._samples if sample.iteration >= start)

    def clear(self) -> None:
        self._samples.clear()
        for value in self.metric_values:
            value.setText("—")
        self.status_label.show()
        self.status_label.setText("Waiting for the first logged iteration.")
        self.canvas.update()

    def add_sample(
        self, iteration: int, objective: float, attachment: float, regularity: float,
        *, elapsed_text: str | None = None,
    ) -> bool:
        if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 0:
            return False
        values = (objective, attachment, regularity)
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in values
        ):
            return False
        if self._samples and iteration <= self._samples[-1].iteration:
            return False
        self._samples.append(LiveOptimizerSample(iteration, *map(float, values)))
        first = self._samples[0].iteration
        self.status_label.setText(
            f"Observed iterations {first}–{iteration} · latest objective {objective:.6g}"
        )
        if self.metric_values:
            for label, value in zip(
                self.metric_values, (f"{iteration:,}", elapsed_text or "—", f"{objective:.6g}"),
                strict=True,
            ):
                label.setText(value)
            self.status_label.hide()
        self.canvas.update()
        return True

    def _change_panels(self, enabled: bool) -> None:
        self.canvas.setFixedHeight(360 if enabled else 230)
        self.canvas.update()


class _OptimizerCanvas(QWidget):
    def __init__(self, plot: LiveOptimizerPlot) -> None:
        super().__init__(plot)
        self.plot = plot
        self.setMinimumWidth(260)
        self.setFixedHeight(230)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = canvas_palette(self)
        painter.fillRect(self.rect(), palette.base())
        painter.setPen(palette.text().color())
        samples = self.plot.chart_samples()
        if not samples:
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for logged objective values"
            )
            return
        separate = self.plot.regularity_checkbox.isChecked()
        main_height = 210 if separate else self.height()
        dark = palette.base().color().lightnessF() < 0.5
        series = [("objective", "#62cbb7" if dark else _OBJECTIVE_COLOR, Qt.PenStyle.SolidLine)]
        if self.plot.attachment_checkbox.isChecked():
            fit_color = "#ffc26b" if dark else _ATTACHMENT_COLOR
            series.append(("weighted_fit_error", fit_color, Qt.PenStyle.DashLine))
        self._draw_panel(
            painter, palette, QRectF(0, 0, self.width(), main_height),
            "Objective / log-likelihood", series,
        )
        if separate:
            self._draw_panel(
                painter,
                palette,
                QRectF(0, main_height, self.width(), self.height() - main_height),
                "Regularity · separate scale",
                [("regularity", "#c5a9ff" if dark else _REGULARITY_COLOR, Qt.PenStyle.SolidLine)],
            )

    def _draw_panel(
        self,
        painter: QPainter,
        palette: QPalette,
        bounds: QRectF,
        title: str,
        series: list[tuple[str, str, Qt.PenStyle]],
    ) -> None:
        samples = self.plot.chart_samples()
        chart = bounds.adjusted(108, 28, -20, -38)
        values = [getattr(sample, field) for field, _, _ in series for sample in samples]
        # Normalize first: finite values at opposite floating-point extremes must
        # not overflow subtraction. This also handles flat and zero histories.
        scale = max(max(abs(value) for value in values), 1.0)
        lower, upper = min(values) / scale, max(values) / scale
        padding = max((upper - lower) * 0.06, 0.000001)
        lower, upper = lower - padding, upper + padding
        first, last = samples[0].iteration, samples[-1].iteration
        x_span = max(last - first, 1)
        painter.setPen(palette.text().color())
        painter.drawText(QPointF(chart.left(), bounds.top() + 17), title)
        grid = palette.text().color()
        grid.setAlpha(42)
        for tick in range(5):
            fraction = tick / 4
            y = chart.bottom() - fraction * chart.height()
            painter.setPen(QPen(grid, 1))
            painter.drawLine(QPointF(chart.left(), y), QPointF(chart.right(), y))
            value = (lower + fraction * (upper - lower)) * scale
            label = f"{value:.4g}" if math.isfinite(value) else ""
            painter.setPen(palette.text().color())
            painter.drawText(
                QRectF(bounds.left() + 4, y - 9, 96, 18), Qt.AlignmentFlag.AlignRight, label
            )
        x_ticks = min(x_span, 4)
        for tick in ([0] if first == last else range(x_ticks + 1)):
            iteration = first + round(x_span * tick / x_ticks)
            x = chart.left() + (iteration - first) / x_span * chart.width()
            painter.drawText(
                QRectF(x - 27, chart.bottom() + 4, 54, 18),
                Qt.AlignmentFlag.AlignCenter,
                str(iteration),
            )
        painter.drawText(
            QRectF(chart.left(), bounds.bottom() - 18, chart.width(), 18),
            Qt.AlignmentFlag.AlignCenter,
            "Iteration",
        )
        painter.save()
        painter.setClipRect(chart.adjusted(-4, -4, 4, 4))
        for field, color, style in series:
            points = QPolygonF(
                [
                    QPointF(
                        chart.left() + (sample.iteration - first) / x_span * chart.width(),
                        chart.bottom()
                        - (getattr(sample, field) / scale - lower)
                        / (upper - lower)
                        * chart.height(),
                    )
                    for sample in samples
                ]
            )
            painter.setPen(QPen(QColor(color), 2, style))
            painter.drawPolyline(points)
            painter.setBrush(QColor(color))
            painter.drawEllipse(points[-1], 3, 3)
        painter.restore()
