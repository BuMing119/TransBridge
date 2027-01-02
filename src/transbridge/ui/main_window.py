# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
import logging
import os

from PyQt6.QtCore import QTimer, pyqtSignal
from PyQt6.QtWidgets import QMainWindow

from transbridge import __version__

from .coordinators import (
    OperationCoordinator,
    ParseCoordinator,
    ProjectCoordinator,
    ProjectManagementCoordinator,
    ProjectTransferCoordinator,
    SourceUpdateCoordinator,
    VariantCoordinator,
)
from .coordinators.project_text_encoding_coordinator import ProjectTextEncodingCoordinator
from .coordinators.source_input_coordinator import SourceInputCoordinator
from .foundation.adapters import ThemeView
from .foundation.components import ComponentKind, ComponentStyle
from .shell.action_catalog import IntentId
from .shell.file_desk_controller import FileDeskController
from .shell.intent_composition import ShellIntentComposition
from .shell.menu_builder import MenuBuilder
from .shell.navigation_rail import WorkspaceShell
from .shell.progressive_menu_bar import ProgressiveMenuBar
from .shell.start_center import StartCenterWidget
from .shell.start_center_controller import StartCenterController
from .shell.status_presenter import StatusPresenter
from .shell.update_controller import UpdateController
from .shell.window_lifecycle import WindowLifecycle
from .workbench.widget import WorkbenchWidget
from .workers import ApiWorker


def _composition_port(field: str) -> property:
    """Expose one documented MainWindow composition dependency."""

    return property(
        lambda instance: getattr(instance, field),
        lambda instance, value: setattr(instance, field, value),
    )


class MainWindow(QMainWindow):
    close_cancelled = pyqtSignal()

    context = _composition_port("_ctx")
    workbench = _composition_port("_workbench")
    app_runtime = _composition_port("_app_runtime")
    runtime_context = _composition_port("_runtime_context")
    project_commands = _composition_port("_project_commands")
    current_project_opener = _composition_port("_current_project_opener")
    operation_menu = _composition_port("_menu")
    upload_card = _composition_port("_card_upload")
    download_card = _composition_port("_card_download")
    write_card = _composition_port("_card_write")
    mode_tabs = _composition_port("_mode_tabs")
    paratranz_widget = _composition_port("_pt_widget")
    session_commands = _composition_port("_session_commands")
    session_projection = _composition_port("_session_projection")
    workers = _composition_port("_workers")
    foreground_worker = _composition_port("_foreground_worker")
    project_open_worker = _composition_port("_project_open_worker")
    save_worker = _composition_port("_save_worker")
    project_coordinator = _composition_port("_project_coordinator")
    project_management_coordinator = _composition_port("_project_management_coordinator")
    source_update_coordinator = _composition_port("_source_update_coordinator")
    project_text_encoding_coordinator = _composition_port("_project_text_encoding_coordinator")
    source_input_coordinator = _composition_port("_source_input_coordinator")
    parse_coordinator = _composition_port("_parse_coordinator")
    operation_coordinator = _composition_port("_operation_coordinator")
    operation_plan_facade = _composition_port("_operation_plan_facade")
    project_transfer_coordinator = _composition_port("_project_transfer_coordinator")
    variant_coordinator = _composition_port("_variant_coordinator")
    tool_windows = _composition_port("_tool_windows")
    status_presenter = _composition_port("_status_presenter")
    close_pending = _composition_port("_close_pending")
    close_ready = _composition_port("_close_ready")
    start_center = _composition_port("_start_center")
    central_stack = _composition_port("_central_stack")
    guided_project_coordinator = _composition_port("_guided_project_coordinator")
    start_center_controller = _composition_port("_start_center_controller")
    ui_foundation = _composition_port("_ui_foundation")
    theme_view = _composition_port("_theme_view")

    def __init__(
        self,
        app_context=None,
        runtime=None,
        runtime_context=None,
        ui_foundation=None,
        initial_project_path: str | None = None,
        initial_import_path: str | None = None,
    ):
        super().__init__()
        self.setWindowTitle("TransBridge")
        self.resize(1280, 820)

        if app_context is None or not app_context.uses_authoritative_projection:
            raise ValueError("MainWindow requires the current project projection")
        if runtime is None or runtime_context is None:
            raise ValueError("MainWindow requires the application runtime and request context")
        self._ctx = app_context
        if (
            app_context is not None
            and hasattr(app_context, "parent")
            and app_context.parent() is None
            and hasattr(app_context, "setParent")
        ):
            app_context.setParent(self)
        self._app_runtime = runtime
        self._runtime_context = runtime_context
        self._ui_foundation = ui_foundation
        self._theme_view = (
            None
            if ui_foundation is None
            else ThemeView(ui_foundation.theme, domain_brush_cache=ui_foundation.domain_brush_cache)
        )
        self._project_commands = None if runtime is None else runtime.use_cases.resolve("gui_project_commands")
        self._current_project_opener = None if runtime is None else runtime.use_cases.resolve("current_project_opener")
        self._session_commands = None if runtime is None else runtime.use_cases.resolve("gui_session_commands")
        self._session_projection = None if runtime is None else runtime.use_cases.resolve("session_projection")
        self._terminology_profile_factory = None
        if runtime is not None and "terminology_profile_service_factory" in runtime.use_cases.names():
            self._terminology_profile_factory = runtime.use_cases.resolve("terminology_profile_service_factory")
        self._workers: list[ApiWorker] = []
        self._foreground_worker: ApiWorker | None = None
        self._project_open_worker: ApiWorker | None = None
        self._save_worker: ApiWorker | None = None
        self._close_pending = False
        self._close_ready = False
        self.storage_migration_destination = None
        self.close_cancelled.connect(lambda: setattr(self, "storage_migration_destination", None))
        from .shell.tool_windows import ToolWindows

        self._tool_windows = ToolWindows(self)
        self._parse_coordinator = ParseCoordinator(self)
        self._operation_coordinator = OperationCoordinator(self)
        self._project_coordinator = ProjectCoordinator(self)
        self._project_management_coordinator = ProjectManagementCoordinator(self)
        self._source_update_coordinator = SourceUpdateCoordinator(self)
        self._project_text_encoding_coordinator = ProjectTextEncodingCoordinator(self)
        self._source_input_coordinator = SourceInputCoordinator(self)
        self._ctx.source_input_coordinator = self._source_input_coordinator
        self._variant_coordinator = VariantCoordinator(self)
        self._project_transfer_coordinator = ProjectTransferCoordinator(self)
        self._operation_plan_facade = None
        if runtime is not None and runtime_context is not None:
            from .operations.production import build_operation_plan_facade

            self._operation_plan_facade = build_operation_plan_facade(runtime, runtime_context, parent=self)
        self.update_controller = UpdateController(self)
        self._intent_composition = ShellIntentComposition(self)
        self.dispatch_intent = self._intent_composition.dispatch

        self._setup_op_cards()
        progressive_menu = ProgressiveMenuBar(self)
        self.setMenuBar(progressive_menu)
        self._menu_builder = MenuBuilder(
            self,
            self._intent_composition.menu_callbacks(),
        )
        self._menu = self._menu_builder.build()
        self._intent_composition.bind_dictionary_menu(self._menu)
        ComponentStyle.apply_static(progressive_menu, ComponentKind.MENU)
        progressive_menu.bind_existing_menus()
        self._init_central()
        self._workbench.project_bar.nexus_menu = self._menu.workbench_nexus
        self.update_controller.bind_navigation(self._mode_tabs.navigation)
        self._init_start_center_controller()
        self._file_desk = FileDeskController(self)
        self._status_presenter = StatusPresenter(self, self._ctx)
        self._status_presenter.start()
        self._intent_composition.start()
        self._user_label = self._status_presenter.user_label
        self._project_label = self._status_presenter.project_label
        self._api_indicator = self._status_presenter.api_indicator
        self._msg_label = self._status_presenter.message_label

        self._ctx.collection_changed.connect(self._on_collection_changed)
        self._ctx.collection_list_changed.connect(self._on_collection_list_changed)
        self._ctx.project_selected.connect(lambda _project: self._operation_coordinator.update_operation_menu_state())
        self._ctx.navigate_to.connect(self._on_navigate_to)

        from .shell.paratranz_auth import ParaTranzAuthNotice

        self._paratranz_auth = ParaTranzAuthNotice(
            self, self._tool_windows, self._status_presenter.status_bar, self._pt_widget
        )

        # Optional remote-service configuration must never block the local
        # startup/restore journey.  Relevant actions expose their own repair UI.
        if self._ctx.config.token:
            self._tool_windows.load_current_user()

        self._window_lifecycle = WindowLifecycle(self)
        self.close_cancelled.connect(self.update_controller.cancel_installation)
        self._window_lifecycle.restore_state()
        if initial_import_path and not initial_project_path:
            self._project_coordinator.init_workspace(restore_active=False)
            QTimer.singleShot(0, lambda: self._open_initial_import_when_idle(initial_import_path))
        else:
            self._project_coordinator.init_workspace(initial_project_path=initial_project_path)
            if not initial_project_path:
                self._file_desk.restore_mode()

        # 自动保存 — 编辑操作触发防抖
        self._window_lifecycle.start()
        self._auto_saver = self._window_lifecycle.auto_saver
        from .coordinators.mod_tasks import ModTasks

        self._ctx.mod_tasks = ModTasks(self._ctx, self)
        self.workbench_bridge = None
        if os.name == "nt":
            from .coordinators.workbench_bridge import WorkbenchBridge

            self.workbench_bridge = WorkbenchBridge(
                self._ctx,
                self._workbench.preview,
                self,
                dialogue=self._dialogue_editor,
                save_failed=self._auto_saver.save_failed,
            )
        self._ctx.dirty_changed.connect(lambda: self._workbench.project_bar.set_save_dirty(self._ctx.dirty))
        from .coordinators.nexus_coordinator import NexusCoordinator

        self.nexus_coordinator = NexusCoordinator(self, self.nexus_widget)
        self.update_controller.start()

    def _open_initial_import_when_idle(self, path: str) -> None:
        if self._close_pending:
            return
        workers = (self._foreground_worker, self._save_worker, self._project_open_worker)
        if getattr(self._ctx, "project_opening", False) or any(worker is not None for worker in workers):
            QTimer.singleShot(100, lambda: self._open_initial_import_when_idle(path))
            return
        self._project_transfer_coordinator.import_transbridge(path)

    def closeEvent(self, event):
        self.update_controller.prepare_for_close()
        if not self._close_pending and not self._dialogue_editor.can_close():
            event.ignore()
            self.storage_migration_destination = None
            self.update_controller.cancel_installation()
            return
        if self.workbench_bridge is not None:
            self.workbench_bridge.disconnect()
        if self._window_lifecycle.close_event(event):
            self._ctx.mod_tasks.close()
            if self.workbench_bridge is not None:
                self.workbench_bridge.close()
            project_saves = getattr(self, "_project_save_coordinator", None)
            if project_saves is not None:
                project_saves.close()
            self._dialogue_editor.close()
            self.nexus_coordinator.close()
            self._file_desk.close()
            self._intent_composition.close()
            if self._theme_view is not None:
                self._theme_view.close()
            super().closeEvent(event)

    # ── Operation cards (hidden, logic-only) ───────────────────

    def _setup_op_cards(self):
        from .workbench.cards.download_card import DownloadCard
        from .workbench.cards.upload_card import UploadCard
        from .workbench.cards.write_card import WriteCard

        self._card_upload = UploadCard(
            self._ctx,
            self._operation_coordinator.run_worker,
            parent=self,
            theme_view=self._theme_view,
        )
        self._card_upload.setVisible(False)
        self._card_download = DownloadCard(
            self._ctx,
            self._operation_coordinator.run_worker,
            parent=self,
            theme_view=self._theme_view,
        )
        self._card_download.setVisible(False)
        self._card_write = WriteCard(
            self._ctx,
            self._operation_coordinator.run_worker,
            parent=self,
            theme_view=self._theme_view,
        )
        self._card_write.setVisible(False)
        if self._operation_plan_facade is not None:
            self._card_upload.bind_operation_plan_facade(self._operation_plan_facade)
            self._card_download.bind_operation_plan_facade(self._operation_plan_facade)
            self._card_write.bind_operation_plan_facade(self._operation_plan_facade)

    # ── Central widget ────────────────────────────────────────

    def _init_central(self):
        from .nexus import NexusWidget
        from .paratranz.widget import ParaTranzWidget
        from .tools.ai_translator.task_registry import project_directory

        self._mode_tabs = WorkspaceShell(self, theme_view=self._theme_view)
        self._mode_tabs.intent_requested.connect(self._intent_composition.dispatch)

        open_codex = self._tool_windows.open_codex if os.name == "nt" else None
        self._workbench = WorkbenchWidget(
            self._ctx,
            theme_view=self._theme_view,
            open_codex=open_codex,
            locale_service=getattr(self._ui_foundation, "locale", None),
            terminology_profile_factory=self._terminology_profile_factory,
            project_directory_provider=lambda: project_directory(self._ctx, self._app_runtime, self._runtime_context),
        )
        self._pt_widget = ParaTranzWidget(self._ctx, theme_view=self._theme_view)

        # 连接 ProjectBar 信号
        pb = self._workbench.project_bar
        pb.new_project_requested.connect(self._intent_composition.callback(IntentId.PROJECT_CREATE))
        pb.open_project_requested.connect(self._intent_composition.callback(IntentId.PROJECT_OPEN))
        pb.source_update_requested.connect(self._intent_composition.callback(IntentId.PROJECT_SOURCE_UPDATE))
        pb.text_encoding_requested.connect(self._intent_composition.callback(IntentId.PROJECT_TEXT_ENCODING))
        pb.variant_switch_requested.connect(self._variant_coordinator.switch_variant)
        pb.save_requested.connect(self._intent_composition.callback(IntentId.PROJECT_SAVE))
        pb.variant_add_requested.connect(self._intent_composition.callback(IntentId.PROJECT_VARIANT_CREATE))
        pb.variant_copy_requested.connect(self._intent_composition.callback(IntentId.PROJECT_VARIANT_COPY))
        pb.variant_delete_requested.connect(self._variant_coordinator.delete_variant)
        pb.project_rename_requested.connect(
            lambda name: self._intent_composition.dispatch(IntentId.PROJECT_RENAME, {"name": name})
        )
        pb.project_delete_requested.connect(
            lambda project_id, name: self._intent_composition.dispatch(
                IntentId.PROJECT_DELETE,
                {"project_id": project_id, "name": name},
            )
        )
        pb.snapshot_delete_requested.connect(self._intent_composition.callback(IntentId.PROJECT_SNAPSHOT_DELETE))

        self._mode_tabs.addTab(self._workbench, "工作台")
        self._mode_tabs.addTab(self._pt_widget, "ParaTranz 管理")
        self._start_center = StartCenterWidget(self, open_codex=open_codex)
        self._mode_tabs.addTab(self._start_center, "开始")
        self.nexus_widget = NexusWidget(self)
        self.nexus_widget.back_requested.connect(
            lambda: self.show_workbench() if self._ctx.active_project_id else self.show_start_center()
        )
        self._mode_tabs.addTab(self.nexus_widget, "Nexus Mods")
        from .dialogue.controller import DialogueEditorController

        self._dialogue_editor = DialogueEditorController(
            self._ctx,
            self,
            self._workbench.preview,
            self._workers,
            projection=(self._app_runtime.use_cases.resolve("project_projection") if self._app_runtime else None),
        )
        self._dialogue_editor.view.dictionary_lookup_requested.connect(
            lambda query: self._intent_composition.dispatch(IntentId.TRANSLATION_DICTIONARY, {"query": query})
        )
        self._workbench.preview.dictionary_lookup_requested.connect(
            lambda query: self._intent_composition.dispatch(IntentId.TRANSLATION_DICTIONARY, {"query": query})
        )
        # Compatibility port for callers that still need the underlying page
        # stack; WorkspaceShell remains the one visible application shell.
        self._central_stack = self._mode_tabs.pages
        self.setCentralWidget(self._mode_tabs)

    def _init_start_center_controller(self) -> None:
        from .shell.start_page_actions import bind_start_page_actions

        self._start_center_controller = StartCenterController(
            self,
            self._start_center,
            dispatch=self._intent_composition.dispatch,
        )
        self._start_center_controller.start()
        bind_start_page_actions(self)
        self._project_transfer_coordinator.project_imported.connect(self._start_center_controller.refresh_directory)
        self._mode_tabs.start_requested.connect(
            lambda: self._start_center_controller.show(user_requested=bool(self._ctx.project_name))
        )
        self._guided_project_coordinator = self._start_center_controller.guided_project

    def show_start_center_restoring(self) -> None:
        self._start_center_controller.show_restoring()

    def show_start_center_empty(self) -> None:
        self._start_center_controller.show_empty()

    def show_start_center_recovery_failed(self, code: str, message: str) -> None:
        self._start_center_controller.show_recovery_failed(code, message)
        self._file_desk.report_restore_error(f"上次文件恢复失败：{message}")

    def show_start_center(self, *, user_requested: bool = False) -> None:
        self._start_center_controller.show(user_requested=user_requested)

    def show_workbench(self) -> None:
        self._start_center_controller.show_workbench()

    def show_nexus(self, page: str = "mods") -> None:
        self.nexus_widget.show_page(page)
        self._mode_tabs.setCurrentWidget(self.nexus_widget)
        # A command-palette request can originate in simple mode.
        self._file_desk.select_mode(False)
        self.nexus_widget.tabBar().setFocus()

    def show_project_open_progress(self, message: str) -> None:
        self._start_center.set_project_opening(message)

    def hide_project_open_progress(self) -> None:
        self._start_center.set_project_opening(None)

    def show_project_open_failure(self, message: str) -> None:
        self._start_center.set_project_open_failure(message)

    # ── Status bar ────────────────────────────────────────────

    # ── Context signal handlers ───────────────────────────────

    def _on_navigate_to(self, index: int):
        self.show_workbench()
        if index == 1:
            self._pt_widget.switch_to_mine()
        self._mode_tabs.setCurrentIndex(index)

    def _on_collection_changed(self, collection):
        if collection:
            self.show_message(f"集合已加载，共 {len(collection)} 条词条")
        self._menu.migrate.setEnabled(bool(self._ctx.slots))
        self._operation_coordinator.update_operation_menu_state()

    def _on_collection_list_changed(self):
        self._menu.migrate.setEnabled(bool(self._ctx.slots))
        self._operation_coordinator.update_operation_menu_state()

    def show_message(self, msg: str, *, error=False, retry=None, retry_label="重试"):
        self._status_presenter.show_message(msg, error=error, retry=retry, retry_label=retry_label)

    # ── Parse actions ─────────────────────────────────────────

    # ── Parse implementation ──────────────────────────────────

    # ── Migration implementation ───────────────────────────────

    # ── Operation menu state ──────────────────────────────────

    # ── Operation actions ─────────────────────────────────────

    # ── Operation worker helper (proxies to Step2 progress) ────

    # ── Existing actions ──────────────────────────────────────

    # ── Smart Assistant ───────────────────────────────────────

    # ── 持久化：工作区管理（S03） ─────────────────────────────

    def start_foreground_task(
        self,
        fn,
        *,
        message: str,
        on_result=None,
        on_error=None,
        on_finished=None,
        before_start=None,
        disable_workbench: bool = True,
    ) -> bool:
        """Run one visible disk task without blocking the GUI event loop."""

        if (
            (self._foreground_worker is not None and self._foreground_worker.isRunning())
            or self._save_worker is not None
            or self._project_open_worker is not None
            or getattr(self._ctx, "project_opening", False)
            or getattr(self._ctx, "project_view_failed", False)
        ):
            self.show_message("另一项后台操作仍在进行，请稍候。")
            return False
        if before_start is not None:
            before_start()
        self._workbench.show_step2_progress(0, message)
        if disable_workbench:
            self._workbench.setEnabled(False)
        worker = None
        outcome: dict[str, object] = {}

        def _cleanup() -> None:
            if worker is None or self._foreground_worker is worker:
                self._foreground_worker = None
                self._workbench.hide_step2_progress()
                if disable_workbench:
                    self._workbench.setEnabled(True)
            if "error" in outcome:
                error = str(outcome["error"])
                if on_error is not None:
                    on_error(error)
                else:
                    self.show_message(error, error=True)
            elif "result" in outcome and on_result is not None:
                on_result(outcome["result"])
            if on_finished is not None:
                on_finished()

        try:
            worker = ApiWorker(fn, route_http_errors=False)
            self._foreground_worker = worker
            worker.result.connect(lambda result: outcome.__setitem__("result", result))
            worker.error.connect(lambda _error: outcome.__setitem__("error", "后台操作失败，请先核对处理结果。"))
            worker.finished.connect(_cleanup)
            worker.start()
        except Exception:
            logging.getLogger(__name__).exception("Cannot start foreground worker")
            outcome["error"] = "无法启动后台操作，请稍后重试。"
            _cleanup()
            if worker is not None:
                worker.deleteLater()
            return True
        self._workers.append(worker)
        return True

    def _save_current_project(self):
        """同步保存实现；仅允许从后台 worker 调用。"""
        projection_diverged = getattr(self._ctx, "authoritative_projection_diverged", None)
        if callable(projection_diverged) and projection_diverged():
            from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult

            return OperationResult.failed(
                DomainError(
                    ErrorCategory.CONFLICT,
                    "PROJECTION_AUTHORITY_DIVERGED",
                    "工作台内容尚未提交到当前工程版本；已拒绝显示为保存成功。请重试刚才的操作。",
                ),
                run_id=None if self._runtime_context is None else self._runtime_context.run_id,
            )
        if self._project_commands is not None and self._runtime_context is not None:
            return self._project_commands.save(self._runtime_context, include_entry_delta=True)
        return None

    def save_current_project_async(
        self, *, automatic: bool = False, on_finished=None, include_dictionary=False, dictionary_source_key=None
    ) -> bool:
        """Queue one Project save and coalesce callers while it is active."""
        from .shell.project_save import ProjectSaveCoordinator

        coordinator = getattr(self, "_project_save_coordinator", None)
        if coordinator is None:
            auto_saver = getattr(self, "_auto_saver", None)
            coordinator = self._project_save_coordinator = ProjectSaveCoordinator(
                self,
                save=lambda: self._save_current_project(),
                on_save_result=auto_saver.record_save_result if auto_saver is not None else None,
            )
        return coordinator.request(
            automatic=automatic,
            on_finished=on_finished,
            worker_factory=ApiWorker,
            include_dictionary=include_dictionary,
            dictionary_source_key=dictionary_source_key,
        )

    def show_about(self):
        from .shell.about_dialog import AboutDialog

        dialog = getattr(self, "_about_dialog", None)
        if dialog is None:
            update_controller = getattr(self, "update_controller", None)
            on_check_update = getattr(update_controller, "check_manually", None)
            dialog = AboutDialog(
                self,
                version=__version__,
                on_check_update=on_check_update if callable(on_check_update) else None,
            )
            self._about_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
