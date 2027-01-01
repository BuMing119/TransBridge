# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit per-entry choices for durable AI candidates and overwritten text."""

from PyQt6.QtCore import QAbstractTableModel, QItemSelection, QItemSelectionModel, QModelIndex, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableView,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
)

from transbridge.converter.translation_entry import STAGE_LABELS
from transbridge.ui.foundation.components.review import wrap_review_table
from transbridge.ui.foundation.components.text_comparison import ReviewText, TextComparison
from transbridge.ui.paratranz._ui_primitives import ParaTranzSelectionBar

from ._theme_support import AiThemeBinding
from .task_merge_review import TaskMergeReview
from .task_widget_style import configure_task_button, configure_task_host, configure_task_tabs, configure_task_title

_REASONS = {
    "source_changed_or_missing": "原文、上下文已变化或词条已删除",
    "decision_stale": "当前内容已再次修改，请核对后重新选择",
    "translation_stage_conflict": "当前译文或状态与任务输入不同",
}


class MergeRowsModel(QAbstractTableModel):
    headers = ("条目", "当前译文", "AI 结果", "最近覆盖前译文", "合入状态")

    def __init__(self, review):
        super().__init__(review)
        self.review, self.keys = review, ()

    def reset(self):
        self.beginResetModel()
        self.keys = tuple(self.review.rows)
        self.endResetModel()

    @property
    def missing_current_label(self):
        return "当前版本内容不可用" if self.review.error else "词条已不存在"

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.keys)

    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in {Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole}:
            return None
        key = self.keys[index.row()]
        row, current = self.review.rows[key], self.review.current.get(key)
        previous = self.review.previous.get(key, ())
        labels = {"applied": "已应用", "kept_current": "已保留当前", "pending": "待处理", "restored": "已恢复"}
        values = (
            key.local_key,
            current.translation if current is not None else self.missing_current_label,
            row["text"],
            previous[0].translation if previous else "—",
            labels.get(row.get("merge_status", ""), "待应用")
            + (f" · {_REASONS.get(row['merge_reason'], '存在内容分歧')}" if row.get("merge_reason") else ""),
        )
        text = values[index.column()]
        if len(text) > ReviewText.page_length and index.column() in (1, 2, 3):
            return f"长文本（{len(text):,} 字），选择此行后在下方查看全文"
        return text


class TaskMergeDialog(QDialog):
    def __init__(self, ctx, directory, task_id, *, parent=None, store=None, theme_view=None):
        super().__init__(parent)
        self.setWindowTitle("处理已保存的 AI 结果")
        configure_task_host(self)
        self.resize(1080, 600)
        self.review = TaskMergeReview(ctx, directory, task_id, self, store=store)
        layout = QVBoxLayout(self)
        self.status = QLabel("正在读取已保存的结果…")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        configure_task_title(self.status, "hint")
        layout.addWidget(self.status)
        splitter = QSplitter(Qt.Orientation.Vertical, self)
        splitter.setProperty("tbReviewSplitter", True)
        self.table = QTableView()
        self.table.setAccessibleName("待处理的已保存结果")
        self.model = MergeRowsModel(self.review)
        self._selection_scope = None
        self._displayed_rows = {}
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        for column in (1, 2, 3):
            self.table.setColumnWidth(column, 250)
        splitter.addWidget(wrap_review_table(self.table))
        self.details = QTabWidget()
        configure_task_tabs(self.details)
        self.comparison = TextComparison("当前译文", "AI 结果")
        self.previous_text = ReviewText("最近覆盖前译文")
        self.comparison.addWidget(self.previous_text)
        self.details.addTab(self.comparison, "译文对照")
        self.detail = QTextEdit()
        self.record_text = ReviewText("当前行的完整记录", editor=self.detail)
        self.details.addTab(self.record_text, "原文与完整记录")
        splitter.addWidget(self.details)
        splitter.setSizes([280, 240])
        layout.addWidget(splitter, 1)
        self.table.selectionModel().currentRowChanged.connect(self._detail)
        self.buttons = []
        for text, action in (
            ("保留所选当前译文", lambda: self.review.resolve(self.selected_keys(), keep=True)),
            ("采纳所选 AI 结果", lambda: self.review.resolve(self.selected_keys())),
            ("恢复所选覆盖前译文", lambda: self.review.resolve(self.selected_keys(), restore=True)),
        ):
            button = QPushButton(text)
            configure_task_button(button, primary=text == "采纳所选 AI 结果")
            button.clicked.connect(action)
            self.buttons.append(button)
        self.selection_bar = ParaTranzSelectionBar(
            self, actions=self.buttons, on_clear=self.table.clearSelection, accessible_name="所选结果的合入操作"
        )
        layout.addWidget(self.selection_bar)
        self.table.selectionModel().selectionChanged.connect(self._sync_actions)
        actions = QHBoxLayout()
        refresh = QPushButton("刷新当前内容")
        configure_task_button(refresh)
        refresh.clicked.connect(self.review.refresh)
        self.buttons.append(refresh)
        actions.addWidget(refresh)
        self.retry_save = QPushButton("重试保存")
        configure_task_button(self.retry_save, primary=True)
        self.retry_save.setToolTip("仅补存任务记录，不会再次修改译文或调用模型。")
        self.retry_save.setAccessibleDescription(self.retry_save.toolTip())
        self.retry_save.clicked.connect(lambda: self.review.retry_save())
        actions.addWidget(self.retry_save)
        actions.addStretch(1)
        close = QPushButton("关闭")
        configure_task_button(close)
        close.setDefault(True)
        close.clicked.connect(self.close)
        actions.addWidget(close)
        layout.addLayout(actions)
        self.review.changed.connect(self._refresh)
        self._theme = AiThemeBinding(self, theme_view, lambda _: None)
        self.review.refresh()

    def selected_keys(self):
        return {self.model.keys[index.row()] for index in self.table.selectionModel().selectedRows()}

    @property
    def busy(self):
        return self.review.busy

    def _refresh(self):
        self.status.setText(
            "正在保存任务记录…"
            if self.busy and self.review.confirmation_finish_pending
            else self.review.error or "处理期间再次修改的词条会保留待处理。"
        )
        if self.busy:
            self._sync_actions()
            return
        self._refresh_rows()
        self._sync_actions()

    def _refresh_rows(self):
        review = self.review
        scope = (review.task_id, review.identity) if review.ctx.active_version_identity == review.identity else None
        selection = self.table.selectionModel()
        current = selection.currentIndex()
        current_key = self.model.keys[current.row()] if current.isValid() else None
        selected = self.selected_keys() if scope and scope == self._selection_scope else set()
        self.model.reset()
        self._detail(QModelIndex(), QModelIndex())
        if selected:
            restored = QItemSelection()
            start = None
            for index, key in enumerate(self.model.keys):
                if key not in selected or self._displayed_rows.get(key) != review.rows[key]:
                    if start is not None:
                        restored.select(start, self.model.index(index - 1, self.model.columnCount() - 1))
                        start = None
                    continue
                if start is None:
                    start = self.model.index(index, 0)
                if key == current_key:
                    selection.setCurrentIndex(self.model.index(index, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
            if start is not None:
                restored.select(start, self.model.index(self.model.rowCount() - 1, self.model.columnCount() - 1))
            selection.select(restored, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self._selection_scope, self._displayed_rows = scope, review.rows

    def _sync_actions(self):
        keys = self.selected_keys()
        available = not self.busy and not self.review.shutting_down
        pending = self.review.confirmation_finish_pending
        self.retry_save.setVisible(pending)
        self.retry_save.setEnabled(available and pending)
        available = available and not pending
        can_resolve = bool(keys) and available and self.review.can_resolve
        count = len(keys)
        scope_label = f"对照区显示当前行，操作将作用于所选 {count} 项" if count > 1 else None
        self.selection_bar.update_selection(count, label=scope_label)
        for button in self.buttons[:2]:
            button.setEnabled(can_resolve)
        restorable = all(self.review.previous.get(key) and key in self.review.current for key in keys)
        self.buttons[2].setEnabled(can_resolve and restorable)
        self.buttons[3].setEnabled(available)

    def _detail(self, current, _previous):
        if not current.isValid():
            self.details.hide()
            self.comparison.set_texts("", "")
            self.previous_text.set_text("")
            self.record_text.set_text("")
            return
        key = self.model.keys[current.row()]
        row, live = self.review.rows[key], self.review.current.get(key)
        previous = self.review.previous.get(key, ())
        live_stage = STAGE_LABELS.get(live.stage, str(live.stage)) if live else "—"
        candidate_stage = STAGE_LABELS.get(row["stage"], str(row["stage"]))
        current_title, candidate_title = f"当前译文（{live_stage}）", f"AI 结果（{candidate_stage}）"
        self.comparison.left_field.set_title(current_title)
        self.comparison.right_field.set_title(candidate_title)
        self.comparison.set_texts(live.translation if live else self.model.missing_current_label, row["text"])
        self.previous_text.setVisible(bool(previous))
        prior_title = "最近覆盖前译文"
        if previous:
            prior_title += f"（{STAGE_LABELS.get(previous[0].stage, str(previous[0].stage))}）"
        self.previous_text.set_title(prior_title)
        self.previous_text.set_text(previous[0].translation if previous else "")
        original = live.original if live else self.model.missing_current_label
        self.record_text.set_text(
            f"任务原文\n{row['before']['original']}\n\n当前原文\n{original}"
            f"\n\n{current_title}\n{live.translation if live else '—'}\n\n{candidate_title}\n{row['text']}"
            f"\n\n{prior_title}\n{previous[0].translation if previous else '没有已确认的覆盖记录'}"
        )
        self.details.show()

    def shutdown(self):
        self.review.shutdown()

    def resume_exports(self):
        self.review.resume_exports()

    def _request_close(self, after_finish):
        if self.busy:
            self.status.setText("正在处理任务结果，请等待处理完成后关闭。")
            return False
        if self.review.confirmation_finish_pending and not self.review.shutting_down:
            self.review.retry_save(on_success=after_finish)
            return False
        self.review.close()
        return True

    def closeEvent(self, event):
        if self._request_close(self.close):
            event.accept()
        else:
            event.ignore()

    def done(self, result):
        if self._request_close(lambda: self.done(result)):
            super().done(result)
