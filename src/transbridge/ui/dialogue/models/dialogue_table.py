# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PyQt6.QtGui import QFont

from transbridge.application.dialogue.index import record_type
from transbridge.converter.translation_entry import STAGE_LABELS, TranslationEntry

from .roles import STAGE_ROLE


class DialogueTableModel(QAbstractTableModel):
    HEADERS = ("字段", "原文", "译文")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.entries: tuple[TranslationEntry, ...] = ()

    def set_entries(self, entries: tuple[TranslationEntry, ...]) -> None:
        self.beginResetModel()
        self.entries = entries
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.HEADERS[section] if 0 <= section < len(self.HEADERS) else None
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.entries):
            return None
        entry = self.entries[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return entry.identity
        if role == STAGE_ROLE:
            return entry.stage
        if role == Qt.ItemDataRole.FontRole and record_type(entry) == "DIAL":
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() == 0:
            return Qt.AlignmentFlag.AlignCenter
        stage_label = STAGE_LABELS.get(entry.stage, str(entry.stage))
        if role == Qt.ItemDataRole.AccessibleDescriptionRole and index.column() == 0:
            return f"状态：{stage_label}"
        if role == Qt.ItemDataRole.ToolTipRole:
            if index.column() == 0:
                return f"{entry.key}\n状态：{stage_label}"
            if index.column() == 1:
                return entry.original
            return entry.translation
        if role == Qt.ItemDataRole.DisplayRole:
            if index.column() == 0:
                return (entry.context or "").split("|", 1)[0]
            if index.column() == 1:
                return entry.original
            return entry.translation
        return None
