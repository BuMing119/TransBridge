# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Show the start and filename of a long path until the user edits it."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QLineEdit, QStyle, QStyleOptionFrame, QStylePainter

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import literal_tooltip


class ArchivePath(QLineEdit):
    def __init__(self, label, parent=None):
        super().__init__(parent)
        self.setAccessibleName(label)
        self.setClearButtonEnabled(True)
        self.textChanged.connect(self._update_tooltip)
        ComponentStyle.apply_static(self, ComponentKind.INPUT)

    def _update_tooltip(self, path: str):
        self.setToolTip(literal_tooltip(path))

    def paintEvent(self, event):  # noqa: N802 - Qt override
        if self.hasFocus() or self.hasSelectedText() or not self.text():
            return super().paintEvent(event)
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        content = self.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, self)
        content.adjust(2, 0, -self.height(), 0)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, max(0, content.width()))
        if text == self.text():
            return super().paintEvent(event)
        painter = QStylePainter(self)
        painter.drawPrimitive(QStyle.PrimitiveElement.PE_PanelLineEdit, option)
        painter.drawItemText(
            content, Qt.AlignmentFlag.AlignVCenter, option.palette, self.isEnabled(), text, QPalette.ColorRole.Text
        )
        painter.end()
