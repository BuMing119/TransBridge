# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit selection of matching originals, including protected entries and review states."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QTextOption
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from transbridge.converter.translation_entry import STAGE_LABELS
from transbridge.ui.foundation.components.review import style_dialog_buttons, style_readonly_field, wrap_review_table

from .models import STAGE_ROLE
from .sync_preview import add_current_translation_preview, literal_tooltip
from .table_delegate import ContextTableStageDelegate


class SyncTranslationDialog(QDialog):
    def __init__(self, candidates, original: str, translation: str, parent=None):
        super().__init__(parent)
        self._candidates = candidates
        self.setWindowTitle("统一相同原文的译文")
        self.resize(850, 560)
        layout = QVBoxLayout(self)
        summary = QLabel(
            f"当前词条已应用。当前内容中还有 {len(candidates)} 条相同原文、不同译文的词条。\n"
            "勾选后统一译文；已检查、已审核条目默认不选，未应用草稿及锁定、隐藏条目受保护。"
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)
        for title, text in (("相同原文", original), ("统一为", translation)):
            layout.addWidget(QLabel(title))
            field = QPlainTextEdit(text)
            field.setWordWrapMode(QTextOption.WrapMode.WordWrap)
            style_readonly_field(field)
            field.setAccessibleName(title)
            field.setToolTip(literal_tooltip(text))
            field.setMaximumHeight(80)
            layout.addWidget(field)
        self.table = QTableWidget(len(candidates), 4)
        self.table.setAccessibleName("待统一译文词条")
        self.table.setHorizontalHeaderLabels(["同步", "词条位置", "当前译文", "状态 / 保护原因"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)
        self.table.setItemDelegate(ContextTableStageDelegate(self.table, field_badge_column=None))
        for row, candidate in enumerate(candidates):
            stage = candidate.draft.before.stage
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            check.setCheckState(Qt.CheckState.Checked if candidate.selected_by_default else Qt.CheckState.Unchecked)
            if candidate.protected_reason:
                check.setFlags(Qt.ItemFlag.NoItemFlags)
                check.setToolTip(candidate.protected_reason)
                check.setData(Qt.ItemDataRole.AccessibleDescriptionRole, candidate.protected_reason)
            check.setData(STAGE_ROLE, stage)
            self.table.setItem(row, 0, check)
            status = STAGE_LABELS.get(stage, str(stage))
            if candidate.protected_reason:
                status += f" · {candidate.protected_reason}"
            for column, value in enumerate((candidate.key, candidate.draft.before.translation, status), 1):
                item = QTableWidgetItem(value)
                item.setToolTip(literal_tooltip(value))
                item.setData(STAGE_ROLE, stage)
                self.table.setItem(row, column, item)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(wrap_review_table(self.table, self), 3)
        add_current_translation_preview(layout, self.table, 2, lambda row: candidates[row].draft.before.translation)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        style_dialog_buttons(buttons, primary=QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("统一所选译文")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("跳过同步")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_candidates(self):
        return tuple(
            candidate
            for row, candidate in enumerate(self._candidates)
            if not candidate.protected_reason and self.table.item(row, 0).checkState() == Qt.CheckState.Checked
        )
