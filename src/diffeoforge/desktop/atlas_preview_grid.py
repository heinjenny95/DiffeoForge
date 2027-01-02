"""Linked, same-iteration template and specimen overlays during joint estimation."""

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QFrame, QGridLayout, QLabel, QPushButton, QSizePolicy

from diffeoforge.desktop.calibration_comparison_widget import CalibrationComparisonCanvas3D
from diffeoforge.desktop.mesh_preview import MeshPreviewModel

_Specimen = tuple[str, MeshPreviewModel, MeshPreviewModel, np.ndarray | None]
_MAX_SPECIMENS = 4
_TILE_HEIGHT = 156


class _Filename(QLabel):
    """Keep both ends of a filename visible without widening the run page."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_name(self, name):
        self.setAccessibleName(name)
        self.setToolTip(name)
        self._elide()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(
            self.accessibleName(), Qt.TextElideMode.ElideMiddle, self.contentsRect().width()
        ))


class AtlasPreviewGrid(QFrame):
    """Switch between the whole snapshot and a larger linked pair, without reloading."""

    def __init__(self, parent=None, *, template_title="Atlas template"):
        super().__init__(parent)
        self._names = ()
        self._controls = ()
        self._show_points = False
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(4)
        self._title = QLabel(template_title, self)
        self._title.setObjectName("reviewValue")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay = QCheckBox("Overlay originals (orange) on reconstructions (blue)", self)
        self.overlay.setChecked(True)
        self.template = self._canvas()
        self.template.setAccessibleName(self._title.text())
        self.template.set_show_original(False)
        self.canvases = tuple(self._canvas() for _ in range(_MAX_SPECIMENS))
        for canvas in self.canvases:
            self.overlay.toggled.connect(canvas.set_show_original)
        self.labels = tuple(_Filename(self) for _ in self.canvases)
        self.enlarge = tuple(QPushButton("Enlarge", self) for _ in self.canvases)
        for index, button in enumerate(self.enlarge):
            button.clicked.connect(lambda _, i=index: self._arrange(i))
        self.back = QPushButton("Back to overview", self)
        self.back.clicked.connect(lambda: self._arrange(None))
        for button in (*self.enlarge, self.back):
            button.setObjectName("actionLink")
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide()

    def _canvas(self):
        canvas = CalibrationComparisonCanvas3D(
            self, show_inspection_hints=False, compact_preview=True
        )
        canvas.setMinimumHeight(0)
        canvas.original_detail.hide()
        canvas.setToolTip("Drag to rotate all views. Scroll to zoom. Double-click to reset.")
        canvas.cameraChanged.connect(self._link_camera)
        return canvas

    def _link_camera(self, state):
        source = self.sender()
        for canvas in (self.template, *self.canvases):
            if canvas is not source:
                canvas.set_linked_camera(state)

    def _arrange(self, selected: int | None):
        # Two columns per tile put the template exactly in the centre for even
        # and odd specimen counts. The enlarged pair occupies a single row.
        overview = selected is None
        count = len(self._names) if overview else 2
        grid = self._layout
        while grid.count():
            grid.takeAt(0)
        for column in range(2 * _MAX_SPECIMENS):
            grid.setColumnStretch(column, int(column < 2 * count))
        row, column = (0, count - 1) if overview else (3, 0)
        # A wrapping status above this grid can reduce its allocation. Give the
        # rows the height request so individual canvases never overlap labels.
        grid.setRowMinimumHeight(1, _TILE_HEIGHT if overview else 0)
        grid.setRowMinimumHeight(4, _TILE_HEIGHT if overview else 2 * _TILE_HEIGHT + 20)
        grid.addWidget(self._title, row, column, 1, 2)
        grid.addWidget(self.template, row + 1, column, 1, 2)
        grid.addWidget(self.overlay, 2, 0, 1, 2 * count, Qt.AlignmentFlag.AlignHCenter)
        for index, (canvas, label, button) in enumerate(
            zip(self.canvases, self.labels, self.enlarge, strict=True)
        ):
            visible = index < len(self._names) if overview else index == selected
            canvas.setVisible(visible)
            label.setVisible(visible)
            button.setVisible(visible and overview)
            if visible:
                column = 2 * index if overview else 2
                grid.addWidget(label, 3, column, 1, 2)
                grid.addWidget(canvas, 4, column, 1, 2)
                if overview:
                    grid.addWidget(button, 5, column, 1, 2, Qt.AlignmentFlag.AlignHCenter)
        self.back.setVisible(not overview)
        if not overview:
            grid.addWidget(self.back, 5, 0, 1, 4, Qt.AlignmentFlag.AlignHCenter)
            self.back.setFocus()

    def set_snapshot(
        self, template: MeshPreviewModel, specimens: tuple[_Specimen, ...]
    ) -> None:
        """Bind one complete snapshot, including the hidden tiles in enlarged mode."""
        if not 1 <= len(specimens) <= _MAX_SPECIMENS:
            raise ValueError("An atlas preview needs one to four specimens")
        names = tuple(item[0] for item in specimens)
        models = [template, *(model for _, target, fit, _ in specimens for model in (target, fit))]
        bounds = np.asarray([model.bounds for model in models])
        low, high = bounds[:, ::2].min(axis=0), bounds[:, 1::2].max(axis=0)
        center, size = (low + high) / 2, high - low
        # One enclosing sphere keeps the same scale in each tile at every
        # angle, without fitting the empty corners of a rotated bounding box.
        radius = max(np.linalg.norm(
            (m.display_proxy.vertices if m.display_proxy else np.asarray(m.vertices)) - center,
            axis=1,
        ).max() for m in models)
        span = (2 * radius / max(size),) * 2

        # Keep the camera, but invalidate every cached image and outstanding
        # render, even when consecutive snapshots share the same target object.
        self.template.set_models(template, template, keep_viewport=True)
        self.template.set_comparison_extent(center, max(size), projected_span=span)
        for index, canvas in enumerate(self.canvases):
            if index >= len(specimens):
                self._clear_tile(index)
                continue
            name, target, fit, _ = specimens[index]
            canvas.set_models(target, fit, keep_viewport=True)
            canvas.set_comparison_extent(center, max(size), projected_span=span)
            canvas.setAccessibleName(f"Reconstruction and original of {name}")
            self.labels[index].set_name(name)
            self.enlarge[index].setAccessibleName(f"Enlarge {name}")
        self._controls = tuple(item[3] for item in specimens)
        self.set_show_control_points(self._show_points)
        if names != self._names:
            self._names = names
            self._arrange(None)
        self.show()

    def set_show_control_points(self, checked: bool) -> None:
        self._show_points = checked
        for index, points in enumerate(self._controls):
            show = checked and points is not None and len(points)
            self.canvases[index].set_control_points(points if show else None)

    def _clear_tile(self, index):
        self.canvases[index].clear()
        self.canvases[index].setAccessibleName("")
        self.labels[index].set_name("")
        self.enlarge[index].setAccessibleName("")

    def clear(self) -> None:
        self.hide()
        self._names = self._controls = ()
        self.template.clear()
        for index in range(len(self.canvases)):
            self._clear_tile(index)
