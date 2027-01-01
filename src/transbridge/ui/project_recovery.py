# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Detached, read-only recovery view for saved Project translations."""

from __future__ import annotations

import json

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTableView,
    QVBoxLayout,
)

from transbridge.converter.translation_entry import STAGE_LABELS
from transbridge.persistence.project_recovery import ProjectRecoverySnapshot
from transbridge.ui.dialogue.models import STAGE_ROLE
from transbridge.ui.dialogue.table_delegate import ContextTableStageDelegate
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    SemanticState,
    configure_dialog,
)
from transbridge.ui.foundation.components.review import style_readonly_field, wrap_review_table
from transbridge.ui.project_feedback import project_diagnostic


class _SavedEntriesModel(QAbstractTableModel):
    """Expose persisted rows lazily; never populate editable workbench slots."""

    headers = ("来源身份", "条目键", "已保存译文", "阶段", "标签")

    def __init__(self, recovery: ProjectRecoverySnapshot, parent=None) -> None:
        super().__init__(parent)
        self.entries = recovery.variant.entries

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.headers)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        entry = self.entries[index.row()]
        if role == STAGE_ROLE:
            return entry.stage.value
        if role not in {Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole}:
            return None
        return (
            entry.entry_key.namespace.value,
            entry.entry_key.local_key,
            entry.translation,
            STAGE_LABELS[entry.stage.value],
            ", ".join(entry.labels),
        )[index.column()]

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.headers[section]
        return super().headerData(section, orientation, role)


class ProjectRecoveryDialog(QDialog):
    source_update_requested = pyqtSignal()

    def __init__(self, recovery: ProjectRecoverySnapshot, parent=None) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"{recovery.name} — 只读恢复")
        self.setAccessibleName("工程已保存译文恢复视图")
        self.resize(960, 600)
        layout = QVBoxLayout(self)
        scope = f"{recovery.name} · {recovery.project_path}"
        project = ElidedLabel(scope, self)
        project.setTextFormat(Qt.TextFormat.PlainText)
        project.setToolTip(scope)
        layout.addWidget(project)
        notice = QLabel(
            "工程保存的来源内容缺失、损坏或无法与版本对应。这里仍可查看和复制已保存的译文。\n"
            "需要原文或插件模板时，可选择文件补充来源；原始参考路径是否存在不会阻止完整工程使用。",
            self,
        )
        notice.setTextFormat(Qt.TextFormat.PlainText)
        notice.setWordWrap(True)
        layout.addWidget(notice)
        failures = QPlainTextEdit(self)
        style_readonly_field(failures)
        failures.setAccessibleName("无法加载的来源")
        details = []
        for item in recovery.diagnostics:
            if location := dict(item.details).get("source_location"):
                details.append(str(location))
            details.append(project_diagnostic(item, "无法读取来源。"))
        failures.setPlainText("\n".join(details))
        failures.setMaximumHeight(110)
        layout.addWidget(failures)
        self.entries_model = _SavedEntriesModel(recovery, self)
        self.table = QTableView(self)
        self.table.setAccessibleName("已保存译文，只读")
        self.table.setModel(self.entries_model)
        self.table.setItemDelegate(ContextTableStageDelegate(self.table, field_badge_column=None))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(wrap_review_table(self.table, self), 1)
        self.details = QPlainTextEdit(self)
        style_readonly_field(self.details)
        self.details.setAccessibleName("选中条目的完整已保存译文")
        self.details.setPlaceholderText("选择一条已保存译文，查看完整内容。")
        self.details.setMaximumHeight(120)
        layout.addWidget(self.details)
        count = QLabel(f"已保存 {len(recovery.variant.entries)} 条", self)
        count.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(count)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        self.copy_button = buttons.addButton("复制选中条目 JSON", QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self.copy_selected)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        retry = buttons.addButton("重新检查来源", QDialogButtonBox.ButtonRole.AcceptRole)
        self.update_source_button = buttons.addButton("更新源文件…", QDialogButtonBox.ButtonRole.ActionRole)
        self.update_source_button.setAutoDefault(False)
        self.update_source_button.clicked.connect(self.source_update_requested.emit)
        retry.setAutoDefault(False)
        for button in buttons.buttons():
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(retry, SemanticState.PRIMARY)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.table)
        self.copy_shortcut.activated.connect(self.copy_selected)

    def _selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        self.copy_button.setEnabled(bool(rows))
        if len(rows) == 1:
            entry = self.entries_model.entries[rows[0].row()]
            self.details.setPlaceholderText("这条记录的已保存译文为空。")
            self.details.setPlainText(entry.translation)
        else:
            self.details.clear()
            self.details.setPlaceholderText(
                f"已选 {len(rows)} 条，可复制全部选中条目。" if rows else "选择一条已保存译文，查看完整内容。"
            )

    def copy_selected(self) -> None:
        rows = sorted(index.row() for index in self.table.selectionModel().selectedRows())
        if rows:
            payload = [self.entries_model.entries[row].to_dict() for row in rows]
            QApplication.clipboard().setText(json.dumps(payload, ensure_ascii=False, indent=2))


__all__ = ["ProjectRecoveryDialog"]
