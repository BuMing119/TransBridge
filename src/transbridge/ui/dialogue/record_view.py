# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A record header and a virtual table of its translatable fields."""

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from transbridge.ui.foundation.components.review import wrap_review_table

from .entry_table import EntryFieldsTable
from .models import RecordFieldsModel


class RecordFieldsView(QWidget):
    entry_selected = pyqtSignal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)
        self.heading = QLabel(self)
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        self.heading.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.heading.setAccessibleName("当前 ESP 记录")
        layout.addWidget(self.heading)
        self.table = EntryFieldsTable("ESP 记录的可翻译字段", RecordFieldsModel, self)
        self.model = self.table.model()
        self.table.selectionModel().currentRowChanged.connect(self._selected)
        layout.addWidget(wrap_review_table(self.table), 1)

    def _selected(self, current, _old) -> None:
        if current.isValid():
            self.entry_selected.emit(current.row())

    def show_record(self, entries, row: int, *, record_type="", editor_id="", form_id="") -> None:
        self.heading.setText(f"类型：{record_type or '—'}    EditorID：{editor_id or '—'}    FormID：{form_id or '—'}")
        with QSignalBlocker(self.table.selectionModel()):
            self.model.set_entries(entries)
            self.table.selectRow(row)
            self.table.scrollTo(self.model.index(row, 0))
