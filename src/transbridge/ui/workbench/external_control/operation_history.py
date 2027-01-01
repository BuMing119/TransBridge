# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Window-local, nonmodal inspection of external edits and their inverses."""

from datetime import datetime
from threading import Event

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
)

from transbridge.application.workbench_api.history import confirm_undo, preview_undo, reconcile
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip, style_readonly_field, wrap_review_table
from transbridge.ui.tools.smart_assistant.change_preview_view import ChangeTableModel
from transbridge.ui.tools.terminology.async_actions import AsyncActionRunner

_STATUS = {
    "awaiting_review": "待审核",
    "committing": "正在核对",
    "staged": "已应用，待保存",
    "saved": "已保存",
    "superseded": "保存前有改动被替换",
    "save_failed": "保存失败，请重试保存",
    "unknown": "结果待核对，请勿重复提交",
    "cancelled": "已取消",
    "rejected": "未批准或已退回",
}


class _HistoryModel(ChangeTableModel):
    headers = ("时间", "操作", "来源", "申请条数", "实际变更", "冲突或保留", "状态")

    def values(self, row):
        record = self.rows[row]
        return (
            datetime.fromtimestamp(record.created_at).strftime("%Y-%m-%d %H:%M:%S"),
            "撤销" if record.undo_of else "外部建议",
            record.source,
            str(len(record.proposals)),
            "待核对" if record.status == "unknown" else str(record.public()["count"]),
            str(len(record.conflicts)),
            _STATUS.get(record.status, record.status),
        )

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        value = super().data(index, role)
        return literal_tooltip(value) if role == Qt.ItemDataRole.ToolTipRole and value else value

    def install(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class OperationHistory(QDialog):
    """Keep local history usable after the script exits or its grant ends."""

    def __init__(self, parent, *, store, commands, commit, identity, binding, save_failed, check_grant):
        super().__init__(parent)
        self._store = store
        self._commands = commands
        self._commit = commit
        self._identity = identity
        self._binding = binding
        self._save_failed = save_failed
        self._check_grant = check_grant
        self._runner = AsyncActionRunner(self, on_error=self._error)
        self._cancel = Event()
        self._preview = None
        self._pending = None
        self._busy = False
        self.setWindowTitle("外部操作历史")
        self.resize(960, 560)
        layout = QVBoxLayout(self)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.notice)
        self.table = QTableView()
        self.table.setAccessibleName("当前翻译版本与来源的外部操作")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.model = _HistoryModel((), self)
        self.table.setModel(self.model)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(80)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.table.selectionModel().currentRowChanged.connect(self._selection)
        layout.addWidget(wrap_review_table(self.table, self), 3)
        self.detail = QPlainTextEdit()
        self.detail.setAccessibleName("所选操作的完整修改和保留原因")
        style_readonly_field(self.detail)
        layout.addWidget(self.detail, 2)
        tools = QHBoxLayout()
        self.refresh = QPushButton("刷新")
        self.refresh.clicked.connect(lambda: self._reload())
        self.preview_button = QPushButton("核对可撤销项")
        self.preview_button.clicked.connect(self._inspect)
        self.reject_button = QPushButton("拒绝撤销请求")
        self.reject_button.clicked.connect(self._decline)
        self.confirm = QPushButton("确认撤销")
        self.confirm.clicked.connect(self._apply)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        tools.addStretch()
        for button in (self.refresh, self.preview_button, self.reject_button, self.confirm, close):
            button.setAutoDefault(False)
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            tools.addWidget(button)
        ComponentStyle.apply_state(self.confirm, SemanticState.PRIMARY)
        layout.addLayout(tools)

    def showEvent(self, event):
        super().showEvent(event)
        self._cancel = Event()
        self._reload()

    def hideEvent(self, event):
        self._cancel.set()
        self._pending = None
        self._preview = None
        self.model.install(())
        self.detail.clear()
        super().hideEvent(event)

    def request_undo(self, undo_record, check):
        if self.isVisible() and (self._busy or self._preview is not None):
            self.notice.setText("收到新的撤销请求。处理当前操作后请刷新。")
            return
        self._pending = (undo_record.project_operation_id, check)
        if self.isVisible():
            self._reload()
        else:
            self.show()

    def _selected(self):
        index = self.table.currentIndex()
        if index.isValid() and index.row() < len(self.model.rows):
            return self.model.rows[index.row()]
        return None

    def _selection(self, *_):
        if self._preview is not None:
            self.notice.setText("已切换操作，请重新核对可撤销项。")
        self._preview = None
        self.detail.clear()
        record = self._selected()
        if record:
            lines = [
                f"工程 {record.project_id}　翻译版本 {record.variant_id}　来源 {record.source}",
                f"操作 {record.operation_id}　工程操作 {record.project_operation_id}",
            ]
            if record.undo_of:
                lines.append(f"撤销的工程操作 {record.undo_of}")
            lines.extend(record.conflicts)
            if record.status == "superseded" and record.after:
                lines.append(f"共 {len(record.approved) - len(record.after)} 条在保存前被替换。")
            if record.public()["count"] and not record.after:
                lines.append("缺少可核验的提交后快照，无法自动撤销。")
            for item in record.approved or record.proposals:
                lines.append(
                    f"\n{item.before.legacy_id}　{item.before.original}\n"
                    f"{item.before.translation} → {item.edit.translation}　阶段 {item.before.stage} → {item.edit.stage}"
                )
            self.detail.setPlainText("\n".join(lines))
        self._sync()

    def _sync(self):
        record = self._selected()
        ready = bool(record and not self._busy)
        pending = ready and bool(record.undo_of) and record.status == "awaiting_review"
        self.table.setEnabled(not self._busy)
        self.refresh.setEnabled(not self._busy)
        self.preview_button.setEnabled(
            pending or (ready and not record.undo_of and bool(record.after) and record.status != "unknown")
        )
        self.reject_button.setEnabled(pending)
        count = len(self._preview.approved) if self._preview else 0
        self.confirm.setText(f"确认撤销 {count} 条" if count else "确认撤销")
        self.confirm.setEnabled(ready and count > 0)

    def _run(self, task, callback):
        self._busy = True
        self._sync()
        self.notice.setText("正在核对操作记录…")
        generation, cancel = self._binding(), self._cancel

        def finish(result, *, failure=False):
            if cancel.is_set():
                return
            self._busy = False
            if self._binding() != generation:
                self.close()
                return
            if failure:
                self._error(result)
            else:
                callback(result)
                self._sync()

        self._runner.run(task, finish, on_error=lambda error: finish(error, failure=True))

    def _error(self, error):
        self._preview = None
        message = error.message if isinstance(error, WorkbenchError) else "无法核对操作，请检查工程和数据目录后刷新。"
        self.notice.setText(message)
        self._sync()

    def _reload(self):
        try:
            identity = self._identity()
        except WorkbenchError as error:
            self._error(error)
            return
        failed = self._save_failed()
        store, commands = self._store, self._commands

        def load():
            return tuple(reconcile(store, commands, record, save_failed=failed) for record in store.history(*identity))

        self._run(load, self._loaded)

    def _loaded(self, records):
        self._preview = None
        self.model.install(records)
        if not records:
            self.notice.setText("当前翻译版本和来源尚无外部操作。")
            return
        self.notice.setText("撤销前请核对可恢复的译文。保存失败时请用工作台的保存功能重试。")
        row = next(
            (
                i
                for i, record in enumerate(records)
                if self._pending and record.project_operation_id == self._pending[0]
            ),
            0,
        )
        self.table.selectRow(row)

    def _inspect(self):
        selected = self._selected()
        request = selected if selected.undo_of else None
        if request:
            selected = next((r for r in self.model.rows if r.project_operation_id == request.undo_of), None)
            if selected is None:
                self._error(WorkbenchError("UNDO_UNAVAILABLE", "找不到原操作，请刷新后核对。"))
                return
        commit, store = self._commit, self._store

        def inspect():
            current = None
            if request:
                current = store.get(request.grant_id, request.operation_id)
                if current is None or current.status != "awaiting_review":
                    raise WorkbenchError("OPERATION_CONFLICT", "撤销请求已失效，请刷新操作历史。")
            return preview_undo(commit, selected, current)

        self._run(inspect, self._review)

    def _review(self, preview):
        self._preview = preview
        self.notice.setText(
            f"可撤销 {len(preview.approved)} 条，保留 {len(preview.retained)} 条。确认后将一次恢复下列可撤销项。"
        )
        lines = [f"保留　{reason}" for reason in preview.retained]
        lines.extend(
            f"\n撤销　{item.before.legacy_id}　{item.before.original}\n"
            f"{item.before.translation} → {item.edit.translation}　阶段 {item.before.stage} → {item.edit.stage}"
            for item in preview.approved
        )
        self.detail.setPlainText("\n".join(lines))

    def _decline(self):
        record, store = self._selected(), self._store
        self._run(lambda: store.update(record, "rejected"), lambda _: self._reload())

    def _apply(self):
        preview = self._preview
        grant_check, cancel = self._check_grant, self._cancel
        pending = self._pending
        store, commit = self._store, self._commit

        def check():
            if cancel.is_set():
                raise WorkbenchError("BINDING_EXPIRED", "本次核对已结束，请重新打开操作历史。")
            if preview.request:
                grant_check(preview.request.grant_id)
                if pending and preview.request.project_operation_id == pending[0]:
                    pending[1]()

        self._run(lambda: confirm_undo(store, commit, preview, check=check), lambda _: self._reload())
