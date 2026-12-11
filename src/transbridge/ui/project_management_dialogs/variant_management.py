# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem

from transbridge.ui.foundation.components.review import literal_tooltip, style_review_list
from transbridge.ui.shell.action_catalog import IntentId

from .project_dialog import ProjectDialog


class VariantManagementDialog(ProjectDialog):
    def __init__(self, parent, context, *, dispatch, availability, switch) -> None:
        super().__init__(parent, context, "管理翻译版本")
        self._dispatch = dispatch
        self._availability = availability
        self._switch = switch
        self._versions = QListWidget(self)
        style_review_list(self._versions)
        self._versions.setAccessibleName("翻译版本列表")
        self._versions.itemSelectionChanged.connect(self._update_actions)
        self._versions.itemActivated.connect(lambda _item: self._switch_selected())
        self._layout.addWidget(self._versions, 1)
        row = QHBoxLayout()
        self._create = self.button(row, "新建…", lambda: self._run(IntentId.PROJECT_VARIANT_CREATE))
        self._copy = self.button(row, "复制当前版本…", lambda: self._run(IntentId.PROJECT_VARIANT_COPY))
        self._activate = self.button(row, "切换到所选版本", self._switch_selected)
        row.addStretch()
        self._layout.addLayout(row)
        cache = QHBoxLayout()
        self._clear = self.button(
            cache, "清除当前版本定位缓存", lambda: self._run(IntentId.SETTINGS_ALIGNMENT_CACHE_CLEAR)
        )
        cache.addStretch()
        self._layout.addLayout(cache)
        self.add_close_button()
        self.refresh()

    def refresh(self) -> None:
        if self.disposed:
            return
        reason = self.unavailable_reason()
        selected = self._selected_id()
        current = self.context.active_variant_id
        self._versions.blockSignals(True)
        try:
            self._versions.clear()
            if not reason:
                self.refresh_target_label()
                for value in self.context.project_variants:
                    identity = str(value["id"])
                    name = str(value["name"])
                    text = f"{name}（当前）" if identity == current else name
                    item = QListWidgetItem(text, self._versions)
                    item.setToolTip(literal_tooltip(f"{name}\n{identity}"))
                    item.setData(Qt.ItemDataRole.UserRole, identity)
                    if identity == (selected or current):
                        self._versions.setCurrentItem(item)
        finally:
            self._versions.blockSignals(False)
        self.set_status(reason or ("当前工程没有翻译版本。" if not self._versions.count() else ""))
        self._update_actions()

    def _selected_id(self) -> str | None:
        items = self._versions.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def _update_actions(self) -> None:
        ready = not self.unavailable_reason()
        current = self.context.active_variant_id
        selected = self._selected_id()
        self._create.setEnabled(ready)
        self._copy.setEnabled(ready and bool(current))
        can_switch = ready and bool(selected) and selected != current
        self._activate.setEnabled(can_switch)
        self._activate.setVisible(can_switch)
        cache = self._availability(IntentId.SETTINGS_ALIGNMENT_CACHE_CLEAR)
        self._clear.setEnabled(ready and cache.enabled)
        self._clear.setToolTip(cache.reason or "清除当前翻译版本的定位判断")

    def _run(self, intent: IntentId) -> None:
        self.refresh()
        if not self.unavailable_reason():
            self._dispatch(intent)

    def _switch_selected(self) -> None:
        target = self._selected_id()
        if not self.unavailable_reason() and target and target != self.context.active_variant_id:
            self._switch(target)
