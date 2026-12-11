# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Side-by-side, selectable full text for a single comparison."""

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .component_style import ComponentKind, ComponentStyle
from .review import style_readonly_field


class ReviewText(QWidget):
    """Keep unusually long lines out of Qt's layout while making every character reachable."""

    page_length = 16 * 1024

    def __init__(
        self, title: str, parent: QWidget | None = None, *, editor: QPlainTextEdit | QTextEdit | None = None
    ) -> None:
        super().__init__(parent)
        self._text = ""
        self.setMinimumWidth(0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(self)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.editor = QPlainTextEdit(self) if editor is None else editor
        style_readonly_field(self.editor)
        self.title.setBuddy(self.editor)
        layout.addWidget(self.title)
        layout.addWidget(self.editor, 1)
        self.pager = QWidget(self)
        row = QHBoxLayout(self.pager)
        row.setContentsMargins(0, 0, 0, 0)
        self.page = QSpinBox(self.pager)
        ComponentStyle.apply_static(self.page, ComponentKind.INPUT)
        self.page.setKeyboardTracking(False)
        self.page.setPrefix("第 ")
        self.page.valueChanged.connect(self._display_page)
        self.page.editingFinished.connect(self.page.interpretText)
        copy = QPushButton("复制全文", self.pager)
        ComponentStyle.apply_static(copy, ComponentKind.BUTTON)
        copy.setAutoDefault(False)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self._text))
        row.addWidget(self.page)
        row.addStretch(1)
        row.addWidget(copy)
        layout.addWidget(self.pager)
        self.pager.hide()
        self.set_title(title)

    def set_title(self, title: str) -> None:
        self.title.setText(title)
        self.editor.setAccessibleName(title)
        self.page.setAccessibleName(f"{title}页码")

    def set_text(self, text: str) -> None:
        if self._text == text:
            return
        self._text = text
        count = max(1, (len(text) + self.page_length - 1) // self.page_length)
        with QSignalBlocker(self.page):
            self.page.setRange(1, count)
            self.page.setSuffix(f" / {count} 页")
            self.page.setValue(1)
        self.pager.setVisible(count > 1)
        self._display_page(1)

    def _display_page(self, page: int) -> None:
        start = (page - 1) * self.page_length
        self.editor.setPlainText(self._text[start : start + self.page_length])


class TextComparison(QSplitter):
    def __init__(self, left_title: str, right_title: str, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setProperty("tbReviewSplitter", True)
        self.setChildrenCollapsible(False)
        self.left_field = ReviewText(left_title)
        self.right_field = ReviewText(right_title)
        self.addWidget(self.left_field)
        self.addWidget(self.right_field)
        self.left, self.right = self.left_field.editor, self.right_field.editor

    def set_texts(self, left: str, right: str) -> None:
        self.left_field.set_text(left)
        self.right_field.set_text(right)
