# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Feature-local Qt composition for the guided start-center workflow."""

from __future__ import annotations

from dataclasses import replace
import logging

from PyQt6.QtWidgets import QFileDialog, QMessageBox

from transbridge.ui.coordinators.guided_project_coordinator import (
    GuidedDraftPhase,
    GuidedProjectCoordinator,
    GuidedProjectDraftState,
)
from transbridge.ui.coordinators.project_creation_operation import ProjectCreationOperation
from transbridge.ui.projection_types import active_source_name
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.workbench.file_source_formats import (
    FILE_FILTER_HINTS,
    INCOMPATIBLE_SOURCE_FILTER,
    PLUGIN_SOURCE_FILTER,
    TRANSLATION_FILE_FILTER,
    is_incompatible_source,
    is_plugin_source,
)

from .project_window_launcher import launch_project_in_new_window
from .start_center import StartCenterViewState, StartCenterWidget, StartDestinationState
from .start_center_directory import StartCenterDirectoryLoader, StartCenterDirectorySnapshot

logger = logging.getLogger(__name__)


class StartCenterController:
    """Wire shell intents to public application/UI ports without business logic."""

    def __init__(self, host, view: StartCenterWidget, *, dispatch=None, project_window_launcher=None) -> None:
        self._host = host
        self._view = view
        self._revision = 0
        self._intent_dispatch = dispatch
        self._project_window_launcher = project_window_launcher or launch_project_in_new_window
        self._directory = StartCenterDirectorySnapshot()
        self._landing_state: StartCenterViewState | None = None
        self._landing_project_id: str | None = None
        self._directory_loader = StartCenterDirectoryLoader(
            self._apply_directory, is_closing=lambda: getattr(host, "close_pending", False)
        )
        self._creation_operation = ProjectCreationOperation(host)
        self.guided_project: GuidedProjectCoordinator | None = None

    def start(self) -> None:
        view = self._view
        host = self._host
        view.choose_plugin_requested.connect(lambda: self._submit(IntentId.PROJECT_CREATE, {"mode": "plugin"}))
        view.open_project_requested.connect(lambda: self._submit(IntentId.PROJECT_OPEN))
        view.open_recent_requested.connect(lambda path: self._submit(IntentId.PROJECT_OPEN, {"path": path}))
        view.open_recent_in_new_window_requested.connect(self._open_recent_in_new_window)
        view.delete_project_requested.connect(
            lambda project_id, name: self._submit(
                IntentId.PROJECT_DELETE,
                {"project_id": project_id, "name": name},
            )
        )
        view.create_empty_requested.connect(self.create_empty)
        view.task_center_requested.connect(lambda: self._submit(IntentId.TASK_OPEN_ACTIVITY))
        view.return_to_current_requested.connect(self.show_workbench)
        view.return_to_landing_requested.connect(lambda: self.show(user_requested=bool(host.context.project_name)))
        if (close_cancelled := getattr(host, "close_cancelled", None)) is not None:
            close_cancelled.connect(self.refresh_directory)
        if host.project_commands is None or host.runtime_context is None:
            logger.error("Project creation requires project commands and a request context")
            view.set_creation_available(False, "当前无法新建工程。")
            return
        self.guided_project = GuidedProjectCoordinator(
            host.project_commands,
            host.runtime_context,
            dispatch=self._dispatch,
            on_state=view.render_draft,
            on_created=self._on_created,
        )
        view.project_name_changed.connect(self.guided_project.set_project_name)
        view.variant_name_changed.connect(self.guided_project.set_variant_name)
        view.choose_migration_requested.connect(self._choose_migrations)
        view.add_sources_requested.connect(self._add_sources)
        view.add_incompatible_requested.connect(lambda: self._choose_source(incompatible=True, append=True))
        view.source_paths_changed.connect(self.guided_project.set_source_paths)
        view.source_format_changed.connect(self.guided_project.set_source_format)
        view.translation_options_changed.connect(lambda options: self.guided_project.set_translation_options(**options))
        view.prepare_requested.connect(self.guided_project.create)

    def show_restoring(self) -> None:
        self._render(StartDestinationState.RESTORING_LAST)

    def show_empty(self) -> None:
        self._render(StartDestinationState.START_CENTER_EMPTY)

    def show_recovery_failed(self, code: str, message: str) -> None:
        self._render(
            StartDestinationState.START_CENTER_RECOVERY_FAILED,
            diagnostic_code=code,
            diagnostic_message=message,
        )

    def show(self, *, user_requested: bool = False) -> None:
        destination = (
            StartDestinationState.START_CENTER_USER_REQUESTED
            if user_requested
            else StartDestinationState.START_CENTER_EMPTY
        )
        self._render(destination)

    def show_workbench(self) -> None:
        self._leave_landing()
        mode_tabs = getattr(self._host, "mode_tabs", None)
        if mode_tabs is not None and hasattr(mode_tabs, "setCurrentIndex"):
            mode_tabs.setCurrentIndex(0)
            return
        self._host.central_stack.setCurrentWidget(self._host.mode_tabs)

    def resume_landing(self) -> None:
        """Refresh the visible landing in place; guided drafts own their own state."""
        if self._landing_state is None:
            return
        self._revision += 1
        context = self._host.context
        project_id = getattr(context, "active_project_id", None)
        state = self._landing_state
        if context.project_name and (
            state.destination is StartDestinationState.START_CENTER_EMPTY
            or (project_id and project_id != self._landing_project_id)
        ):
            state = replace(
                state,
                destination=StartDestinationState.START_CENTER_USER_REQUESTED,
                diagnostic_code="",
                diagnostic_message="",
            )
        self._landing_project_id = project_id
        self._landing_state = replace(
            state,
            revision=self._revision,
            active_total=None,
            active_translated=None,
            active_proofread=0,
            active_questionable=0,
        )
        self._render_directory()
        self.refresh_directory()

    def choose_source(self) -> None:
        """Choose plugin sources inside the unified Project creation flow."""

        self._choose_source()

    def choose_source_path(self, source_path: str) -> None:
        """Start the same guided draft with an already reviewed local path."""

        state = self._source_selection_draft()
        if state is not None:
            self._accept_sources((source_path,), state, incompatible=not is_plugin_source(source_path))

    def create_empty(self) -> None:
        """Create an empty Project from the advanced choice on the creation page."""

        self._begin_project(())

    def begin_creation(self) -> None:
        """Open the single public Project creation entry page."""

        self.show(user_requested=True)

    def _open_recent_in_new_window(self, path: str) -> None:
        try:
            started = self._project_window_launcher(path)
        except Exception:  # noqa: BLE001 - process adapters can fail at the OS boundary
            logger.exception("Failed to launch a Project in a detached GUI process")
            started = False
        if not started:
            self._host.show_message("无法在新窗口打开工程。可以在当前窗口选择“打开已有工程…”。")
            return
        self._host.show_message("已请求在新窗口打开工程。")

    def _submit(self, intent_id: IntentId, payload=None) -> object:
        if self._intent_dispatch is not None:
            return self._intent_dispatch(intent_id, payload)
        if intent_id is IntentId.PROJECT_CREATE:
            mode = None if payload is None else payload.get("mode")
            if mode == "plugin":
                return self.choose_source()
            return self.begin_creation()
        if intent_id is IntentId.PROJECT_OPEN:
            path = None if payload is None else payload.get("path")
            return (
                self._host.project_coordinator.open_project_path(path)
                if path
                else self._host.project_coordinator.open_project()
            )
        raise KeyError(intent_id)

    def _dispatch(self, operation, message, on_result, on_error) -> bool:
        if self.guided_project is not None and self.guided_project.state.phase is GuidedDraftPhase.COMMITTING:
            return self._creation_operation.start(
                operation,
                message,
                on_result,
                on_error,
                has_sources=bool(self.guided_project.state.source_paths or self.guided_project.state.migration_sources),
                preview_token=self.guided_project.state.preview_token,
            )
        return self._host.start_foreground_task(
            operation,
            message=message,
            on_result=on_result,
            on_error=on_error,
            disable_workbench=False,
        )

    def _source_selection_draft(self) -> GuidedProjectDraftState | None:
        if self.guided_project is None:
            self._host.show_message("当前无法新建工程。")
            return None
        state = self.guided_project.state
        return None if state.in_flight else state

    def _choose_source(self, *, incompatible: bool = False, append: bool = False) -> None:
        state = self._source_selection_draft()
        if state is None:
            return
        title = "添加插件（可多选）" if append else "选择来源文件（可多选）"
        if incompatible:
            title = "导入其他格式（可多选）"
        paths, selected_filter = QFileDialog.getOpenFileNames(
            self._host,
            self._view.gettext(title),
            "",
            INCOMPATIBLE_SOURCE_FILTER if incompatible else PLUGIN_SOURCE_FILTER,
        )
        if paths:
            self._accept_sources(
                tuple(paths),
                state,
                incompatible=incompatible,
                append=append,
                format_hint=FILE_FILTER_HINTS.get(selected_filter) if incompatible else None,
            )

    def _add_sources(self) -> None:
        self._choose_source(append=True)

    def _accept_sources(
        self,
        paths: tuple[str, ...],
        state: GuidedProjectDraftState,
        *,
        incompatible: bool,
        append: bool = False,
        format_hint: str | None = None,
    ) -> None:
        guided = self.guided_project
        if guided is None or guided.state is not state or getattr(self._host, "close_pending", False):
            return
        allowed = is_incompatible_source if incompatible else is_plugin_source
        if not all(allowed(path) for path in paths):
            reason = (
                "请选择 EET、SST、XML、JSON 或 Strings 文件。插件请用“添加插件…”。"
                if incompatible
                else "这里只能选择 ESP、ESM、ESL 插件。其他文件请在创建工程页选择“导入其他格式…”。"
            )
            self._host.show_message(self._view.gettext(reason))
            return
        if incompatible and not self._confirm_incompatible_sources():
            return
        if guided.state is not state or getattr(self._host, "close_pending", False):
            return
        if append:
            if not incompatible:
                format_hint = state.source_format_hint
            elif any(is_incompatible_source(path) for path in state.source_paths):
                format_hint = None
            guided.set_source_paths((*state.source_paths, *paths), source_format_hint=format_hint)
        else:
            self._begin_project(paths, source_format_hint=format_hint)

    def _confirm_incompatible_sources(self) -> bool:
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        dialog = QMessageBox(
            QMessageBox.Icon.Warning,
            self._view.gettext("导入其他格式"),
            self._view.gettext(
                "这些文件缺少完整的插件结构，无法查看任务与对话树或直接写回插件，其他功能也可能受格式限制。"
                "建议优先选择 ESP、ESM、ESL 插件。\n\n如果只想补充译文，请勾选“同时导入已有译文”。是否继续？"
            ),
            yes | no,
            self._view,
        )
        dialog.button(yes).setText(self._view.gettext("继续导入"))
        dialog.button(no).setText(self._view.gettext("取消"))
        dialog.setDefaultButton(no)
        dialog.setEscapeButton(no)
        try:
            return dialog.exec() == yes
        finally:
            dialog.deleteLater()

    def _begin_project(self, paths: tuple[str, ...], *, source_format_hint: str | None = None) -> None:
        if self.guided_project is None:
            self._host.show_message("当前无法新建工程。")
            return
        self._leave_landing()
        self.guided_project.begin_sources(paths, source_format_hint=source_format_hint)
        self._show_start_center_view()

    def _show_start_center_view(self) -> None:
        mode_tabs = getattr(self._host, "mode_tabs", None)
        if mode_tabs is not None and hasattr(mode_tabs, "setCurrentWidget"):
            mode_tabs.setCurrentWidget(self._view)
        else:
            self._host.central_stack.setCurrentWidget(self._view)

    def _choose_migrations(self) -> None:
        if self.guided_project is None or self.guided_project.state.in_flight:
            return
        state = self.guided_project.state
        hint = state.translation_format_hint
        if hint == "strings-directory":
            path = QFileDialog.getExistingDirectory(self._host, "选择 Strings 目录", state.translation_path or "")
            paths = (path,) if path else ()
        else:
            paths, selected_filter = QFileDialog.getOpenFileNames(
                self._host,
                self._view.gettext("选择已有译文（可多选）"),
                state.translation_path or "",
                TRANSLATION_FILE_FILTER,
            )
            hint = FILE_FILTER_HINTS.get(selected_filter)
        if paths:
            self.guided_project.set_translation_options(
                enabled=True,
                paths=tuple(paths),
                format_hint=hint,
                replace_existing=state.replace_existing,
                strings_lang=state.strings_lang,
            )

    def _on_created(self, _value: dict) -> None:
        if self.guided_project is None:
            return
        state = self.guided_project.state
        self.show_workbench()
        self._host.show_message("\n".join((f"本地工程“{state.project_name}”已创建", *state.completion_notes)))

    def _render(
        self,
        destination: StartDestinationState,
        *,
        diagnostic_code: str = "",
        diagnostic_message: str = "",
    ) -> None:
        self._revision += 1
        self._landing_project_id = getattr(self._host.context, "active_project_id", None)
        self._landing_state = StartCenterViewState(
            destination=destination,
            revision=self._revision,
            diagnostic_code=diagnostic_code,
            diagnostic_message=diagnostic_message,
        )
        self._render_directory()
        self._show_start_center_view()
        self.refresh_directory()

    def _leave_landing(self) -> None:
        self._landing_state = None
        self._directory_loader.invalidate()

    def refresh_directory(self) -> None:
        runtime = self._host.app_runtime
        if runtime is not None and self._landing_state is not None:
            slot = getattr(self._host.context, "active_slot", None)
            self._directory_loader.request(
                self._landing_state.revision,
                runtime.use_cases,
                self._host.runtime_context,
                slot.collection if slot else None,
            )

    def _apply_directory(
        self, revision: int, snapshot: StartCenterDirectorySnapshot, collection=None, source_revision=None
    ) -> None:
        if self._landing_state is None or self._landing_state.revision != revision:
            return
        stack = getattr(self._host, "central_stack", None)
        if stack is not None and stack.currentWidget() is not self._view:
            return
        self._directory = snapshot
        slot = getattr(self._host.context, "active_slot", None)
        progress = snapshot.active_progress
        if not (
            slot is not None
            and slot.collection is collection
            and source_revision == getattr(collection, "collection_revision", None)
            and progress is not None
        ):
            progress = None
        self._landing_state = replace(
            self._landing_state,
            active_translated=progress.completed if progress is not None else None,
            active_proofread=progress.proofread if progress is not None else 0,
            active_questionable=progress.needs_review if progress is not None else 0,
            active_total=progress.total if progress is not None else None,
        )
        self._render_directory()

    def _render_directory(self) -> None:
        context = self._host.context
        slot = getattr(context, "active_slot", None)
        name = active_source_name(context) if slot is not None else ""
        total = self._landing_state.active_total
        if total is None and slot is not None:
            total = len(slot.collection)
        detail = f"{name} · {total} 条原文" if slot is not None else ""
        self._view.render(
            replace(
                self._landing_state,
                active_project_name=context.project_name,
                active_source_detail=detail,
                active_source_name=name,
                active_total=total,
                dirty=context.dirty,
                recent_projects=self._directory.project_rows(getattr(context, "active_project_id", None)),
                recovery_items=self._directory.recovery,
                recovery_diagnostic_message=self._directory.diagnostic,
            )
        )


__all__ = ["StartCenterController"]
