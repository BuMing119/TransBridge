# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind the start page's workspace shortcuts to their existing desktop services."""

import logging
from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices

from transbridge.config.ui_preferences import ThemeMode
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference


def toggle_workspace_theme(theme, show_message) -> None:
    snapshot = theme.snapshot()
    mode = ThemeMode.LIGHT if snapshot.effective_scheme == ThemeScheme.DARK else ThemeMode.DARK
    result = theme.set_preference(ThemePreference(mode, snapshot.theme_id), persist=True)
    failed = result.status in {ThemeApplyStatus.FAILED, ThemeApplyStatus.FALLBACK}
    if failed or not result.persisted:
        logging.getLogger(__name__).warning("Workspace theme change: %s", result.diagnostics)
        current = theme.snapshot()
        scheme = "深色" if current.effective_scheme == ThemeScheme.DARK else "浅色"
        reason = "未能切换到所选主题" if failed else "未能保存配色"
        show_message(f"{reason}，当前使用{scheme}主题。", error=True)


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
        toggle_workspace_theme(host.ui_foundation.theme, host.show_message)

    view.open_directory_requested.connect(open_directory)
    view.project_settings_requested.connect(open_settings)
    view.set_theme_switch_available(host.ui_foundation is not None)
    if host.ui_foundation is not None:
        view.toggle_theme_requested.connect(toggle_theme)
