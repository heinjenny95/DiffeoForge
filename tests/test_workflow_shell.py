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


def test_details_paths_follow_project_and_template_changes(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel

    from diffeoforge.desktop.widgets import DiffeoForgeWindow

    app = QApplication.instance() or QApplication([])
    window = DiffeoForgeWindow()
    details = window.workflow_details
    try:
        old_template = str(tmp_path / "previous" / "template.vtk")
        window.template_edit.setText(old_template)
        template = next(
            label for label in details.stack.currentWidget().findChildren(QLabel)
            if label.toolTip() == old_template
        )
        window.template_edit.setText("replacement.vtk")
        assert template.text() == "replacement.vtk" and not template.toolTip()

        details.show_step(3)
        for project in ("first", "second"):
            path = tmp_path / project / "runs" / "run-01"
            window._reference_run_request = SimpleNamespace(destination=path)
            details.refresh()
            label = next(
                item for item in details.stack.currentWidget().findChildren(QLabel)
                if item.text() == "Run folder\nrun-01"
            )
            assert label.toolTip() == str(path)
    finally:
        window._reference_run_request = None
        window.close()
        window.deleteLater()
        app.processEvents()


def test_footer_actions_reflow_with_details_and_when_options_change(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPushButton

    from diffeoforge.desktop.widgets import DiffeoForgeWindow

    app = QApplication.instance() or QApplication([])
    window = DiffeoForgeWindow()
    window.show()
    try:
        message = "Could not load " + "A" * 180 + ".vtk"
        window.status_label.setText(message)
        window.data_status_label.setText(window.status_label.text())
        assert window.data_status_label.text() == message
        assert window.data_status_label.minimumSizeHint().width() < (
            window.data_status_label.fontMetrics().horizontalAdvance("A" * 80)
        )
        window.show_run_button.setText("Continue to supervised Deformetrica execution")
        window.new_project_instead_button.show()
        window.skip_reference_pilot_button.show()
        window.new_parameter_workflow_button.show()
        window.qc_more_iterations_button.show()
        window.result_qc_finalize_button.show()
        actions = (
            window.continue_parameter_button,
            window.create_button,
            window.show_run_button,
            window.start_atlas_button,
            window.registration_results_button,
            window.result_back_button,
        )
        # The offscreen platform may have only a wide fallback font. Leave
        # room for the widest individual button but not the entire row.
        narrow = max(900, max(button.sizeHint().width() for button in actions) + 540)
        for width in (narrow, 2600, narrow):
            window.resize(width, 700)
            app.processEvents()
            if window.workflow_details.stack.isHidden():
                window.workflow_details.toggle.click()
            for step, action in enumerate(actions):
                window.page_stack.setCurrentIndex(step)
                app.processEvents()
                footer = action.parentWidget()
                buttons = [
                    b for b in footer.findChildren(QPushButton) if b.isVisible()
                ]
                assert action in buttons
                for index, button in enumerate(buttons):
                    assert button.width() >= button.sizeHint().width(), button.text()
                    assert footer.rect().contains(button.geometry()), button.text()
                    assert all(
                        not button.geometry().intersects(other.geometry())
                        for other in buttons[:index]
                    )
                if step == 2:
                    center = action.geometry().center().y()
                    same_row = all(b.y() <= center < b.y() + b.height() for b in buttons)
                    assert same_row == (width > narrow)
            window.skip_reference_pilot_button.hide()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()
