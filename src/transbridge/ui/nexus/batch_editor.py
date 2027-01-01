# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage already inspected plans. Submission stays in the normal release workflow."""

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from transbridge.application.nexus.batch import plan_batch
from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.release_plan import ReleasePlan, preflight
from transbridge.ui.foundation.components import WrappingLabel
from transbridge.ui.foundation.components.review import literal_tooltip, style_review_list
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .presentation import action, badge, human_size, note, set_badge


class BatchEditor(QWidget):
    review_requested = pyqtSignal(object)
    size_changed = pyqtSignal(int)
    message = pyqtSignal(str)

    def __init__(
        self,
        parent: QWidget,
        current: Callable[[], ReleasePlan | None],
        *,
        scheme_name: Callable[[str], str] = lambda _: "",
    ):
        super().__init__(parent)
        self._current = current
        self._scheme_name = scheme_name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._hint = note()
        layout.addWidget(self._hint)
        self._add = action("加入当前文件", self._append, icon="file-plus")
        self._review = action("全部预览", self._show, icon="list-details")
        actions = FilterFlowLayout()
        actions.setSpacing(8)
        actions.addWidget(self._add)
        actions.addWidget(self._review)
        layout.addLayout(actions)
        self._items = QListWidget()
        style_review_list(self._items)
        self._items.setAccessibleName("待发布文件")
        layout.addWidget(self._items)
        self._summary = QWidget()
        row = QHBoxLayout(self._summary)
        row.setContentsMargins(0, 0, 0, 0)
        self._operation = badge()
        self._page = WrappingLabel()
        self._remove = action("移除", self._discard, icon="x", quiet=True)
        self._remove.setAccessibleName("从待发布文件中移除")
        row.addWidget(self._operation)
        row.addWidget(self._page, 1)
        row.addWidget(self._remove)
        layout.addWidget(self._summary)
        self._details = note()
        layout.addWidget(self._details)
        self._items.currentRowChanged.connect(self._selection)
        self.clear()

    def refresh(self) -> None:
        plan = self._current()
        ready = plan is not None and preflight(plan).ready
        self._add.setEnabled(ready)
        if not ready:
            hint = "先选好汉化包和汉化页面，填写文件信息。"
        elif self._items.count():
            hint = "要修改已加入的文件，请先移除再添加。"
        else:
            hint = "加入一个文件后，可继续选择下一个汉化包。"
        self._hint.setText(hint)
        self._selection()

    def clear(self) -> None:
        self._items.clear()
        self._selection()
        self.size_changed.emit(0)

    def _plans(self) -> tuple[ReleasePlan, ...]:
        return tuple(self._items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self._items.count()))

    def _append(self) -> None:
        try:
            plan = self._current()
            checked = preflight(plan) if plan else None
            if not checked or not checked.ready:
                raise NexusError("请先检查汉化包和文件信息。")
            plan_batch((*self._plans(), plan))
        except NexusError as exc:
            self.message.emit(str(exc))
            return
        item = QListWidgetItem(f"{plan.metadata.name}  ·  {plan.metadata.version}  ·  {plan.selection.page.name}")
        target = plan.selection
        info = [plan.archive.path, target.page.url]
        if target.file:
            info.append(f"{target.file.name}（{target.file.file_id}）")
        if plan.scope.scheme_id:
            info.append(f"译名方案　{plan.scope.scheme_id}")
        item.setToolTip(literal_tooltip("\n".join(info)))
        item.setData(Qt.ItemDataRole.UserRole, plan)
        item.setData(Qt.ItemDataRole.UserRole + 1, checked.expected_side_effects[1:])
        self._items.addItem(item)
        self._items.setCurrentItem(item)
        self.refresh()
        self.size_changed.emit(self._items.count())
        self.message.emit("")

    def _selection(self) -> None:
        item = self._items.currentItem()
        count = self._items.count()
        self._items.setVisible(bool(count))
        if count:
            line = max(self._items.sizeHintForRow(0), self._items.fontMetrics().height() + 10)
            self._items.setMinimumHeight(line + 8)
            self._items.setMaximumHeight(min(count, 5) * line + 8)
        self._review.setVisible(bool(count))
        self._review.setEnabled(bool(count))
        self._review.setText(f"预览 {count} 个文件")
        self._summary.setVisible(item is not None)
        self._details.setVisible(item is not None)
        if item is None:
            self._details.clear()
            self._page.clear()
            return
        plan = item.data(Qt.ItemDataRole.UserRole)
        target = plan.selection
        set_badge(self._operation, "更新" if target.file else "新增", "info")
        name = target.file.name if target.file else plan.metadata.name
        self._page.setText(f"{target.page.name}  /  {name}  ·  {plan.metadata.version}")
        effects = item.data(Qt.ItemDataRole.UserRole + 1)
        summary = f"{Path(plan.archive.path).name}  ·  {human_size(plan.archive.size)}"
        if plan.scope.scheme_id:
            summary += "  ·  " + (self._scheme_name(plan.scope.scheme_id) or "自选译名方案")
        self._details.setText(summary + ("\n" + "、".join(effects) if effects else ""))
        self._details.setToolTip(item.toolTip())

    def _discard(self) -> None:
        self._items.takeItem(self._items.currentRow())
        self.refresh()
        self.size_changed.emit(self._items.count())
        self.message.emit("已移除，本地汉化包仍保留。")

    def _show(self) -> None:
        self.review_requested.emit(plan_batch(self._plans()))
