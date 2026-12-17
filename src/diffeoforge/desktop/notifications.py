"""Desktop notifications for finished work and decisions that need a researcher."""

import weakref
from time import monotonic

from PySide6.QtCore import QEvent, QObject, Qt, Slot
from PySide6.QtWidgets import QApplication, QMessageBox, QStyle, QSystemTrayIcon, QWidget
from shiboken6 import isValid

_BANNER_SECONDS = 10


def _in_foreground() -> bool:
    """Any focused DF window counts. Qt can keep a minimized window active."""
    if QApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
        return False
    active = QApplication.activeWindow()
    if active is not None:
        return active.isVisible() and not active.isMinimized()
    focus = QApplication.focusWindow()
    return (focus is not None and focus.isVisible()
            and not (focus.windowStates() & Qt.WindowState.WindowMinimized))


class _DecisionPrompts(QObject):
    @Slot(int)
    def _answered(self, _result):
        self.sender()._df_announced = False

    def eventFilter(self, watched, event):  # noqa: N802
        if (event.type() == QEvent.Type.Show and isinstance(watched, QMessageBox)
                and len(watched.buttons()) > 1 and not getattr(watched, "_df_announced", False)):
            # Restoring a minimized dialog can emit Show again for the same question.
            if not hasattr(watched, "_df_announced"):
                watched.finished.connect(self._answered)
            watched._df_announced = True
            # Two independent questions may have the same generic window title.
            notify(watched, "Decision needed", watched.windowTitle(), event_key=object())
        return False


def install_decision_notifications(app: QApplication) -> None:
    if not hasattr(app, "_df_decision_prompts"):
        app._df_decision_prompts = _DecisionPrompts(app)
        app.installEventFilter(app._df_decision_prompts)


class _WindowTray(QSystemTrayIcon):
    def __init__(self, owner: QWidget):
        icon = owner.windowIcon()
        if icon.isNull():
            icon = owner.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation)
        super().__init__(icon, owner)
        self.setToolTip("DiffeoForge")
        self.target = weakref.ref(owner)
        self.messageClicked.connect(self.open_window)

    @Slot()
    def open_window(self):
        target = self.target()
        if target is None or not isValid(target) or not target.isVisible():
            target = self.parent()
        modal = QApplication.activeModalWidget()
        if modal is not None:
            target = modal
        for window in (self.parent(), target):
            if window.isMinimized():
                window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        target.raise_()
        target.activateWindow()


def notify(widget: QWidget, title: str, message: str, *, warning: bool = False,
           event_key=None) -> bool:
    """Return whether a background cue was requested or already covered this event."""
    if _in_foreground():
        return False
    target = widget.window()
    owner = target
    while owner.parentWidget() is not None:
        owner = owner.parentWidget().window()
    # Coalesce repeated deliveries while the original banner is on screen.
    # Distinct review requests can have identical text.
    now = monotonic()
    recent = getattr(owner, "_df_recent_notices", {})
    recent = {key: expiry for key, expiry in recent.items() if expiry > now}
    key = (title, message, warning, event_key)
    if key in recent:
        return True
    recent[key] = now + _BANNER_SECONDS
    owner._df_recent_notices = recent
    windows = QApplication.platformName() == "windows"
    if windows:
        # A delivered Windows banner can vanish before the user sees it.
        # The main window owns the taskbar button, even for modal pilot work.
        QApplication.alert(owner, 0)
    if not QSystemTrayIcon.isSystemTrayAvailable() or not QSystemTrayIcon.supportsMessages():
        if not windows:
            QApplication.alert(target, _BANNER_SECONDS * 1000)
        return True
    tray = getattr(owner, "_task_notification_tray", None)
    if tray is None:
        tray = owner._task_notification_tray = _WindowTray(owner)
    tray.target = weakref.ref(target)
    tray.show()
    icon = (QSystemTrayIcon.MessageIcon.Warning if warning
            else QSystemTrayIcon.MessageIcon.Information)
    tray.showMessage(f"DiffeoForge · {title}", message, icon, _BANNER_SECONDS * 1000)
    return True
