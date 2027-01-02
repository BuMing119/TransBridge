# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench project and collection controls with a full-width translation preview."""

import logging

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QShowEvent
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.guidance.qt import GuidanceBanner
from transbridge.ui.project_feedback import project_failure
from transbridge.ui.shell.action_catalog import DEFAULT_ACTION_CATALOG, IntentId
from transbridge.ui.shell.start_translation_progress import TranslationProgressBar
from transbridge.ui.windowing import show_and_activate

from ._project_bar import ProjectBar
from .project_configuration_view import ProjectConfigurationView
from .remote_target_view import RemoteTargetView
from .step2 import Step2PreviewWidget
from .terminology_profile_bar import TerminologyProfileBar
from .terminology_profile_controller import TerminologyProfileUiController
from .workflow_actions_view import WorkflowActionsView
from .workflow_presenter import WorkbenchHierarchyViewState, WorkbenchWorkflowPresenter


def _track_ai_progress(tool_windows: dict, progress_win) -> None:
    tool_windows["ai_translator_progress"] = progress_win
    tool_windows.pop("ai_translator", None)
    show_and_activate(progress_win, deferred=True)


class WorkbenchWidget(QWidget):
    intent_requested = pyqtSignal(str)

    def __init__(
        self,
        ctx,
        parent=None,
        *,
        theme_view: ThemeView | None = None,
        open_codex=None,
        locale_service=None,
        terminology_profile_factory=None,
        project_directory_provider=None,
    ):
        super().__init__(parent)
        self.setObjectName("tbWorkbench")
        self.setAccessibleName("翻译工作台")
        self._initial_focus_set = False
        self._ctx = ctx
        self._theme_view = theme_view
        self._terminology_profile_factory = terminology_profile_factory
        self._terminology_profile_controller = None
        self._tool_windows: dict = {}
        from transbridge.ui.tools.ai_translator.task_registry import AiTaskRegistry

        self.ai_tasks = AiTaskRegistry(ctx, self, directory_provider=project_directory_provider, theme_view=theme_view)
        self._pending_ai_recovery = None
        self.ai_tasks.recovery_requested.connect(self._request_ai_recovery)
        self._workflow_presenter = WorkbenchWorkflowPresenter()
        self._init_ui(open_codex=open_codex, locale_service=locale_service)

    def _init_ui(self, *, open_codex, locale_service):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        context_card = QFrame(self)
        context_card.setAccessibleName("当前翻译上下文")
        ComponentStyle.apply_static(context_card, ComponentKind.CARD)
        context_layout = QVBoxLayout(context_card)
        context_layout.setContentsMargins(10, 6, 10, 6)
        context_layout.setSpacing(5)
        project_row = QHBoxLayout()
        project_row.setSpacing(8)
        content_row = QHBoxLayout()
        content_row.setSpacing(12)
        context_layout.addLayout(project_row)
        context_layout.addLayout(content_row)

        # ── 项目与翻译内容上下文 ───────────────────────────
        self._project_bar = ProjectBar(self._ctx, theme_view=self._theme_view)
        self._project_bar.snapshot_save_requested.connect(
            lambda: self.intent_requested.emit(IntentId.PROJECT_SNAPSHOT_SAVE.value)
        )
        self._project_bar.snapshot_load_requested.connect(
            lambda: self.intent_requested.emit(IntentId.PROJECT_SNAPSHOT_LOAD.value)
        )
        self._project_bar.ai_history_requested.connect(self.ai_tasks.open_history)
        project_row.addWidget(self._project_bar, 1)

        self._remote_target = RemoteTargetView(self._ctx, self, compact=True)
        project_row.addWidget(self._remote_target, 0)

        self._workflow_actions = WorkflowActionsView(
            context_card, separate_status=True, open_codex=open_codex, locale_service=locale_service
        )
        self._workflow_actions.set_management_menu(self._build_collection_menu())
        self._collection_bar = self._build_collection_bar()
        content_row.addWidget(self._collection_bar, 1)
        content_row.addWidget(self._workflow_actions)

        self._translation_progress_row = QWidget(context_card)
        progress_row_layout = QHBoxLayout(self._translation_progress_row)
        progress_row_layout.setContentsMargins(0, 0, 0, 0)
        progress_row_layout.setSpacing(8)
        self._translation_progress = TranslationProgressBar(self._translation_progress_row)
        self._translation_progress.setObjectName("workbenchTranslationProgress")
        self._translation_progress.setAccessibleName("当前文件整体翻译进度")
        self._translation_progress.setFixedHeight(4)
        self._translation_progress.setTextVisible(False)
        self._translation_progress_label = ElidedLabel("待统计", self._translation_progress_row)
        self._translation_progress_label.setProperty("tbSecondary", "true")
        self._translation_progress_label.setAccessibleName("当前翻译完成率")
        self._translation_progress_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pct_font = self._translation_progress_label.font()
        pct_font.setPointSize(9)
        self._translation_progress_label.setFont(pct_font)
        progress_row_layout.addWidget(self._translation_progress, 7)
        progress_row_layout.addWidget(self._translation_progress_label, 1)
        context_layout.addWidget(self._translation_progress_row)
        layout.addWidget(context_card)

        self._terminology_profile_bar = None
        if self._terminology_profile_factory is not None:
            self._terminology_profile_bar = TerminologyProfileBar(self)
        self._project_configuration = ProjectConfigurationView(
            self._remote_target,
            self._terminology_profile_bar,
            self,
            embed_remote_target=False,
        )
        self._project_bar.configuration_action = self._project_configuration.action
        if self._terminology_profile_bar is not None:
            project_row.insertWidget(1, self._project_configuration.badge)
        layout.addWidget(self._project_configuration)

        self._guidance_banner = GuidanceBanner(self)
        layout.addWidget(self._guidance_banner)

        self._step2 = Step2PreviewWidget(
            self._ctx, theme_view=self._theme_view, workflow_actions=self._workflow_actions
        )
        self._step2.summary_changed.connect(self._update_translation_progress)
        self._step2.intent_requested.connect(self.intent_requested.emit)
        layout.addWidget(self._step2)

        if self._terminology_profile_bar is not None:
            self._terminology_profile_controller = TerminologyProfileUiController(
                self._ctx,
                self._terminology_profile_factory,
                self._terminology_profile_bar,
                self._step2,
                self,
            )

        self._ctx.collection_list_changed.connect(self._rebuild_collection_combo)
        self._ctx.collection_changed.connect(self._sync_active_collection)
        self._rebuild_collection_combo()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._initial_focus_set:
            return
        self._initial_focus_set = True
        self._collection_combo.setFocus()

    @property
    def project_bar(self) -> ProjectBar:
        """Public shell integration point; callers need not reach into layout state."""
        return self._project_bar

    @property
    def preview(self) -> Step2PreviewWidget:
        """Return the stable Step2 facade, not its private table implementation."""
        return self._step2

    @property
    def hierarchy_state(self) -> WorkbenchHierarchyViewState:
        return self._project_bar.hierarchy_state

    @property
    def guidance_banner(self) -> GuidanceBanner:
        return self._guidance_banner

    @property
    def terminology_profile_controller(self):
        """Expose the shared naming-scheme coordinator to project tool windows."""

        return self._terminology_profile_controller

    def collect_labels(self) -> tuple[dict[str, set[str]], dict[str, dict]]:
        return self._step2.collect_labels()

    def confirm_inline_edit_close(self) -> bool:
        return self._step2.confirm_inline_edit_close()

    def selected_entry_ids(self) -> tuple[str, ...]:
        return self._step2.selected_entry_ids()

    def selected_row_entry_ids(self) -> tuple[str, ...]:
        return self._step2.selected_row_entry_ids()

    def filtered_entries(self):
        return self._step2.filtered_entries()

    def locate_entry(self, entry_id: str) -> None:
        self._step2.locate_entry(entry_id)

    def open_management_menu(self) -> None:
        """Open the secondary management surface for the canonical intent."""

        self._workflow_actions.open_management_menu()

    def choose_file_desk_target(self, parent: QWidget) -> None:
        self._remote_target.choose_target(file_desk_parent=parent)

    def clear_file_desk_target(self) -> None:
        self._remote_target.clear_target()

    # ── Step2 progress proxy ──────────────────────────────────

    def show_step2_progress(self, total: int, msg: str = ""):
        self._step2.show_progress(total, msg)

    def update_step2_progress(self, current: int, total: int, msg: str):
        self._step2.update_progress(current, total, msg)

    def hide_step2_progress(self):
        self._step2.hide_progress()

    def set_step2_parsing(self, parsing: bool):
        self._step2.set_parsing(parsing)

    # ── Tool windows ──────────────────────────────────────────

    def _request_ai_recovery(self, record, restart):
        self._pending_ai_recovery = (record, restart)
        self.intent_requested.emit(IntentId.TRANSLATION_AI.value)

    def refresh_ai_drafts(self, config) -> None:
        """A project may have several unstarted task windows open at once."""
        from transbridge.ui.tools.ai_translator.ai_translator_window import AITranslatorWindow

        for window in self.findChildren(AITranslatorWindow, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if window.isVisible():
                window.refresh_service(config)

    def open_tool(
        self, tool_id: str, *, task_runtime=None, settings_requested=None, source_keys=None, scope_preset=None
    ):
        if tool_id == "ai_batch_translation":
            tool_id = "ai_translator"

        if tool_id == "ai_translator":
            recovery = getattr(self, "_pending_ai_recovery", None)
            if recovery is None and self.ai_tasks.foreground():
                return

            def reopen():
                return self.open_tool(
                    tool_id,
                    task_runtime=task_runtime,
                    settings_requested=settings_requested,
                    source_keys=source_keys,
                    scope_preset=scope_preset,
                )

            if recovery is None and self.ai_tasks.recovery.reoffer_deferred(reopen):
                return
            if not self._step2.when_filtered_entries_ready(reopen):
                return

            from transbridge.ui.tools.ai_translator.ai_translator_window import AITranslatorWindow

            try:
                win = AITranslatorWindow.open_for_translation(
                    self._ctx,
                    self._step2,
                    parent=self,
                    task_runtime=task_runtime,
                    theme_view=self._theme_view,
                    settings_requested=settings_requested,
                    show_window=recovery is None,
                    source_keys=source_keys,
                    scope_preset=scope_preset,
                    terminology_profile_controller=self._terminology_profile_controller,
                    terminology_workbench_requested=lambda: self.intent_requested.emit(
                        IntentId.TERMINOLOGY_WORKBENCH.value
                    ),
                )
            except Exception:
                if recovery is not None:
                    self.ai_tasks.release_recovery_request(recovery[0]["task_id"])
                    self._pending_ai_recovery = None
                raise
            if win is None:
                if recovery is not None:
                    self.ai_tasks.release_recovery_request(recovery[0]["task_id"])
                    self._pending_ai_recovery = None
                return

            if isinstance(win, AITranslatorWindow):
                win._task_project_directory_provider = self.ai_tasks.directory_provider
                win._task_recovery_registry = self.ai_tasks
                win.progress_window_created.connect(self._on_progress_window_created)
                self._tool_windows["ai_translator"] = win
                if recovery is not None:
                    from transbridge.ui.tools.ai_translator.task_recovery_binding import open_recovery

                    self._pending_ai_recovery = None
                    open_recovery(win, recovery[0], restart=recovery[1])
            else:
                _track_ai_progress(self._tool_windows, win)
            return win

        if tool_id in self._tool_windows:
            show_and_activate(self._tool_windows[tool_id])

    def _on_progress_window_created(self, progress_win):
        # The signal is emitted while the configuration window is still active.
        # Defer activation until that window's start handler has closed it.
        self.ai_tasks.register(progress_win)
        _track_ai_progress(self._tool_windows, progress_win)

    # ── Collection toolbar ───────────────────────────────────

    def _build_collection_bar(self) -> QWidget:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self._collection_combo = ElidedComboBox()
        self._collection_combo.setAccessibleName("当前翻译内容")
        # Leave room for all file actions on narrow windows. The combo elides
        # its text and retains the full source name in its tooltip.
        self._collection_combo.setMinimumWidth(100)
        self._collection_combo.setMinimumContentsLength(16)
        self._collection_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        ComponentStyle.apply_static(self._collection_combo, ComponentKind.INPUT)
        self._collection_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._collection_combo.currentIndexChanged.connect(self._on_collection_switch)
        row.addWidget(self._collection_combo, stretch=1)

        self._collection_count_badge = QLabel(bar)
        self._collection_count_badge.setProperty("tbCountBadge", True)
        self._collection_count_badge.setAccessibleName("当前翻译内容序号")
        self._collection_count_badge.hide()
        row.addWidget(self._collection_count_badge, 0)
        return bar

    def _build_collection_menu(self) -> QMenu:
        manage_menu = QMenu(self)
        manage_menu.setAccessibleName("翻译内容管理")
        self._btn_new = manage_menu.addAction(DEFAULT_ACTION_CATALOG.get(IntentId.WORKBENCH_CONTENT_PREPARE).label)
        self._btn_new.setToolTip("选择插件、XML、EET、SST 或 JSON 作为当前工程的新翻译内容")
        self._btn_new.triggered.connect(self._on_new_slot)
        self._btn_import = manage_menu.addAction("导入译文…")
        self._btn_import.setToolTip(
            "从已翻译插件、DSD JSON、ParaTranz JSON、XML、EET、SST 或 Strings 导入当前内容的译文"
        )
        self._btn_import.triggered.connect(lambda: self.intent_requested.emit(IntentId.SOURCE_MIGRATE.value))
        manage_menu.addSeparator()
        self._btn_terminology = manage_menu.addAction("构建术语库…")
        self._btn_terminology.setToolTip("构建、检查、调整并发布当前工程的术语库")
        self._btn_terminology.triggered.connect(
            lambda: self.intent_requested.emit(IntentId.TERMINOLOGY_WORKBENCH.value)
        )
        manage_menu.addSeparator()
        self._btn_remove = manage_menu.addAction("移除当前翻译内容…")
        self._btn_remove.setToolTip("移除当前翻译内容（不删除源文件）")
        self._btn_remove.triggered.connect(self._on_remove_slot)
        return manage_menu

    def _rebuild_collection_combo(self):
        """根据 ctx.slots 重建下拉列表。无集合时禁用控件。"""
        slots = self._ctx.slots
        active = self._ctx.active_key

        self._collection_combo.blockSignals(True)
        try:
            self._collection_combo.clear()
            if not slots:
                sources = getattr(self._ctx, "project_sources", ())
                if sources:
                    for source in sources:
                        state = self._workflow_presenter.hierarchy(
                            project_id=getattr(self._ctx, "active_project_id", None),
                            project_name=getattr(self._ctx, "project_name", None),
                            variant_id=getattr(self._ctx, "active_variant_id", None),
                            variant_name=self._ctx.active_variant,
                            sources=(source,),
                        )
                        self._collection_combo.addItem(state.content_label, state.identity)
                        self._collection_combo.setItemData(
                            self._collection_combo.count() - 1,
                            state.content_label,
                            Qt.ItemDataRole.ToolTipRole,
                        )
                else:
                    self._collection_combo.addItem("（无翻译内容）")
                self._collection_combo.setEnabled(False)
                self._btn_remove.setEnabled(False)
                self._sync_collection_count_badge()
                return

            self._collection_combo.setEnabled(True)
            self._btn_remove.setEnabled(True)
            active_idx = 0
            for i, (key, slot) in enumerate(slots.items()):
                label = slot.content_label(key)
                self._collection_combo.addItem(label, key)
                self._collection_combo.setItemData(i, label, Qt.ItemDataRole.ToolTipRole)
                if key == active:
                    active_idx = i
            self._collection_combo.setCurrentIndex(active_idx)
        finally:
            self._collection_combo.blockSignals(False)
            self._collection_combo.setToolTip(self._collection_combo.currentText())
            self._sync_collection_count_badge()

    def _sync_active_collection(self):
        active = self._ctx.active_key
        if active is not None and self._collection_combo.currentData() != active:
            self._collection_combo.setCurrentIndex(self._collection_combo.findData(active))
        self._sync_collection_count_badge()

    def _sync_collection_count_badge(self) -> None:
        total = len(self._ctx.slots)
        if total > 1 and self._collection_combo.count() == total:
            current = max(1, self._collection_combo.currentIndex() + 1)
            self._collection_count_badge.setText(f"{current}/{total}")
            self._collection_count_badge.setToolTip(f"当前工程共有 {total} 个翻译内容（第 {current} 个）")
            self._collection_count_badge.show()
        else:
            self._collection_count_badge.hide()

    def _update_translation_progress(self, summary) -> None:
        total = getattr(summary, "total", None)
        completed = getattr(summary, "completed", 0)
        proofread = getattr(summary, "proofread", 0)
        questionable = getattr(summary, "needs_review", 0)
        if not total:
            self._translation_progress.set_counts(0, 0, 0, 0)
            text = "待统计" if total is None else "0.0%"
            self._translation_progress_label.set_full_text(text)
            self._translation_progress_label.setToolTip("翻译进度未知" if total is None else "当前共 0 条")
            return
        pct = completed / total * 100
        self._translation_progress.set_counts(total, completed, proofread, questionable)
        tooltip = f"翻译进度：{pct:.1f}%（{completed:,} / {total:,}）· {self._translation_progress.toolTip()}"
        self._translation_progress.setToolTip(tooltip)
        self._translation_progress_label.set_full_text(f"{pct:.1f}%")
        self._translation_progress_label.setToolTip(tooltip)

    def _on_collection_switch(self, index: int):
        self._collection_combo.setToolTip(self._collection_combo.currentText())
        key = self._collection_combo.itemData(index)
        if key and key != self._ctx.active_key:
            self._ctx.activate_slot(key)

    def _on_new_slot(self):
        self.intent_requested.emit(IntentId.WORKBENCH_CONTENT_PREPARE.value)

    def _on_remove_slot(self):
        active = self._ctx.active_key
        if not active:
            return
        slot = self._ctx.slots.get(active)
        label = slot.label if slot else active
        if self._ctx.project_commands is None or self._ctx.runtime_context is None:
            QMessageBox.warning(self, "移除未执行", "请先打开工程，再移除工程内容。")
            return
        identity = getattr(self._ctx, "active_version_identity", None)
        scope = (
            "范围：从当前工程移除此内容、译文状态，以及已合并的汉化来源登记，不删除磁盘上的源文件。\n"
            "保存后重新打开工程，此内容也不会恢复。重新导入源文件不能保证恢复工程内的译文编辑。"
        )
        ret = QMessageBox.question(
            self,
            "移除集合",
            f"确定要移除翻译内容「{label}」吗？\n{scope}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret == QMessageBox.StandardButton.Yes:
            context = self._ctx
            if (
                getattr(context, "active_version_identity", None) != identity
                or context.active_key != active
                or getattr(context, "project_opening", False)
                or getattr(context, "project_view_failed", False)
            ):
                QMessageBox.warning(self, "移除未执行", "当前工程或活动来源已变化，请重新确认。")
                return
            view_token = context.begin_project_open() if hasattr(context, "install_working_sources") else None
            try:
                removed = context.project_commands.remove_source(active, context.runtime_context)
                if removed.is_success:
                    if view_token is None:
                        context.remove_slot(active)
                    else:
                        token, view_token = view_token, None
                        self._refresh_removed_source(identity, removed.value.source_id, view_token=token)
            finally:
                if view_token is not None:
                    context.finish_project_open(view_token)
            if not removed.is_success:
                fallback = (
                    "移除未能完成，工程内容未改变。请查看日志中的错误详情。"
                    if removed.diagnostics and removed.diagnostics[0].code == "ACTIVE_CONTENT_CHANGE_FAILED"
                    else "无法确认移除结果，请重新打开工程核对来源列表。"
                )
                QMessageBox.warning(self, "移除失败", project_failure(removed, fallback))

    def _refresh_removed_source(self, identity, source_id, *, view_token=None):
        context = self._ctx
        installed = False
        try:
            if context.active_version_identity == identity:
                installed = context.install_working_sources(identity, removals=(source_id,), view_token=view_token)
        except (RuntimeError, ValueError):
            logging.getLogger(__name__).exception("Could not install the workbench after removing a source")
        finally:
            if view_token is not None:
                context.finish_project_open(view_token)
        if context.active_version_identity != identity or (installed and not context.project_view_failed):
            return
        context.project_view_failed = True
        message = "来源已从工作副本移除，工作台还未更新。"
        show = getattr(self.window(), "show_message", None)
        if show is not None:
            show(
                message,
                error=True,
                retry=lambda: self._refresh_removed_source(identity, source_id),
                retry_label="重试刷新工作台",
            )
        else:
            QMessageBox.warning(self, "工作台未更新", message)
