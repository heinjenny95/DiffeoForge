"""Saved application appearance, independent of scientific display colors."""

from __future__ import annotations

import re
import weakref
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QSettings
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

_DEFAULT_ACCENTS = {"light": "#476dc1", "dark": "#6d4de5"}


def canvas_palette(widget: QWidget) -> QPalette:
    """Resolve the owning workflow palette even after Qt repolishes a child."""
    window = widget.window()
    while window is not None:
        palette = window.property("workflowCanvasPalette")
        if isinstance(palette, QPalette):
            return palette
        parent = window.parentWidget()
        window = parent.window() if parent is not None else None
    return widget.palette()


@dataclass(frozen=True)
class Appearance:
    mode: str = "light"
    accent: str = ""

    def __post_init__(self):
        if self.mode not in {"light", "dark"}:
            raise ValueError("Choose light or dark appearance")
        if self.accent == "":
            object.__setattr__(self, "accent", _DEFAULT_ACCENTS[self.mode])
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", self.accent):
            raise ValueError("Accent must be a six-digit RGB color")


def contrast_text(color: QColor) -> str:
    def linear(value):
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    luminance = sum(
        weight * linear(value)
        for weight, value in zip(
            (0.2126, 0.7152, 0.0722), (color.redF(), color.greenF(), color.blueF()), strict=True
        )
    )
    return "#000000" if (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) else "#ffffff"


def _contrast(first: QColor, second: QColor) -> float:
    def luminance(color):
        values = (color.redF(), color.greenF(), color.blueF())
        return sum(
            weight * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
            for weight, v in zip((0.2126, 0.7152, 0.0722), values, strict=True)
        )

    left, right = sorted((luminance(first), luminance(second)))
    return (right + 0.05) / (left + 0.05)


def readable_accent(accent: QColor, dark: bool) -> QColor:
    color = QColor(accent)
    hue, saturation, lightness, alpha = color.getHslF()
    background = QColor("#29292e" if dark else "#ffffff")
    for _ in range(101):
        color.setHslF(hue, saturation, lightness, alpha)
        if _contrast(color, background) >= 4.5:
            return color
        lightness = min(1.0, lightness + 0.01) if dark else max(0.0, lightness - 0.01)
    return QColor("#ffffff" if dark else "#000000")


def _mix(a: QColor, b: str, fraction: float) -> str:
    other = QColor(b)
    return QColor(
        *(
            round(x * (1 - fraction) + y * fraction)
            for x, y in zip(a.getRgb()[:3], other.getRgb()[:3], strict=True)
        )
    ).name()


def themed_style(source: str, appearance: Appearance) -> str:
    accent = QColor(appearance.accent)
    dark = appearance.mode == "dark"
    # Text links must remain legible even for very pale or near-black accents.
    link = readable_accent(accent, dark)
    mapping = {
        "#167c6b": link.name(),
        "#0f5f52": link.name(),
        "#268f7a": accent.name(),
        "#116858": _mix(accent, "#000000", 0.18),
        "#54c6a1": accent.name(),
        "#123b3a": _mix(accent, "#000000", 0.65),
        "#0b302f": contrast_text(accent),
        "#1b4b49": _mix(accent, "#000000", 0.45),
        "#e8f4f0": _mix(accent, "#1d242b" if dark else "#ffffff", 0.92),
        "#eaf7f4": _mix(accent, "#1d242b" if dark else "#ffffff", 0.93),
        "#b7dcd2": _mix(accent, "#39454f" if dark else "#ffffff", 0.65),
        "#9bd5c8": _mix(accent, "#39454f" if dark else "#ffffff", 0.55),
        "#245b52": "#d5e8e5" if dark else _mix(accent, "#000000", 0.45),
        "#b9d1cd": _mix(accent, "#ffffff", 0.78),
        "#c9dedb": _mix(accent, "#ffffff", 0.85),
        "#789b97": _mix(accent, "#ffffff", 0.62),
    }
    if dark:
        mapping.update(
            {
                "#f4f7f8": "#202023",
                "#ffffff": "#29292e",
                "#f7f9f9": "#252528",
                "#17252a": "#f2f1f5",
                "#526b70": "#c5c3ce",
                "#64777c": "#a9a7b3",
                "#eef3f4": "#333338",
                "#f2f5f6": "#333338",
                "#f2f8f6": "#252f38",
                "#f2f5f4": "#303035",
                "#d5dfdc": "#494951",
                "#78918d": "#a9a7b3",
                "#dbe4e6": "#414147",
                "#bdcbce": "#57575f",
                "#c8d5d7": "#57575f",
                "#cee3dd": "#445c57",
                "#24474b": "#e2e8ee",
                "#405d61": "#c4d0db",
                "#314f53": "#c4d0db",
                "#455e65": "#c4d0db",
                "#cbd7da": "#414147",
                "#e5f5ed": "#203e32",
                "#176345": "#8bdfb2",
                "#fff7df": "#42391f",
                "#765500": "#f4d279",
                "#e8cf86": "#8e793b",
                "#fff0ed": "#482b2b",
                "#a13a2d": "#ffafa4",
                "#8d3025": "#ffafa4",
                "#91382e": "#ffafa4",
                "#e2aaa1": "#975b54",
            }
        )
    result = re.sub(r"#[0-9a-fA-F]{6}", lambda m: mapping.get(m[0].lower(), m[0]), source)
    # Semantic success colors are independent of the user's accent.
    foreground = contrast_text(accent)
    heading = "#f2f1f5" if dark else "#25282d"
    muted = _mix(accent, "#39454f" if dark else "#ffffff", 0.65)
    checkbox_surface = "#29292e" if dark else "#ffffff"
    checkbox_text = "#f2f1f5" if dark else "#17252a"
    checkbox_edge = "#aab7c3" if dark else "#57575f"
    checkbox_disabled = "#b3c0cc" if dark else "#526b70"
    result += f"""
QMainWindow, QDialog, QScrollArea, QStackedWidget, QWidget#content,
QScrollArea > QWidget > QWidget {{ background: {"#202023" if dark else "#f4f7f8"}; }}
QTableView, QListView, QTreeView, QTextBrowser {{
background: {"#29292e" if dark else "#ffffff"}; }}
QLineEdit:focus, QComboBox:focus, QPushButton:focus {{ border: 2px solid {link.name()}; }}
QPushButton#primary {{ background: {accent.name()}; border-color: {accent.name()};
color: {foreground}; }}
QPushButton#primary:focus {{ border: 2px solid {foreground}; }}
QLabel#brand, QPushButton#stepActive, QPushButton#stepActive:disabled {{ color: #ffffff; }}
QLabel#title, QLabel#sectionTitle, QLabel#reviewValue {{ color: {heading}; }}
QLabel#conceptDifference {{ color: {heading}; }}
QPushButton#primary:disabled {{ background: {muted}; border-color: {muted};
color: {contrast_text(QColor(muted))}; }}
QCheckBox#comparisonOriginalDetail {{
    color: {checkbox_text}; background-color: {checkbox_surface};
    border: 2px solid {checkbox_edge}; border-radius: 5px;
    padding: 3px 7px; spacing: 7px;
}}
QCheckBox#comparisonOriginalDetail:focus {{ border-color: {link.name()}; }}
QCheckBox#comparisonOriginalDetail:disabled {{ color: {checkbox_disabled}; }}
QCheckBox#comparisonOriginalDetail::indicator {{
    width: 12px; height: 12px;
    border: 1px solid {checkbox_edge}; border-radius: 3px;
    background-color: {checkbox_surface};
}}
QCheckBox#comparisonOriginalDetail::indicator:checked {{
    border-color: {checkbox_text}; background-color: {checkbox_text};
}}
QCheckBox#comparisonOriginalDetail::indicator:checked:disabled {{
    border-color: {checkbox_edge}; background-color: {checkbox_edge};
}}
"""
    if "QFrame#rail" in source:
        rail = "#28282d" if dark else "#f1f5f9"
        paper = "#202023" if dark else "#ffffff"
        edge = "#414147" if dark else "#dbe0e6"
        secondary = "#c5c3ce" if dark else "#4e5e70"
        active = _mix(accent, rail, 0.60 if dark else 0.84)
        if dark and _contrast(QColor(active), QColor(heading)) < 4.5:
            active = _mix(accent, rail, 0.70)
        result += f"""
QMainWindow, QStackedWidget, QScrollArea, QWidget#content, QScrollArea > QWidget > QWidget,
QStatusBar {{ background: {paper}; border: 0; }}
QFrame#rail {{ background: {rail}; border: 0; border-right: 1px solid {edge}; }}
QFrame#workflowDetails {{ background: {rail}; border-left: 1px solid {edge}; }}
QFrame#workflowDetails QScrollArea, QFrame#workflowDetails QStackedWidget,
QFrame#workflowDetails QScrollArea > QWidget > QWidget {{ background: {rail}; }}
QLabel#brand {{ color: {heading}; font-size: 21px; }}
QLabel#railCaption, QLabel#detailKey, QLabel#muted {{ color: {secondary}; font-size: 12px; }}
QLabel#title {{ color: {heading}; font-size: 30px; font-weight: 650; }}
QFrame#card {{ background: {paper}; border: 0; border-top: 1px solid {edge}; border-radius: 0; }}
QFrame#footer {{ background: {paper}; border: 0; border-top: 1px solid {edge}; }}
QPushButton, QPushButton#secondary {{ min-height: 23px; padding: 4px 10px; font-weight: 500; }}
QPushButton#primary {{ min-height: 28px; padding: 4px 14px; font-weight: 600; }}
QLineEdit, QComboBox {{ min-height: 24px; padding: 3px 8px; }}
QPushButton#stepActive, QPushButton#stepActive:disabled, QPushButton#stepAvailable,
QPushButton#stepFuture, QPushButton#stepFuture:disabled {{
    border: 0; border-radius: 6px; min-height: 23px; padding: 8px 10px;
    background: transparent; color: {secondary}; text-align: left; }}
QPushButton#stepActive, QPushButton#stepActive:disabled {{
    background: {active}; color: {heading}; font-weight: 650; }}
QPushButton#stepAvailable:hover {{ background: {active}; color: {heading}; }}
QPushButton#appearanceButton, QPushButton#detailsToggle, QPushButton#actionLink,
QPushButton#parameterHelpButton, QPushButton#infoDisclosureButton {{
    color: {link.name()}; background: transparent; border: 0; min-height: 18px;
    padding: 2px 3px; text-align: left; }}
QPushButton#actionLink:disabled {{ color: {secondary}; }}
QPushButton#detailsToggle {{ text-align: center; padding: 0; font-size: 19px; }}
QPushButton:focus, QPushButton#actionLink:focus, QPushButton#detailsToggle:focus,
QPushButton#appearanceButton:focus, QPushButton#stepAvailable:focus,
QPushButton#infoDisclosureButton:focus {{ border: 1px solid {link.name()}; }}
QAbstractSpinBox, QHeaderView::section {{
    background: {rail}; color: {heading}; border: 1px solid {edge}; padding: 3px 6px; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {edge}; background: {paper}; }}
QTabBar::tab {{
    background: {paper}; color: {secondary}; padding: 7px 12px;
    border: 0; border-bottom: 2px solid transparent; margin-right: 2px; }}
QTabBar::tab:hover:!selected {{ background: {rail}; color: {heading}; }}
QTabBar::tab:selected {{ color: {heading}; border-bottom: 2px solid {link.name()}; }}
QTabBar::tab:disabled {{ color: {"#9695a0" if dark else "#6c7885"}; }}
QGraphicsView, QTableView, QListView, QTreeView, QTextBrowser {{
    background: {checkbox_surface}; color: {checkbox_text}; border: 1px solid {edge};
    alternate-background-color: {rail}; gridline-color: {edge};
    selection-background-color: {active}; selection-color: {heading}; }}
QComboBox QAbstractItemView, QMenu {{
    background: {checkbox_surface}; color: {heading}; border: 1px solid {edge};
    selection-background-color: {active}; selection-color: {heading}; }}
QMenu::item:selected {{ background: {active}; color: {heading}; }}
QToolTip {{ background: {checkbox_surface}; color: {heading}; border: 1px solid {edge}; }}
QHeaderView, QTableCornerButton::section {{ background: {rail}; border: 0; }}
QTabWidget#visualizationTabs QGraphicsView {{ border: 0; }}
QScrollBar:vertical {{ width: 12px; background: {paper}; margin: 0; }}
QScrollBar:horizontal {{ height: 12px; background: {paper}; margin: 0; }}
QScrollBar::handle {{ background: {"#666671" if dark else "#b1bdcb"}; border-radius: 4px; }}
QScrollBar::handle:vertical {{ min-height: 26px; margin: 2px; }}
QScrollBar::handle:horizontal {{ min-width: 26px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {"#94949e" if dark else "#8796a7"}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {edge}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {link.name()}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {link.name()}; width: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:disabled {{ background: {secondary}; }}
QLabel#visualizationViewHelp {{ color: {secondary}; }}
QComboBox, QLineEdit {{ background: {"#29292e" if dark else paper}; }}
QPushButton#choiceSegment:checked {{ background: {active}; border: 1px solid {link.name()};
color: {heading}; font-weight: 600; }}
QLabel#metricCaption {{ font-size: 12px; color: {secondary}; }}
QLabel#metricValue {{ font-size: 24px; color: {heading}; font-weight: 650; }}
QStatusBar::item {{ border: 0; }}
"""
    return result


class AppearanceController(QObject):
    def __init__(self, window, base_style, settings=None):
        super().__init__(window)
        self._window, self.base_style = weakref.ref(window), base_style
        self.settings = settings if settings is not None else QSettings()
        self._applying = False
        self.current = self.load()
        QApplication.instance().installEventFilter(self)
        self.apply(self.current)

    @property
    def window(self):
        return self._window()

    def load(self):
        try:
            return Appearance(
                str(self.settings.value("appearance/mode", "light")),
                str(self.settings.value("appearance/accent", "")),
            )
        except ValueError:
            return Appearance()

    def _owned(self, widget):
        parent = widget
        while parent is not None:
            if parent is self.window:
                return True
            parent = parent.parent()
        return False

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() in (QEvent.Type.Polish, QEvent.Type.Show) and not self._applying:
            if isinstance(obj, QWidget) and obj is not self.window and self._owned(obj):
                self._apply_surface_palette(obj)
                if event.type() == QEvent.Type.Show:
                    return False
                base = obj.styleSheet()
                if base:
                    if base == self.window.styleSheet():
                        base = self.base_style
                    obj.setProperty("appearanceBaseStyle", base)
                    obj.setStyleSheet(themed_style(base, self.current))
        return False

    def _apply_surface_palette(self, widget):
        # Stylesheet-owned containers can shadow inherited Base. Canvas painters
        # and item views need the active surface even when opened after a switch.
        palette = widget.palette()
        for role in (QPalette.ColorRole.Base, QPalette.ColorRole.AlternateBase,
                     QPalette.ColorRole.Highlight, QPalette.ColorRole.HighlightedText):
            palette.setColor(role, self._surface_palette.color(role))
        if palette != widget.palette():
            widget.setPalette(palette)

    def apply(self, value, *, save=False):
        self.current = value
        self._applying = True
        try:
            palette = QPalette()
            if value.mode == "dark":
                for role, color in (
                    (QPalette.ColorRole.Window, "#202023"),
                    (QPalette.ColorRole.Base, "#29292e"),
                    (QPalette.ColorRole.AlternateBase, "#333338"),
                    (QPalette.ColorRole.Button, "#333338"),
                    (QPalette.ColorRole.Mid, "#57575f"),
                    (QPalette.ColorRole.PlaceholderText, "#b7b6c1"),
                    (QPalette.ColorRole.Text, "#f2f1f5"),
                    (QPalette.ColorRole.WindowText, "#f2f1f5"),
                    (QPalette.ColorRole.ButtonText, "#f2f1f5"),
                    (QPalette.ColorRole.ToolTipBase, "#29292e"),
                    (QPalette.ColorRole.ToolTipText, "#f2f1f5"),
                ):
                    palette.setColor(role, QColor(color))
            else:
                palette.setColor(QPalette.ColorRole.Window, QColor("#ffffff"))
                palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
                palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#f1f5f9"))
                palette.setColor(QPalette.ColorRole.Button, QColor("#eef3f4"))
                palette.setColor(QPalette.ColorRole.Mid, QColor("#ccd4dd"))
                palette.setColor(QPalette.ColorRole.Text, QColor("#17252a"))
                palette.setColor(QPalette.ColorRole.WindowText, QColor("#17252a"))
                palette.setColor(QPalette.ColorRole.ButtonText, QColor("#17252a"))
                palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#526b70"))
                palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#ffffff"))
                palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#17252a"))
            palette.setColor(QPalette.ColorRole.Highlight, QColor(value.accent))
            palette.setColor(
                QPalette.ColorRole.HighlightedText, QColor(contrast_text(QColor(value.accent)))
            )
            self._surface_palette = palette
            self.window.setProperty("workflowCanvasPalette", palette)
            self.window.setStyleSheet(themed_style(self.base_style, value))
            self.window.setPalette(palette)
            for widget in QApplication.allWidgets():
                if widget is self.window or not self._owned(widget):
                    continue
                base = widget.property("appearanceBaseStyle")
                if base:
                    widget.setStyleSheet(themed_style(str(base), value))
                if widget.isWindow():
                    widget.setPalette(palette)
                else:
                    self._apply_surface_palette(widget)
            if save:
                self.settings.setValue("appearance/mode", value.mode)
                self.settings.setValue("appearance/accent", value.accent.lower())
                self.settings.sync()
        finally:
            self._applying = False

    def show_dialog(self):
        original = self.current
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Appearance")
        dialog.setMinimumWidth(340)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        mode = QComboBox()
        mode.addItems(["Light", "Dark"])
        mode.setCurrentIndex(original.mode == "dark")
        color = QPushButton(original.accent)
        selected = ["" if original.accent == _DEFAULT_ACCENTS[original.mode] else original.accent]

        def preview():
            palette_mode = "dark" if mode.currentIndex() else "light"
            self.apply(Appearance(palette_mode, selected[0]))
            color.setText(self.current.accent)

        def choose():
            value = QColorDialog.getColor(QColor(self.current.accent), dialog, "Accent color")
            if value.isValid():
                selected[0] = value.name()
                preview()

        color.clicked.connect(choose)
        mode.currentIndexChanged.connect(preview)
        form.addRow("Theme", mode)
        form.addRow("Accent color", color)
        layout.addLayout(form)
        reset = QPushButton("Restore default appearance")

        def defaults():
            selected[0] = ""
            mode.setCurrentIndex(0)
            preview()

        reset.clicked.connect(defaults)
        layout.addWidget(reset)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.apply(self.current, save=True)
            else:
                self.apply(original)
        finally:
            dialog.deleteLater()
