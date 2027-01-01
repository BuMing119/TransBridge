# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project history listing with explicit access to live and persisted tasks."""

from __future__ import annotations

import logging

from PyQt6.QtCore import QPoint, QSignalBlocker, Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from transbridge.application.tasks.history_service import TaskHistoryService
from transbridge.application.translation.imported_task_history import ProjectTaskHistoryReader
from transbridge.ui.foundation.components import ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip, wrap_review_table
from transbridge.ui.paratranz._ui_primitives import ParaTranzSelectionBar
from transbridge.ui.windowing import show_and_activate
from transbridge.ui.workers import ApiWorker

from ._theme_support import AiThemeBinding
from .task_recovery_prompt import RECOVERABLE_STATES, matches_version, read_recovery_records, recovery_summary
from .task_widget_style import configure_task_button, configure_task_host

_MISSING = "所选任务记录已不存在。"
_RECOVERY_ERROR = "无法恢复此任务，请先查看已有结果。"

STATE_LABELS = {
    "preparing": "准备中",
    "running": "执行中",
    "failed": "有失败条目",
    "error": "失败",
    "cancelled": "已取消",
    "cancelling": "正在取消",
    "completed": "已完成",
    "pending_confirmation": "待确认",
    "partial": "部分已应用",
    "interrupted": "已中断",
    "applying": "应用未完成",
    "cleanup_pending": "临时材料清理待重试",
}


class TaskHistoryDialog(QDialog):
    def __init__(self, registry, *, theme_view=None, run_id=None):
        super().__init__()
        self.registry = registry
        identity = registry.ctx.active_version_identity
        self.project_id = identity[0] if identity is not None else None
        directory = registry.directory_provider()
        task_store = getattr(registry.ctx, "task_store", None)
        self.history = TaskHistoryService(task_store, registry.ctx.project_commands) if task_store is not None else None
        self.store = self.history or (ProjectTaskHistoryReader(directory, self.project_id) if directory else None)
        self.project_dir = directory
        self._theme_view = theme_view
        self._dialogs = []
        self.worker = None
        self._records = ()
        self._recovery_records = {}
        self._requested_run_id = run_id
        self._auto_open_run_id = run_id
        self._result_generation = 0
        self._closed = False
        self._selection_recovery_error = ""
        self._selection_cleared = False
        self.setWindowTitle("AI 任务记录")
        configure_task_host(self)
        self.resize(1060, 540)
        layout = QVBoxLayout(self)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setAccessibleName("任务记录读取状态")
        layout.addWidget(self.status)
        self.tasks = QTreeWidget()
        self.tasks.setAccessibleName("AI 任务记录")
        self.tasks.setHeaderLabels(["时间", "处理内容", "状态", "结果", "项目", "版本"])
        self.tasks.setRootIsDecorated(False)
        for column, width in enumerate((170, 200, 130, 240, 100)):
            self.tasks.setColumnWidth(column, width)
        self.tasks.itemDoubleClicked.connect(lambda *_: self.open_selected())
        self.tasks.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(wrap_review_table(self.tasks, self), 1)
        self.open_button = QPushButton("查看任务")
        configure_task_button(self.open_button, primary=True)
        self.open_button.setDefault(True)
        self.open_button.clicked.connect(self.open_selected)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.clicked.connect(self.refresh)
        self.delete_button = QPushButton("删除任务记录")
        self.delete_button.clicked.connect(self._delete_selected)
        self.reclaim_button = QPushButton("回收临时检查点")
        self.reclaim_button.clicked.connect(self._reclaim_selected)
        self.continue_button = QPushButton("继续任务")
        self.restart_button = QPushButton("重新开始")
        for button in (
            self.continue_button,
            self.restart_button,
            self.delete_button,
            self.reclaim_button,
            self.refresh_button,
        ):
            configure_task_button(button)
        ComponentStyle.apply_state(self.delete_button, SemanticState.ERROR)
        self.continue_button.clicked.connect(lambda: self._recover_selected(False))
        self.restart_button.clicked.connect(lambda: self._recover_selected(True))
        selection_actions = [self.open_button]
        if self.history is not None:
            selection_actions.extend((self.delete_button, self.reclaim_button))
        selection_actions.extend((self.continue_button, self.restart_button))
        self.selection_bar = ParaTranzSelectionBar(
            self, actions=selection_actions, on_clear=self.tasks.clearSelection, accessible_name="所选任务记录操作"
        )
        layout.addWidget(self.selection_bar)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.refresh_button)
        layout.addLayout(buttons)
        focus_order = [self.tasks, *selection_actions, self.selection_bar.clear_btn, self.refresh_button]
        for current, following in zip(focus_order, focus_order[1:]):
            self.setTabOrder(current, following)
        self._theme = AiThemeBinding(self, theme_view, lambda _: None)
        # Refresh live status at a bounded rate, without reading disk on each progress event.
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._populate)
        self.timer.start()
        self.refresh()

    @property
    def busy(self):
        return self.worker is not None

    def refresh(self, *, notice=""):
        if self.worker is not None or self._closed:
            return
        if self.store is None:
            self.status.setText("请先打开项目")
            self._populate()
            QTimer.singleShot(0, self._open_requested)
            return
        self.status.setText("正在读取任务记录")

        def loaded(result):
            records, recovery_records, recovery_error = result
            self._records = records
            self._recovery_records = {record["task_id"]: record for record in recovery_records}
            self.status.setText(recovery_error or notice or ("" if records or recovery_records else "暂无任务记录"))
            self._populate(catalog_loaded=True)

        def read():
            if self.history is not None:
                records, recoveries = self.history.catalog()
                return records, recoveries, ""
            records = tuple(
                record
                for record in self.store.list_records()
                if not record.get("project_id")
                or (self.project_id is not None and str(record["project_id"]) == str(self.project_id))
            )
            try:
                recovery_records = read_recovery_records(self.project_dir, project_id=self.project_id)
            except (OSError, ValueError, RuntimeError):
                logging.getLogger(__name__).exception("Could not read task recovery records")
                return records, (), "无法读取恢复信息，仍可查看已有结果。"
            return records, recovery_records, ""

        self._dispatch(read, loaded)

    def _populate(self, *, catalog_loaded=False):
        selected = self.tasks.currentItem()
        key = selected.data(0, Qt.ItemDataRole.UserRole) if selected else self._requested_run_id
        live = {
            run_id: win
            for run_id, win in self.registry.windows.items()
            if self.history is not None
            or (win.session.project_dir == self.project_dir and win.session.version_identity[0] == self.project_id)
        }
        records = {item["run_id"]: item for item in self._records}
        for run_id, record in self._recovery_records.items():
            records.setdefault(run_id, {**record, "run_id": run_id})
        for run_id, window in live.items():
            records[run_id] = window.run.records.record or {
                "run_id": run_id,
                "created_at": window.run.records.created_at,
                "project_id": window.session.version_identity[0],
                "variant_id": window.session.version_identity[1],
                "sources": [{"label": task.label} for task in window.session.tasks],
            }
        existing = {
            self.tasks.topLevelItem(index).data(0, Qt.ItemDataRole.UserRole): self.tasks.topLevelItem(index)
            for index in range(self.tasks.topLevelItemCount())
        }
        anchor = self.tasks.itemAt(QPoint(2, 2))
        vertical, horizontal = self.tasks.verticalScrollBar().value(), self.tasks.horizontalScrollBar().value()
        blocker = QSignalBlocker(self.tasks)
        rows = {}
        ordered = sorted(records.values(), key=lambda item: item.get("created_at", ""), reverse=True)
        for index, record in enumerate(ordered):
            run_id = record["run_id"]
            window = live.get(run_id)
            recovery = self._recovery_records.get(run_id)
            current_state = (recovery or record).get("state")
            state = window.run.status if window else STATE_LABELS.get(current_state, "已中断")
            if not window and current_state in {"running", "preparing", "cancelling"}:
                state = "已中断"
            if not window and current_state == "pending_confirmation":
                state = "待确认（已结束）"
            counts = record.get("counts", {})
            summary = (
                f"成功 {counts.get('successful', 0)} · 失败 {counts.get('failed', 0)}"
                f" · 未处理 {counts.get('unprocessed', 0)}"
            )
            if run_id in self._recovery_records:
                summary = recovery_summary(self._recovery_records[run_id])
            applied = record.get("applied")
            if window:
                applied = (
                    bool(window.session.applied_keys)
                    if hasattr(window.session, "applied_keys")
                    else window.session.completed
                )
            saved = window.session.project_saved if window else record.get("project_saved", record.get("saved"))
            project_state = "已保存" if saved else ("已应用" if applied else "未应用")
            if recovery is not None and window is None:
                if "project_saved" in recovery:
                    project_state = (
                        "已保存" if recovery["project_saved"] else "已应用" if recovery.get("applied") else "未应用"
                    )
                else:
                    project_state = "已保存部分结果" if recovery.get("applied_entries") else "保存状态待核验"
            if record.get("target_unavailable") or (recovery or {}).get("target_unavailable"):
                project_state = "原项目已删除"
                summary = f"{project_state} · {summary}"
            values = [
                record.get("created_at", "")[:19].replace("T", " "),
                "、".join(item["label"] for item in record.get("sources", ())),
                state,
                summary,
                project_state,
                str(record.get("version_label") or "未命名版本")
                if record.get("project_id")
                else "未知归属（仅供查看）",
            ]
            row = existing.pop(run_id, None)
            if row is None:
                row = QTreeWidgetItem()
                self.tasks.insertTopLevelItem(index, row)
            elif self.tasks.indexOfTopLevelItem(row) != index:
                self.tasks.takeTopLevelItem(self.tasks.indexOfTopLevelItem(row))
                self.tasks.insertTopLevelItem(index, row)
            row.setData(0, Qt.ItemDataRole.UserRole, run_id)
            for column, value in enumerate(values):
                row.setText(column, value)
                row.setToolTip(column, literal_tooltip(value))
            if recovery is not None and recovery.get("recovery_error"):
                row.setToolTip(2, _RECOVERY_ERROR)
            rows[run_id] = row
        for row in existing.values():
            self.tasks.takeTopLevelItem(self.tasks.indexOfTopLevelItem(row))
        current = rows.get(key)
        missing = key is not None and current is None and (selected is not None or catalog_loaded or not self.busy)
        if missing:
            self._selection_cleared = True
            self._requested_run_id = None
            self.status.setText(_MISSING)
        if current is None and rows and key is None and not self._selection_cleared:
            current = self.tasks.topLevelItem(0)
        if self.tasks.currentItem() is not current:
            self.tasks.setCurrentItem(current)
        if self._selection_cleared:
            self.tasks.clearSelection()
        if anchor is not None and anchor.treeWidget() is self.tasks:
            self.tasks.scrollToItem(anchor, QAbstractItemView.ScrollHint.PositionAtTop)
        elif selected is not None:
            self.tasks.verticalScrollBar().setValue(vertical)
        self.tasks.horizontalScrollBar().setValue(horizontal)
        del blocker
        self._update_recovery_buttons()

    def _selected_row(self):
        row = self.tasks.currentItem()
        return row if row is not None and row.isSelected() else None

    def _selection_changed(self):
        self._selection_cleared = not self.tasks.selectedItems()
        if not self._selection_cleared and self.status.text() == _MISSING:
            self.status.clear()
        self._update_recovery_buttons()

    def _selected_recovery(self, *, restart=False):
        row = self._selected_row()
        key = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        record = self._recovery_records.get(key)
        if (
            record is None
            or self.project_dir != self.registry.directory_provider()
            or self.registry.is_recovery_active(key)
            or not record.get("supported", True)
            or (not restart and record.get("state") not in RECOVERABLE_STATES)
            or not matches_version(record, getattr(self.registry.ctx, "active_version_identity", None))
        ):
            return None
        return record

    def _update_recovery_buttons(self):
        row = self._selected_row()
        key = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        self.selection_bar.update_selection(int(row is not None))
        error = self._recovery_records.get(key, {}).get("recovery_error", "")
        text = _RECOVERY_ERROR if error else ""
        if text or self.status.text() == self._selection_recovery_error:
            self.status.setText(text)
        self._selection_recovery_error = text
        available = not self.registry.shutting_down and not self._closed and not self.busy
        cleanup_pending = self._recovery_records.get(key, {}).get("state") == "cleanup_pending"
        self.open_button.setEnabled(available and row is not None and not cleanup_pending)
        self.delete_button.setText("重试清理" if cleanup_pending else "删除任务记录")
        self.delete_button.setEnabled(
            available
            and key is not None
            and key not in self.registry.windows
            and not self.registry.is_recovery_active(key)
        )
        record = self._recovery_records.get(key, {})
        self.reclaim_button.setEnabled(
            self.delete_button.isEnabled() and record.get("state") == "completed" and not record.get("result_kind")
        )
        self.refresh_button.setEnabled(available)
        self.continue_button.setEnabled(available and self._selected_recovery() is not None)
        self.restart_button.setEnabled(available and self._selected_recovery(restart=True) is not None)

    def _recover_selected(self, restart):
        if self.busy or self._closed or self.registry.shutting_down:
            return
        record = self._selected_recovery(restart=restart)
        if record is not None:
            self.registry.request_recovery(record, restart=restart)

    def open_selected(self):
        if self._closed or self.registry.shutting_down:
            return
        row = self._selected_row()
        if row is None or self.busy:
            return
        run_id = row.data(0, Qt.ItemDataRole.UserRole)
        if self._recovery_records.get(run_id, {}).get("state") == "cleanup_pending":
            return
        live = self.registry.windows.get(run_id)
        if live is not None and (self.history is not None or live.session.version_identity[0] == self.project_id):
            live.reopen()
            return
        if (
            self.history is None
            and run_id in self._recovery_records
            and not any(record["run_id"] == run_id for record in self._records)
        ):
            self.status.setText("该任务尚无完整结果报告，可选择继续任务或重新开始。")
            return
        if self.store is not None:
            generation = self._result_generation
            self._dispatch(
                lambda: self.store.load(run_id),
                lambda record: self._open_record(record, generation),
                refresh_on_error=True,
            )

    def _delete_selected(self):
        row = self._selected_row()
        if self.history is None or row is None or not self.delete_button.isEnabled():
            return
        run_id = row.data(0, Qt.ItemDataRole.UserRole)
        cleanup = self._recovery_records.get(run_id, {}).get("state") == "cleanup_pending"
        if (
            not cleanup
            and QMessageBox.question(
                self,
                "删除任务记录",
                "删除此任务的执行记录、续跑材料和待合入成果？已保存的项目译文将保留。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if self._selected_row() is row and self.delete_button.isEnabled():
            self._dispatch(lambda: self.history.delete(run_id), None, failure="任务记录未能完全清理。")

    def _reclaim_selected(self):
        if self.history is None or not self.reclaim_button.isEnabled():
            return
        row = self._selected_row()
        if row is not None:
            run_id = row.data(0, Qt.ItemDataRole.UserRole)
            self._dispatch(
                lambda: self.history.reclaim_checkpoints(run_id),
                lambda _: self.status.setText("已回收临时检查点，任务成果和报告已保留。"),
                failure="未能回收临时检查点。",
            )

    def _open_record(self, record, generation):
        if generation != self._result_generation or self._closed or self.registry.shutting_down:
            return
        row = self._selected_row()
        if row is None or row.data(0, Qt.ItemDataRole.UserRole) != record["run_id"]:
            return
        from .task_result_dialog import TaskResultDialog

        task_id = next(
            (
                key
                for key, recovery in self._recovery_records.items()
                if record["run_id"] in recovery.get("execution_runs", (key,))
            ),
            None,
        )
        dialog = TaskResultDialog(
            record,
            theme_view=self._theme_view,
            review_results=(lambda: self._open_merge_review(task_id))
            if task_id is not None
            and not record.get("target_unavailable")
            and matches_version(record, self.registry.ctx.active_version_identity)
            else None,
        )
        self._dialogs.append(dialog)
        show_and_activate(dialog)

    def _open_merge_review(self, task_id):
        from .task_merge_dialog import TaskMergeDialog

        dialog = TaskMergeDialog(
            self.registry.ctx,
            self.project_dir,
            task_id,
            theme_view=self._theme_view,
        )
        self._dialogs.append(dialog)
        show_and_activate(dialog)

    def _open_requested(self):
        run_id, self._auto_open_run_id = self._auto_open_run_id, None
        row = self.tasks.currentItem()
        if run_id is not None and row is not None and row.data(0, Qt.ItemDataRole.UserRole) == run_id:
            self.open_selected()

    def _dispatch(self, action, completed, *, failure="任务记录读取失败。", refresh_on_error=False):
        worker = ApiWorker(action, route_http_errors=False)
        self.worker = worker
        self._update_recovery_buttons()
        failed = False

        def on_error(_error):
            nonlocal failed
            failed = True
            self.status.setText(failure)

        if completed is not None:
            worker.result.connect(completed)
        worker.error.connect(on_error)

        def finished():
            self.worker = None
            worker.deleteLater()
            if not self._closed and (completed is None or failed and refresh_on_error):
                self.refresh(notice=failure if failed else "")
                return
            self._update_recovery_buttons()
            if self._auto_open_run_id is not None:
                QTimer.singleShot(0, self._open_requested)

        worker.finished.connect(finished)
        worker.start()

    def closeEvent(self, event):
        self._closed = True
        self._auto_open_run_id = None
        self._result_generation += 1
        self.timer.stop()
        event.accept()

    def showEvent(self, event):
        self._closed = False
        self.timer.start()
        self._update_recovery_buttons()
        super().showEvent(event)
