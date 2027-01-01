# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from weakref import WeakKeyDictionary

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from transbridge.application.io.identity import EntryRevision
from transbridge.application.workbench_statistics import StatisticsSummary
from transbridge.ui.projection_types import active_source_name
from transbridge.ui.workbench.file_source_formats import FILE_SOURCE_FORMATS

from ..start_center_directory import StartCenterDirectorySnapshot
from ..start_page_actions import toggle_workspace_theme
from ..workspace_mode_switch import WorkspaceModeSwitch
from .snapshot_loader import FileDeskSnapshotLoader

_FORMAT_NAMES = {format_id: label for label, format_id in FILE_SOURCE_FORMATS if format_id}


@dataclass(frozen=True, slots=True)
class _FileDeskProgress:
    revision: EntryRevision | None
    summary: StatisticsSummary | None
    error: str = ""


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


class FileDeskController:
    def __init__(self, host) -> None:
        self._host = host
        self.view = None
        self._generation = 0
        self._snapshot_revision = 0
        self._restore_error = ""
        self._directory = StartCenterDirectorySnapshot()
        self._ai_model = ""
        self._progress_cache: WeakKeyDictionary[object, _FileDeskProgress] = WeakKeyDictionary()
        self._requested_progress: tuple[object, EntryRevision | None] | None = None
        self._directory_refresh_pending = False
        self._snapshot_loader = FileDeskSnapshotLoader(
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
        runtime = getattr(host, "app_runtime", None)
        self._nexus = None
        if runtime is not None and "nexus_config" in runtime.use_cases.names():
            self._nexus = runtime.use_cases.resolve("nexus_config")
            unsubscribe = self._nexus.subscribe(self._refresh_account)
            navigation.destroyed.connect(lambda: unsubscribe())
        self._switch.simple_requested.connect(self.select_mode)
        host.context.config_changed.connect(self._refresh_account)
        host.context.user_changed.connect(self._refresh_account)
        host.context.project_installed.connect(self._clear_restore_error)
        host.close_cancelled.connect(self._resume_snapshots)
        self._refresh_account()

    @property
    def active(self) -> bool:
        return self.view is not None and self._host.central_stack.currentWidget() is self.view

    def open(self) -> None:
        if self.view is None:
            from ..file_desk_actions import FileDeskActions
            from ..file_desk_source import FileDeskSource
            from ..file_desk_view import FileDeskView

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
            self._invalidate_snapshot_request()

    def _verified_user(self) -> dict | None:
        ctx = self._host.context
        user = ctx.current_user or {}
        account_id = user.get("id")
        if not ctx.config.token or type(account_id) is not int or account_id <= 0 or ctx.config.user_id != account_id:
            return None
        return user

    def _refresh_account(self, *_args) -> None:
        account = self._nexus.account if self._nexus is not None and not self._nexus.connection_restriction else None
        self._host.mode_tabs.navigation.set_user(self._verified_user(), nexus_name=account.name if account else "")

    def close(self) -> None:
        self._snapshot_loader.close()

    def _invalidate_snapshot_request(self) -> None:
        self._requested_progress = None
        self._directory_refresh_pending = False
        self._snapshot_loader.invalidate()

    def _resume_snapshots(self) -> None:
        self._invalidate_snapshot_request()
        self._refresh_snapshot()

    def refresh(self, *_args) -> None:
        self._render_state(force_snapshot=False)

    def _refresh_snapshot(self, *_args) -> None:
        self._render_state(force_snapshot=True)

    def _render_state(self, *, force_snapshot: bool) -> None:
        if not self.active:
            return
        from ..file_desk_view import FileDeskSourceChoice, FileDeskState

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
        progress_error = ""
        proofread_count = 0
        questionable_count = 0
        busy = bool(status)
        disabled = set()
        progress_collection = None
        source_revision = None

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
                source_revision = slot.collection.collection_revision
                cached = self._progress_cache.get(slot.collection)
                if cached is not None and cached.revision == source_revision:
                    progress = cached.summary
                    progress_error = cached.error
                    if progress is not None:
                        translated_count = progress.completed
                        proofread_count = progress.proofread
                        questionable_count = progress.needs_review
                else:
                    progress_collection = slot.collection
            if not slot.source_id:
                disabled.add("download")
            profiles = self._host.workbench.terminology_profile_controller
            if profiles is not None and not profiles.write_ready:
                disabled.add("export")
                if not status:
                    status = profiles.write_error or "正在准备导出…"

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
                progress_error=progress_error,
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
        if force_snapshot or self._snapshot_revision == 0 or progress_collection is not None:
            self._request_snapshot(progress_collection, source_revision, refresh_directory=force_snapshot)

    def _request_snapshot(self, collection, source_revision: EntryRevision | None, *, refresh_directory: bool) -> None:
        runtime = getattr(self._host, "app_runtime", None)
        if runtime is None:
            return
        requested = self._requested_progress
        if requested is not None and requested[0] is collection and requested[1] == source_revision:
            self._directory_refresh_pending |= refresh_directory
            return
        self._requested_progress = (collection, source_revision) if collection is not None else None
        self._directory_refresh_pending = False
        self._snapshot_revision += 1
        self._snapshot_loader.request(
            self._snapshot_revision,
            runtime.use_cases,
            self._host.runtime_context,
            collection,
            source_revision,
        )

    def _apply_snapshot(
        self,
        revision: int,
        snapshot: StartCenterDirectorySnapshot | None,
        ai_model: str,
        collection=None,
        source_revision: EntryRevision | None = None,
        error: str = "",
    ) -> None:
        if revision != self._snapshot_revision or not self.active:
            return
        if snapshot is not None:
            self._directory = snapshot
            self._ai_model = ai_model
        slot = self._host.context.active_slot
        if (
            collection is not None
            and slot is not None
            and slot.collection is collection
            and source_revision == collection.collection_revision
        ):
            progress = snapshot.active_progress if snapshot is not None else None
            if progress is None:
                if snapshot is not None:
                    error = snapshot.active_progress_error
                error = error or "未取得当前文件的翻译统计。"
            self._progress_cache[collection] = _FileDeskProgress(source_revision, progress, error)
        refresh_directory = self._directory_refresh_pending
        self._requested_progress = None
        self._directory_refresh_pending = False
        self._render_state(force_snapshot=refresh_directory)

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
        elif action == "retry_progress":
            slot = self._host.context.active_slot
            if slot is not None:
                self._progress_cache.pop(slot.collection, None)
                self.refresh()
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
        toggle_workspace_theme(foundation.theme, self._host.show_message)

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
