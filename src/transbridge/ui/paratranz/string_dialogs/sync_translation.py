# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QTextOption
from PyQt6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
)

from transbridge.ui.dialogue.models import STAGE_ROLE
from transbridge.ui.dialogue.sync_preview import add_current_translation_preview, literal_tooltip
from transbridge.ui.dialogue.table_delegate import ContextTableStageDelegate
from transbridge.ui.foundation.components import SemanticState

from .._strings_common import _STAGE_LABELS
from .._ui_primitives import (
    style_paratranz_button,
    style_paratranz_input,
    style_paratranz_table,
    wrap_paratranz_table_surface,
)


class _SyncTranslationDialog(QDialog):
    """发现相同原文的低状态词条时，弹出此对话框询问是否批量同步。"""

    def __init__(self, matches: list, original: str, translation: str, new_stage: int, parent=None):
        super().__init__(parent)
        self._matches = matches
        self.setWindowTitle("发现相同原文的词条")
        self.setMinimumWidth(580)
        self.resize(640, 460)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        stage_text = _STAGE_LABELS.get(new_stage, str(new_stage))

        info = QLabel(
            f"发现 <b>{len(matches)}</b> 条相同原文的词条（状态低于「{stage_text}」）<br>"
            f"勾选要同步的词条，将其译文和状态一并同步。"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        preview = QGridLayout()
        for column, (title, text) in enumerate((("相同原文", original), ("同步为", translation))):
            preview.addWidget(QLabel(title), 0, column)
            field = QTextEdit(self)
            field.setReadOnly(True)
            field.setProperty("tbReadOnlyField", True)
            field.setWordWrapMode(QTextOption.WrapMode.WordWrap)
            field.setPlainText(text)
            style_paratranz_input(field)
            field.setAccessibleName(title)
            field.setToolTip(literal_tooltip(text))
            preview.addWidget(field, 1, column)
            preview.setColumnStretch(column, 1)
        layout.addLayout(preview, 1)

        # 全选 / 全不选
        sel_row = QHBoxLayout()
        sel_all_btn = QPushButton("全选")
        sel_none_btn = QPushButton("全不选")
        style_paratranz_button(sel_all_btn)
        style_paratranz_button(sel_none_btn)
        sel_all_btn.clicked.connect(lambda: self._set_all(True))
        sel_none_btn.clicked.connect(lambda: self._set_all(False))
        self._sel_label = QLabel()
        sel_row.addWidget(sel_all_btn)
        sel_row.addWidget(sel_none_btn)
        sel_row.addStretch()
        sel_row.addWidget(self._sel_label)
        layout.addLayout(sel_row)

        # 词条列表（带复选框，显示全部）
        self._table = QTableWidget(len(matches), 3)
        self._table.setHorizontalHeaderLabels(["键名", "当前译文", "状态变化"])
        style_paratranz_table(self._table, fixed_widths={0: 160}, stretch_columns=(1,))
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self._table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._table.setWordWrap(False)
        self._table.setItemDelegate(ContextTableStageDelegate(self._table, field_badge_column=None))

        for i, m in enumerate(matches):
            stage = m.get("stage", 0)
            old_stage_text = _STAGE_LABELS.get(stage, str(stage))

            key_item = QTableWidgetItem(m.get("key", "—"))
            key_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            key_item.setCheckState(Qt.CheckState.Checked)
            current = QTableWidgetItem(m.get("translation") or "（空）")
            transition = QTableWidgetItem(f"{old_stage_text} → {stage_text}")
            for column, item in enumerate((key_item, current, transition)):
                item.setData(STAGE_ROLE, stage)
                item.setToolTip(literal_tooltip(item.text()))
                self._table.setItem(i, column, item)

        self._table.itemChanged.connect(self._on_check_changed)
        layout.addWidget(wrap_paratranz_table_surface(self._table, self), stretch=3)
        add_current_translation_preview(layout, self._table, 1, lambda row: matches[row].get("translation") or "")

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        skip_btn = QPushButton("跳过")
        style_paratranz_button(skip_btn)
        skip_btn.clicked.connect(self.reject)
        self._sync_btn = QPushButton()
        style_paratranz_button(self._sync_btn, SemanticState.PRIMARY)
        self._sync_btn.setDefault(True)
        self._sync_btn.clicked.connect(self.accept)
        btn_row.addWidget(skip_btn)
        btn_row.addWidget(self._sync_btn)
        layout.addLayout(btn_row)

        self._update_count()
        if self._sync_btn.isEnabled():
            self._sync_btn.setFocus()

    def _set_all(self, checked: bool):
        self._table.itemChanged.disconnect(self._on_check_changed)
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 0)
            if item:
                item.setCheckState(state)
        self._table.itemChanged.connect(self._on_check_changed)
        self._update_count()

    def _on_check_changed(self, item):
        if item.column() == 0:
            self._update_count()

    def _update_count(self):
        count = sum(
            1
            for row in range(self._table.rowCount())
            if self._table.item(row, 0) and self._table.item(row, 0).checkState() == Qt.CheckState.Checked
        )
        total = self._table.rowCount()
        self._sync_btn.setText(f"同步 {count} 条")
        self._sync_btn.setEnabled(count > 0)
        self._sel_label.setText(f"已选 {count} / {total}")

    def get_selected_ids(self) -> list:
        return [
            self._matches[row].get("id")
            for row in range(self._table.rowCount())
            if self._table.item(row, 0) and self._table.item(row, 0).checkState() == Qt.CheckState.Checked
        ]
