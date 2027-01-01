# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Verify Nexus accounts in a worker and stage independent offline package preferences."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
)

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.privacy import safe_detail
from transbridge.config.nexus import NexusConfig, NexusPreferences, VerifiedConnection
from transbridge.ui.foundation.accessibility import update_accessible_state
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.nexus.presentation import action, badge, heading, note, section, set_badge
from transbridge.ui.workers import ApiWorker

from .draft import NexusSettingsDraft
from .page_common import SettingsPage, password_editor


def _verify(config: NexusConfig, key: str, generation: int) -> VerifiedConnection | str:
    try:
        return config.verify(key, generation=generation)
    except NexusError as exc:
        # The API boundary supplies safe messages. Do not pass an exception chain to a worker log.
        message = str(exc)
        return "请检查密钥后重试。" if key and key in message else safe_detail(message)
    except Exception:
        return "无法验证账号，请检查网络和本机保存的密钥。"


class NexusSettingsPage(SettingsPage):
    def __init__(self, draft: NexusSettingsDraft, parent=None) -> None:
        super().__init__(parent)
        self._draft = draft
        self._worker: ApiWorker | None = None
        self._closed = False
        self._revision = self._checking = 0
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 12, 8)
        root.setSpacing(16)
        self._build_account(root)
        self._build_packages(root)
        root.addStretch()
        self.key_edit.textChanged.connect(self._invalidate)
        self.disconnect_check.toggled.connect(self._invalidate)
        self.refresh_account()

    def _build_account(self, root: QVBoxLayout) -> None:
        card, content = section(hero=True)
        root.addWidget(card)
        title = QHBoxLayout()
        self.account_label = heading("Nexus Mods")
        self.account_label.setTextFormat(Qt.TextFormat.PlainText)
        self.connection_badge = badge()
        self.connection_badge.setAccessibleName("Nexus Mods 连接状态")
        title.addWidget(self.account_label, 1)
        title.addWidget(self.connection_badge, alignment=Qt.AlignmentFlag.AlignTop)
        content.addLayout(title)

        self._connection = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.key_edit = password_editor(False, parent=card)
        self.key_edit.setAccessibleName("Nexus Mods API Key")
        self.test_button = action("验证密钥", self._start, icon="circle-check")
        self._connection.addWidget(self.key_edit)
        self._connection.addWidget(self.test_button)
        content.addLayout(self._connection)

        self.test_status = note()
        self.test_status.setTextFormat(Qt.TextFormat.PlainText)
        self.test_status.setAccessibleName("Nexus Mods 验证结果")
        content.addWidget(self.test_status)
        security = QHBoxLayout()
        self._notice = note(self._draft.source.connection_restriction or "密钥保存在本机，限自用和测试。")
        security.addWidget(self._notice, 1)
        self.disconnect_check = QCheckBox("断开连接", card)
        security.addWidget(self.disconnect_check)
        content.addLayout(security)

    def _build_packages(self, root: QVBoxLayout) -> None:
        files = QVBoxLayout()
        files.setSpacing(10)
        files.addWidget(heading("下载与打包"))
        self._paths = QFormLayout()
        self._paths.setVerticalSpacing(8)
        self._paths.setHorizontalSpacing(14)
        self._paths.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        files.addLayout(self._paths)
        prefs = self._draft.preferences
        self.download_edit = self._directory("原版下载到", "选择原版下载文件夹", prefs.download_dir, "每次询问")
        self.output_edit = self._directory("汉化包存到", "选择汉化包文件夹", prefs.output_dir, "与第一个文件同目录")
        self.format_combo = ElidedComboBox(self)
        ComponentStyle.apply_static(self.format_combo, ComponentKind.INPUT)
        self.format_combo.addItem("ZIP", "zip")
        self.format_combo.addItem("7z", "7z")
        self.format_combo.setCurrentIndex(self.format_combo.findData(prefs.archive_format))
        self.format_combo.setAccessibleName("默认压缩格式")
        self.format_combo.setMaximumWidth(150)
        self._paths.addRow("压缩格式", self.format_combo)
        root.addLayout(files)

        publishing = QVBoxLayout()
        publishing.addWidget(heading("发布默认选项"))
        self._options = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._options.setSpacing(12)
        self.archive_check = QCheckBox("归档旧版本", self)
        self.archive_check.setChecked(prefs.archive_previous)
        self.sync_check = QCheckBox("同步页面版本号", self)
        self.sync_check.setChecked(prefs.sync_version)
        self._options.addWidget(self.archive_check)
        self._options.addWidget(self.sync_check)
        self._options.addStretch()
        publishing.addLayout(self._options)
        root.addLayout(publishing)

    def _directory(self, label: str, prompt: str, value: str, placeholder: str) -> QLineEdit:
        edit = QLineEdit(value, self)
        edit.setAccessibleName(label)
        edit.setPlaceholderText(placeholder)
        ComponentStyle.apply_static(edit, ComponentKind.INPUT)

        def choose() -> None:
            path = QFileDialog.getExistingDirectory(self, prompt, edit.text())
            if path:
                edit.setText(path)

        browse = action("选择…", choose, icon="folder")
        browse.setAccessibleName(prompt)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(edit, 1)
        row.addWidget(browse)
        self._paths.addRow(label, row)
        return edit

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        narrow = event.size().width() < 400
        direction = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        self._connection.setDirection(direction)
        self._options.setDirection(direction)
        policy = QFormLayout.RowWrapPolicy
        self._paths.setRowWrapPolicy(policy.WrapAllRows if narrow else policy.WrapLongRows)

    def refresh_account(self) -> None:
        config = self._draft.source
        account = config.account
        self.account_label.setText(account.name if account else "Nexus Mods")
        self.account_label.setToolTip(f"Nexus Mods 账号编号 {account.account_id}" if account else "")
        self.key_edit.clear()
        self.key_edit.setPlaceholderText("输入新密钥可更换账号" if account else "粘贴个人密钥（API Key）")
        self.disconnect_check.setChecked(False)
        self.disconnect_check.setEnabled(account is not None)
        self.disconnect_check.setVisible(account is not None)
        self._invalidate()
        if config.load_error:
            self._status("读取失败", "error", config.load_error)
            self.setEnabled(False)

    def _invalidate(self) -> None:
        self._revision += 1
        self._draft.verified = None
        disconnect = self.disconnect_check.isChecked()
        source = self._draft.source
        enabled = not disconnect and not source.connection_restriction and not source.load_error
        self.key_edit.setEnabled(enabled)
        self.key_edit.setVisible(enabled)
        self.test_button.setVisible(enabled)
        self._notice.setVisible(not disconnect)
        self._sync_button()
        if disconnect:
            self._status("待断开", "warning", "点击「应用」断开连接。工程关联和发布记录会保留。")
        elif source.connection_restriction:
            message = "仍可离线打包和查看本机记录。" if source.account else "仍可离线打包。"
            self._status("仅离线", "neutral", message)
        elif self.key_edit.text().strip():
            self._status("待验证", "info")
        elif source.account:
            self._status("已连接", "success")
        else:
            self._status("未连接", "neutral")

    def _sync_button(self) -> None:
        has_key = bool(self.key_edit.text().strip())
        available = self._draft.source.account is not None or has_key
        action_text = "验证连接" if self._draft.source.account and not has_key else "验证密钥"
        self.test_button.setText(action_text)
        self.test_button.setAccessibleName(action_text)
        self.test_button.setEnabled(available and self._worker is None and self.key_edit.isEnabled())
        self.test_button.setToolTip("" if available else "请先输入个人密钥")

    def _status(self, status: str, tone: str, message: str = "") -> None:
        set_badge(self.connection_badge, status, tone)
        self.test_status.setText(message)
        self.test_status.setVisible(bool(message))
        update_accessible_state(self.connection_badge, status)
        update_accessible_state(self.test_status, message or status)

    def _start(self) -> None:
        if self._closed or self._worker is not None:
            return
        self._draft.verified = None
        self._checking = self._revision
        worker = ApiWorker(
            _verify,
            self._draft.source,
            self.key_edit.text().strip(),
            self._draft.generation,
            route_http_errors=False,
            report_api_status=False,
        )
        self._worker = worker
        worker.result.connect(self._receive)
        worker.finished.connect(self._finished)
        self._sync_button()
        self._status("正在验证", "info")
        worker.start()

    def _receive(self, result: VerifiedConnection | str) -> None:
        if self._closed or self._revision != self._checking:
            return
        if not self._draft.source.is_current(self._draft.generation):
            self._status("账号已变更", "warning", "请重新打开设置。")
        elif isinstance(result, VerifiedConnection):
            self._draft.verified = result
            if self.key_edit.text().strip():
                self._status("已验证", "success", f"点击「应用」连接账号「{result.account.name}」。")
            else:
                self._status("连接正常", "success")
        else:
            self._status("验证失败", "error", result)

    def _finished(self) -> None:
        self._worker = None
        if not self._closed:
            self._sync_button()

    def apply_to_draft(self) -> None:
        draft = self._draft
        draft.disconnect = self.disconnect_check.isChecked()
        draft.replacing = bool(self.key_edit.text().strip()) and not draft.disconnect
        draft.error = "请等待账号验证完成。" if self._worker and not draft.disconnect else ""
        try:
            draft.preferences = NexusPreferences(
                self.download_edit.text().strip(),
                self.output_edit.text().strip(),
                self.format_combo.currentData(),
                self.archive_check.isChecked(),
                self.sync_check.isChecked(),
            )
        except ValueError as exc:
            draft.error = str(exc)

    def dispose(self) -> None:
        self._closed = True
        self.key_edit.clear()
        self._draft.verified = None
