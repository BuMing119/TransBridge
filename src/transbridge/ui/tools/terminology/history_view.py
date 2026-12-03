# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable terminology-version history page."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHeaderView, QLabel, QPushButton, QTableView, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import wrap_review_table
from transbridge.ui.paratranz._ui_primitives import ParaTranzSelectionBar

from .change_review_dialog import CanonicalDiffView
from .paged_models import KeysetPagedTableModel
from .pagination_bar import PaginationBar


class HistoryView(QWidget):
    compare_requested = pyqtSignal(object)
    restore_requested = pyqtSignal(object)

    def __init__(self, model: KeysetPagedTableModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        compare = QPushButton("与当前版本比较", self)
        restore = QPushButton("以此内容创建新版…", self)
        for button in (compare, restore):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        compare.clicked.connect(lambda: self._emit_selected(self.compare_requested))
        restore.clicked.connect(lambda: self._emit_selected(self.restore_requested))
        self.table = QTableView(self)
        self.selection_bar = ParaTranzSelectionBar(
            self, actions=(compare, restore), on_clear=self.table.clearSelection, accessible_name="所选历史版本操作"
        )
        layout.addWidget(self.selection_bar)
        self.table.setModel(model)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(wrap_review_table(self.table, self), 1)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        model.modelReset.connect(self._selection_changed)
        self.pagination = PaginationBar(model, self)
        layout.addWidget(self.pagination)
        self.status = QLabel("尚无已发布版本。", self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.comparison = CanonicalDiffView(self)
        self.comparison.setMinimumHeight(320)
        self.comparison.hide()
        layout.addWidget(self.comparison, 1)
        model.rowsInserted.connect(self._sync_status)
        model.modelReset.connect(self._sync_status)

    def set_status(self, message: str) -> None:
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def set_comparison(self, comparison) -> None:
        self.comparison.set_comparison(comparison)
        self.comparison.show()
        self.set_status(f"比较完成：共 {len(comparison.changes)} 项变化。")

    def _sync_status(self, *_args) -> None:
        self.set_status("" if self.model.rowCount() else "尚无已发布版本。")

    def _emit_selected(self, signal) -> None:
        rows = self.table.selectionModel().selectedRows()
        if len(rows) == 1:
            signal.emit(rows[0].data(Qt.ItemDataRole.UserRole))

    def _selection_changed(self) -> None:
        self.selection_bar.update_selection(len(self.table.selectionModel().selectedRows()))


__all__ = ["HistoryView"]
