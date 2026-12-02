# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Virtual Qt views over the task/topic projection and current topic entries."""

from __future__ import annotations

from collections import Counter

from PyQt6.QtCore import QAbstractItemModel, QAbstractTableModel, QModelIndex, Qt
from PyQt6.QtGui import QFont

from transbridge.application.dialogue.index import DialogueQuest, record_type
from transbridge.application.dialogue.record_fields import record_field_id
from transbridge.converter.translation_entry import STAGE_LABELS, TranslationEntry

STAGE_ROLE = Qt.ItemDataRole.UserRole + 1


class TopicTreeModel(QAbstractItemModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.quest: DialogueQuest | None = None

    def set_quest(self, quest: DialogueQuest | None) -> None:
        self.beginResetModel()
        self.quest = quest
        self.endResetModel()

    def index(self, row, column, parent=QModelIndex()):
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        return self.createIndex(row, column)

    def parent(self, index=QModelIndex()):
        return QModelIndex()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return len(self.quest.topics) if self.quest is not None and not parent.isValid() else 0

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if self.quest is None or not index.isValid():
            return None
        topic = self.quest.topics[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return topic.label
        if role == Qt.ItemDataRole.ToolTipRole:
            return topic.tooltip or topic.label
        if role == Qt.ItemDataRole.UserRole:
            return topic.identity
        return None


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


class RecordFieldsModel(QAbstractTableModel):
    """Keep every physical text occurrence as a separately selectable row."""

    HEADERS = ("字段", "原文", "译文")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.entries: tuple[TranslationEntry, ...] = ()
        self._field_ids: tuple[str, ...] = ()

    def set_entries(self, entries: tuple[TranslationEntry, ...]) -> None:
        if entries is self.entries:
            return
        self.beginResetModel()
        self.entries = tuple(entries)
        fields = tuple(record_field_id(entry) for entry in self.entries)
        counts = Counter(fields)
        occurrences = Counter()
        labels = []
        for field in fields:
            occurrences[field] += 1
            labels.append(f"{field} [{occurrences[field]}]" if counts[field] > 1 else field)
        self._field_ids = tuple(labels)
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
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() == 0:
            return Qt.AlignmentFlag.AlignCenter
        stage_label = STAGE_LABELS.get(entry.stage, str(entry.stage))
        if role == Qt.ItemDataRole.AccessibleDescriptionRole and index.column() == 0:
            return f"状态：{stage_label}"
        if role == Qt.ItemDataRole.ToolTipRole:
            if index.column() == 0:
                return f"{entry.key}\n状态：{stage_label}"
            return (self._field_ids[index.row()], entry.original, entry.translation)[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return (self._field_ids[index.row()], entry.original, entry.translation)[index.column()]
        return None
