# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage-aware field, source and translation columns shared by both editor tabs."""

from PyQt6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from .table_delegate import ContextTableStageDelegate


class EntryFieldsTable(QTableView):
    def __init__(self, name, model_type, parent=None):
        super().__init__(parent)
        self.setAccessibleName(name)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(False)
        self.verticalHeader().setDefaultSectionSize(34)
        self.setModel(model_type(self))
        self.setItemDelegate(ContextTableStageDelegate(self))
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
