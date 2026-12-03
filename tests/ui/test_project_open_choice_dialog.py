"""A still-open project mode picker follows the application palette and logical DPI."""

from types import SimpleNamespace

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication, QLabel

from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.components import ElidedLabel
from transbridge.ui.foundation.tabler_icons import tabler_pixmap
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.shell.project_open_choice_dialog import ProjectOpenChoiceDialog

_APP = QApplication.instance() or QApplication([])


def test_open_picker_updates_icons_on_live_theme_change_and_exposes_full_path():
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(_APP, create_builtin_registry(), preferences)
    service.start()
    path = "D:/projects/" + "similar-project/" * 16 + "source.json"
    dialog = ProjectOpenChoiceDialog("OtherMod", path)
    try:
        dialog.show()
        dialog.resize(420, dialog.height())
        _APP.processEvents()

        assert dialog.width() == 420
        path_label = next(label for label in dialog.findChildren(ElidedLabel) if label.full_text == path)
        assert path_label.toolTip() == path_label.accessibleDescription() == path
        assert path_label.text() != path
        assert dialog.current_window_button.hasFocus()
        icons = [label for label in dialog.findChildren(QLabel) if not label.pixmap().isNull()]
        assert len(icons) == 5
        before = [icon.pixmap().toImage() for icon in icons]
        service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
        _APP.processEvents()
        assert all(icon.pixmap().toImage() != previous for icon, previous in zip(icons, before))
        for icon, name, size, role in zip(
            icons,
            ("folder", "home", "chevron-right", "plus", "chevron-right"),
            (26, 26, 20, 26, 20),
            (
                QPalette.ColorRole.Link,
                QPalette.ColorRole.Link,
                QPalette.ColorRole.Text,
                QPalette.ColorRole.Link,
                QPalette.ColorRole.Text,
            ),
        ):
            expected = tabler_pixmap(name, size, icon.palette().color(role), dpr=icon.devicePixelRatioF())
            assert icon.pixmap().toImage() == expected.toImage()
            assert icon.pixmap().devicePixelRatio() == icon.devicePixelRatioF()
        assert dialog.current_window_button.hasFocus()
    finally:
        dialog.close()
        service.close()
