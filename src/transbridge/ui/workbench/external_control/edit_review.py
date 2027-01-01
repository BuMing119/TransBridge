# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Local, non-modal approval of an exact subset of external edits."""

from collections.abc import Callable, Sequence

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.io.identity import EntryKey
from transbridge.application.workbench_api.proposals import Proposal, ReviewItem
from transbridge.converter.translation_entry import STAGE_LABELS
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip, style_readonly_field, wrap_review_table
from transbridge.ui.tools.smart_assistant.change_preview_view import ChangeTableModel


def _stage(stage: int) -> str:
    return STAGE_LABELS.get(stage, str(stage))


class _ReviewModel(ChangeTableModel):
    headers = ("词条", "核对结果", "原文", "读取时译文", "当前译文", "建议译文", "译文阶段", "建议理由")

    def __init__(self, items, parent):
        super().__init__(items, parent)
        self._checked = {item.proposal.key for item in self.rows if not item.conflict}

    def values(self, row):
        item = self.rows[row]
        proposal, current = item.proposal, item.current
        before, edit = proposal.before, proposal.edit
        stages = (_stage(before.stage), _stage(current.stage) if current else "未知", _stage(edit.stage))
        return (
            proposal.key.local_key,
            item.conflict or "可应用",
            before.original,
            before.translation or "（无译文）",
            (current.translation or "（无译文）") if current else "无法核验",
            edit.translation or ("（清空译文）" if before.translation else "（无译文）"),
            " → ".join(stages),
            proposal.reason,
        )

    def _can_toggle(self, index):
        return index.isValid() and index.column() == 0 and not self.rows[index.row()].conflict

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsUserCheckable if self._can_toggle(index) else flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.CheckStateRole and self._can_toggle(index):
            checked = self.rows[index.row()].proposal.key in self._checked
            return Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.DisplayRole and index.isValid() and index.column() == 6:
            item = self.rows[index.row()]
            if not item.conflict:
                before, after = item.proposal.before.stage, item.proposal.edit.stage
                return _stage(after) if before == after else f"{_stage(before)} → {_stage(after)}"
        value = super().data(index, role)
        return literal_tooltip(value) if role == Qt.ItemDataRole.ToolTipRole and value else value

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.CheckStateRole or not self._can_toggle(index):
            return False
        key = self.rows[index.row()].proposal.key
        if value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value):
            self._checked.add(key)
        else:
            self._checked.discard(key)
        self.dataChanged.emit(index, index, [role])
        return True

    def checked(self) -> tuple[Proposal, ...]:
        return tuple(item.proposal for item in self.rows if not item.conflict and item.proposal.key in self._checked)

    def check_all(self, checked: bool) -> None:
        self._checked = {item.proposal.key for item in self.rows if checked and not item.conflict}
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.ItemDataRole.CheckStateRole])

    def update_items(self, items) -> None:
        # A refreshed or newly eligible suggestion cannot inherit a different approval.
        selected = {proposal.key: proposal for proposal in self.checked()}
        self.beginResetModel()
        self.rows = tuple(items)
        self._checked = {
            item.proposal.key
            for item in self.rows
            if not item.conflict and selected.get(item.proposal.key) == item.proposal
        }
        self.endResetModel()


class EditReview(QDialog):
    def __init__(
        self,
        items: Sequence[ReviewItem],
        *,
        approve: Callable[[tuple[Proposal, ...]], None],
        reject: Callable[[], None],
        cancel: Callable[[], None],
        locate: Callable[[EntryKey], None],
        refresh: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("审核外部译文建议")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1040, 620)
        self._finished = False
        self._approve = approve
        self._cancel = cancel
        self._locate = locate
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QTableView()
        self.table.setAccessibleName("外部译文建议，使用词条列的复选框选择要应用的行")
        self.model = _ReviewModel(items, self)
        self.table.setModel(self.model)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(104)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(wrap_review_table(self.table, self), 3)
        self.full_text = QPlainTextEdit()
        self.full_text.setAccessibleName("当前词条完整对照")
        style_readonly_field(self.full_text)
        layout.addWidget(self.full_text, 2)
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.hide()
        layout.addWidget(self.notice)

        tools = QHBoxLayout()
        self.toggle_button = QPushButton()
        self.toggle_button.clicked.connect(self._toggle_all)
        tools.addWidget(self.toggle_button)
        self.locate_button = QPushButton("定位当前词条")
        self.locate_button.clicked.connect(self._locate_current)
        tools.addWidget(self.locate_button)
        if refresh is not None:
            self.refresh_button = QPushButton("重新核对")
            self.refresh_button.clicked.connect(lambda: self._run(refresh))
            tools.addWidget(self.refresh_button)
        tools.addStretch()
        layout.addLayout(tools)
        actions = QHBoxLayout()
        actions.addStretch()
        self.reject_button = QPushButton("拒绝整批")
        self.reject_button.clicked.connect(lambda: self._dismiss(reject))
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button = QPushButton("应用勾选项")
        self.apply_button.clicked.connect(self._confirm)
        for button in (self.reject_button, self.cancel_button, self.apply_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.apply_button, SemanticState.PRIMARY)
        self.model.dataChanged.connect(self._sync)
        self.table.selectionModel().currentRowChanged.connect(self._show_current)
        self._select_row(0)

    def _sync(self):
        count = len(self.model.rows)
        conflicts = sum(bool(item.conflict) for item in self.model.rows)
        checked = len(self.model.checked())
        self.summary.setText(f"共 {count} 条建议，{conflicts} 条冲突，已勾选 {checked} 条。仅应用勾选项。")
        self.toggle_button.setEnabled(count > conflicts)
        self.toggle_button.setText("取消全选" if checked == count - conflicts else "全选可应用项")
        self.apply_button.setEnabled(bool(checked))
        self.locate_button.setEnabled(self.table.currentIndex().isValid())

    def _toggle_all(self):
        eligible = sum(not item.conflict for item in self.model.rows)
        self.model.check_all(len(self.model.checked()) != eligible)

    def _show_current(self, index):
        if index.isValid():
            key, result, original, before, current, proposed, stages, reason = self.model.values(index.row())
            self.full_text.setPlainText(
                f"词条　{key}　·　{result}\n"
                f"原文　{original}\n"
                f"读取时译文　{before}\n"
                f"当前译文　{current}\n"
                f"建议译文　{proposed}\n"
                f"阶段（读取、当前、建议）　{stages}\n"
                f"建议理由　{reason}"
            )
        else:
            self.full_text.clear()
        self._sync()

    def _select_row(self, row):
        if self.model.rows:
            self.table.selectRow(max(0, min(row, len(self.model.rows) - 1)))
        else:
            self._show_current(self.table.currentIndex())

    def _locate_current(self):
        if self._finished:
            return
        index = self.table.currentIndex()
        if index.isValid():
            try:
                self.notice.hide()
                self._locate(self.model.rows[index.row()].proposal.key)
            except WorkbenchError as exc:
                self.show_error(exc.message or exc.code)

    def _confirm(self):
        selected = self.model.checked()
        if selected:
            self._run(lambda: self._approve(selected))

    def _run(self, action):
        if self._finished or not self.isEnabled():
            return
        self.setEnabled(False)
        self.notice.setText("正在核对本批词条…")
        self.notice.show()
        try:
            action()
        except WorkbenchError as exc:
            self.show_error(exc.message or exc.code)

    def update_items(self, items: Sequence[ReviewItem]) -> None:
        if self._finished:
            return
        row = self.table.currentIndex().row()
        self.model.update_items(items)
        self._select_row(row)
        self.notice.hide()
        self.setEnabled(True)

    def show_error(self, message: str) -> None:
        if not self._finished:
            self.notice.setText(message)
            self.notice.show()
            self.setEnabled(True)

    def _dismiss(self, action):
        if not self._finished and self.isEnabled():
            self._finished = True
            action()
            super().reject()

    def reject(self):
        self._dismiss(self._cancel)

    def finish_review(self) -> None:
        """Close after commit, revocation or external cancellation without another decision."""
        if not self._finished:
            self._finished = True
            self.done(QDialog.DialogCode.Accepted)
