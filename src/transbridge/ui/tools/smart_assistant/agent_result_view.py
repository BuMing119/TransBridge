# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Review verified suggestions without creating an approval or editing a workbench entry."""

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import style_readonly_field, wrap_review_table


def _coverage(findings):
    lines = []
    for row in findings.coverage:
        total = row.get("total")
        if total is None:
            summary = "范围未知"
        else:
            summary = (
                f"共 {total} 条，完整读取 {row['complete']} 条，部分读取 {row['partial']} 条，未读 {row['unread']} 条"
            )
        lines.append(f"{row['goal']} · {summary}")
    lines.extend(findings.gaps)
    return "\n".join(lines) or "未能确认检查范围。"


def _identity(original):
    if original is None:
        return "原文缺失"
    return original or "原文为空"


def _details(row, goals):
    lines = [
        f"词条 · {row.entry_key.local_key}",
        f"原文 · {_identity(row.original)}",
        f"检查时译文 · {row.translation}",
        f"建议译文 · {row.suggestion}",
        "修改理由 · " + "；".join(row.reasons),
    ]
    if row.context:
        lines.append(f"语境 · {row.context}")
    sources = dict.fromkeys(goals[ref["run_id"]] for ref in row.refs if ref["run_id"] in goals)
    if sources:
        lines.append("来源 · " + "、".join(sources))
    if row.stale:
        lines.append("词条或版本已变化，请重新核对。")
    return "\n".join(lines)


class _Suggestions(QAbstractTableModel):
    headers = ("状态", "原文", "建议译文", "检查时译文", "词条")

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = ()
        self.choices = ()

    def display(self, findings):
        self.beginResetModel()
        self.rows = findings.suggestions if findings else ()
        self.choices = findings.selected_refs if findings else ()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.headers[section]
        return super().headerData(section, orientation, role)

    def chosen(self, row):
        return any(ref in self.choices for ref in row.refs)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role != Qt.ItemDataRole.DisplayRole:
            return None
        row = self.rows[index.row()]
        if row.stale:
            status = "已过期"
        elif self.chosen(row):
            status = "已选定"
        elif row.conflict:
            status = "有分歧"
        else:
            status = "建议"
        return (status, _identity(row.original), row.suggestion, row.translation, row.entry_key.local_key)[
            index.column()
        ]


class AgentResultView(QWidget):
    """Only an explicit button click may record a preference among conflicting findings."""

    choose = pyqtSignal(object)

    def __init__(self, findings, *, edits_enabled=False):
        super().__init__()
        self._edits_enabled = edits_enabled
        layout = QVBoxLayout(self)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.notice)
        self.coverage = QPlainTextEdit()
        style_readonly_field(self.coverage)
        self.coverage.setAccessibleName("各项检查的读取范围和遗漏")
        layout.addWidget(self.coverage, 1)
        self.table = QTableView()
        self.table.setAccessibleName("修改建议与分歧")
        self.model = _Suggestions(self)
        self.table.setModel(self.model)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(self.fontMetrics().horizontalAdvance("检查时译文") + 16)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.surface = wrap_review_table(self.table, self)
        layout.addWidget(self.surface, 2)
        self.detail = QPlainTextEdit()
        style_readonly_field(self.detail)
        self.detail.setAccessibleName("建议全文与修改理由")
        layout.addWidget(self.detail, 2)
        self.select = QPushButton("选定此建议")
        self.select.setAutoDefault(False)
        ComponentStyle.apply_static(self.select, ComponentKind.BUTTON)
        self.select.clicked.connect(self._choose)
        layout.addWidget(self.select, alignment=Qt.AlignmentFlag.AlignLeft)
        self.table.selectionModel().selectionChanged.connect(self._show_selection)
        self.display(findings)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # The detail below always retains the full key and original translation.
        header = self.table.horizontalHeader()
        narrow = event.size().width() < max(72, header.minimumSectionSize()) * self.model.columnCount()
        for column in (3, 4):
            self.table.setColumnHidden(column, narrow)

    def display(self, findings, *, chosen=()):
        self._allow_choice = self._edits_enabled and findings.executable
        self._goals = {row["run_id"]: row["goal"] for row in findings.coverage if "run_id" in row}
        self.model.display(findings)
        self.coverage.setPlainText(_coverage(findings))
        rows = self.model.rows
        self.surface.setVisible(bool(rows))
        self.detail.setVisible(bool(rows))
        self.table.setEnabled(True)
        self._show_selection()
        if not rows:
            complete = (
                findings.coverage
                and not findings.gaps
                and all(
                    row.get("status") == "completed" and row.get("finding_count", 0) > 0 for row in findings.coverage
                )
            )
            text = "检查已结束，没有修改建议。" if complete else "没有可用的修改建议。"
        elif chosen and any(ref in findings.selected_refs for ref in chosen):
            selected = next((row for row in rows if row.refs == chosen), None)
            text = "已选定建议。"
            if selected and len(selected.suggestion) <= 40 and "\n" not in selected.suggestion:
                text = f"已选“{selected.suggestion}”"
        elif self._allow_choice and any(row.conflict and row.execution_eligible and not row.stale for row in rows):
            text = "同一词条有不同建议，请选择要采用的译文。"
        else:
            text = ""
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        if rows:
            index = next((i for i, row in enumerate(rows) if chosen and row.refs == chosen), 0)
            self.table.selectRow(index)
            if chosen:
                self.table.setFocus(Qt.FocusReason.OtherFocusReason)

    def unavailable(self):
        self._allow_choice = False
        self.model.display(None)
        self.coverage.clear()
        self._show_selection()
        self.surface.hide()
        self.detail.hide()
        self.notice.setText("无法读取建议或保存选择，请核对权限和词条是否有变动。")
        self.notice.show()

    def _selected(self):
        indices = self.table.selectionModel().selectedRows()
        return self.model.rows[indices[0].row()] if indices and indices[0].row() < len(self.model.rows) else None

    def _show_selection(self):
        row = self._selected()
        self.detail.setPlainText(_details(row, self._goals) if row else "")
        self.select.setVisible(
            bool(row and self._allow_choice and row.execution_eligible and row.conflict and not row.stale)
        )
        self.select.setEnabled(bool(row and not self.model.chosen(row)))

    def _choose(self):
        row = self._selected()
        if self.select.isHidden() or not self.select.isEnabled() or row is None:
            return
        self.select.setEnabled(False)
        self.table.setEnabled(False)
        self.notice.setText("正在保存选择……")
        self.choose.emit(row.refs)
