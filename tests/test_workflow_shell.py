"""Cross-page navigation, inspector bindings and native theme switching."""

import pytest

pytest.importorskip("PySide6")


def test_seven_pages_and_inspectors_share_navigation_and_theme(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from diffeoforge.desktop.appearance import Appearance
    from diffeoforge.desktop.widgets import DiffeoForgeWindow
    from diffeoforge.desktop.workflow_shell import TemplateThumbnail

    app = QApplication.instance() or QApplication([])
    window = DiffeoForgeWindow()
    window.resize(1360, 850)
    window.show()
    try:
        inspector = window.workflow_details
        assert window.page_stack.count() == inspector.stack.count() == 7
        assert window.findChild(QLabel, "productMark").pixmap().width() > 0
        assert window.findChild(QPushButton, "appearanceButton").text() == "Appearance"
        assert not hasattr(window, "process_recorder")
        thumbnail = inspector.findChild(TemplateThumbnail)
        window.template_edit.setText(str(tmp_path / "example.vtk"))
        assert thumbnail.isVisible()
        window.template_edit.clear()
        assert not thumbnail.isVisible()
        for mode in ("light", "dark"):
            window.appearance.apply(Appearance(mode))
            for index, step in enumerate(window.rail_steps):
                window.page_stack.setCurrentIndex(index)
                app.processEvents()
                title = window.page_stack.currentWidget().findChild(QLabel, "title")
                assert title.text() == step.property("stepLabel")
                assert inspector.stack.currentIndex() == index
        window.resize(1040, 760)
        app.processEvents()
        assert inspector.stack.isHidden()
        inspector.toggle.click()
        assert inspector.stack.isVisible()
        inspector.toggle.click()
        assert inspector.stack.isHidden()
    finally:
        window.close()
        app.processEvents()
