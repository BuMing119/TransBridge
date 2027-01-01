# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Open the local log root without reading or sharing its contents."""

import logging
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QMessageBox, QWidget

from transbridge.application.local_logs import runtime
from transbridge.application.local_logs.guide import ensure_guide
from transbridge.application.local_logs.protection import check_directory
from transbridge.config.storage_location import StorageLocationError
from transbridge.paratranz.config_manager import ParatranzConfig


def open_log_folder(parent: QWidget) -> None:
    directory = runtime.log_root()
    try:
        if directory is None:
            directory = Path(ParatranzConfig.get_data_dir()) / "log"
        check_directory(directory, directory, create=True)
    except (OSError, ValueError, StorageLocationError):
        logging.getLogger(__name__).exception("Log directory inaccessible")
        _warning(parent, "无法访问日志文件夹，部分日志可能没有保存。请检查文件夹权限和可用空间。", directory)
        return
    try:
        ensure_guide(directory)
    except OSError:
        runtime.report_missing()
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
        _warning(parent, "系统未能打开日志文件夹。可以复制以下位置，在文件管理器中打开。", directory)
    elif runtime.logging_incomplete():
        _warning(parent, "部分日志可能没有保存。请检查文件夹权限和可用空间。", directory)


def _warning(parent: QWidget, message: str, directory: Path | None) -> None:
    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Warning)
    dialog.setWindowTitle("日志文件夹")
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(message)
    if directory is not None:
        dialog.setInformativeText(str(directory))
    dialog.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
    )
    close = dialog.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(close)
    dialog.setEscapeButton(close)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.open()
