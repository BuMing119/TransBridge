# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind the start page's workspace shortcuts to their existing desktop services."""

from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices

from transbridge.config.ui_preferences import ThemeMode
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference


def bind_start_page_actions(host) -> None:
    view = host.start_center

    def open_directory(project_file: str) -> None:
        directory = Path(project_file).parent
        if not directory.is_absolute() or not directory.is_dir():
            host.show_message("找不到这个工程的目录。", error=True)
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
            host.show_message(f"无法打开工程目录：{directory}", error=True)

    def open_settings() -> None:
        host.start_center_controller.show_workbench()
        host.workbench.project_bar.configuration_action.trigger()

    def toggle_theme() -> None:
        theme = host.ui_foundation.theme
        snapshot = theme.snapshot()
        mode = ThemeMode.LIGHT if snapshot.effective_scheme == ThemeScheme.DARK else ThemeMode.DARK
        result = theme.set_preference(ThemePreference(mode, snapshot.theme_id), persist=True)
        if result.status == ThemeApplyStatus.FAILED or not result.persisted:
            host.show_message("切换或保存主题失败：" + "、".join(result.diagnostics), error=True)

    view.open_directory_requested.connect(open_directory)
    view.project_settings_requested.connect(open_settings)
    view.set_theme_switch_available(host.ui_foundation is not None)
    if host.ui_foundation is not None:
        view.toggle_theme_requested.connect(toggle_theme)
