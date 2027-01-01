# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Window-owned external sharing controls, independent of the selected chat."""

import os

from PyQt6.QtCore import QUrl, pyqtSlot
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.workbench_api.scopes import GRANT_SECONDS
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.codex_launch import CodexLaunch, prepare_launch
from transbridge.ui.foundation.components import WrappingLabel, configure_dialog, make_primary_button, make_separator
from transbridge.ui.windowing import show_and_activate
from transbridge.ui.workers import ApiWorker


class CodexDialog(QDialog):
    def __init__(self, bridge, parent=None) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("Codex 与工作台")
        self.resize(540, 470)
        self._bridge = bridge
        self._client = os.environ.get("TRANSBRIDGE_CODEX") != "0"
        self._worker = None
        self._pending: CodexLaunch | None = None
        self._displayed = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        self.status = WrappingLabel(bridge.status)
        layout.addWidget(self.status)
        layout.addWidget(make_separator())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        inner = QVBoxLayout(content)
        inner.setContentsMargins(0, 0, 8, 0)
        inner.setSpacing(10)
        self.target = WrappingLabel()
        inner.addWidget(self.target)
        self._add_permissions(inner)
        self.granted = WrappingLabel()
        inner.addWidget(self.granted)
        inner.addWidget(
            WrappingLabel(
                "查询到的内容可能交给外部模型。此授权仅限制工作台接口，脚本仍有宿主赋予的其他权限。"
                f"授权最多持续 {GRANT_SECONDS // 60} 分钟，关闭此面板会保留授权。断开后已交出的数据无法收回。"
            )
        )
        self.notice = WrappingLabel()
        inner.addWidget(self.notice)
        self._add_instructions(inner)
        inner.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        layout.addWidget(make_separator())
        actions = QHBoxLayout()
        self.review = QPushButton("审核建议")
        self.review.clicked.connect(bridge.review)
        self.history = QPushButton("操作历史")
        self.history.setVisible(self._edits)
        self.history.clicked.connect(bridge.history)
        self.revoke = QPushButton("断开并撤权")
        self.revoke.clicked.connect(bridge.disconnect)
        self.launch = make_primary_button("授权并打开 Codex" if self._client else "授权并生成命令")
        self.launch.clicked.connect(self._start)
        actions.addWidget(self.review)
        actions.addWidget(self.history)
        actions.addStretch()
        actions.addWidget(self.revoke)
        actions.addWidget(self.launch)
        layout.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        bridge.status_changed.connect(self._status_changed)

    def _add_permissions(self, outer) -> None:
        self.permissions = QWidget()
        layout = QVBoxLayout(self.permissions)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        line = QHBoxLayout()
        self.scope = QComboBox()
        self.scope.addItem("启动时选区", "selection")
        self.scope.addItem("当前筛选结果", "filtered")
        self.scope.addItem("当前来源", "source")
        label = QLabel("允许读取")
        label.setBuddy(self.scope)
        line.addWidget(label)
        line.addWidget(self.scope, 1)
        self.refresh = QPushButton("刷新范围")
        self.refresh.clicked.connect(self._refresh)
        line.addWidget(self.refresh)
        layout.addLayout(line)
        self.references = QCheckBox("允许查询有效术语和本来源关联对话")
        self.control = QCheckBox("允许筛选、选择、定位和展示结果")
        self.propose = QCheckBox("允许为选区提交建议，每批由我审核")
        self._edits = self._bridge.edits_enabled
        self.propose.setVisible(self._edits)
        layout.addWidget(self.references)
        layout.addWidget(self.control)
        layout.addWidget(self.propose)
        outer.addWidget(self.permissions)

    def _add_instructions(self, layout) -> None:
        self.manual = QWidget()
        box = QVBoxLayout(self.manual)
        box.setContentsMargins(0, 0, 0, 0)
        self.directory = QLineEdit()
        self.command = QLineEdit()
        for caption, field in (("工作区", self.directory), ("PowerShell 连接命令", self.command)):
            field.setReadOnly(True)
            label = QLabel(caption)
            label.setBuddy(field)
            box.addWidget(label)
            box.addWidget(field)
        layout.addWidget(self.manual)

    def present(self) -> None:
        self._status_changed(self._bridge.status)
        show_and_activate(self)

    def _refresh(self) -> None:
        self._displayed = self._bridge.describe()
        self.scope.setCurrentIndex(0)
        for permission in (self.control, self.references, self.propose):
            permission.setChecked(False)
        data = self._displayed
        error = data.get("error")
        self.target.setText(
            error
            or f"工作台工程　{data['project']}\n翻译版本　　{data['variant']}\n"
            f"当前来源　　{data['source']}\n启动选区　　{data['selection_count']} 条"
        )
        self.notice.clear()
        self._set_controls()

    def _set_controls(self) -> None:
        active = self._bridge.active
        ready = not self._displayed.get("error")
        for widget in (self.scope, self.control, self.references, self.propose):
            widget.setEnabled(not active and ready)
        self.permissions.setVisible(not active)
        if active:
            grants = [f"读取{self.scope.currentText()}"]
            if self.references.isChecked():
                grants.append("术语和本来源关联对话")
            if self.control.isChecked():
                grants.append("控制视图")
            if self.propose.isChecked():
                grants.append("提交建议")
            self.granted.setText("已授权　" + "、".join(grants))
        self.granted.setVisible(active)
        self.launch.setVisible(not active)
        self.launch.setEnabled(ready)
        self.revoke.setVisible(active)
        self.review.setVisible(active and self.propose.isChecked())
        self.history.setEnabled(ready)
        self.manual.setVisible(bool(self.command.text()))
        self.notice.setVisible(bool(self.notice.text()))

    def _status_changed(self, status: str) -> None:
        self.status.setText(f"工作台连接　{status}")
        if not self._bridge.active:
            self._worker = self._pending = None
            self.command.clear()
            self.directory.clear()
            self._refresh()
        else:
            self._open_when_ready(status)
            self._set_controls()

    def _start(self) -> None:
        if self._bridge.active:
            return
        if self._bridge.describe() != self._displayed:
            self._refresh()
            self.notice.setText("工作台范围已变化，请重新核对后授权。")
            self.notice.show()
            return
        try:
            launch_id = self._bridge.start(
                scope=self.scope.currentData(),
                control=self.control.isChecked(),
                references=self.references.isChecked(),
                propose=self._edits and self.propose.isChecked(),
            )
        except WorkbenchError as error:
            self._refresh()
            self.notice.setText(f"未能授权。{error.message} {error.next_step or '请检查当前工程和本机权限后重试。'}")
            self.notice.show()
            return
        self._set_controls()
        self._worker = ApiWorker(
            prepare_launch, self._displayed["project_id"], launch_id, route_http_errors=False, report_api_status=False
        )
        self._worker.result.connect(self._prepared)
        self._worker.exception.connect(self._failed)
        self._worker.start()

    @pyqtSlot(object)
    def _failed(self, error) -> None:
        if self.sender() is not self._worker:
            return
        self._bridge.disconnect()
        reason = str(error) if type(error) is ValueError else "请检查本地数据目录的读写权限。"
        self.notice.setText(f"无法准备工作区，已撤权。{reason}")
        self.notice.show()

    @pyqtSlot(object)
    def _prepared(self, handoff: CodexLaunch) -> None:
        if self.sender() is not self._worker or not self._bridge.active:
            return
        self._worker = None
        self._pending = handoff
        self._open_when_ready(self._bridge.status)
        self._set_controls()

    def _open_when_ready(self, status: str) -> None:
        # Both the private pipe and static workspace must finish initialising.
        if self._pending is None or not status.startswith("等待连接"):
            return
        handoff, self._pending = self._pending, None
        self.directory.setText(str(handoff.directory))
        self.command.setText(handoff.command)
        self.command.home(False)
        if self._client and QDesktopServices.openUrl(QUrl.fromEncoded(handoff.url.encode("ascii"))):
            hint = "请在 Codex 中核对工作区、信任目录后发送预填消息，再核对脚本并批准运行。"
        elif self._client:
            hint = "无法打开 Codex，请检查客户端和访问权限。可断开后重试，或手动连接。"
        else:
            hint = "已关闭自动打开 Codex。"
        self.notice.setText(hint + " 手动连接时，在下方目录中核对并运行命令。")
