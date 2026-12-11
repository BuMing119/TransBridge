# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import QAbstractItemModel, QModelIndex, Qt

from transbridge.application.dialogue.index import DialogueQuest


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
