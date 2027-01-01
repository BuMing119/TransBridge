# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route file-desk actions to the existing single-file operation windows."""

import logging
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog

from transbridge.converter.translation_entry import STAGE_HIDDEN
from transbridge.ui.coordinators.migration_coordinator import run_migration
from transbridge.ui.workbench.translation_import_dialog import TranslationImportDialog
from transbridge.ui.workbench.translation_references import TranslationReferences


class FileDeskActions(QObject):
    changed = pyqtSignal()

    def __init__(self, host, *, owner_scope=lambda: 0, references=None):
        super().__init__()
        self._host = host
        self._owner_scope = owner_scope
        self._references = references if references is not None else TranslationReferences()
        self._references.changed.connect(self.changed)
        self._pending_write = None
        self._notice = ""
        self._notice_identity = None
        self.busy = False
        self._profiles = getattr(getattr(host, "workbench", None), "terminology_profile_controller", None)
        if self._profiles is not None:
            self._profiles.write_readiness_changed.connect(self._queue_pending_write)
        stack = getattr(host, "central_stack", None)
        if stack is not None:
            stack.currentChanged.connect(self._queue_pending_write)
        collection_changed = getattr(host.context, "collection_changed", None)
        if collection_changed is not None:
            collection_changed.connect(self._queue_pending_write)

    def _identity(self):
        return self._references.identity(self._host.context)

    @property
    def reference_name(self) -> str:
        path, _format = self._references.get(self._identity())
        return Path(path).name if path else ""

    @property
    def notice(self) -> str:
        if self._notice and self._notice_identity == self._identity():
            return self._notice
        return ""

    def run(self, action):
        context = self._host.context
        identity = self._identity()
        if self.busy or not identity:
            return
        if action in {"import", "export", "ai", "upload", "download"}:
            self._notice = ""
            self._notice_identity = None
        if action == "import":
            self._import(identity, self._owner_scope())
        elif action == "export":
            self._export(identity, self._owner_scope())
        elif action == "ai":
            self._host.tool_windows.open_ai_translator(source_keys=(context.active_key,), scope_preset="untranslated")
        elif action in {"upload", "download"}:
            target = context.resolve_paratranz_target()
            if not context.config.token or not target.is_executable or not context.config.user_id:
                self._host.show_message("请先连接 ParaTranz 账号并选择可用的项目。")
                return
            if action == "upload":
                self._host.operation_plan_facade.begin_upload(context, batch=False, choose_layout=True)
            elif context.active_slot.source_id:
                self._host.operation_plan_facade.begin_download(context, fixed_source_id=context.active_slot.source_id)
            else:
                self._host.show_message("当前文件没有可用于取回译文的来源标识。")

    def _import(self, identity, owner, *, then_export=False):
        slot = self._host.context.active_slot
        dialog = TranslationImportDialog(slot, parent=self._host)
        if then_export:
            dialog.setWindowTitle("导出前导入译文")
            dialog.import_button.setText("导入并继续导出")
        self._references.prefill(identity, dialog)
        # A desk operation applies only to the displayed file, including for Strings imports.
        dialog.strings_apply_all.hide()
        try:
            if (
                dialog.exec() != QDialog.DialogCode.Accepted
                or self._host.context.active_slot is not slot
                or not self._current(identity, owner)
            ):
                return
            config = dialog.get_config()
        finally:
            dialog.deleteLater()
        self._references.select(identity, config.import_source_path, config.import_format_hint)
        self._set_busy(True)

        def finished(count):
            if count and then_export:
                self._request_write(identity, owner)
            else:
                if not then_export and count and self._current(identity, owner):
                    self._notice = f"已导入 {count:,} 条译文"
                    self._notice_identity = identity
                self._set_busy(False)

        try:
            run_migration(self._host, slot, config, on_finished=finished)
        except Exception:
            self._set_busy(False)
            logging.getLogger(__name__).exception("Could not start translation import from file desk")
            if self._current(identity, owner):
                self._host.show_message("无法启动译文导入。已保留所选文件，请检查文件位置和格式。", error=True)

    def _export(self, identity, owner):
        context = self._host.context
        collection = context.active_slot.collection
        revision = collection.collection_revision

        def result(has_translations):
            if not self._current(identity, owner):
                self._set_busy(False)
                return
            if context.active_slot.collection is not collection or collection.collection_revision != revision:
                self._set_busy(False)
                self._host.show_message("文件内容已变化，请重新选择导出。")
                return
            if has_translations:
                self._request_write(identity, owner)
            else:
                self._set_busy(False)
                self._import(identity, owner, then_export=True)

        def failed(message):
            self._set_busy(False)
            logging.getLogger(__name__).warning("File desk translation check failed: %s", message)
            if self._current(identity, owner):
                self._host.show_message("无法检查当前文件的译文，尚未开始导出。请稍后再试。", error=True)

        self._set_busy(True)
        if not self._host.start_foreground_task(
            lambda: any(entry.stage != STAGE_HIDDEN and entry.translation.strip() for entry in collection),
            message="正在检查当前文件的译文…",
            on_result=result,
            on_error=failed,
        ):
            self._set_busy(False)

    def _current(self, identity, owner):
        return (
            owner is not None
            and owner == self._owner_scope()
            and identity == self._identity()
            and not self._host.close_pending
        )

    def _request_write(self, identity, owner):
        self._pending_write = (identity, owner)
        self._resume_write()

    def _queue_pending_write(self, *_args):
        if self._pending_write is None:
            return
        if not self._current(*self._pending_write):
            self._pending_write = None
            self._set_busy(False)
        else:
            QTimer.singleShot(0, self._resume_write)

    def _resume_write(self):
        pending = self._pending_write
        if pending is None:
            return
        current = self._current(*pending)
        profiles = self._profiles
        if current and profiles is not None and profiles.write_pending:
            return
        self._pending_write = None
        self._set_busy(False)
        if not current:
            return
        if profiles is None or profiles.write_ready:
            self._host.operation_coordinator.write()
        else:
            self._host.show_message(profiles.write_error or "暂时无法导出，请重新打开当前文件。", error=True)

    def _set_busy(self, busy):
        self.busy = busy
        self.changed.emit()
