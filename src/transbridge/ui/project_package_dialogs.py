# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""File selection and completion prompts for portable project imports."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState, configure_dialog


def choose_project_package(parent: QWidget) -> str:
    path, _ = QFileDialog.getOpenFileName(parent, "导入工程包", "", "TransBridge 工程包 (*.transbridge)")
    return path


class ImportedProjectDialog(QDialog):
    def __init__(self, name: str, parent: QWidget) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("导入完成")
        self.resize(440, 140)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        message = QLabel(self)
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.setText(f"{name} 已加入本地工程。现在打开吗？")
        message.setWordWrap(True)
        layout.addWidget(message, 1)
        footer = QHBoxLayout()
        footer.addStretch()
        later = QPushButton("稍后打开", self)
        later.clicked.connect(self.reject)
        open_now = QPushButton("现在打开", self)
        open_now.setDefault(True)
        open_now.clicked.connect(self.accept)
        for button in (later, open_now):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            footer.addWidget(button)
        ComponentStyle.apply_state(open_now, SemanticState.PRIMARY)
        open_now.setFocus()
        layout.addLayout(footer)
