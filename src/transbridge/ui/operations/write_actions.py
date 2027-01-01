# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""File actions shared by the export window and task history."""

from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QDialogButtonBox, QMenu, QMessageBox

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle

from .preflight_view import OperationObjectStatus, PreflightCheckStatus
from .runtime_adapter import operation_object_results


def needs_result_view(result):
    """Keep the original submit button away from batches and uncertain writes."""
    return (
        isinstance(result.value, dict)
        and result.value.get("is_batch")
        or any(item.code == "WRITE_BATCH_RESULTS" for item in result.diagnostics)
        or any(item.status is OperationObjectStatus.UNKNOWN for item in operation_object_results(result))
    )


def add_package_action(buttons, facade, ref, actor):
    resolve = getattr(facade, "result_action", None)
    if resolve is None or (action := resolve(ref, actor)) is None:
        return None
    button = buttons.addButton(action.label, QDialogButtonBox.ButtonRole.ActionRole)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    button.setAutoDefault(False)

    def handoff():
        if (
            action.warning
            and QMessageBox.question(
                buttons,
                "核对安装包",
                action.warning,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        # A window-modal export must release its parent before opening the next window.
        buttons.window().accept()
        action.run()

    button.clicked.connect(handoff)
    return button


def add_write_actions(buttons, result, facade, ref, actor, *, allow_retry=True, retry_requested=None):
    actions = []

    def button(label):
        action = buttons.addButton(label, QDialogButtonBox.ButtonRole.ActionRole)
        ComponentStyle.apply_static(action, ComponentKind.BUTTON)
        action.setAutoDefault(False)
        actions.append(action)
        return action

    def open_directory(directory):
        if not directory.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
            QMessageBox.warning(buttons, "无法打开输出位置", f"请检查目录是否存在并可访问。\n{directory}")

    objects = operation_object_results(result)
    paths = (*result.artifact_refs, *(item.object_ref for item in objects))
    folders = tuple(dict.fromkeys(Path(path).parent for path in paths if path and Path(path).is_absolute()))
    if folders:
        location = button("打开输出位置")
        if len(folders) == 1:
            location.clicked.connect(lambda: open_directory(folders[0]))
        else:
            menu = QMenu(location)
            for folder in folders:
                menu.addAction(str(folder).replace("&", "&&"), lambda checked=False, path=folder: open_directory(path))
            location.setMenu(menu)

    def start_retry():
        retry.setEnabled(False)
        if not facade.can_retry_write(ref, actor):
            QMessageBox.information(buttons, "无法重试", "原输入已失效或已重试，请查看最新结果并核对来源文件。")
            return
        dialog = retry_requested() if retry_requested is not None else facade.retry_write(ref, actor)
        if dialog is not None:

            def refresh():
                if not sip.isdeleted(retry):
                    available = facade.can_retry_write(ref, actor)
                    retry.setEnabled(available)
                    retry.setVisible(available)

            dialog.finished.connect(refresh)

    if handoff := add_package_action(buttons, facade, ref, actor):
        actions.append(handoff)
    if allow_retry and getattr(facade, "can_retry_write", lambda *_args: False)(ref, actor):
        retry = button("重试失败的文件")
        retry.clicked.connect(start_retry)
    return actions


def requires_overwrite(result):
    remaining = [item for item in result.checks if item.status is not PreflightCheckStatus.PASSED]
    return any("OVERWRITE" in item.check_id for item in remaining) and not any(
        item.status is PreflightCheckStatus.BLOCKED and "OVERWRITE" not in item.check_id for item in remaining
    )


def confirm_overwrite(parent, result):
    paths = [path for path, fingerprint in result.target_fingerprints if fingerprint.exists]
    question = f"替换以下 {len(paths)} 个文件？替换前会创建备份。" if paths else "替换已有文件？替换前会创建备份。"
    if len(paths) > 5 or sum(map(len, paths)) > 350:
        dialog = QMessageBox(
            QMessageBox.Icon.Question, "文件已存在", question + "请展开详细信息核对文件。", parent=parent
        )
        dialog.setDetailedText("\n".join(paths))
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        return dialog.exec() == QMessageBox.StandardButton.Yes
    return (
        QMessageBox.question(
            parent,
            "文件已存在",
            "\n".join((question, *paths)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        == QMessageBox.StandardButton.Yes
    )
