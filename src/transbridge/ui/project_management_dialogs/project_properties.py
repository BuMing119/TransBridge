# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from PyQt6.QtWidgets import QHBoxLayout

from transbridge.ui.shell.action_catalog import IntentId

from .project_dialog import ProjectDialog


class ProjectPropertiesDialog(ProjectDialog):
    def __init__(self, parent, context, *, dispatch, availability) -> None:
        super().__init__(parent, context, "工程属性")
        self._dispatch = dispatch
        self._availability = availability
        self.resize(460, 185)
        row = QHBoxLayout()
        self._rename = self.button(row, "重命名工程…", lambda: self._run(IntentId.PROJECT_RENAME))
        self._encoding = self.button(row, "文本编码…", lambda: self._run(IntentId.PROJECT_TEXT_ENCODING))
        self._nexus = self.button(row, "Nexus Mods 关联…", lambda: self._run(IntentId.NEXUS_BIND))
        row.addStretch()
        self._layout.addLayout(row)
        self._layout.addStretch()
        self.add_close_button()
        self.refresh()

    def refresh(self) -> None:
        if self.disposed:
            return
        reason = self.unavailable_reason()
        if not reason:
            self.refresh_target_label()
        encoding = self._availability(IntentId.PROJECT_TEXT_ENCODING)
        self._rename.setEnabled(not reason)
        self._encoding.setEnabled(not reason and encoding.enabled)
        self._encoding.setToolTip(encoding.reason or "修改工程语言及文本编码设置")
        nexus = self._availability(IntentId.NEXUS_BIND)
        self._nexus.setEnabled(not reason and nexus.enabled)
        self._nexus.setToolTip(reason or nexus.reason or "管理原版跟踪和汉化发布目标")
        self.set_status(reason or encoding.reason or "")

    def _run(self, intent: IntentId) -> None:
        self.refresh()
        if not self.unavailable_reason():
            self._dispatch(intent)
