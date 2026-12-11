# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLayout, QPushButton, QVBoxLayout

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, WrappingLabel
from transbridge.ui.foundation.components.review import style_dialog_buttons


class ProjectDialog(QDialog):
    def __init__(self, parent, context, title: str, *, fixed_variant: bool = False) -> None:
        super().__init__(parent)
        self.context = context
        self.project_id = context.active_project_id
        self.scope = context.active_version_identity if fixed_variant else None
        self._closed = False
        self._detached = False
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(540, 360)
        self._layout = QVBoxLayout(self)
        self._target = WrappingLabel(parent=self)
        self._target.setAccessibleName("当前操作对象")
        self._layout.addWidget(self._target)
        self._status = WrappingLabel(parent=self)
        self._status.setAccessibleName("操作状态")
        self._layout.addWidget(self._status)
        self._context_timer = QTimer(self)
        self._context_timer.setSingleShot(True)
        self._context_timer.timeout.connect(self.refresh)
        context.project_changed.connect(self._queue_refresh)
        context.variant_changed.connect(self._queue_refresh)
        context.workspace_changed.connect(self._queue_refresh)
        context.project_editability_changed.connect(self._queue_refresh)
        self.finished.connect(self._mark_closed)
        self.refresh_target_label()

    @property
    def disposed(self) -> bool:
        return self._closed or sip.isdeleted(self)

    def _mark_closed(self) -> None:
        self._closed = True

    def _queue_refresh(self, *_args) -> None:
        if self.disposed:
            return
        self._detached = self._detached or not self.targets_current_scope()
        if self.unavailable_reason():
            self.refresh()
        else:
            self._context_timer.start(0)

    def targets_current_scope(self) -> bool:
        return not self._detached and self._is_bound_scope()

    def _is_bound_scope(self) -> bool:
        return self.context.active_project_id == self.project_id and (
            self.scope is None or self.context.active_version_identity == self.scope
        )

    def unavailable_reason(self) -> str:
        if not self.targets_current_scope():
            return "当前工程或翻译版本已切换，请重新打开此窗口。"
        if self.context.project_opening:
            return "正在加载工作台，请稍候。"
        if self.context.project_view_failed:
            return "工作台未能加载，请重新打开工程。"
        return ""

    def refresh_target_label(self) -> None:
        project = self.context.project_name or "未命名工程"
        if self.scope is None:
            self._target.setText(f"工程 · {project}")
        else:
            variant = next(
                (str(item["name"]) for item in self.context.project_variants if item["id"] == self.scope[1]),
                self.scope[1],
            )
            self._target.setText(f"工程 · {project}\n翻译版本 · {variant}")

    def set_status(self, message: str) -> None:
        self._status.setText(message)
        self._status.setVisible(bool(message))

    def add_close_button(self) -> None:
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        style_dialog_buttons(close)
        close.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        close.rejected.connect(self.reject)
        self._layout.addWidget(close)

    def button(self, row: QLayout, text: str, callback) -> QPushButton:
        button = QPushButton(text, self)
        ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        button.clicked.connect(callback)
        row.addWidget(button)
        return button
