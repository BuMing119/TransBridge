# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Full-text fields and dictionary lookup for the entry editor."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QSplitter, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import style_readonly_field


class _LookupTextEdit(QPlainTextEdit):
    lookup_requested = pyqtSignal(str)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 - Qt override
        query = self.textCursor().selectedText().replace("\u2029", "\n").strip()
        if not query:
            super().contextMenuEvent(event)
            return
        menu = self.createStandardContextMenu(event.pos())
        menu.addSeparator()
        action = menu.addAction("查询词典…")
        event.accept()
        chosen = menu.exec(event.globalPos())
        menu.deleteLater()
        if chosen is action:
            self.lookup_requested.emit(query)


class EntryTextFields(QSplitter):
    def __init__(self, copy_button, use_button, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setProperty("tbReviewSplitter", True)
        self.original = _LookupTextEdit()
        style_readonly_field(self.original)
        self.original.setAccessibleName("完整原文（只读）")
        self.original.setPlaceholderText("原文（只读）")
        self.translation = _LookupTextEdit()
        ComponentStyle.apply_static(self.translation, ComponentKind.INPUT)
        self.translation.setAccessibleName("译文草稿")
        self.char_count_label = QLabel("0 → 0 字")
        self.char_count_label.setProperty("tbSecondary", "true")
        self.original_label = self._add_field("原文（只读）", self.original, (copy_button, use_button))
        self.translation_label = self._add_field("译文草稿", self.translation, (self.char_count_label,))
        self.setChildrenCollapsible(False)
        self.setSizes([400, 600])

    def _add_field(self, title, editor, actions):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.setSpacing(6)
        label = QLabel(title)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setBuddy(editor)
        header.addWidget(label)
        header.addStretch(1)
        for action in actions:
            header.addWidget(action)
        layout.addLayout(header)
        layout.addWidget(editor, 1)
        self.addWidget(panel)
        return label
