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
        self._selection_ready = False
        self._reload_after_open = False
        self._selected_before_open = None
        self._snapshots = QListWidget(self)
        style_review_list(self._snapshots)
        self._snapshots.setAccessibleName("历史还原点列表")
        self._snapshots.itemSelectionChanged.connect(self._update_actions)
        self._layout.addWidget(self._snapshots, 1)
        row = QHBoxLayout()
        self._create = self.button(row, "创建还原点…", self._create_snapshot)
        self._reload = self.button(row, "刷新", self._retry)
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

    def refresh(self) -> None:
        if self.disposed:
            return
        reason = self.unavailable_reason()
        if reason:
            self._reload_after_open = self.scope is not None and self.targets_current_scope()
            selected = self._snapshots.selectedItems()
            if self._detached:
                self._selected_before_open = None
            elif selected:
                self._selected_before_open = selected[0].data(Qt.ItemDataRole.UserRole).identity
            self._selection_ready = False
            self._snapshots.clear()
            returned = self._detached and self._is_bound_scope()
            self.set_status("已返回原翻译版本，请刷新还原点列表。" if returned else reason)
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
        self._selection_ready = False
        self._snapshots.clear()
        self.set_status("正在读取历史还原点…")
        self._update_actions()
        if not self._transfer.list_snapshots(
            self.scope, on_result=self._show_snapshots, on_error=self._load_failed, on_finished=self._read_finished
        ):
            self._load_failed("另一项后台操作仍在进行。请稍后刷新。")
            self._read_finished()

    def _retry(self) -> None:
        if self._is_bound_scope():
            self._detached = False
            self.reload()

    def _show_snapshots(self, snapshots) -> None:
        if self.disposed or self.unavailable_reason() or self._reload_after_open:
            return
        selection = None
        for snapshot in snapshots:
            item = QListWidgetItem(f"{snapshot.name}（修订 {snapshot.revision}）", self._snapshots)
            item.setData(Qt.ItemDataRole.UserRole, snapshot)
            item.setToolTip(literal_tooltip(f"{item.text()}\n{snapshot.identity}"))
            if snapshot.identity == self._selected_before_open:
                selection = item
        self._snapshots.setCurrentItem(selection)
        self._selected_before_open = None
        self._selection_ready = True
        self.set_status("" if snapshots else "当前版本尚无历史还原点。")

    def _load_failed(self, error: str) -> None:
        if not self.disposed and not self.unavailable_reason() and not self._reload_after_open:
            self.set_status(f"无法读取历史还原点：{error}")

    def _read_finished(self) -> None:
        self._busy = False
        self.refresh()

    def _update_actions(self) -> None:
        ready = self.scope is not None and not self._busy and not self.unavailable_reason()
        selected = self._selection_ready and bool(self._snapshots.selectedItems())
        self._create.setEnabled(ready)
        returned = self._detached and self._is_bound_scope() and not self.context.project_opening
        self._reload.setEnabled(ready or (not self._busy and returned and not self.context.project_view_failed))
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
            self._read_finished()

    def _operation_finished(self) -> None:
        self._busy = False
        self.reload()

    def _create_snapshot(self) -> None:
        self._run_operation(self._transfer.save_snapshot, scope=self.scope)

    def _apply(self, operation) -> None:
        items = self._snapshots.selectedItems()
        if self._selection_ready and items:
            self._run_operation(operation, items[0].data(Qt.ItemDataRole.UserRole), self.scope)
