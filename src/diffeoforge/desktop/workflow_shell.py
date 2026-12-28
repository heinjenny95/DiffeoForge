"""Navigation artwork and the contextual inspector shared by the seven atlas steps."""

import re
from functools import partial
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap, QRegion
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.mesh_preview import load_mesh_preview

# Folder, settings sliders, checklist, engine, visual check, PCA scores, volume, gear.
_SYMBOLS = (
    '<path d="M2 5h6l2 2h8v9H2z"/>',
    (
        '<path d="M2 5h4m4 0h8M2 10h10m4 0h2M2 15h3m4 0h9"/>'
        '<circle cx="8" cy="5" r="2"/><circle cx="14" cy="10" r="2"/>'
        '<circle cx="7" cy="15" r="2"/>'
    ),
    '<path d="M6 3H4v15h12V3h-2M7 2h6v3H7zM6 9l1 1 2-3m1 2h3M6 14l1 1 2-3m1 2h3"/>',
    '<path d="m2 6 8-4 8 4-8 4zM2 10l8 4 8-4M2 14l8 4 8-4"/>',
    '<circle cx="8.5" cy="8.5" r="5.6"/><path d="m13 13 4.5 4.5M5.5 8.6l1.8 1.8 4-4"/>',
    (
        '<path d="M3 3v14h15"/><circle cx="7" cy="12" r="1"/>'
        '<circle cx="10.5" cy="7" r="1"/><circle cx="15" cy="9" r="1"/>'
    ),
    '<path d="m10 2 7 4v8l-7 4-7-4V6zM3 6l7 4 7-4m-7 4v8"/>',
    (
        '<path d="m8 2-.4 2-1.6.9-2-.7-1.8 3 1.6 1.4v2l-1.6 1.5 1.8 3 2-.6 1.6.9.4 '
        '2.1h3.8l.5-2.1 1.5-.9 2 .6 1.8-3-1.6-1.5v-2l1.6-1.4-1.8-3-2 .7-1.5-.9-.5-2z"/>'
        '<circle cx="9.9" cy="9.7" r="2.7"/>'
    ),
)


def navigation_icon(index: int, color: str = "#76869b") -> QIcon:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20">'
        f'<g stroke="{color}" stroke-width="1.5" fill="none" stroke-linecap="round" '
        f'stroke-linejoin="round">{_SYMBOLS[index]}</g></svg>'
    )
    px = QPixmap(48, 48)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    px.setDevicePixelRatio(3)
    icon = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Disabled):
        icon.addPixmap(px, mode)
    return icon


def product_mark() -> QPixmap:
    source = QPixmap(str(Path(__file__).with_name("assets") / "app-icon.png"))
    bounds = QRegion(source.mask()).boundingRect()
    if not bounds.isEmpty():
        source = source.copy(bounds)
    px = source.scaled(
        68, 68, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    px.setDevicePixelRatio(2)
    return px


# Labels point to the controls that actually own these values. Reading them must
# never trigger preflight, touch geometry or change a saved selection.
_FIELDS = (
    (
        ("Project", "name_edit"),
        ("Mesh folder", "mesh_edit"),
        ("Initial template", "template_edit"),
        ("Coordinate unit", "units_combo"),
    ),
    (
        ("Surface detail", "reference_surface_detail_combo"),
        ("Deformation scale", "reference_deformation_scale_combo"),
        ("Shape disparity", "reference_shape_disparity_combo"),
    ),
    (
        ("Engine", "engine_label"),
        ("Start method", "_atlas_start_method_text"),
        ("Stop criterion", "atlas_stop_combo"),
    ),
)


class WorkflowStatus(QLabel):
    """Keep long filenames readable without changing messages passed between steps."""

    def __init__(self, message=""):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setText(message)

    def setText(self, message):  # noqa: N802
        self._message = message
        # QLabel's word wrapping alone clips unbroken names. Only the label
        # gets optional break positions in runs of 20 or more characters.
        super().setText(re.sub(r"(\S{12})(?=\S{8})", r"\1" + "\u200b", message))

    def text(self):
        return self._message if super().text() else ""


class WorkflowActions(QHBoxLayout):
    """Keep the footer actions readable when the details pane takes space."""

    def minimumSize(self):  # noqa: N802
        size = super().minimumSize()
        margins = self.contentsMargins()
        size.setWidth(max((self.itemAt(i).minimumSize().width() for i in range(self.count())),
                          default=0) + margins.left() + margins.right())
        return size

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, width):  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), draw=False)

    def setGeometry(self, rect):  # noqa: N802
        self._arrange(rect, draw=True)

    def _arrange(self, rect, *, draw):
        area = rect.marginsRemoved(self.contentsMargins())
        buttons = []
        right = False
        status = None
        spacing = self.spacing()
        for i in range(self.count()):
            item = self.itemAt(i)
            if item.spacerItem() is not None:
                right = True
            elif not item.isEmpty():
                if isinstance(item.widget(), QLabel):
                    status = item
                    right = True
                else:
                    buttons.append((item, right))
        # A status compressed between several actions can wrap to one word
        # per line and obscure most of the form. Give it its own line too.
        required = sum(item.sizeHint().width() for item, _ in buttons)
        required += max(0, len(buttons) - 1) * spacing
        if status is not None:
            required += max(170, status.minimumSize().width()) + spacing
        if required <= area.width():
            if draw:
                super().setGeometry(rect)
            return max(super().heightForWidth(rect.width()), self.sizeHint().height())

        if draw:
            QLayout.setGeometry(self, rect)
        y = area.top()
        if status is not None:
            height = max(status.minimumSize().height(), status.heightForWidth(area.width()))
            if draw:
                status.setGeometry(QRect(area.left(), y, area.width(), height))
            y += height + 6
        while buttons:
            row, width, height = [], 0, 0
            for item, align_right in buttons:
                size = item.sizeHint()
                if row and width + spacing + size.width() > area.width():
                    break
                width += (spacing if row else 0) + size.width()
                height = max(height, size.height())
                row.append((item, align_right))
            if draw:
                x = area.left()
                gap = max(0, area.width() - width)
                for item, align_right in row:
                    if align_right:
                        x += gap
                        gap = 0
                    size = item.sizeHint()
                    item.setGeometry(QRect(x, y + (height - size.height()) // 2,
                                           size.width(), size.height()))
                    x += size.width() + spacing
            buttons = buttons[len(row):]
            y += height + (6 if buttons else 0)
        return y - rect.top() + self.contentsMargins().bottom()


class WorkflowDetails(QFrame):
    def __init__(self, owner, pages: dict[int, QWidget]):
        super().__init__(owner)
        self.setObjectName("workflowDetails")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self._refreshers = [[] for _ in range(7)]
        self._user_open = None
        self._wide = True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 18, 8, 10)
        head = QHBoxLayout()
        self.title = QLabel("Details")
        self.title.setObjectName("sectionTitle")
        head.addWidget(self.title, 1)
        self.toggle = QPushButton()
        self.toggle.setObjectName("detailsToggle")
        self.toggle.setFixedSize(26, 26)
        self.toggle.clicked.connect(self._toggle)
        head.addWidget(self.toggle)
        outer.addLayout(head)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        for index in range(7):
            panel = pages.get(index)
            if panel is None:
                panel = self._details_for_step(index, owner)
            scroll = QScrollArea()
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(panel)
            self.stack.addWidget(scroll)
        self._display()

    def _details_for_step(self, index, owner):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(5, 14, 5, 8)
        layout.setSpacing(6)
        for label, attr in _FIELDS[index] if index < len(_FIELDS) else ():
            source = getattr(owner, attr)
            self._refreshers[index].append(self._bind(layout, label, source))
        if index == 3:
            destination = QLabel()
            destination.setWordWrap(True)
            destination.setTextFormat(Qt.TextFormat.PlainText)
            destination.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

            def show_destination():
                path = getattr(owner._reference_run_request, "destination", None)
                if path is None and owner._result_review is not None:
                    path = owner._result_review.run_directory
                if path is None and owner._run_result is not None:
                    path = owner._run_result.terminal_event.payload.get("destination")
                destination.setVisible(path is not None)
                text = f"Run folder\n{Path(path).name}" if path else ""
                if text != destination.text():
                    destination.setText(text)
                # Different projects can contain identically named runs.
                destination.setToolTip(str(path) if path else "")

            self._refreshers[index].append(show_destination)
            show_destination()
            layout.addWidget(destination)
        if index == 0:
            layout.addWidget(TemplateThumbnail(owner.template_edit))
        if index == 1:
            picker = owner.reference_pilot_subject_picker
            selected = QLabel()
            selected.setWordWrap(True)
            selected.setTextFormat(Qt.TextFormat.PlainText)

            def show_selection():
                item = owner.pilot_specimen_list.currentItem()
                inspected = item.data(0, Qt.ItemDataRole.UserRole) if item else None
                names = picker.selected_filenames
                if inspected:
                    selected.setText(f"Pilot specimen\n{inspected}")
                else:
                    selected.setText("Pilot selection\n" + "\n".join(names))
                selected.setVisible(bool(inspected or names))

            owner.pilot_specimen_list.currentItemChanged.connect(show_selection)
            picker.selectionChanged.connect(show_selection)
            show_selection()
            layout.addWidget(selected)
        layout.addStretch()
        return panel

    @staticmethod
    def _bind(layout, label, source):
        caption = QLabel(label)
        caption.setObjectName("detailKey")
        value = QLabel()
        value.setWordWrap(True)
        value.setTextFormat(Qt.TextFormat.PlainText)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(caption)
        layout.addWidget(value)
        layout.addSpacing(9)

        def refresh():
            if callable(source):
                text = source()
            else:
                text = source.currentText() if isinstance(source, QComboBox) else source.text()
            text = text.strip()
            visible = bool(text)
            caption.setVisible(visible)
            value.setVisible(visible)
            if isinstance(source, QLineEdit) and ("/" in text or chr(92) in text):
                value.setText(Path(text).name or text)
                value.setToolTip(text)
            else:
                value.setText(text)
                value.setToolTip("")

        if isinstance(source, QComboBox):
            source.currentTextChanged.connect(refresh)
        elif isinstance(source, QLineEdit):
            source.textChanged.connect(refresh)
        refresh()
        return refresh

    def refresh(self):
        for refresh in self._refreshers[self.stack.currentIndex()]:
            refresh()

    def show_step(self, index):
        self.stack.setCurrentIndex(index)
        self.refresh()

    def adapt_to_width(self, width):
        wide = width >= 1230
        if self._wide != wide:
            self._wide = wide
            self._user_open = None
            self._display()

    def _toggle(self):
        self._user_open = self.stack.isHidden()
        self._display()

    def _display(self):
        opened = self._wide if self._user_open is None else self._user_open
        self.stack.setVisible(opened)
        self.title.setVisible(opened)
        self.toggle.setText("\u00d7" if opened else "\u2039")
        self.toggle.setAccessibleName("Hide details" if opened else "Show details")
        self.toggle.setToolTip(self.toggle.accessibleName())
        self.setFixedWidth(242 if opened else 43)


class TemplateThumbnail(QWidget):
    """Read the selected template on demand. A changed path invalidates the displayed mesh."""

    def __init__(self, path_edit):
        super().__init__()
        from diffeoforge.desktop.mesh_preview_widget import MeshPreviewCanvas
        from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader

        self.path_edit = path_edit
        self.loader = PreviewMeshLoader(self)
        self.preview = MeshPreviewCanvas()
        self.preview.original_detail.hide()
        self.preview.setFixedHeight(146)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName("detailKey")
        self.open = QPushButton("Preview template")
        self.open.clicked.connect(self._load)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.open)
        layout.addWidget(self.preview)
        layout.addWidget(self.status)
        self.loader.loaded.connect(self._loaded)
        self.loader.failed.connect(self._failed)
        path_edit.textChanged.connect(self._clear)
        self._clear()

    def _clear(self):
        self.loader.cancel()
        self.preview.set_model(None)
        self.preview.hide()
        self.status.clear()
        self.open.setEnabled(True)
        self.setVisible(bool(self.path_edit.text().strip()))

    def _load(self):
        path = Path(self.path_edit.text().strip()).expanduser()
        self.open.setEnabled(False)
        self.status.setText("Loading template…")
        self.loader.request_operation(path, partial(load_mesh_preview, path, triangle_budget=1500))

    def _loaded(self, path, model):
        self.preview.set_model(model)
        self.preview.show()
        self.open.setEnabled(True)
        points = model.source_point_count or model.point_count
        triangles = model.source_triangle_count or model.triangle_count
        self.status.setText(f"{points:,} vertices · {triangles:,} triangles")

    def _failed(self, path, reason):
        self.preview.set_model(None)
        self.preview.hide()
        self.open.setEnabled(True)
        self.status.setText(reason)
