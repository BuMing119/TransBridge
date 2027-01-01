# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A reopenable view of an independently owned AI task."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.translation.entry_alias import ai_entry_id
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.windowing import show_and_activate

from ._theme_support import AiThemeBinding
from .task_activity_panel import TaskActivityPanel
from .task_outcome_dialog import TaskOutcomeDialog
from .task_run import AiTaskRun
from .task_run_presentation import source_label
from .task_source_table import SourceProgressTable
from .task_widget_style import configure_task_button, configure_task_host, configure_task_title


class AiTaskProgressWindow(QWidget):
    translation_completed = pyqtSignal()

    def __init__(self, request, session, activity, *, client=None, project_id=None, theme_view=None, consistency=None):
        super().__init__(None, Qt.WindowType.Window)
        self.run = AiTaskRun(request, session, activity, client=client, project_id=project_id, consistency=consistency)
        self.request, self.session, self.activity = request, session, activity
        self._theme_view = theme_view
        self._dialogs = []
        self._preview_open = False
        self._last_selected = None
        self._primary_button = None
        self.setWindowTitle("AI 翻译任务")
        configure_task_host(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        configure_task_title(self.status, "section")
        layout.addWidget(self.status)
        self.result_summary = QLabel()
        self.result_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.result_summary.setWordWrap(True)
        layout.addWidget(self.result_summary)
        self.project_summary = QLabel()
        self.project_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.project_summary.setWordWrap(True)
        self.project_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        progress_labels = QHBoxLayout()
        progress_labels.addWidget(self.project_summary, 1)
        self.progress_count = QLabel()
        self.progress_count.setTextFormat(Qt.TextFormat.PlainText)
        progress_labels.addWidget(self.progress_count)
        layout.addLayout(progress_labels)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        ComponentStyle.apply_static(self.bar, ComponentKind.PROGRESS)
        layout.addWidget(self.bar)
        self.request_status = QLabel()
        self.request_status.setTextFormat(Qt.TextFormat.PlainText)
        self.request_status.setWordWrap(True)
        configure_task_title(self.request_status, "meta")
        self.run.request_state.changed.connect(self._request_counts_changed)
        self._request_counts_changed(self.run.request_state.text)
        layout.addWidget(self.request_status)
        self.sources = SourceProgressTable()
        self.sources.setHeaderLabels(["处理内容", "阶段", "进度", "当前处理"])
        self.sources.setRootIsDecorated(False)
        self.sources.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.sources.setWordWrap(False)
        header = self.sources.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.rows = {}
        for task in session.tasks:
            row = QTreeWidgetItem([source_label(session.tasks, task.key), "等待", "—", f"{len(task.entries)} 条"])
            row.setData(0, Qt.ItemDataRole.UserRole, task.key)
            row.setToolTip(0, row.text(0))
            self.sources.addTopLevelItem(row)
            self.rows[task.key] = row
        self.sources.setColumnWidth(0, 290)
        layout.addWidget(self.sources)
        self.activity_panel = TaskActivityPanel(self)
        self.logs = self.activity_panel.logs
        self.log_toggle = self.activity_panel.toggle
        self.log_button = QPushButton("LLM 日志")
        configure_task_button(self.log_button)
        self.log_button.clicked.connect(self._open_log)
        log_policy = self.log_button.sizePolicy()
        log_policy.setRetainSizeWhenHidden(True)
        self.log_button.setSizePolicy(log_policy)
        self.log_button.hide()
        self.activity_panel.header.insertWidget(1, self.log_button)
        self.log_toggle.toggled.connect(self.log_button.setVisible)
        layout.addWidget(self.activity_panel, 1)
        self.record_status = QLabel()
        self.record_status.setWordWrap(True)
        self.save_status = QLabel()
        self.save_status.setWordWrap(True)
        layout.addWidget(self.record_status)
        layout.addWidget(self.save_status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        for name, label, callback in (
            ("pause_button", "暂停", self.run.toggle_pause),
            ("preview_button", "确认结果", self._confirm),
            ("retry_button", "重试失败条目", self.run.retry),
            ("save_button", "保存项目", self.run.save),
            ("report_button", "查看结果", self._open_report),
            ("stop_button", "取消任务", self._stop),
        ):
            button = QPushButton(label)
            configure_task_button(button)
            button.clicked.connect(callback)
            buttons.addWidget(button)
            setattr(self, name, button)
        layout.addLayout(buttons)
        self.retry_record_button = QPushButton("重试保存")
        configure_task_button(self.retry_record_button)
        self.retry_record_button.setToolTip("仅补存任务记录，不会再次合并译文或调用模型。")
        self.retry_record_button.setAccessibleDescription(self.retry_record_button.toolTip())
        self.retry_record_button.clicked.connect(self.run.completion.retry_record)
        layout.addWidget(self.retry_record_button)
        self._theme = AiThemeBinding(self, theme_view, lambda _: self.sources.updateGeometry())
        self.run.changed.connect(self._refresh)
        self.run.logged.connect(self.activity_panel.append)
        self.run.preview_requested.connect(self._offer_preview)
        self.run.translation_completed.connect(self.translation_completed)
        self.run.completion_notice.connect(self._show_completion)
        self._refresh()
        self.resize(720 if len(session.tasks) == 1 else 860, self.sizeHint().height())

    def _request_counts_changed(self, text):
        self.request_status.setText(text)
        self.request_status.setVisible(bool(text))

    def prepare(self):
        self.run.prepare()

    def _refresh(self):
        run = self.run
        self.status.setText(run.status)
        self.result_summary.setText(run.result_summary)
        self.result_summary.setVisible(bool(run.result_summary))
        record_error = run.completion.has_record_error
        self.record_status.setText(run.completion.record_message if record_error else run.records.status)
        self.record_status.setVisible(record_error or (bool(run.records.status) and not run.running))
        self.save_status.setText(run.save_status)
        self.save_status.setVisible(bool(run.save_status))
        self.retry_record_button.setVisible(record_error)
        self.retry_record_button.setEnabled(record_error and not run.busy and not run.shutting_down)
        current, total, pattern = run.progress
        self.bar.setRange(0, total)
        self.bar.setValue(current)
        self.bar.setFormat(pattern)
        self.bar.setAccessibleName(pattern)
        self._refresh_source_progress()
        if self._last_selected != run.selected_key and run.selected_key in self.rows:
            self.sources.setCurrentItem(self.rows[run.selected_key])
            self._last_selected = run.selected_key
        self.pause_button.setEnabled(run.worker is not None and not run.completion_received and not run.cancelled)
        self.pause_button.setText("继续" if run.pause_state != "running" else "暂停")
        self.stop_button.setText("取消任务" if run.running and not run.completion_received else "关闭")
        self.stop_button.setEnabled(not run.cancelled or not run.running)
        self.retry_button.setEnabled(run.can_retry)
        self.preview_button.setText("确认结果" if run.state == "pending_confirmation" else "应用成功结果")
        self.preview_button.setEnabled(run.can_apply_success and not self._preview_open)
        self.report_button.setEnabled(run.records.record is not None)
        self.save_button.setText("保存项目")
        self.save_button.setEnabled(self.session.can_save and not self.session.is_busy)
        self._refresh_actions()
        self.activity_panel.observe(run)

    def _refresh_source_progress(self):
        view = getattr(self.run, "progress_view", None)
        summary = getattr(view, "summary", "")
        source_rows = getattr(view, "source_rows", {})
        single = getattr(view, "single_source_key", None)
        self.sources.setVisible(single is None)
        row = source_rows.get(single)
        if single is not None and self.run.state == "running" and self.run.pause_state == "running":
            label = self.rows[single].text(0)
            if row and getattr(view, "show_single_phase", False):
                self.status.setText(f"{label} · {row.phase}")
                summary = row.detail
            else:
                self.status.setText(f"正在执行 · {label}")
        show_bar = self.run.running and not getattr(view, "show_source_overview", False)
        self.bar.setVisible(show_bar)
        self.project_summary.setText(summary.partition("\n")[0])
        self.project_summary.setToolTip(summary)
        self.project_summary.setVisible(bool(summary))
        self.progress_count.setText(self.bar.text())
        self.progress_count.setVisible(show_bar and self.bar.maximum() > 0)
        for key, (phase, detail) in self.run.rows.items():
            progress = "—"
            fraction = None
            source = source_rows.get(key)
            if source is not None and self.run.state == "running":
                phase, detail = source.phase, source.detail
                progress = getattr(source, "count_text", "") or (
                    f"{source.current:,} / {source.total:,}" if source.total > 0 else "—"
                )
                if source.total:
                    fraction = source.current / source.total
            row = self.rows[key]
            row.setData(2, Qt.ItemDataRole.UserRole, fraction)
            for column, value in enumerate((phase, progress, detail), start=1):
                row.setText(column, value)
                row.setToolTip(column, value)
        self.sources.updateGeometry()

    def _refresh_actions(self):
        run = self.run
        executing = run.worker is not None and not run.completion_received and not run.cancelled
        self.pause_button.setVisible(executing)
        self.retry_button.setVisible(run.can_retry)
        self.preview_button.setVisible(
            not run.cancelled
            and not run.blocked
            and not run.running
            and (run.state == "pending_confirmation" or bool(run.entries.ready_keys))
        )
        self.report_button.setVisible(run.records.record is not None and not run.running)
        self.save_button.setVisible(self.session.can_save)
        primary = None
        if executing:
            primary = self.pause_button
        elif run.running or self.session.is_busy:
            pass
        elif run.can_apply_success:
            primary = self.preview_button
        elif self.session.can_save:
            primary = self.save_button
        elif run.can_retry:
            primary = self.retry_button
        elif run.completion.has_record_error:
            primary = self.retry_record_button if self.retry_record_button.isEnabled() else None
        elif run.state == "error":
            primary = self.stop_button
        elif run.records.record is not None:
            primary = self.report_button
        else:
            primary = self.stop_button
        if primary is not self._primary_button:
            for button in (self._primary_button, primary):
                if button is not None:
                    selected = button is primary
                    button.setProperty("tbTaskPrimary", selected)
                    ComponentStyle.apply_state(button, SemanticState.PRIMARY if selected else SemanticState.DEFAULT)
            self._primary_button = primary

    def _offer_preview(self):
        if self.isVisible() and not self.isMinimized():
            self._confirm()

    def _confirm(self):
        if self._preview_open or self.run.state not in {"pending_confirmation", "failed", "partial"}:
            return
        self._preview_open = True
        try:
            self.run.completion.reset()
            preview = self._apply_preview if self.request.spec.execution_profile.preview_enabled else None
            self.run.apply_results(preview)
        finally:
            self._preview_open = False
            self._refresh()

    def _apply_preview(self):
        from ._polish_preview_dialog import _PolishPreviewDialog

        decisions = {}
        ready = self.run.entries.ready_keys
        for outcome in self.run.outcomes.values():
            entries = [
                entry
                for entry in outcome.task.polish_entries
                if entry.identity in ready and self.run.entries.entries[entry.identity].decision == "pending"
            ]
            if not entries:
                continue
            dialog = _PolishPreviewDialog(entries, outcome.polish, parent=self, theme_view=self._theme_view)
            dialog.setWindowTitle(f"{outcome.task.label} · 校改结果")
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            chosen = dialog.get_results()
            decisions.update({entry.identity: chosen.get(ai_entry_id(entry)) is not None for entry in entries})
        self.run.entries.decide(decisions)
        return True

    def _selected_key(self):
        single_key = getattr(self.run.progress_view, "single_source_key", None)
        if single_key is not None:
            return single_key
        row = self.sources.currentItem()
        return None if row is None else row.data(0, Qt.ItemDataRole.UserRole)

    def _open_report(self):
        from .task_result_dialog import TaskResultDialog

        record = self.run.records.record
        if record is None:
            return
        if self.run.merge_unconfirmed:
            record = dict(record, application_label=self.run.status)
        dialog = TaskResultDialog(
            record,
            source_key=self._selected_key(),
            theme_view=self._theme_view,
            review_results=self._open_merge_review
            if self.run.recovery.record is not None and not self.run.merge_unconfirmed
            else None,
        )
        self._dialogs.append(dialog)
        show_and_activate(dialog)

    def _open_merge_review(self):
        from .task_merge_dialog import TaskMergeDialog

        record = self.run.recovery.record
        if record is None or self.run.running or self.run.merge_unconfirmed:
            return
        dialog = TaskMergeDialog(
            self.session._ctx,
            self.session.project_dir,
            record["task_id"],
            store=self.run.recovery.store,
            theme_view=self._theme_view,
        )
        self._dialogs.append(dialog)
        show_and_activate(dialog)

    def _open_log(self):
        from ._llm_log_viewer import _LLMLogViewer

        outcome = self.run.outcomes.get(self._selected_key())
        path = self.run.log_paths.get(self._selected_key())
        if self._selected_key() not in self.run.log_paths and outcome is not None:
            path = outcome.log_dir
        if path:
            dialog = _LLMLogViewer(path)
            self._dialogs.append(dialog)
            show_and_activate(dialog)
        else:
            dialog = QMessageBox(self)
            dialog.setWindowTitle("LLM 日志")
            dialog.setText("日志不可用，请检查日志目录权限。" if path == "" else "正在等待日志目录创建，请稍后打开。")
            self._dialogs.append(dialog)
            dialog.open()

    def _show_completion(self, notice):
        if notice.get("refresh_only") and not any(
            isinstance(dialog, TaskOutcomeDialog) and dialog.isVisible() for dialog in self._dialogs
        ):
            return
        for previous in tuple(self._dialogs):
            if isinstance(previous, TaskOutcomeDialog):
                previous.close()
                self._dialogs.remove(previous)
                previous.deleteLater()
        dialog = TaskOutcomeDialog(self, notice)
        self.hide()
        self._dialogs.append(dialog)
        dialog.open()

    def reopen(self):
        if self.run.state in {"completed", "partial", "failed", "error", "cancelled"} and not self.run.busy:
            self._show_completion(self.run.completion.current_notice())
        else:
            show_and_activate(self)

    def _stop(self):
        if self.run.running and not self.run.completion_received:
            self.run.cancel()
        else:
            self.close()

    def is_running(self):
        return self.run.running

    def _prepare_failed(self, error):
        # The launch dialog presents synchronous startup errors itself.
        self.run._prepare_failed(error, notify=False)

    def closeEvent(self, event):
        # Window closure only changes visibility. Registry shutdown owns disposal.
        event.accept()

    def dispose(self):
        self.activity_panel.timer.stop()
        self.run.dispose()
        for dialog in self._dialogs:
            dialog.close()
        self._theme.close()
        self.close()
