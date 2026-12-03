# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only extracted-text preview and explicit removal of composer attachments."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import style_dialog_buttons, style_readonly_field, style_review_list


class AttachmentDialog(QDialog):
    def __init__(self, binding, parent):
        super().__init__(parent)
        self.binding = binding
        self.setWindowTitle("当前会话的参考文件")
        self.resize(620, 500)
        layout = QVBoxLayout(self)
        notice = QLabel("每次发送会使用当前附件快照；移除仅影响后续发送，未发送附件退出后不恢复。")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.files = QListWidget()
        style_review_list(self.files)
        self.files.setAccessibleName("当前附件列表")
        self.files.setMaximumHeight(110)
        layout.addWidget(self.files)
        self.preview = QPlainTextEdit()
        style_readonly_field(self.preview)
        self.preview.setAccessibleName("附件完整提取文本")
        layout.addWidget(self.preview, 1)
        row = QHBoxLayout()
        add = QPushButton("添加文件")
        add.clicked.connect(lambda: binding.select_files())
        self.remove = QPushButton("移除所选附件")
        self.remove.clicked.connect(self._remove)
        clear = QPushButton("清空附件")
        clear.setToolTip("移除当前文件并取消接收正在提取的文件；已发送历史仍保留")
        clear.clicked.connect(binding.clear)
        for button in (add, self.remove, clear):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(add, SemanticState.PRIMARY)
        ComponentStyle.apply_state(self.remove, SemanticState.ERROR)
        ComponentStyle.apply_state(clear, SemanticState.ERROR)
        row.addWidget(add)
        row.addWidget(self.remove)
        row.addWidget(clear)
        row.addStretch()
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        style_dialog_buttons(buttons)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        self.files.currentTextChanged.connect(self._preview)
        self.refresh()

    def refresh(self):
        selected = self.files.currentItem().text() if self.files.currentItem() else ""
        self.files.clear()
        for name in self.binding.documents:
            item = QListWidgetItem(name, self.files)
            item.setToolTip(name)
        matches = self.files.findItems(selected, Qt.MatchFlag.MatchExactly)
        if matches:
            self.files.setCurrentItem(matches[0])
        elif self.files.count():
            self.files.setCurrentRow(0)
        else:
            self._preview("")

    def _preview(self, name):
        document = self.binding.documents.get(name)
        self.preview.setPlainText(document.raw_text if document is not None else "暂无参考文件。")
        self.remove.setEnabled(document is not None)

    def _remove(self):
        item = self.files.currentItem()
        if item is not None:
            self.binding.remove(item.text())
