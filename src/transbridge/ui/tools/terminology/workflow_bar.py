# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One compact, zero-shift explanation of the current stage and its next action."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel
from transbridge.ui.foundation.components.review import literal_tooltip


class _WorkflowDetailLabel(ElidedLabel):
    """Single-line elided detail label that exposes its full text for tests and tooltips."""

    def text(self) -> str:  # noqa: N802 - Qt override
        return self._full_text


class TerminologyWorkflowBar(QWidget):
    edit_requested = pyqtSignal()
    publish_requested = pyqtSignal()
    build_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = None
        self._pending = 0
        self._editing = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(32)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self.title = QLabel("正在读取术语状态…", self)
        self.title.setWordWrap(False)
        self.title.setProperty("tbTerminologySectionTitle", True)
        row.addWidget(self.title)

        self.detail = _WorkflowDetailLabel("", self)
        self.detail.setProperty("tbSecondary", True)
        self.detail.hide()
        row.addWidget(self.detail, 1)

        self.edit_button = QPushButton("继续编辑", self)
        ComponentStyle.apply_static(self.edit_button, ComponentKind.BUTTON)
        self.edit_button.setProperty("tbTerminologyPrimary", True)
        self.edit_button.clicked.connect(self.edit_requested)
        row.addWidget(self.edit_button)

        self.publish_button = QPushButton("应用到项目术语…", self)
        ComponentStyle.apply_static(self.publish_button, ComponentKind.BUTTON)
        self.publish_button.setProperty("tbTerminologyPrimary", True)
        self.publish_button.clicked.connect(self.publish_requested)
        row.addWidget(self.publish_button)

        self.build_button = QPushButton("重新提取术语…", self)
        ComponentStyle.apply_static(self.build_button, ComponentKind.BUTTON)
        self.build_button.setProperty("tbTerminologyPrimary", True)
        self.build_button.clicked.connect(self.build_requested)
        row.addWidget(self.build_button)

        self.build_button.hide()
        self.edit_button.hide()
        self.publish_button.hide()

    def render(self, state) -> None:
        self._state = state
        self.edit_button.hide()
        self.publish_button.setVisible(state.can_publish)
        self.build_button.hide()
        self.publish_button.setToolTip("检查本次变化并确认应用，之后用于项目翻译。")
        self.set_pending(self._pending)

    def set_pending(self, pending: int) -> None:
        self._pending = pending
        if self._state is None:
            return
        title, detail = self._state.display_copy(pending)
        self.title.setText("正在编辑术语" if self._editing and not pending else title)
        self.detail.set_full_text(detail)
        self.detail.setToolTip(literal_tooltip(detail))
        self.detail.setVisible(bool(detail))

    def set_editing(self, editing: bool) -> None:
        self._editing = editing
        self.set_pending(self._pending)


__all__ = ["TerminologyWorkflowBar"]
