# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QListWidget, QListWidgetItem

from transbridge.ui.foundation.components import ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip, style_review_list
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .project_dialog import ProjectDialog


class SnapshotHistoryDialog(ProjectDialog):
    def __init__(self, parent, context, *, transfer) -> None:
        super().__init__(parent, context, "历史还原", fixed_variant=True)
        self._transfer = transfer
        self._busy = False
        self._active_read = None
        self._selection_ready = False
        self._reload_after_open = False
        self._selected_identity = None
        self._scroll_position = 0
        self._snapshots = QListWidget(self)
        style_review_list(self._snapshots)
        self._snapshots.setAccessibleName("历史还原点列表")
        self._snapshots.itemSelectionChanged.connect(self._update_actions)
        self._layout.addWidget(self._snapshots, 1)
        row = QHBoxLayout()
        self._create = self.button(row, "创建还原点…", self._create_snapshot)
        self._reload = self.button(row, "刷新", self.reload)
        row.addStretch()
        self._layout.addLayout(row)
        self._selection_actions = QFrame(self)
        self._selection_actions.setObjectName("tbSelectionActionsBar")
        self._selection_actions.setAccessibleName("所选还原点操作")
        actions = FilterFlowLayout(self._selection_actions)
        actions.setContentsMargins(6, 4, 6, 4)
        self._restore = self.button(actions, "恢复所选还原点…", lambda: self._apply(self._transfer.restore_snapshot))
        self._delete = self.button(actions, "删除所选还原点…", lambda: self._apply(self._transfer.remove_snapshot))
        ComponentStyle.apply_state(self._restore, SemanticState.PRIMARY)
        ComponentStyle.apply_state(self._delete, SemanticState.ERROR)
        self._layout.addWidget(self._selection_actions)
        self.add_close_button()
        self.reload()

    def _queue_refresh(self, *_args) -> None:
        # A detached list can be rebound only by reading its original scope again.
        if not self.disposed and self._detached and self._is_bound_scope():
            self._detached = False
        super()._queue_refresh()

    def _clear_snapshots(self) -> None:
        if self._selection_ready:
            selected = self._snapshots.selectedItems()
            self._selected_identity = selected[0].data(Qt.ItemDataRole.UserRole).identity if selected else None
            self._scroll_position = self._snapshots.verticalScrollBar().value()
        self._selection_ready = False
        self._snapshots.clear()

    def refresh(self) -> None:
        if self.disposed:
            return
        reason = self.unavailable_reason()
        if reason or self.scope is None:
            self._reload_after_open = self.scope is not None
            self._clear_snapshots()
            if self.scope is None:
                reason = "请先打开一个翻译版本。"
            elif self._detached:
                reason = "已切换工程或翻译版本。返回原版本后会自动更新还原点列表。"
            self.set_status(reason)
        else:
            self.refresh_target_label()
            if self._reload_after_open and not self._busy:
                self.reload()
                return
        self._update_actions()

    def reload(self) -> None:
        if self.disposed or self._busy:
            return
        if self.scope is None or self.unavailable_reason():
            self.refresh()
            return
        self._reload_after_open = False
        self._busy = True
        self._clear_snapshots()
        self.set_status("正在读取历史还原点…")
        self._update_actions()
        read = self._active_read = object()
        if not self._transfer.list_snapshots(
            self.scope,
            on_result=lambda records: self._show_snapshots(read, records),
            on_error=lambda _error: self._load_failed(read),
            on_finished=lambda: self._read_finished(read),
        ):
            if not self.disposed and self._active_read is read:
                self.set_status("另一项后台操作仍在进行，请稍后重试。")
                self._read_finished(read)

    def _accepts_read(self, read) -> bool:
        return (
            self._active_read is read
            and not self.disposed
            and not self._reload_after_open
            and not self.unavailable_reason()
        )

    def _show_snapshots(self, read, snapshots) -> None:
        if not self._accepts_read(read):
            return
        selection = None
        for snapshot in snapshots:
            item = QListWidgetItem(f"{snapshot.name}（修订 {snapshot.revision}）", self._snapshots)
            item.setData(Qt.ItemDataRole.UserRole, snapshot)
            item.setToolTip(literal_tooltip(f"{item.text()}\n{snapshot.identity}"))
            if snapshot.identity == self._selected_identity:
                selection = item
        self._snapshots.setCurrentItem(selection)
        self._snapshots.doItemsLayout()
        self._snapshots.verticalScrollBar().setValue(self._scroll_position)
        self._selection_ready = True
        status = "" if snapshots else "当前版本尚无历史还原点。"
        if self._selected_identity is not None and selection is None:
            status = "原来选中的还原点已不可用。" + status
        self.set_status(status)

    def _load_failed(self, read) -> None:
        if self._accepts_read(read):
            self.set_status("无法读取历史还原点，请检查工程文件是否可访问后重试。")

    def _read_finished(self, read) -> None:
        if self._active_read is not read:
            return
        self._active_read = None
        self._busy = False
        self.refresh()

    def _update_actions(self) -> None:
        ready = self.scope is not None and not self._busy and not self.unavailable_reason()
        selected = self._selection_ready and bool(self._snapshots.selectedItems())
        self._create.setEnabled(ready)
        self._reload.setEnabled(ready)
        self._selection_actions.setVisible(selected)
        self._restore.setEnabled(ready and selected)
        self._delete.setEnabled(ready and selected)

    def _run_operation(self, operation, *args, **kwargs) -> None:
        if self._busy or self.scope is None or self.unavailable_reason():
            self.refresh()
            return
        self._busy = True
        self._update_actions()
        if not operation(*args, **kwargs, on_finished=self._operation_finished):
            self._busy = False
            self.refresh()

    def _operation_finished(self) -> None:
        self._busy = False
        self.reload()

    def _create_snapshot(self) -> None:
        self._run_operation(self._transfer.save_snapshot, scope=self.scope)

    def _apply(self, operation) -> None:
        items = self._snapshots.selectedItems()
        if self._selection_ready and items:
            self._run_operation(operation, items[0].data(Qt.ItemDataRole.UserRole), self.scope)
