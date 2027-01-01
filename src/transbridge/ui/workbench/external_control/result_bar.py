# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compact, keyboard-accessible caption above the original workbench table."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from transbridge.ui.foundation.components import ComponentDensity, ComponentKind, ComponentStyle, ElidedLabel
from transbridge.ui.foundation.components.review import literal_tooltip


class ResultBar(QWidget):
    exit_requested = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setAccessibleName("脚本分析结果")
        self.caption = ElidedLabel(parent=self)
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.indicator = QLabel(self)
        self.indicator.setTextFormat(Qt.TextFormat.PlainText)
        self.button = QPushButton("退出结果", self)
        self.button.setAccessibleName("退出结果并恢复原工作台视图")
        ComponentStyle.apply_static(self.button, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self.button.clicked.connect(self.exit_requested.emit)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.addWidget(self.caption, 1)
        layout.addWidget(self.indicator)
        layout.addWidget(self.button)
        self.hide()

    def update_result(self, title: str, *, total: int, visible: int, stale: bool):
        self.set_message(title)
        count = f"{total} 条" if visible == total else f"显示 {visible} / {total} 条"
        self.indicator.setText(f"结果已过期 · {count}" if stale else count)
        self.button.setText("退出结果")
        self.button.setAccessibleName("退出结果并恢复原工作台视图")
        self.show()

    def set_message(self, message):
        self.caption.set_full_text(" ".join(message.splitlines()))
        self.caption.setToolTip(literal_tooltip(message))

    def show_notice(self, message):
        self.set_message(message)
        self.indicator.clear()
        self.button.setText("关闭")
        self.button.setAccessibleName("关闭视图恢复提示")
        self.show()
