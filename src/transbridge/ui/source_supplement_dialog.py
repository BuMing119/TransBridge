# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose exact entry correspondences without creating an editor for every row."""

from PyQt6.QtCore import QAbstractListModel, QAbstractTableModel, QModelIndex, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTableView,
    QVBoxLayout,
)

from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    WrappingLabel,
    configure_dialog,
)
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import style_dialog_buttons, style_readonly_field, wrap_review_table


class _Choices(QAbstractListModel):
    def __init__(self, choices, parent=None):
        super().__init__(parent)
        self.choices = choices
        self.indices = {choice.key: index + 1 for index, choice in enumerate(choices)}
        self.by_key = {choice.key: choice for choice in choices}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.choices) + 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if index.row() == 0:
            return "暂不对应，保留这条译文" if role == Qt.ItemDataRole.DisplayRole else None
        choice = self.choices[index.row() - 1]
        if role == Qt.ItemDataRole.DisplayRole:
            return f"{choice.label} — {choice.original}"
        if role == Qt.ItemDataRole.UserRole:
            return choice.key
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{choice.label}\n{choice.original}"
        return None


class _Mappings(QAbstractTableModel):
    def __init__(self, rows, choices, parent=None):
        super().__init__(parent)
        self.rows, self.choices = rows, choices
        self.mappings = {row.old_key: row.matched_key for row in rows}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 4

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return ("已保存条目键", "已保存译文", "对应输入条目", "输入中的原文")[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in {Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole}:
            return None
        row = self.rows[index.row()]
        choice = self.choices.by_key.get(self.mappings[row.old_key])
        return (
            row.old_key.local_key,
            row.translation,
            choice.label if choice else "暂不对应，保留译文",
            choice.original if choice else "",
        )[index.column()]


class SourceSupplementDialog(QDialog):
    def __init__(self, preview, parent=None):
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("补充处理所需的输入")
        self.resize(900, 540)
        self._selected = -1
        layout = QVBoxLayout(self)
        path = ElidedLabel(preview.replacement_path, self)
        path.setTextFormat(Qt.TextFormat.PlainText)
        path.setToolTip(preview.replacement_path)
        layout.addWidget(path)
        summary = WrappingLabel(
            f"输入：{preview.source_name}\n"
            f"将应用到工程的 {preview.variant_count} 个翻译版本；自动对应 {preview.matched_count} 条、"
            f"待手动对应 {preview.unmatched_count} 条、新输入新增 {preview.added_count} 条。\n"
            "暂不对应的译文仍保留在工程中，不会删除，也不纳入此次依赖输入的操作。",
            self,
        )
        layout.addWidget(summary)
        self.choices = _Choices(preview.choices, self)
        self.mapping_model = _Mappings(preview.rows, self.choices, self)
        self.table = QTableView(self)
        self.table.setModel(self.mapping_model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAccessibleName("保存译文与实际输入的对应关系")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(wrap_review_table(self.table, self), 1)
        self.selector = ElidedComboBox(self)
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.selector.setMinimumContentsLength(12)
        ComponentStyle.apply_static(self.selector, ComponentKind.INPUT)
        self.selector.setModel(self.choices)
        self.selector.setAccessibleName("为选中的保存译文选择输入词条")
        self.selector.setEnabled(bool(preview.rows))
        self.selector.currentIndexChanged.connect(self._mapped)
        self.table.selectionModel().selectionChanged.connect(self._selected_row)
        layout.addWidget(self.selector)
        self.details = QPlainTextEdit(self)
        style_readonly_field(self.details)
        self.details.setAccessibleName("所选条目的已保存译文及输入原文")
        self.details.setPlaceholderText("没有需要对应的已保存条目。")
        self.details.setMaximumHeight(150)
        layout.addWidget(self.details)
        self.scope = QLabel(self)
        self.scope.setTextFormat(Qt.TextFormat.PlainText)
        self._mapped_count = preview.matched_count
        self._update_scope()
        layout.addWidget(self.scope)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        style_dialog_buttons(buttons, primary=QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存输入并继续")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消当前操作")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if preview.rows:
            self.table.setCurrentIndex(self.mapping_model.index(0, 0))

    def _selected_row(self, *_args):
        rows = self.table.selectionModel().selectedRows()
        self.selector.setEnabled(bool(rows))
        if not rows:
            self._selected = -1
            self.details.clear()
            self.details.setPlaceholderText("选择一行，核对已保存译文及输入原文。")
            self.selector.setCurrentIndex(-1)
            self.selector.setToolTip("")
            return
        self._selected = rows[0].row()
        key = self.mapping_model.mappings[self.mapping_model.rows[self._selected].old_key]
        self.selector.blockSignals(True)
        self.selector.setCurrentIndex(self.choices.indices.get(key, 0))
        self.selector.blockSignals(False)
        self._show_detail()

    def _mapped(self, _index):
        if self._selected < 0:
            return
        old_key = self.mapping_model.rows[self._selected].old_key
        old_choice = self.mapping_model.mappings[old_key]
        new_choice = self.selector.currentData()
        self.mapping_model.mappings[old_key] = new_choice
        self._mapped_count += int(new_choice is not None) - int(old_choice is not None)
        self._update_scope()
        self._show_detail()
        self.mapping_model.dataChanged.emit(
            self.mapping_model.index(self._selected, 2), self.mapping_model.index(self._selected, 3)
        )

    def _show_detail(self):
        row = self.mapping_model.rows[self._selected]
        choice = self.choices.by_key.get(self.mapping_model.mappings[row.old_key])
        parts = [f"已保存条目：{row.old_key.local_key}", f"已保存译文\n{row.translation}"]
        if choice is not None:
            parts.extend((f"输入条目：{choice.label}", f"输入原文\n{choice.original}"))
        else:
            parts.append("暂不对应，保留这条译文。")
        self.details.setPlainText("\n\n".join(parts))
        self.selector.setToolTip(self.selector.currentData(Qt.ItemDataRole.ToolTipRole) or self.selector.currentText())

    def _update_scope(self):
        self.scope.setText(
            f"本次保存：对应 {self._mapped_count} 条，暂不对应 {len(self.mapping_model.rows) - self._mapped_count} 条。"
        )

    def mappings(self):
        return dict(self.mapping_model.mappings)
