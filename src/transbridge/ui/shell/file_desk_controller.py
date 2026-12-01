# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compose the file-first GUI over the same active file and commands as the workbench."""

from __future__ import annotations

import logging
from pathlib import Path, PureWindowsPath

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from transbridge.config.ui_preferences import ThemeMode
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference
from transbridge.ui.projection_types import active_source_name
from transbridge.ui.workbench.file_source_formats import FILE_SOURCE_FORMATS
from transbridge.ui.workers import ApiWorker

from .start_center_directory import StartCenterDirectorySnapshot, read_start_center_directory
from .workspace_mode_switch import WorkspaceModeSwitch

logger = logging.getLogger(__name__)
_FORMAT_NAMES = {format_id: label for label, format_id in FILE_SOURCE_FORMATS if format_id}


def _read_ai_model_name() -> str:
    try:
        from transbridge.config.llm import LLMConfig

        return str(LLMConfig.load_from_file().model or "").strip()
    except Exception:
        return ""


def _slot_display_name(ctx, key: str, slot) -> str:
    if slot.reference_path:
        return PureWindowsPath(slot.reference_path).name
    if slot.source_id:
        for source in ctx.project_sources:
            if source.get("source_id") == slot.source_id and source.get("display_name"):
                return str(source["display_name"])
    return slot.content_name(key)


def _find_slot_key(ctx, source_key: str) -> str | None:
    for key, slot in ctx.slots.items():
        if source_key in {getattr(slot, "source_namespace", None), getattr(slot, "source_id", None)}:
            return key
    return None


def _read_file_desk_snapshot(use_cases, context, collection) -> tuple[StartCenterDirectorySnapshot, str]:
    snapshot = read_start_center_directory(use_cases, context, collection)
    return snapshot, _read_ai_model_name()


class _FileDeskSnapshotLoader:
    """Coalesce background progress, catalog, and AI-model lookups for the file desk."""

    def __init__(self, on_snapshot, *, is_closing) -> None:
        self._on_snapshot = on_snapshot
        self._is_closing = is_closing
        self._worker: ApiWorker | None = None
        self._pending = None
        self._closed = False

    def request(self, revision: int, use_cases, context, collection=None) -> None:
        if self._closed or self._is_closing():
            return
        self._pending = revision, use_cases, context, collection
        self._start_pending()

    def invalidate(self) -> None:
        self._pending = None

    def close(self, timeout_ms: int = 5000) -> None:
        self._closed = True
        self._pending = None
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.wait(timeout_ms)
        self._worker = None

    def _start_pending(self) -> None:
        if self._closed or self._worker is not None or self._pending is None or self._is_closing():
            return
        revision, use_cases, context, collection = self._pending
        source_revision = getattr(collection, "collection_revision", None)
        self._pending = None
        try:
            worker = ApiWorker(_read_file_desk_snapshot, use_cases, context, collection, route_http_errors=False)
            self._worker = worker
            worker.result.connect(lambda value: self._deliver(revision, value, collection, source_revision))
            worker.error.connect(lambda _error: self._failed(revision))
            worker.finished.connect(self._finished)
            worker.start()
        except Exception:
            self._worker = None
            logger.exception("Failed to start the file-desk snapshot loader")

    def _deliver(self, revision: int, value, collection=None, source_revision=None) -> None:
        if not self._closed and not self._is_closing():
            snapshot, ai_model = value
            self._on_snapshot(revision, snapshot, ai_model, collection, source_revision)

    def _failed(self, revision: int) -> None:
        if not self._closed and not self._is_closing():
            self._on_snapshot(revision, StartCenterDirectorySnapshot(), "", None, None)

    def _finished(self) -> None:
        self._worker = None
        if not self._closed and not self._is_closing():
            self._start_pending()


class FileDeskController:
    def __init__(self, host) -> None:
        self._host = host
        self.view = None
        self._generation = 0
        self._snapshot_revision = 0
        self._restore_error = ""
        self._directory = StartCenterDirectorySnapshot()
        self._ai_model = ""
        self._progress_key = None
        self._active_progress = None
        self._snapshot_loader = _FileDeskSnapshotLoader(
            self._apply_snapshot, is_closing=lambda: getattr(host, "close_pending", False)
        )
        menu = host.menuBar()
        menu.setNativeMenuBar(False)
        navigation = host.mode_tabs.navigation
        controls = QWidget(menu)
        layout = QHBoxLayout(controls)
        layout.setContentsMargins(4, 3, 6, 3)
        layout.setSpacing(12)
        self._switch = WorkspaceModeSwitch(controls)
        layout.addWidget(self._switch)
        layout.addWidget(navigation.take_header_account())
        menu.setCornerWidget(controls, Qt.Corner.TopRightCorner)
        menu.compact_width_changed.connect(navigation.set_compact_account)
        navigation.account_connection_requested.connect(lambda: host.tool_windows.show_ui_settings("paratranz"))
        self._switch.simple_requested.connect(self.select_mode)
        host.context.config_changed.connect(self._refresh_account)
        host.context.user_changed.connect(self._refresh_account)
        host.context.project_installed.connect(self._clear_restore_error)
        self._refresh_account()

    @property
    def active(self) -> bool:
        return self.view is not None and self._host.central_stack.currentWidget() is self.view

    def open(self) -> None:
        if self.view is None:
            from .file_desk_actions import FileDeskActions
            from .file_desk_source import FileDeskSource
            from .file_desk_view import FileDeskView

            self.view = FileDeskView(self._host)
            self._source = FileDeskSource(self._host)
            self._actions = FileDeskActions(
                self._host,
                owner_scope=lambda: self._generation if self.active else None,
                references=self._host.parse_coordinator.references,
            )
            self.view.requested.connect(self._dispatch)
            self.view.recent_project_requested.connect(self.open_recent_project)
            self.view.source_slot_requested.connect(self.activate_project_slot)
            self.view.recent_source_requested.connect(self.open_recent_source)
            self._source.changed.connect(self.refresh)
            self._actions.changed.connect(self.refresh)
            profiles = self._host.workbench.terminology_profile_controller
            if profiles is not None:
                profiles.write_readiness_changed.connect(self.refresh)
            ctx = self._host.context
            for signal in (
                ctx.config_changed,
                ctx.user_changed,
                ctx.paratranz_binding_changed,
                ctx.project_editability_changed,
            ):
                signal.connect(self.refresh)
            for signal in (
                ctx.project_installed,
                ctx.collection_changed,
                ctx.collection_list_changed,
                ctx.project_changed,
                ctx.dirty_changed,
            ):
                signal.connect(self._refresh_snapshot)
            self._host.central_stack.currentChanged.connect(self._page_changed)
        self._host.mode_tabs.show_simple_page(self.view)
        self.view.focus_default()

    def select_mode(self, simple: bool) -> None:
        if simple == self.active:
            return
        if simple:
            self.open()
        else:
            self._host.mode_tabs.restore_standard_page()
            if self._host.central_stack.currentWidget() is self._host.start_center:
                self._host.start_center_controller.resume_landing()
        workspace = self._host.context.workspace
        if workspace is not None:
            workspace.last_session["interface_mode"] = "simple" if simple else "standard"

    def restore_mode(self) -> None:
        workspace = self._host.context.workspace
        if workspace is not None and workspace.last_session.get("interface_mode") == "simple":
            self.open()

    def report_restore_error(self, message: str) -> None:
        self._restore_error = message
        self.refresh()

    def open_dropped_path(self, path: str, *, format_hint: str | None = None) -> None:
        if self.active and not self._source.busy and not self._actions.busy:
            self._source.open_path(path, format_hint=format_hint)

    def open_recent_project(self, path: str) -> None:
        if (
            self.active
            and not self._source.busy
            and not self._actions.busy
            and not getattr(self._host.context, "project_opening", False)
        ):
            self._host.project_coordinator.open_project_path(path, on_finished=lambda _ok: self._refresh_snapshot())

    def activate_project_slot(self, key: str) -> None:
        ctx = self._host.context
        if (
            self.active
            and not self._source.busy
            and not self._actions.busy
            and not getattr(ctx, "project_opening", False)
            and key in ctx.slots
        ):
            ctx.activate_slot(key)

    def open_recent_source(self, path: str, source_key: str) -> None:
        ctx = self._host.context
        if not self.active or self._source.busy or self._actions.busy or getattr(ctx, "project_opening", False):
            return
        active_id = getattr(ctx, "active_project_id", None)
        current_entry = next((item for item in self._directory.projects if item.project_id == active_id), None)
        if current_entry is not None and Path(current_entry.path) == Path(path):
            if (slot_key := _find_slot_key(ctx, source_key)) is not None:
                ctx.activate_slot(slot_key)
            return

        def after_open(ok: bool) -> None:
            if ok and self.active and (slot_key := _find_slot_key(self._host.context, source_key)) is not None:
                self._host.context.activate_slot(slot_key)
            self._refresh_snapshot()

        self._host.project_coordinator.open_project_path(path, on_finished=after_open)

    def _clear_restore_error(self) -> None:
        self._restore_error = ""

    def _page_changed(self, _index: int) -> None:
        self._generation += 1
        self._host.mode_tabs.navigation.setVisible(not self.active)
        self._host.menuBar().set_standard_menus(not self.active)
        self._switch.set_simple(self.active)
        if self.active:
            self._render_state(force_snapshot=True)
            self.view.focus_default()
        else:
            self._snapshot_loader.invalidate()

    def _verified_user(self) -> dict | None:
        ctx = self._host.context
        user = ctx.current_user or {}
        account_id = user.get("id")
        if not ctx.config.token or type(account_id) is not int or account_id <= 0 or ctx.config.user_id != account_id:
            return None
        return user

    def _refresh_account(self, *_args) -> None:
        self._host.mode_tabs.navigation.set_user(self._verified_user())

    def close(self) -> None:
        self._snapshot_loader.close()

    def refresh(self, *_args) -> None:
        self._render_state(force_snapshot=False)

    def _refresh_snapshot(self, *_args) -> None:
        self._render_state(force_snapshot=True)

    def _render_state(self, *, force_snapshot: bool) -> None:
        if not self.active:
            return
        from .file_desk_view import FileDeskSourceChoice, FileDeskState

        ctx = self._host.context
        slot = ctx.active_slot
        account = self._verified_user()
        target = ctx.resolve_paratranz_target() if account else None
        status = ""
        if self._source.busy or ctx.project_opening:
            status = "正在打开文件…"
        elif self._actions.busy:
            status = "正在处理当前文件…"
        elif ctx.project_view_failed:
            cause = self._restore_error or "当前文件加载失败。"
            status = f"{cause} 请返回标准模式重新打开文件。"

        summary = ""
        source_name = ""
        source_path = ""
        active_source_id = ""
        project_sources: tuple[FileDeskSourceChoice, ...] = ()
        count = 0
        translated_count: int | None = None
        proofread_count = 0
        questionable_count = 0
        busy = bool(status)
        disabled = set()
        need_snapshot = force_snapshot or self._snapshot_revision == 0

        if slot is not None:
            source_name = active_source_name(ctx)
            source_path = getattr(slot, "reference_path", "") or ""
            active_source_id = getattr(slot, "source_namespace", None) or getattr(slot, "source_id", None) or ""
            project_sources = tuple(
                FileDeskSourceChoice(
                    key=key,
                    name=_slot_display_name(ctx, key, entry_slot),
                    count=len(entry_slot.collection),
                    active=entry_slot is slot,
                )
                for key, entry_slot in ctx.slots.items()
            )
            count = len(slot.collection)
            summary = " · ".join(filter(None, (_FORMAT_NAMES.get(slot.format_id), f"{count:,} 条原文")))
            if not count:
                disabled.update(("ai", "import", "export", "upload"))
                translated_count = 0
            else:
                progress_key = (slot.collection, getattr(slot.collection, "collection_revision", None))
                if self._progress_key == progress_key and self._active_progress is not None:
                    translated_count = self._active_progress.completed
                    proofread_count = self._active_progress.proofread
                    questionable_count = self._active_progress.needs_review
                else:
                    need_snapshot = True
            if not slot.source_id:
                disabled.add("download")
            profiles = self._host.workbench.terminology_profile_controller
            if profiles is not None and not profiles.write_ready:
                disabled.add("export")
                if not status:
                    status = profiles.write_error or "正在准备导出…"

        if need_snapshot:
            self._request_snapshot(slot.collection if slot is not None else None)

        self.view.set_state(
            FileDeskState(
                source_name=source_name,
                source_summary=summary,
                source_path=source_path,
                active_source_id=active_source_id,
                project_title=ctx.project_name or "",
                project_sources=project_sources,
                total_count=count,
                translated_count=translated_count,
                proofread_count=proofread_count,
                questionable_count=questionable_count,
                dirty=bool(slot is not None and ctx.dirty),
                reference_name=self._actions.reference_name,
                project_name=(target.project_name or str(target.project_id)) if target and target.is_executable else "",
                ai_model=self._ai_model,
                connected=bool(account),
                busy=busy,
                status=status or self._restore_error,
                notice=self._actions.notice,
                disabled_actions=frozenset(disabled),
                recent_projects=self._directory.project_rows(getattr(ctx, "active_project_id", None)),
                theme_switch_available=getattr(self._host, "ui_foundation", None) is not None,
            )
        )

    def _request_snapshot(self, collection) -> None:
        runtime = getattr(self._host, "app_runtime", None)
        if runtime is None:
            return
        self._snapshot_revision += 1
        self._snapshot_loader.request(
            self._snapshot_revision,
            runtime.use_cases,
            self._host.runtime_context,
            collection,
        )

    def _apply_snapshot(
        self,
        revision: int,
        snapshot: StartCenterDirectorySnapshot,
        ai_model: str,
        collection=None,
        source_revision=None,
    ) -> None:
        if revision != self._snapshot_revision or not self.active:
            return
        self._directory = snapshot
        if ai_model:
            self._ai_model = ai_model
        else:
            self._ai_model = ""
        slot = self._host.context.active_slot
        progress = snapshot.active_progress
        if (
            slot is not None
            and slot.collection is collection
            and source_revision == getattr(collection, "collection_revision", None)
            and progress is not None
        ):
            self._progress_key = (collection, source_revision)
            self._active_progress = progress
        elif slot is None:
            self._progress_key = None
            self._active_progress = None
        self._render_state(force_snapshot=False)

    def _dispatch(self, action: str) -> None:
        if not self.active:
            return
        if action == "source":
            self._source.open_source()
        elif action == "project":
            self._select_project()
        elif action == "clear_project":
            self._host.workbench.clear_file_desk_target()
        elif action == "open_directory":
            self._open_directory()
        elif action == "open_workbench":
            self.select_mode(False)
            self._host.show_workbench()
        elif action == "open_settings":
            self._open_settings()
        elif action == "toggle_theme":
            self._toggle_theme()
        else:
            self._actions.run(action)

    def _open_directory(self) -> None:
        ctx = self._host.context
        slot = ctx.active_slot
        directory: Path | None = None
        if slot is not None and getattr(slot, "reference_path", ""):
            candidate = Path(slot.reference_path).parent
            if candidate.is_absolute() and candidate.is_dir():
                directory = candidate
        if directory is None and ctx.active_project_id:
            entry = next(
                (
                    item
                    for item in self._directory.projects
                    if item.project_id == ctx.active_project_id and item.available
                ),
                None,
            )
            if entry is not None:
                candidate = Path(entry.path).parent
                if candidate.is_absolute() and candidate.is_dir():
                    directory = candidate
        if directory is None:
            self._host.show_message("找不到当前文件的所在目录。", error=True)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
            self._host.show_message(f"无法打开目录：{directory}", error=True)

    def _open_settings(self) -> None:
        self._host.tool_windows.show_ui_settings("ai_service")
        if self.active:
            self._render_state(force_snapshot=True)

    def _toggle_theme(self) -> None:
        foundation = getattr(self._host, "ui_foundation", None)
        if foundation is None:
            return
        theme = foundation.theme
        snapshot = theme.snapshot()
        mode = ThemeMode.LIGHT if snapshot.effective_scheme == ThemeScheme.DARK else ThemeMode.DARK
        result = theme.set_preference(ThemePreference(mode, snapshot.theme_id), persist=True)
        if result.status == ThemeApplyStatus.FAILED or not result.persisted:
            self._host.show_message("切换或保存主题失败：" + "、".join(result.diagnostics), error=True)

    def _select_project(self) -> None:
        host = self._host
        ctx = host.context
        scope = (ctx.active_version_identity, ctx.active_key, self._generation)

        def choose(*_args):
            if (
                self.active
                and not host.close_pending
                and scope == (ctx.active_version_identity, ctx.active_key, self._generation)
                and self._verified_user()
            ):
                host.workbench.choose_file_desk_target(self.view)

        if self._verified_user():
            choose()
        else:
            host.tool_windows.show_ui_settings("paratranz", on_verified=choose)
