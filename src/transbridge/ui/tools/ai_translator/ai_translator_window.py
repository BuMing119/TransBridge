# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QLineEdit, QMessageBox, QWidget

from transbridge.ui.dynamic_terminology_source import dynamic_terminology_source
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.source_input_state import ensure_source_input
from transbridge.ui.tools.ai_translator.config_dialogs import open_term_editor, show_connection_test
from transbridge.ui.tools.ai_translator.config_presenter import ConfigPresenter
from transbridge.ui.tools.ai_translator.config_view import (
    AITranslatorView,
    ConfigAutosaveBinding,
    WindowConfigView,
)
from transbridge.ui.tools.ai_translator.custom_profile_controller import CustomProfileController
from transbridge.ui.tools.ai_translator.embedding_connection_controller import EmbeddingConnectionController
from transbridge.ui.tools.ai_translator.embedding_model_controller import (
    EmbeddingModelController,
    EmbeddingWindowCallbacks,
)
from transbridge.ui.tools.ai_translator.llm_connection_controller import LlmConnectionController
from transbridge.ui.tools.ai_translator.project_terminology_controller import ProjectTerminologyController
from transbridge.ui.tools.ai_translator.run_controller import RunController
from transbridge.ui.tools.ai_translator.scope_presenter import ScopePresenter, Step2ScopeAdapter
from transbridge.ui.tools.ai_translator.task_scope import TaskScope
from transbridge.ui.tools.ai_translator.view_state import TranslatorViewPort
from transbridge.ui.windowing import show_and_activate
from transbridge.ui.workbench.filters_presenter import ALL_CATEGORIES, entry_category

from ._theme_support import AiThemeBinding
from ._window_actions import (
    apply_window_theme,
    missing_original_source_keys,
    selected_source_keys,
    update_window_quick_run,
)

if TYPE_CHECKING:
    from transbridge.application.tasks import TaskRuntime
    from transbridge.ui.context import AppContext
    from transbridge.ui.workbench.step2 import Step2PreviewWidget


class AITranslatorWindow(QWidget):
    """AI 翻译配置窗口。点击「开始翻译」后关闭自身并弹出进度窗口。"""

    progress_window_created = pyqtSignal(object)

    def __init__(
        self,
        ctx: AppContext,
        step2: Step2PreviewWidget,
        parent=None,
        *,
        task_runtime: TaskRuntime | None = None,
        theme_view: ThemeView | None = None,
        settings_requested: Callable[[], None] | None = None,
        terminology_profile_controller=None,
        terminology_workbench_requested: Callable[[], None] | None = None,
        source_keys=None,
        scope_preset: str | None = None,
    ):
        super().__init__(parent, Qt.WindowType.Window)
        self._ctx = ctx
        self._step2 = step2
        self._task_runtime = task_runtime
        self.theme_view = theme_view
        self.on_open_settings = settings_requested or (lambda: None)
        self._terminology_workbench_requested = terminology_workbench_requested
        self._scope_port = Step2ScopeAdapter(step2)
        self._task_scope = TaskScope(ctx, self._scope_port, entry_category)
        self._scope_presenter = ScopePresenter(
            collection_provider=lambda: (
                [entry for slot in self._view.sources_panel.selected_slots() for entry in (slot.collection or ())]
                if hasattr(self, "_view")
                else list(self._ctx.collection or ())
            ),
            label_projection_provider=lambda: self._ctx.entry_labels,
            category_of=entry_category,
            workbench=self._scope_port,
        )
        self.setWindowTitle("AI 翻译任务")
        self.setMinimumSize(720, 480)
        self.resize(1120, 760)
        self._view_callbacks = EmbeddingWindowCallbacks(self)
        self._view = AITranslatorView(self, self._view_callbacks, theme_view=theme_view)
        self._view_port = TranslatorViewPort(self._view)
        from transbridge.ui.tools.ai_translator.naming_scheme_controller import AiNamingSchemeBinding

        self._naming_schemes = AiNamingSchemeBinding(
            terminology_profile_controller,
            self._view.controls,
            self.request_task_refresh,
            self,
        )
        self._task_refresh_timer = QTimer(self)
        self._source_tags_dirty = False
        self._pending_service = None
        self._task_refresh_timer.setSingleShot(True)
        self._task_refresh_timer.timeout.connect(self.update_estimate)
        from transbridge.ui.paratranz.target_context import bound_paratranz_project

        config_view = WindowConfigView(self._view, self._view_callbacks, lambda: bound_paratranz_project(self._ctx))
        self._config_presenter = ConfigPresenter(config_view, task_draft=True)
        self.embedding_models = EmbeddingModelController(
            self,
            self._view,
            self._view_port,
            self._config_presenter,
            self.update_quick_run,
        )
        self._embedding_connection = EmbeddingConnectionController(
            self._view,
            self._config_presenter,
            lambda result: show_connection_test(self, result),
        )
        self._llm_connection = LlmConnectionController(
            self._view, self._config_presenter, lambda result: show_connection_test(self, result)
        )
        self._config_binding = ConfigAutosaveBinding(
            self._view,
            self,
            self._config_presenter.save,
            self,
            refresh_callback=self.request_task_refresh,
        )
        self.run_controller = RunController(task_runtime=task_runtime)
        self._theme_binding = AiThemeBinding(self, theme_view, lambda binding: apply_window_theme(self, binding))
        self._config_presenter.load()
        self._project_terminology = ProjectTerminologyController(
            self,
            ctx,
            self._view.controls.project_terminology_panel,
            can_open=terminology_workbench_requested is not None,
            profile_controller=terminology_profile_controller,
        )
        self.embedding_models.restore_managed_path()
        self._custom_profiles = CustomProfileController(
            self, self._view, self._view_port, self._config_presenter, self.on_mode_changed
        )
        self._config_binding.start()
        if source_keys is not None:
            self.select_sources(source_keys)
        if scope_preset is not None:
            self.on_preset(scope_preset)
        elif self._scope_port.selected_entry_ids():
            self.on_preset("selection")
        else:
            self._reset_scope_to_default(False)
            self.update_estimate()

    @classmethod
    def open_for_translation(
        cls,
        ctx: AppContext,
        step2: Step2PreviewWidget,
        parent=None,
        *,
        task_runtime: TaskRuntime | None = None,
        theme_view: ThemeView | None = None,
        settings_requested: Callable[[], None] | None = None,
        terminology_profile_controller=None,
        terminology_workbench_requested: Callable[[], None] | None = None,
        show_window: bool = True,
        source_keys=None,
        scope_preset: str | None = None,
    ) -> QWidget | None:
        """打开统一任务，默认勾选当前内容，可扩展到多个插件。"""
        if not ctx.slots:
            QMessageBox.warning(parent, "AI 翻译", "请先加载插件。")
            return None
        window = cls(
            ctx,
            step2,
            parent,
            task_runtime=task_runtime,
            theme_view=theme_view,
            settings_requested=settings_requested,
            terminology_profile_controller=terminology_profile_controller,
            terminology_workbench_requested=terminology_workbench_requested,
            source_keys=source_keys,
            scope_preset=scope_preset,
        )
        if show_window:
            show_and_activate(window)
        return window

    @classmethod
    def open_for_batch_translation(
        cls,
        ctx: AppContext,
        step2: Step2PreviewWidget,
        parent=None,
        *,
        task_runtime: TaskRuntime | None = None,
        theme_view: ThemeView | None = None,
        settings_requested=None,
        terminology_profile_controller=None,
        terminology_workbench_requested: Callable[[], None] | None = None,
    ) -> QWidget | None:
        """旧调用方的兼容别名；不再创建独立批量窗口。"""
        return cls.open_for_translation(
            ctx,
            step2,
            parent,
            task_runtime=task_runtime,
            theme_view=theme_view,
            settings_requested=settings_requested,
            terminology_profile_controller=terminology_profile_controller,
            terminology_workbench_requested=terminology_workbench_requested,
        )

    def on_provider_changed(self):
        self._view_port.update_provider_controls()

    def refresh_service(self, config) -> None:
        if self.run_controller.pending_launch is not None or self.run_controller.is_running:
            # A failed or cancelled launch will refresh this draft before it can start again.
            self._pending_service = config.copy_for_execution()
            return
        if self._config_presenter.refresh_service(config):
            self.request_task_refresh()

    def on_mode_changed(self):
        if self._view_port.selected_mode == "custom":
            self._custom_profiles.activate_selected()
        else:
            self._config_presenter.switch_preset(self._view_port.mode)
        mode = self._view_port.mode
        self._view_port.update_mode_controls()
        if mode != "mixed":
            self._reset_scope_to_default(mode == "polish")
        else:
            from .scope_presenter import TranslationScope

            self._scope_presenter.restore(TranslationScope())
            self._rebuild_scope_tags()
        self._view.controls.tabs.widget(0).verticalScrollBar().setValue(0)
        self.request_task_refresh()

    def _reset_scope_to_default(self, is_polish: bool):
        self._scope_presenter.reset_default(polish=is_polish)
        self._rebuild_scope_tags()

    def on_preset(self, preset: str):
        self._scope_presenter.select_preset(preset)
        self._rebuild_scope_tags()
        self.update_estimate()

    def on_scope_stage_clicked(self, stage: int | None):
        self._scope_presenter.toggle_stage(stage)
        self._rebuild_scope_tags()
        self.update_estimate()

    def on_scope_label_clicked(self, mark: str | None):
        self._scope_presenter.toggle_label(mark)
        self._rebuild_scope_tags()
        self.update_estimate()

    def on_scope_category_clicked(self, category: str | None):
        self._scope_presenter.toggle_category(category)
        self._rebuild_scope_tags()
        self.update_estimate()

    def _rebuild_scope_tags(self):
        from .scope_view import render_scope_tags

        collection = [e for slot in self._view.sources_panel.selected_slots() for e in (slot.collection or ())]
        render_scope_tags(
            self._view,
            self,
            entries=collection,
            state=self._scope_presenter.state,
            label_library=self._ctx.label_library,
            entry_labels=self._ctx.entry_labels,
            categories=ALL_CATEGORIES,
            category_of=entry_category,
        )

    def _build_scope_candidates(self) -> list:
        return [entry for task in self._task_sources() for entry in task.entries]

    def on_pp_enable_changed(self):
        self._view_port.update_post_process_controls()
        self.request_task_refresh()

    def on_polish_changed(self):
        self._view_port.update_polish_controls()

    def update_estimate(self):
        from .task_scope import estimate_tasks

        if not hasattr(self, "_custom_profiles"):
            return
        self._task_refresh_timer.stop()
        if self.run_controller.pending_launch is not None:
            self.request_task_refresh()
            return
        if self._source_tags_dirty:
            self._rebuild_scope_tags()
            self._source_tags_dirty = False
        config = self._config_presenter.build()
        try:
            missing = None if getattr(self, "_recovery_selection", None) is not None else set()
            all_tasks = self._task_sources(config=config, all_sources=True, missing_originals=missing)
            by_key = {task.key: task for task in all_tasks}
            by_slot = {id(slot): str(key) for key, slot in self._ctx.slots.items()}
            selected = self._view.sources_panel.selected_slots()
            if any(id(slot) not in by_slot for slot in selected):
                raise ValueError("处理来源已变化，请重新打开 AI 翻译任务。")
            tasks = tuple(by_key[by_slot[id(slot)]] for slot in selected)
            counts = {task.key: len(task.entries) for task in all_tasks}
            text = estimate_tasks(tasks, config)
        except ValueError as exc:
            text, counts = str(exc), {}
            self._view.controls.start_btn.setEnabled(False)
            self._view.controls.preflight_label.set_full_text(text)
        else:
            update_window_quick_run(self, config=config, tasks=tasks, missing_originals=missing)
        self._view.controls.estimate_lbl.setText(text)
        self._view.controls.mixed_estimate_lbl.setText(text)
        self._view.sources_panel.set_counts(counts)

    def request_task_refresh(self):
        """Coalesce edits and mode hydration; compute only the final UI state on the next event turn."""
        if not hasattr(self, "_custom_profiles"):
            return
        controls = self._view.controls
        controls.start_btn.setEnabled(False)
        if self.run_controller.pending_launch is not None:
            self._task_refresh_timer.stop()
            controls.preflight_label.set_full_text("正在准备 AI 任务…")
            return
        if self._pending_service is not None and not self.run_controller.is_running:
            self._config_presenter.refresh_service(self._pending_service)
            self._pending_service = None
        recovery = getattr(self, "_recovery_selection", None)
        controls.start_btn.setText(
            ("重新开始" if recovery[1] else "继续任务")
            if recovery
            else ("开始 AI 翻译" if self._view_port.mode == "translate" else "开始 AI 任务")
        )
        if not self._custom_profiles.block_unavailable_start():
            controls.preflight_label.set_full_text("正在更新本次任务范围…")
        self._task_refresh_timer.start(0)

    def update_quick_run(self):
        update_window_quick_run(self)

    def on_test_connection(self, target: str = "llm"):
        if target == "embedding":
            self._embedding_connection.start()
            return
        self._llm_connection.start()

    def browse_file(self, target_edit: QLineEdit, file_filter: str):
        path, _ = QFileDialog.getOpenFileName(self, "选择文件", "", file_filter)
        if path:
            target_edit.setText(path)

    def on_view_terms(self):
        source = dynamic_terminology_source(self._ctx)
        open_term_editor(self, source.reference, source_key=source.source_key)

    def on_save_term_source_as_scheme(self) -> None:
        if self._terminology_workbench_requested is None:
            QMessageBox.information(self, "译名方案", "请从项目术语工作台管理和创建译名方案。")
            return
        self._terminology_workbench_requested()

    def on_start(self):
        from .task_runtime import start_task

        keys = selected_source_keys(self)

        def resume():
            self.close()
            self._ctx.source_input_coordinator.open_ai(keys)

        if not ensure_source_input(
            self._ctx, "originals", source_keys=missing_original_source_keys(self), resume=resume, parent=self
        ):
            return
        start_task(self)

    def select_sources(self, keys):
        self._view.sources_panel.select_keys(keys)

    def _on_mixed_start(self):
        self.on_start()

    def _task_sources(self, *, config=None, all_sources=False, missing_originals=None):
        config = config or self._config_presenter.build()
        if getattr(self, "_recovery_selection", None) is not None:
            from .task_recovery_binding import recovery_sources

            return recovery_sources(self, config)
        slots = list(self._ctx.slots.values()) if all_sources else self._view.sources_panel.selected_slots()
        return self._task_scope.build(
            slots,
            self._scope_presenter.state,
            mode=self._view_port.mode,
            config=config,
            overwrite=self._view_port.overwrite,
            missing_originals=missing_originals,
        )

    def on_sources_changed(self):
        if hasattr(self, "_custom_profiles"):
            self._source_tags_dirty = True
            self.request_task_refresh()

    def on_save_task_preset(self):
        from PyQt6.QtWidgets import QInputDialog

        from transbridge.application.translation.custom_workflow_profile import CustomWorkflowProfile
        from transbridge.config.ai_workflow_profiles import AiWorkflowProfileRepository

        name, accepted = QInputDialog.getText(self, "保存任务预设", "预设名称")
        if not accepted or not name.strip():
            return
        try:
            profile = CustomWorkflowProfile.from_config(
                name.strip(),
                self._view_port.mode,
                self._config_presenter.profile_config(),
            )
            AiWorkflowProfileRepository().upsert(profile, select=True)
        except Exception as exc:
            QMessageBox.warning(self, "预设保存失败", str(exc))
            return
        QMessageBox.information(self, "任务预设已保存", f"已保存“{name.strip()}”。")

    def on_open_history(self):
        from .result_view import open_report_history

        open_report_history(self, self.theme_view)

    def closeEvent(self, event):
        launch = self.run_controller.pending_launch
        if launch is not None:
            launch.cancel()
        self._task_refresh_timer.stop()
        self._project_terminology.close()
        self._config_binding.close()
        self._embedding_connection.close()
        self._llm_connection.close()
        self.run_controller.close()
        self._theme_binding.close()
        super().closeEvent(event)
