# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from dataclasses import replace
from pathlib import Path as PathLib

from PyQt6.QtWidgets import QMessageBox

from transbridge.application.io.dialogue_reading_view import ReadingEntry
from transbridge.application.projects.source_registry import plugin_source_location, select_workbench_source
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.persistence import (
    WorkspaceState,
    projects_path,
    workspace_path,
)

from ..context import CollectionSlot
from ..project_picker_dialog import ProjectPickerDialog
from ..text_encoding import context_text_encodings
from ..workers import ApiWorker


class ProjectCoordinator:
    """Own one application-shell interaction slice."""

    def __init__(self, host) -> None:
        self._host = host

    def _prepare(self, name, *args):
        opener = self._host.current_project_opener
        prepare = getattr(opener, name)
        if getattr(opener, "supports_paged_workbench", False):
            return prepare(*args, paged=True)
        return prepare(*args)

    def init_workspace(self, *, initial_project_path: str | None = None, restore_active: bool = True) -> None:
        """读取 workspace.json 和筛选设置，按启动意图打开或恢复工程。"""
        ws_path = workspace_path()
        ws = WorkspaceState.load(ws_path)
        self._host.context.workspace = ws
        self._apply_saved_filter_state(ws.last_session.get("filter_state", {}))

        if not restore_active and not initial_project_path:
            self._show_start_center_empty()
            return
        if self._host.current_project_opener is None or self._host.runtime_context is None:
            self._show_start_center_failure(
                "PROJECT_OPENER_UNAVAILABLE",
                "当前工程打开服务不可用。",
            )
            return
        if initial_project_path:
            if hasattr(self._host, "show_start_center_restoring"):
                self._host.show_start_center_restoring()
            self._start_current_project_open(
                lambda: self._prepare(
                    "prepare_path",
                    initial_project_path,
                    self._host.runtime_context,
                ),
                dirty_decision=None,
                success_verb="已打开",
                show_error_dialog=False,
                on_success=lambda _opened: self._show_workbench(),
                on_failure=self._show_start_center_failure,
            )
            return
        if not getattr(self._host.current_project_opener, "has_active_reference", True):
            self._show_start_center_empty()
            return
        from transbridge.application.projects import DirtyDecision

        if hasattr(self._host, "show_start_center_restoring"):
            self._host.show_start_center_restoring()
        self._start_current_project_open(
            lambda: self._prepare("prepare_active", self._host.runtime_context),
            dirty_decision=DirtyDecision.SAVE,
            success_verb="已恢复",
            show_error_dialog=False,
            on_success=lambda _opened: self._show_workbench(),
            on_failure=self._show_start_center_failure,
        )
        return

    def save_workspace_session(self):
        """关闭前保存会话状态。"""
        ctx = self._host.context
        ws = ctx.workspace
        if ws is None:
            return
        # 保存筛选状态
        ws.last_session["filter_state"] = self._host.workbench.preview.get_filter_state()

    def _apply_saved_filter_state(self, filter_state: dict):
        """恢复持久化的筛选状态。"""
        if filter_state:
            self._host.workbench.preview.apply_filter_state(filter_state)

    def new_project(self):
        """弹出新建项目对话框。"""
        self._host.show_start_center(user_requested=True)

    def open_project(self):
        """按工程名称选择本地工程。"""
        initial_directory = (
            str(projects_path())
            if self._host.current_project_opener is None
            else self._host.current_project_opener.directory
        )
        dialog = ProjectPickerDialog(
            self._host.context.project_catalog,
            self._host.context.active_project_id,
            initial_directory,
            self._host,
        )
        dialog.path_selected.connect(self.open_project_path)
        dialog.package_selected.connect(self._host.project_transfer_coordinator.import_transbridge)
        dialog.open()

    def open_project_path(self, path: str, *, on_finished=None) -> None:
        """Open a selected/recent Project through the same lifecycle intent."""

        def finish(success):
            nonlocal on_finished
            callback, on_finished = on_finished, None
            if callback is not None:
                callback(success)

        if (
            getattr(self._host.context, "project_opening", False)
            or getattr(self._host, "project_open_worker", None) is not None
        ):
            self._host.show_message("已有项目正在后台打开，请稍候。")
            finish(False)
            return
        if self._host.current_project_opener is None or self._host.runtime_context is None:
            self._host.show_message("当前项目打开服务不可用。")
            finish(False)
            return
        accepted, dirty_decision = self.confirm_project_switch()
        if not accepted:
            finish(False)
            return

        def opened(_result):
            if on_finished is None:
                self._show_workbench()
            else:
                finish(True)

        def failed(code, message):
            self._host.show_message(f"{code}: {message}")
            finish(False)

        started = self._start_current_project_open(
            lambda: self._prepare("prepare_path", path, self._host.runtime_context),
            dirty_decision=dirty_decision,
            success_verb="已打开",
            on_success=opened,
            on_failure=failed if on_finished is not None else None,
        )
        if not started:
            finish(False)

    def confirm_project_switch(self):
        """Use the same save/discard/cancel decision for every Project navigation."""
        from transbridge.application.projects import DirtyDecision

        if not self._host.context.dirty:
            return True, None
        answer = QMessageBox.question(
            self._host,
            "保存确认",
            "当前工程版本有未保存修改。切换前是否保存？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False, None
        return True, DirtyDecision.SAVE if answer == QMessageBox.StandardButton.Yes else DirtyDecision.DISCARD

    def open_project_identity(self, context, on_finished) -> None:
        """Open an assistant's exact binding through the normal background transaction."""
        accepted, decision = self.confirm_project_switch()
        if not accepted:
            on_finished(False)
            return
        completed = False

        def finish(success):
            nonlocal completed
            if completed:
                return
            completed = True
            matches = self._host.context.active_version_identity == (context.project_id, context.variant_id)
            ready = success and matches and not getattr(self._host.context, "project_view_failed", False)
            if ready:
                self._show_workbench()
            on_finished(ready)

        started = self._start_current_project_open(
            lambda: self._prepare("prepare_identity", context.project_id, context.variant_id, context),
            dirty_decision=decision,
            success_verb="已打开",
            on_success=lambda _opened: finish(True),
            on_failure=lambda _code, _message: finish(False),
            request_context=context,
        )
        if not started:
            finish(False)

    def open_project_variant(self, variant_id, *, decision, display_name) -> bool:
        """Switch through the same bounded Workbench installation as project open."""
        project_id = self._host.context.active_project_id
        context = replace(self._host.runtime_context, project_id=project_id, variant_id=variant_id)
        return self._start_current_project_open(
            lambda: self._prepare("prepare_identity", project_id, variant_id, context),
            dirty_decision=decision,
            success_verb=f"已切换至「{display_name}」",
            request_context=context,
        )

    def _start_current_project_open(
        self,
        prepare,
        *,
        dirty_decision,
        success_verb: str,
        show_error_dialog: bool = True,
        on_success=None,
        on_failure=None,
        request_context=None,
        **options,
    ) -> bool:
        """Run preparation, activation and detached view construction in one worker."""
        from .project_open_operation import ProjectOpenOperation

        if not hasattr(self, "_project_open"):
            self._project_open = ProjectOpenOperation(self._host, self._restore_plugin_sources, self.open_project_path)
        return self._project_open.start(
            prepare,
            dirty_decision=dirty_decision,
            success_verb=success_verb,
            show_error_dialog=show_error_dialog,
            on_success=on_success,
            on_failure=on_failure,
            request_context=request_context,
            **options,
        )

    def refresh_committed_sources(self, token, context, *, view_token=None, on_finished=None) -> bool:
        """Install the committed sources without reactivating or saving the working copy."""
        project_id, variant_id = token.project_id.value, token.variant_id.value
        host = self._host
        view = host.context

        def failed(_code, message):
            host.show_message(
                message,
                error=True,
                retry=lambda: self.refresh_committed_sources(token, context),
                retry_label="重试刷新工作台",
            )
            if on_finished is not None:
                on_finished(False)

        if view.active_version_identity != (project_id, variant_id):
            if view_token is not None:
                view.finish_project_open(view_token)
            if on_finished is not None:
                on_finished(False)
            return False
        started = self._start_current_project_open(
            lambda: self._prepare("prepare_identity", project_id, variant_id, context),
            dirty_decision=None,
            success_verb="来源视图已更新",
            show_error_dialog=False,
            on_failure=failed,
            on_success=None if on_finished is None else lambda _opened: on_finished(True),
            request_context=context,
            source_token=token,
            view_token=view_token,
        )
        if not started:
            if view_token is not None:
                view.finish_project_open(view_token)
            if not getattr(host, "close_pending", False):
                view.project_view_failed = True
                failed("PROJECT_VIEW_REFRESH_PENDING", "来源已提交。空闲后可重试刷新工作台。")
            elif on_finished is not None:
                on_finished(False)
        return started

    def _show_start_center_empty(self) -> None:
        if hasattr(self._host, "show_start_center_empty"):
            self._host.show_start_center_empty()

    def _show_start_center_failure(self, code: str, message: str) -> None:
        self._host.show_message(f"{code}: {message}")
        if hasattr(self._host, "show_start_center_recovery_failed"):
            self._host.show_start_center_recovery_failed(code, message)

    def _show_workbench(self) -> None:
        if hasattr(self._host, "show_workbench"):
            self._host.show_workbench()

    def _restore_plugin_sources(self, sources, hydrations=None) -> str | None:
        if hydrations is not None:
            from transbridge.ui.source_hydration import prepare_project_slots

            projection = self._host.app_runtime.use_cases.resolve("project_projection").snapshot()
            try:
                prepared_slots = prepare_project_slots(hydrations, projection)
            except Exception as exc:  # noqa: BLE001 - opening must surface a recoverable source error
                message = f"工程来源界面数据恢复失败：{exc}。请重新打开工程或检查来源文件。"
                self._host.show_message(message)
                return message
            for key in tuple(self._host.context.slots):
                self._host.context.remove_slot(key)
            for location, slot in prepared_slots:
                self._host.context.add_slot(location, slot)
            return None
        source = select_workbench_source(sources)
        location = plugin_source_location(source)
        if location is not None:
            self.restore_parse_esp(location)
        return None

    def restore_active_sources(self, *, on_restored=None) -> None:
        """Rebuild the source view after an explicit saved version operation."""
        if getattr(self._host.current_project_opener, "supports_paged_workbench", False):
            self._start_current_project_open(
                lambda: self._prepare("prepare_active", self._host.runtime_context),
                dirty_decision=None,
                success_verb="来源视图已更新",
                on_success=None if on_restored is None else lambda _opened: on_restored(),
            )
            return
        projection = self._host.app_runtime.use_cases.resolve("project_projection")
        expected = projection.snapshot()
        if expected is None:
            return

        def _restore(prepared) -> None:
            current = projection.snapshot()
            if current != expected:
                self._host.show_message("工程版本已变化，已忽略过期的来源加载结果。请重新打开当前工程。")
                return
            if not prepared.is_success or prepared.value is None:
                message = "；".join(item.message for item in prepared.diagnostics)
                self._host.show_message(f"工程来源恢复失败：{message}。请重新打开工程。")
                return
            value = prepared.value
            if value.recovery is not None:
                self._host.show_message("工程来源不可用，工作台已清空。请重新打开工程进入恢复视图。")
                return
            error = self._restore_plugin_sources(value.sources, value.hydrations)
            if error is None and on_restored is not None:
                on_restored()

        started = self._host.start_foreground_task(
            lambda: self._host.current_project_opener.prepare_active(self._host.runtime_context),
            message="正在恢复当前版本的全部来源…",
            on_result=_restore,
        )
        if started:
            # A failed/late hydration must never leave the previous Variant editable.
            for key in tuple(self._host.context.slots):
                self._host.context.remove_slot(key)

    def restore_parse_esp(self, esp_path: str, *, hydration=None):
        """后台解析 ESP 源文件（启动恢复用，不阻塞 UI）。"""
        from transbridge.parser.plugin_parser import PluginParser
        from transbridge.ui.source_hydration import apply_variant_projection, slot_from_hydration, source_slot_key

        if hydration is not None:
            try:
                projection = self._host.app_runtime.use_cases.resolve("project_projection").snapshot()
                states = () if projection is None else projection.to_dict()["values"].get("entries", ())
                slot = slot_from_hydration(hydration)
                slot.collection = apply_variant_projection(slot.collection, states)
                self._host.context.add_slot(source_slot_key(hydration), slot)
            except Exception as exc:  # noqa: BLE001 - compatibility callers need an actionable error
                self._host.show_message(f"工程来源界面数据恢复失败：{exc}。请重新打开工程或检查来源文件。")
            return

        self._host.workbench.show_step2_progress(0, f"解析中: {PathLib(esp_path).name}…")

        def _do():
            parser = PluginParser()
            parsed_entries = parser.parse_plugin(
                PathLib(esp_path), **context_text_encodings(self._host.context).read_options()
            )
            collection = TranslationEntryCollection(parsed_entries)
            reading_entries = tuple(
                ReadingEntry(entry.identity, entry.context, entry.metadata, bool(entry.original.strip()))
                for entry in collection
            )
            if self._host.context.uses_authoritative_projection:
                projection = self._host.app_runtime.use_cases.resolve("project_projection").snapshot()
                states = () if projection is None else projection.to_dict()["values"].get("entries", ())
                collection = apply_variant_projection(collection, states)
            return collection, parser.get_plugin(), reading_entries

        def _on_done(result):
            collection, plugin, reading_entries = result
            try:
                # 应用已缓存的翻译数据（必须在 add_slot 之前，否则 collection_changed 触发时表格仍为空）
                label = PathLib(esp_path).stem
                slot = CollectionSlot(
                    label=label,
                    collection=collection,
                    esp_path=esp_path,
                    plugin=plugin,
                    reading_source_entries=reading_entries,
                )
                self._host.context.add_slot(esp_path, slot)
            finally:
                self._host.workbench.hide_step2_progress()

        def _on_error(msg: str):
            self._host.workbench.hide_step2_progress()
            self._host.show_message(f"工程来源恢复失败：{msg}", error=True)

        w = ApiWorker(_do)
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        w.start()
        self._host.workers.append(w)
