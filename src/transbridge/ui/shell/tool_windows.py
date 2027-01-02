# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Create and reuse auxiliary windows without owning their business state."""

from __future__ import annotations

import logging
from os import getpid

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtWidgets import QApplication, QDialog

from transbridge.paratranz.api.paratranz_user_api import ParatranzUserAPI
from transbridge.ui.windowing import show_and_activate
from transbridge.ui.workers import ApiWorker

from .overlay_geometry import workspace_overlay_rect

_logger = logging.getLogger(__name__)


def _fetch_current_user(config):
    api = ParatranzUserAPI(token=config.token, config=config)
    try:
        user = api.get_my_user()
        try:
            return api.with_avatar_payload(user)
        except Exception:
            _logger.warning("ParaTranz user loaded, but the avatar download failed", exc_info=True)
            return user
    finally:
        api.close()


class ToolWindows:
    def __init__(self, host) -> None:
        self._host = host
        self.assistant_panel = None
        self._codex_launcher = None
        self._assistant_overlay_host_geometry: QRect | None = None
        self._terminology_launcher = None
        self._dictionary_window = None
        self._history_search_windows: dict[int, object] = {}
        self._next_history_search_window_id = 1

    def load_current_user(self, *, on_verified=None, on_verification_finished=None) -> None:
        context = self._host.context
        config = context.config
        snapshot = config.copy_for_execution()

        def is_current() -> bool:
            return context.config is config and snapshot.base_url == config.base_url and snapshot.token == config.token

        def done(user) -> None:
            if not is_current():
                return
            user_id = user.get("id") if isinstance(user, dict) else None
            if type(user_id) is not int or user_id <= 0:
                self._host.show_message("ParaTranz 未返回有效的用户 ID，请重新验证连接。")
                return
            account_changed = config.user_id != user_id
            if account_changed:
                previous_user_id = config.user_id
                config.user_id = user_id
                try:
                    config.save_to_file()
                except Exception:
                    _logger.exception("Unable to persist the verified ParaTranz account ID")
                    self._host.show_message("已获取 ParaTranz 用户信息，但保存账号配置失败。")
                if previous_user_id is not None:
                    context.clear_paratranz_browsing()
                    context.config_changed.emit(config)
            context.current_user = user
            if account_changed:
                context.project_list_changed.emit()
            if on_verified is not None and is_current():
                on_verified(config, user)

        def failed(_error) -> None:
            if is_current():
                self._host.show_message("无法获取用户信息，请在“通用设置 → ParaTranz”中验证连接。")

        # Apply the same connection check to authentication failures as to successful replies.
        worker = ApiWorker(_fetch_current_user, snapshot, route_http_errors=False)
        worker.result.connect(done)
        worker.error.connect(failed)
        if on_verification_finished is not None:
            worker.finished.connect(on_verification_finished)
        worker.start()
        self._host.workers.append(worker)

    def refresh_projects(self) -> None:
        self._host.paratranz_widget.refresh_projects()

    def show_config(self) -> None:
        """Compatibility entry for callers that previously opened ParaTranz settings."""

        self.show_ui_settings("paratranz")

    def show_nexus_settings(self) -> None:
        self.show_ui_settings("nexus")

    def show_ui_settings(
        self, initial_section: str = "appearance", *, on_verified=None, on_verification_finished=None
    ) -> None:
        foundation = getattr(self._host, "ui_foundation", None)
        if foundation is None:
            _logger.error("Settings could not open because the UI foundation is missing")
            self._host.show_message("当前无法打开通用设置。")
            if on_verification_finished is not None:
                on_verification_finished()
            return
        from transbridge.config.llm import LLMConfig
        from transbridge.ui.settings_dialog import SettingsDialog

        context = getattr(self._host, "context", None)
        paratranz_config = None if context is None else context.config
        runtime = getattr(self._host, "app_runtime", None)
        task_result_preferences = None
        nexus_config = None
        warnings = []
        if runtime is not None:
            if "nexus_config" in runtime.use_cases.names():
                nexus_config = runtime.use_cases.resolve("nexus_config")
            try:
                task_result_preferences = runtime.use_cases.resolve("task_result_preferences")
            except Exception:
                _logger.exception("Could not load the task_result_preferences use case")
            if task_result_preferences is None:
                warnings.append("无法打开结果与冲突设置。")
        text_encoding_defaults = getattr(context, "text_encoding_defaults", None)

        saved_connection = None

        def paratranz_saved(config) -> None:
            nonlocal saved_connection
            if context is not None:
                context.config = config
                saved_connection = config

        try:
            llm_config = LLMConfig.load_from_file()
        except Exception:
            _logger.exception("Could not load AI settings")
            llm_config = None
            warnings.append("无法读取 AI 设置。")
        dialog = SettingsDialog(
            foundation.theme,
            foundation.config,
            self._host,
            registry=foundation.registry,
            locale_service=foundation.locale,
            initial_section=initial_section,
            llm_config=llm_config,
            paratranz_config=paratranz_config,
            nexus_config=nexus_config,
            reload_llm=LLMConfig.load_from_file,
            on_llm_saved=getattr(getattr(self._host, "workbench", None), "refresh_ai_drafts", None),
            on_paratranz_saved=paratranz_saved,
            task_result_preferences=task_result_preferences,
            text_encoding_defaults=text_encoding_defaults,
            storage_blocker=self._storage_migration_blocker,
            app_context=context,
            section_warning="".join(warnings),
        )
        result = dialog.exec()
        if (destination := getattr(dialog, "storage_destination", None)) is not None:
            if on_verification_finished is not None:
                on_verification_finished()
            reason = self._storage_migration_blocker()
            if reason:
                self._host.show_message(reason)
                return
            self._host.storage_migration_destination = destination
            self._host.close()
            return
        if not getattr(context, "active_project_id", None):
            self.refresh_open_dictionary()
        if context is not None and context.config.token:
            if on_verified is not None and result == QDialog.DialogCode.Accepted and context.config is saved_connection:
                self.load_current_user(on_verified=on_verified, on_verification_finished=on_verification_finished)
                return
            if not context.current_user and (initial_section != "nexus" or saved_connection is not None):
                self.load_current_user()
        if on_verification_finished is not None:
            on_verification_finished()

    def _storage_migration_blocker(self) -> str:
        from transbridge.application.tasks import TASKS_MANAGE_PERMISSION, OwnerRef
        from transbridge.ui.worker_registry import get_api_worker_registry

        if self._host.context.dirty:
            return "项目有尚未保存的修改。请先保存项目，再开始迁移。"
        actor = OwnerRef("gui:storage", "gui", permissions=frozenset({TASKS_MANAGE_PERMISSION}))
        jobs = self._host.app_runtime.tasks.list(actor)
        if (
            any(not job.is_terminal for job in jobs)
            or get_api_worker_registry().busy
            or self._host.workbench.ai_tasks.busy
        ):
            return "还有任务正在运行。请等任务结束后再开始迁移。"
        return ""

    def show_user(self) -> None:
        if not self._host.context.current_user:
            self.show_config()
            return
        from transbridge.ui.paratranz.user_dialog import UserInfoDialog

        UserInfoDialog(self._host.context, self._host).exec()
        self.load_current_user()

    def show_mails(self) -> None:
        if not self._host.context.current_user:
            self.show_config()
            return
        from transbridge.ui.paratranz.mails_dialog import MailsDialog

        MailsDialog.for_account(self._host.context, self._host).exec()

    def open_ai_translator(self, *, source_keys=None, scope_preset=None) -> None:
        runtime = getattr(self._host, "app_runtime", None)
        self._host.workbench.open_tool(
            "ai_translator",
            task_runtime=runtime.tasks if runtime is not None else None,
            settings_requested=lambda: self.show_ui_settings("ai_service"),
            source_keys=source_keys,
            scope_preset=scope_preset,
        )

    def open_batch_ai_translation(self) -> None:
        """Route legacy callers to the unified AI task entry."""
        self.open_ai_translator()

    def _has_history_search_runtime(self) -> bool:
        runtime = getattr(self._host, "app_runtime", None)
        runtime_context = getattr(self._host, "runtime_context", None)
        return (
            runtime is not None
            and runtime_context is not None
            and {"history_search", "history_search_tasks"}.issubset(runtime.use_cases.names())
        )

    def _create_unified_search_window(self, *, initial_tab: str, query: str | None = None, title: str):
        from transbridge.application.tasks import OwnerRef
        from transbridge.ui.tools.history_search import HistorySearchWindow

        runtime = self._host.app_runtime
        runtime_context = self._host.runtime_context
        window_id = self._next_history_search_window_id
        self._next_history_search_window_id += 1
        owner = OwnerRef(
            runtime_context.owner_id,
            f"history-search:{window_id}",
            session_id=runtime_context.session_id,
            permissions=runtime_context.permissions,
        )
        window = HistorySearchWindow(
            runtime.use_cases.resolve("history_search"),
            runtime.use_cases.resolve("history_search_tasks"),
            owner,
            None,
            app_context=getattr(self._host, "context", None),
            initial_tab=initial_tab,
            initial_query=query,
            taskbar_app_user_model_id=f"TransBridge.HistorySearch.{getpid()}.{window_id}",
        )
        window.setWindowTitle(title.format(window_id=window_id))
        icon_getter = getattr(self._host, "windowIcon", None)
        if callable(icon_getter):
            icon = icon_getter()
            if not icon.isNull():
                window.setWindowIcon(icon)
        return window_id, window

    def open_dictionary(self, query: str | None = None) -> None:
        window = self._dictionary_window
        if window is None:
            if self._has_history_search_runtime():
                _window_id, window = self._create_unified_search_window(
                    initial_tab="dictionary",
                    query=query,
                    title="词典与历史搜索",
                )
            else:
                from transbridge.ui.tools.dictionary_lookup import DictionaryLookupDialog

                window = DictionaryLookupDialog(self._host.context)
                window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self._dictionary_window = window
            window.finished.connect(self._clear_dictionary_window)
            show_and_activate(window)
            if hasattr(window, "focus_query"):
                window.focus_query(query)
            return

        if hasattr(window, "refresh_dictionary"):
            window.refresh_dictionary()
            window.show_tab("dictionary", query)
        else:
            window.refresh_scope()
            window.focus_query(query)
        show_and_activate(window)

    def _clear_dictionary_window(self) -> None:
        self._dictionary_window = None

    def refresh_open_dictionary(self) -> None:
        if self._dictionary_window is not None:
            if hasattr(self._dictionary_window, "refresh_dictionary"):
                self._dictionary_window.refresh_dictionary()
            else:
                self._dictionary_window.refresh_scope()
        for window in self._history_search_windows.values():
            if hasattr(window, "refresh_dictionary"):
                window.refresh_dictionary()

    def open_history_search(self, query: str | None = None) -> None:
        if not self._has_history_search_runtime():
            _logger.error("History search requires history_search and history_search_tasks with a request context")
            self._host.show_message("无法打开历史搜索。仍可使用词典查询。")
            return
        window_id, window = self._create_unified_search_window(
            initial_tab="history",
            query=query,
            title="词典与历史搜索 {window_id}",
        )
        self._history_search_windows[window_id] = window
        window.finished.connect(lambda _result=0, identity=window_id: self._clear_history_search(identity))
        window.destroyed.connect(lambda _obj=None, identity=window_id: self._clear_history_search(identity))
        window.show()
        window.raise_()
        window.activateWindow()

    def _clear_history_search(self, window_id: int) -> None:
        self._history_search_windows.pop(window_id, None)

    def open_terminology(self) -> None:
        if self._terminology_launcher is None:
            from transbridge.ui.tools.terminology import TerminologyLauncher

            self._terminology_launcher = TerminologyLauncher(self._host)
        self._terminology_launcher.open()

    def open_fomod(self, new_archive: str | None = None) -> None:
        from transbridge.ui.tools.fomod import FomodPanel

        panel = FomodPanel(
            self._host.context,
            self._host,
            operation_plan_facade=getattr(self._host, "operation_plan_facade", None),
        )
        if new_archive:
            panel.prefill_new_archive(new_archive)
        panel.exec()

    def _open_codex(self) -> None:
        from transbridge.ui.coordinators.codex_launcher import CodexLauncher

        if self._codex_launcher is None:
            foundation = getattr(self._host, "ui_foundation", None)
            self._codex_launcher = CodexLauncher(
                self._host.workbench_bridge, self._host, locale_service=getattr(foundation, "locale", None)
            )
        self._codex_launcher.open()

    def get_assistant_panel(self):
        if self.assistant_panel is None or self.assistant_panel.is_disposed:
            from transbridge.ui.tools.smart_assistant import SmartAssistantPanel

            from .assistant_navigation import assistant_navigation

            previous = self.assistant_panel
            if previous is not None:
                previous.deleteLater()
                self.assistant_panel = None
            panel = SmartAssistantPanel(
                self._host.context,
                None,
                session_commands=self._host.session_commands,
                session_projection=self._host.session_projection,
                runtime_context=self._host.runtime_context,
                theme_view=getattr(self._host, "theme_view", None),
                navigation=assistant_navigation(
                    self._host,
                    lambda: self.show_ui_settings("ai_service"),
                    open_codex=self._open_codex if getattr(self._host, "workbench_bridge", None) is not None else None,
                ),
            )
            icon_getter = getattr(self._host, "windowIcon", None)
            application = QApplication.instance()
            if callable(icon_getter):
                icon = icon_getter()
            else:
                icon = None if application is None else application.windowIcon()
            if icon is not None and not icon.isNull():
                panel.setWindowIcon(icon)
            self.assistant_panel = panel
            self._assistant_overlay_host_geometry = None
            panel.visibility_changed.connect(self.on_assistant_visibility_changed)
            panel_identity = id(panel)
            panel.destroyed.connect(lambda _obj=None: self._clear_assistant_panel(panel_identity))
            panel.hide()
        return self.assistant_panel

    def _clear_assistant_panel(self, panel_identity: int) -> None:
        if self.assistant_panel is not None and id(self.assistant_panel) == panel_identity:
            self.assistant_panel = None
            self._assistant_overlay_host_geometry = None

    def dispose(self, *, wait_for_worker: bool = True) -> None:
        if self._codex_launcher is not None:
            self._codex_launcher.deleteLater()
            self._codex_launcher = None
        if self._dictionary_window is not None:
            self._dictionary_window.close()
        history_windows = tuple(self._history_search_windows.values())
        self._history_search_windows.clear()
        for window in history_windows:
            window.close()
            window.deleteLater()
        if self._terminology_launcher is not None:
            self._terminology_launcher.close()
            self._terminology_launcher = None
        panel = self.assistant_panel
        if panel is not None:
            panel.close()
            panel.dispose(wait_for_worker=wait_for_worker)
            panel.deleteLater()
            self.assistant_panel = None
            self._assistant_overlay_host_geometry = None

    def toggle_smart_assistant(self) -> None:
        panel = self.get_assistant_panel()
        if panel.isMinimized():
            panel.showNormal()
            panel.raise_()
            panel.activateWindow()
        elif panel.isVisible():
            panel.hide()
        else:
            # The parentless Qt.Window remains independent from the translation
            # workbench; SmartAssistantPanel gives its HWND a separate taskbar
            # identity when it is shown on Windows.
            host_geometry = QRect(self._host.frameGeometry())
            if self._assistant_overlay_host_geometry != host_geometry:
                overlay_rect = workspace_overlay_rect(self._host.rect())
                panel.resize(overlay_rect.size())
                panel.move(self._host.mapToGlobal(overlay_rect.topLeft()))
                self._assistant_overlay_host_geometry = host_geometry
            panel.show()
            panel.raise_()
            panel.activateWindow()

    def on_assistant_visibility_changed(self, visible: bool) -> None:
        self._host.operation_menu.smart_assistant.setChecked(visible)
        if self._host.operation_menu.view_assistant is not self._host.operation_menu.smart_assistant:
            self._host.operation_menu.view_assistant.setChecked(visible)
