# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Persistent, keyboard-accessible mode selection in the application header."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton


class WorkspaceModeSwitch(QFrame):
    simple_requested = pyqtSignal(bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.setAccessibleName("界面模式")
        self.setObjectName("shellModeSelector")
        buttons = QHBoxLayout(self)
        buttons.setContentsMargins(3, 3, 3, 3)
        buttons.setSpacing(2)
        self.group = QButtonGroup(self)
        for simple, name, text in ((False, "shellStandardMode", "标准模式"), (True, "shellSimpleMode", "简易模式")):
            button = QPushButton(text, self)
            button.setObjectName(name)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(button, int(simple))
            buttons.addWidget(button)
        self.group.idClicked.connect(lambda index: self.simple_requested.emit(bool(index)))
        self.set_simple(False)

    def set_simple(self, simple: bool) -> None:
        self.group.button(int(simple)).setChecked(True)
