# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
步骤2：解析结果预览。
显示解析进度、状态筛选和词条预览表格。
支持多选标签筛选、文本搜索、行内编辑、三态标记（★/?/✓）。
"""

from PyQt6.QtCore import QModelIndex, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QMenu,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.io.identity import EntryKey
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.project_labels import entry_label_key
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.workbench.dialogue_reading_order import DialogueReadingOrderCoordinator
from transbridge.ui.workbench.entry_action_scope import resolve_entry_action_scope
from transbridge.ui.workbench.entry_menu import build_entry_menu
from transbridge.ui.workbench.entry_refresh import prepare_entry_refresh
from transbridge.ui.workbench.filters_presenter import (
    FiltersPresenter,
    FilterState,
    entry_category,
)
from transbridge.ui.workbench.filters_view import FiltersView
from transbridge.ui.workbench.inline_edit import InlineEditController
from transbridge.ui.workbench.preview_labels import PreviewLabels
from transbridge.ui.workbench.progress_view import ProgressView
from transbridge.ui.workbench.project_paging import WorkbenchProjectPaging
from transbridge.ui.workbench.row_selection import WorkbenchRowSelection
from transbridge.ui.workbench.selection_actions_bar import SelectionActionsBar, WorkbenchSelectionFooter
from transbridge.ui.workbench.table_presenter import TablePresenter
from transbridge.ui.workbench.terminology_preview import TerminologyPreviewCoordinator, preview_identity
from transbridge.ui.workbench.translation_reset import TranslationResetAction
from transbridge.ui.workbench.translation_stage_action import TranslationStageAction
from transbridge.ui.workbench.translation_table import (
    COL_MARK as _COL_MARK,
    COL_TRANSLATION as _COL_TRANS,
    TranslationTable,
)
from transbridge.ui.workbench.workflow_actions_view import (
    StatisticsSummaryView,
    WorkflowActionBinding,
    WorkflowActionsView,
)
from transbridge.ui.workbench.workflow_presenter import (
    StatisticsSummary,
)

# Compatibility alias used by older internal consumers. New code imports the
# public ``entry_category`` function from filters_presenter.
_entry_category = entry_category


# ────────────────────────────── 步骤2 主 Widget ──────────────────────────────

# 表格列常量由 translation_table 统一定义。
_COL_CHECK = _COL_MARK  # 向后兼容别名


class Step2PreviewWidget(QWidget):
    intent_requested = pyqtSignal(str)
    entry_edit_requested = pyqtSignal(object)
    summary_changed = pyqtSignal(object)
    dictionary_lookup_requested = pyqtSignal(str)

    def __init__(
        self,
        ctx,
        parent=None,
        *,
        theme_view: ThemeView | None = None,
        workflow_actions: WorkflowActionsView | None = None,
    ):
        super().__init__(parent)
        self._ctx = ctx
        self._theme_view = theme_view
        self._entries: list[TranslationEntry] = []  # 全部词条
        self._category_filters: set[str] = set()  # 多选分类标签
        self._stage_filters: set[int] = set()  # 多选翻译状态标签（0=未翻译,1=有疑问,2=已翻译）
        self._labeled_count = 0
        self._label_filters: set[str] = set()  # 标签筛选
        self._focus_labeled: bool = False  # 只看有标签条目
        self._filtered_total = 0
        self._pending_locate_entry_id: str | None = None
        self._filter_scope: tuple[object, ...] | None = None
        self._filters_presenter = FiltersPresenter()
        self._summary = StatisticsSummary(0, 0, 0, 0)
        self._tag_buttons: dict[str | int | None, QPushButton] = {}  # 标签按钮
        self._workflow_actions = workflow_actions or WorkflowActionsView(self)
        self._init_ui(show_workflow_actions=workflow_actions is None)
        self._dialogue_reading_order = DialogueReadingOrderCoordinator(self, table=self._table, context=ctx)
        self._context_connections = [
            ctx.project_changed.connect(self._dialogue_reading_order.invalidate_context),
            ctx.variant_changed.connect(self._dialogue_reading_order.invalidate_context),
        ]
        self._terminology_preview = TerminologyPreviewCoordinator(
            self,
            identity=lambda: preview_identity(ctx, self._filter_scope),
            alignment_identity=lambda: preview_identity(ctx, None),
        )
        self._terminology_preview.changed.connect(
            lambda: (
                self._refresh_terminology_projection()
                if self._paging.collection is not None
                else self._populate_table()
            )
        )
        self._context_connections.extend((
            ctx.project_changed.connect(self._terminology_preview.invalidate_context),
            ctx.variant_changed.connect(self._terminology_preview.invalidate_context),
        ))
        self._paging = WorkbenchProjectPaging(
            self,
            table=self._table,
            filter_state=self._filters_view.state,
            terminology_active=lambda: self._terminology_preview.profile_label is not None,
        )
        self._labels = PreviewLabels(
            ctx,
            self._paging,
            current_scope=lambda: self._current_filter_scope(ctx.collection),
            theme_view=theme_view,
            parent=self,
        )
        self._labels.changed.connect(self._labels_changed)
        self._paging.page_ready.connect(self.apply_project_page)
        self._paging.statistics_ready.connect(self.apply_project_statistics)
        self._paging.entry_edit_requested.connect(self.entry_edit_requested)
        self._paging.scope_selection_changed.connect(self._update_workflow_actions)
        self._paging.terminology_window_changed.connect(self._apply_terminology_window)
        self._paging.error_changed.connect(self._footer.set_error)
        self._context_connections.append(ctx.dirty_changed.connect(self._paging.source_changed))
        self._row_selection = WorkbenchRowSelection(
            ctx,
            self._table,
            self._paging,
            is_current=lambda collection: self._filter_scope == self._current_filter_scope(collection),
        )
        self.destroyed.connect(self._row_selection.close)
        self._context_connections.append(ctx.filter_changed.connect(self.apply_filter_state))
        self.apply_filter_state(ctx.filter_state)
        self._context_connections.extend((
            ctx.collection_changed.connect(self.refresh),
            ctx.collection_list_changed.connect(self._update_workflow_actions),
        ))
        if getattr(ctx, "uses_authoritative_projection", False):
            self._context_connections.append(ctx.label_data_changed.connect(self._reload_projected_labels))
            self._reload_projected_labels()
        self._update_workflow_actions()

    # ── 初始化 UI ────────────────────────────────────────────────────────────

    def _init_ui(self, *, show_workflow_actions: bool):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        # 进度条（贴合表格顶边，不额外占据上方工具栏高度）
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setFixedHeight(3)
        self._progress.setTextVisible(False)
        self._progress.setProperty("tbTableProgress", True)
        progress_policy = self._progress.sizePolicy()
        progress_policy.setRetainSizeWhenHidden(True)
        self._progress.setSizePolicy(progress_policy)
        ComponentStyle.apply_static(self._progress, ComponentKind.PROGRESS)
        self._progress.hide()

        # 可点击的紧凑摘要；它只改变 FilterState，不直接操作数据。
        self._summary_view = StatisticsSummaryView(self, theme_view=self._theme_view)
        self._summary_view.filter_requested.connect(self._on_summary_filter_requested)
        self._summary_view.summary_changed.connect(self.summary_changed)

        self._filters_view = FiltersView(
            on_changed=self._on_filters_changed,
            on_manage_labels=lambda: self._labels.manage(),
            leading_widget=self._summary_view,
            parent=self,
            theme_view=self._theme_view,
        )
        outer.addWidget(self._filters_view)
        # Compatibility aliases while external consumers migrate to the public
        # filter/selection ports.
        self._category_filters = self._filters_view.category_filters
        self._stage_filters = self._filters_view.stage_filters
        self._label_filters = self._filters_view.label_filters
        self._search_key = self._filters_view.search_key
        self._search_orig = self._filters_view.search_original
        self._search_trans = self._filters_view.search_translation
        self._focus_btn = self._filters_view.focus_button
        self._tags_widget = self._filters_view.category_widget
        self._stage_tags_widget = self._filters_view.stage_widget
        self._mark_tags_widget = self._filters_view.label_widget
        self._search_widget = self._filters_view.search_widget

        # 词条表格（标记列 + 行背景色）
        self._table = TranslationTable(
            on_progress=self._on_render_progress,
            on_batch=self._update_count_label,
            parent=self,
            theme_view=self._theme_view,
        )
        self._table.setToolTip("双击编辑 · F2 行内编辑 · Ctrl+S 保存")
        self._table_presenter = TablePresenter(self._table)
        self._table.doubleClicked.connect(self._on_double_clicked)
        self._table.entry_edit_requested.connect(lambda key: self._paging.open_entry(key))
        self._table.translation_edit_requested.connect(self._on_translation_edit_requested)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_context_menu)

        self._workflow_actions.intent_requested.connect(self.intent_requested.emit)
        self._selection_bar = SelectionActionsBar(self)
        self._workflow_binding = WorkflowActionBinding(
            self._ctx, self._workflow_actions, self._selection_bar, self._table
        )
        self._table.selectionModel().selectionChanged.connect(self._update_workflow_actions)
        self._selection_bar.ai_requested.connect(lambda: self.intent_requested.emit(IntentId.TRANSLATION_AI.value))
        self._selection_bar.stage_requested.connect(self._on_bulk_stage_change)
        self._selection_bar.label_menu_requested.connect(self._on_bulk_label_menu)
        self._selection_bar.clear_selection_requested.connect(self._table.clearSelection)

        self._table_surface = QFrame(self)
        self._table_surface.setObjectName("tbTableSurface")
        table_layout = QVBoxLayout(self._table_surface)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(0)
        if show_workflow_actions:
            outer.addWidget(self._workflow_actions)
        table_layout.addWidget(self._progress)
        table_layout.addWidget(self._table, stretch=1)
        outer.addWidget(self._table_surface, stretch=1)
        self._inline_edits = InlineEditController(
            self._ctx, self._table, refresh_entry=self._refresh_changed_entry, parent=self
        )
        outer.addWidget(self._inline_edits.view)

        # 底部计数与编辑快捷键提示。模型包含全部条目，视图只绘制可见行。
        status = None if show_workflow_actions else self._workflow_actions.status_view
        self._footer = WorkbenchSelectionFooter(self._selection_bar, status, self)
        self._count_lbl = self._footer.count_label
        outer.addWidget(self._footer)

        # 操作进度区域（解析/上传/下载/写回共用）
        self._progress_view = ProgressView(self)
        outer.addWidget(self._progress_view)
        # Compatibility aliases for existing shell/card integrations.
        self._op_progress = self._progress_view.bar
        self._op_progress_lbl = self._progress_view.label

    # ── 操作进度接口 ──────────────────────────────────────────────────────────

    def show_progress(self, total: int, msg: str = ""):
        self._progress_view.show_progress(total, msg)

    def update_progress(self, current: int, total: int, msg: str):
        self._progress_view.update_progress(current, total, msg)

    def hide_progress(self):
        self._progress_view.hide_progress()

    # ── 公共接口 ──────────────────────────────────────────────────────────────

    def confirm_inline_edit_close(self) -> bool:
        return self._inline_edits.confirm_close()

    def get_selected_entries(self) -> list[TranslationEntry]:
        """返回所有有标签的条目，供 AI 翻译浮窗使用。"""
        return self._labels.marked_entries(self._entries)

    def selected_entry_ids(self) -> tuple[str, ...]:
        """Return stable IDs for the compatibility 'marked entries' selection."""
        scope = self._paging.selected_entry_ids()
        return (
            tuple(entry_label_key(entry) for entry in self.get_selected_entries() if entry.id)
            if scope is None
            else scope
        )

    def selected_row_entry_ids(self) -> tuple[str, ...]:
        """Return actual table-row selection without changing legacy marked-entry scope."""
        return self._paging.selected_row_entry_ids()

    def selected_row_entry_keys(self) -> tuple[EntryKey, ...]:
        """Snapshot the full identities of the rows selected for a translation task."""
        if not self._row_selection.is_complete():
            raise RuntimeError("请等待工作台完整选区准备完成。")
        return tuple(entry.identity for entry in self._row_selection.entries())

    def filtered_entries(self) -> tuple[TranslationEntry, ...]:
        """Return the full filtered projection, including offscreen rows."""
        if self._paging.collection is not None:
            return self._paging.filtered_entries()
        return self._table_presenter.session.entries

    def when_filtered_entries_ready(self, callback) -> bool:
        """Return readiness, or schedule the callback for this precise filter scope."""
        return self._paging.when_ready(callback)

    def get_filtered_count(self) -> int:
        """返回当前筛选后显示的条数。"""
        return self._filtered_total

    # ── 进度 / 刷新 ───────────────────────────────────────────────────────────

    def _current_filter_scope(self, collection: TranslationEntryCollection | None) -> tuple[object, ...]:
        """Identify the content whose local filters are currently describing."""

        slot = self._ctx.active_slot
        collection_fallback = id(collection) if slot is None and collection is not None else None
        return (
            self._ctx.active_version_identity,
            self._ctx.active_key,
            id(slot) if slot is not None else collection_fallback,
        )

    def set_parsing(self, parsing: bool):
        self._progress.setVisible(parsing)
        if parsing:
            self._progress.setRange(0, 0)
        else:
            self._progress.setRange(0, 100)
            self._progress.setValue(100)

    def apply_project_page(self, collection, entries, labels, total) -> None:
        if collection is not self._paging.collection:
            return
        self._entries = list(entries)
        self._labels.load_page(labels)
        self._filters_view.set_content_visible(True)
        self._terminology_preview.set_entries(self._entries, viewport_only=True)
        self._populate_table()
        if collection is self._paging.collection:
            self._filtered_total = total
            self._update_count_label()
            self._update_workflow_actions()

    def apply_project_statistics(self, collection, statistics) -> None:
        if collection is not self._paging.collection:
            return
        self._summary = statistics.summary
        self._summary_view.set_summary(self._summary)
        self._build_category_tags(statistics)
        self._build_stage_tags(statistics)
        self._build_label_tags(statistics)
        self._update_count_label()
        self._update_workflow_actions()

    def _try_refresh_entries(self, collection) -> bool:
        if collection is None or self._terminology_preview.profile_label is not None:
            return False
        state = self._filters_view.state()
        patch = prepare_entry_refresh(
            self._entries,
            collection,
            rendered=self._table_presenter.session.entries,
            entry_labels=self._labels.assignments,
            filter_state=state,
            previous_filter_state=self._filters_presenter.state,
        )
        if patch is None or not self._table.accepts_entry_patch(patch, self._labels.assignments):
            return False
        self._filters_presenter.update(state)
        projection = getattr(self._ctx, "project_projection", None)
        revision = getattr(projection.snapshot(), "revision", None) if projection is not None else None
        session = self._table_presenter.replace_entries(patch.filtered, projection_revision=revision)
        self._table.replace_session(session)
        self._entries = patch.entries
        if patch.changes:
            self._summary = StatisticsSummary.from_entries(patch.entries)
            self._summary_view.set_summary(self._summary)
            if any(before.stage != after.stage for before, after in patch.changes):
                self._build_stage_tags()
            for _, entry in patch.changes:
                if self._table.row_for_identity(entry.identity) >= 0:
                    self._table.update_rendered_entry(entry)
            self._update_workflow_actions()
        return True

    def refresh(self, collection: TranslationEntryCollection | None):
        if self._paging.closed:
            return
        filter_scope = self._current_filter_scope(collection)
        content_changed = filter_scope != self._filter_scope
        self._filter_scope = filter_scope
        if self._paging.refresh(collection):
            if content_changed and self._paging.statistics is None:
                self._build_label_tags()
            return
        if not content_changed and self._try_refresh_entries(collection):
            self._terminology_preview.set_entries(self._entries)
            return
        self._progress.setRange(0, 100)
        if collection is None:
            self._summary = StatisticsSummary(0, 0, 0, 0)
            self._summary_view.set_summary(self._summary)
            self._entries = []
            self._dialogue_reading_order.set_entries(())
            self._category_filters.clear()
            self._stage_filters.clear()
            self._summary_view.set_stage_filter(frozenset())
            self._labels.load_page({})
            self._labeled_count = 0
            self._label_filters.clear()
            self._focus_labeled = False
            self._filters_view.focus_labeled = False
            self._ctx.filter_state = self.get_filter_state()
            self._filters_view.sync_focus_style()
            self._focus_btn.setEnabled(False)
            self._tags_widget.hide()
            self._stage_tags_widget.hide()
            self._mark_tags_widget.hide()
            self._filters_view.set_content_visible(False)
            self._filtered_total = 0
            self._terminology_preview.set_entries(())
            self._footer.set_terminology("")
            self._table.set_terminology_projection({}, profile_label=self._terminology_preview.profile_label)
            self._table.set_labels_column_visible(False)
            self._table_presenter.render((), {}, {})
            self._update_count_label()
            self._update_workflow_actions()
            return

        self._progress.setValue(100)
        self._entries = list(collection)
        self._dialogue_reading_order.set_entries(self._entries)
        self._terminology_preview.set_entries(self._entries)
        statistics = self._ctx.workbench_statistics(collection)
        self._summary = statistics.summary
        self._summary_view.set_summary(self._summary)
        if content_changed:
            self._category_filters.clear()
            self._stage_filters.clear()

        self._labels.retain_entries(collection)
        if content_changed:
            self._label_filters.clear()

        self._build_category_tags(statistics)
        self._build_stage_tags(statistics)
        self._build_label_tags(statistics)
        self._filters_view.set_content_visible(True)
        self._populate_table()

    # ── 表格填充 ──────────────────────────────────────────────────────────────

    # ── 标签样式 ────────────────────────────────────────────────────────────

    # ── 分类筛选标签 ────────────────────────────────────────────────────────

    def _build_category_tags(self, stats=None):
        if stats is None:
            stats = self._paging.statistics
        self._filters_view.build_categories(self._entries, counts=None if stats is None else stats.categories)

    def _on_category_tag_clicked(self, category: str | None):
        self._filters_view.toggle_category(category)

    # ── 翻译状态标签 ────────────────────────────────────────────────────────

    # STAGE_LABELS 从 translation_entry 导入，不再本地定义

    def _build_stage_tags(self, stats=None):
        if stats is None:
            stats = self._paging.statistics
        self._filters_view.build_stages(self._entries, counts=None if stats is None else stats.stages)
        self._summary_view.set_stage_filter(frozenset(self._stage_filters))

    def _on_stage_tag_clicked(self, stage: int | None):
        self._filters_view.toggle_stage(stage)

    # ── 标签筛选与管理 ─────────────────────────────────────────────────────

    def _build_label_tags(self, stats=None):
        if stats is None:
            if self._paging.collection is not None:
                stats = self._paging.statistics
                if stats is None:
                    self._labeled_count = self._filters_view.build_labels((), {}, {}, counts={}, labeled_count=0)
                    return
            else:
                stats = self._ctx.workbench_statistics(self._entries)
        self._labeled_count = self._filters_view.build_labels(
            self._entries,
            self._labels.library,
            self._labels.assignments,
            counts=stats.labels,
            labeled_count=stats.labeled,
        )
        self._focus_labeled = self._filters_view.focus_labeled
        self._table.set_labels_column_visible(self._labeled_count > 0)

    def _on_label_tag_clicked(self, lid: str | None):
        self._filters_view.toggle_label(lid)

    def _on_focus_toggle(self):
        self._filters_view.toggle_focus()

    def _on_filters_changed(self) -> None:
        self._focus_labeled = self._filters_view.focus_labeled
        self._ctx.filter_state = self.get_filter_state()
        if self._paging.collection is not None:
            self._filters_view.refresh_active_summary()
            self._summary_view.set_stage_filter(frozenset(self._stage_filters))
            self._paging.request_query()
            return
        statistics = self._ctx.workbench_statistics(self._entries)
        self._build_category_tags(statistics)
        self._build_stage_tags(statistics)
        self._build_label_tags(statistics)
        self._populate_table()

    # ── 表格填充 ──────────────────────────────────────────────────────────────

    def _apply_terminology_window(self, entries):
        self._terminology_preview.set_entries(entries, viewport_only=True)
        self._refresh_terminology_projection()

    def _refresh_terminology_projection(self):
        preview = self._terminology_preview
        self._footer.set_terminology(preview.message)
        self._table.set_terminology_projection(
            preview.projection, profile_label=preview.profile_label, pending=preview.pending, error=preview.error
        )
        self._table.viewport().update()

    def _populate_table(self):
        if getattr(self._ctx, "project_installing", False):
            return
        self._refresh_terminology_projection()
        self._filters_view.refresh_active_summary()
        self._filters_presenter.update(self._filters_view.state())
        self._ctx.filter_state = self._filters_presenter.state.to_mapping()
        projection = getattr(self._ctx, "project_projection", None)
        snapshot = projection.snapshot() if projection is not None else None
        revision = getattr(snapshot, "revision", None)
        if self._paging.collection is not None:
            total, rows, scope = self._paging.table_range()
            self._filtered_total = total
            self._table_presenter.render_logical(
                total,
                rows,
                self._labels.assignments,
                self._labels.library,
                projection_revision=revision,
                content_scope=scope,
            )
        else:
            filtered = tuple(self._filters_presenter.apply(self._entries, self._labels.assignments))
            self._filtered_total = len(filtered)
            self._table_presenter.render(
                filtered,
                self._labels.assignments,
                self._labels.library,
                projection_revision=revision,
                content_scope=self._filter_scope,
            )
        if self._pending_locate_entry_id is not None:
            self._table.locate_entry(self._pending_locate_entry_id)
            self._pending_locate_entry_id = None
        self._update_workflow_actions()

    def _on_render_progress(self, current: int, total: int) -> None:
        if total:
            self._progress.setVisible(current < total)
            self._progress.setRange(0, total)
            self._progress.setValue(current)
            return
        self._progress.hide()
        self._progress.setRange(0, 100)
        self._progress.setValue(100)

    def _clear_search(self):
        self._filters_view.clear_search()

    def get_filter_state(self) -> dict:
        """返回当前筛选状态，用于持久化。"""
        return self._filters_view.state().to_mapping()

    def apply_filter_state(self, state: dict) -> None:
        """从持久化状态恢复筛选条件。"""
        state = FilterState.from_mapping(state)
        if state == self._filters_view.state():
            return
        self._filters_view.apply_state(state)
        self._on_filters_changed()

    def collect_labels(self) -> tuple[dict[str, set[str]], dict[str, dict]]:
        """返回 (_entry_labels, _label_library) 副本，供持久化保存。"""
        return self._labels.snapshot()

    # ── 事件处理 ──────────────────────────────────────────────────────────────

    def _on_double_clicked(self, index: QModelIndex):
        """打开词条编辑窗口；未绑定窗口时保留译文行内编辑。"""
        if self._table.activate_entry_editor(index):
            return
        if index.column() == _COL_TRANS:
            self._table.edit(index)

    def set_terminology_profile(self, profile, *, base_snapshot=None, source_profile=None) -> None:
        """Apply one frozen published profile to display without changing entries."""

        if self._terminology_preview.set_profile(profile, base_snapshot, source_profile=source_profile):
            self._populate_table()

    @property
    def terminology_preview(self):
        """Expose the bounded preview coordinator to scheme actions."""
        return self._terminology_preview

    @property
    def _terminology_profile(self):
        return self._terminology_preview.profile

    @property
    def _terminology_projection(self):
        return self._terminology_preview.projection

    def set_editable_entry_keys(self, keys) -> None:
        """Bind popup activation without making Step2 own the editor window."""
        self._table.set_editable_entry_keys(keys)

    def editor_navigation_keys(self):
        """Return all filtered keys in display order, including offscreen rows."""
        if self._paging.collection is not None:
            return tuple(entry.identity for entry in self._paging.selection_entries(self._entries))
        return self._table.navigation_keys()

    def return_from_editor(self, key) -> None:
        if self._paging.collection is not None:
            self._paging.locate(key)
        else:
            self._table.restore_current_entry(key)
        self._table.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_translation_edit_requested(self, entry: TranslationEntry, text: str, row: int):
        self._inline_edits.edit_requested(entry, text, row)

    # ── 右键菜单 ────────────────────────────────────────────────────────

    def _on_context_menu(self, pos):
        row = self._table.rowAt(pos.y())
        if row < 0:
            return
        point = self._table.viewport().mapToGlobal(pos)

        def show():
            menu = self._build_context_menu(row)
            try:
                menu.exec(point)
            finally:
                menu.deleteLater()

        if self._paging.when_ready(show):
            show()

    def _build_context_menu(self, row: int):
        entry = self._table.entry_at_row(row)
        if not isinstance(entry, TranslationEntry) or not entry.id:
            return QMenu(self)
        selected_ids = tuple(selected.identity for selected in self._row_selection.entries())
        entries = self._paging.selection_entries(self._entries)
        reset = TranslationResetAction(self._ctx, entry, entries=entries, selected_ids=selected_ids, parent=self)
        scope = resolve_entry_action_scope(entry, entries, selected_ids)
        stages = {selected.stage for selected in scope}
        current_stage = next(iter(stages)) if len(stages) == 1 else None

        def cancel_translation():
            if reset.run():
                self._summary = StatisticsSummary.from_entries(self._entries)
                self._summary_view.set_summary(self._summary)
                self._build_stage_tags()
                self._populate_table()

        return build_entry_menu(
            current_stage=current_stage,
            **self._labels.menu_options(scope, self._entries),
            on_stage_change=lambda stage: self._on_stage_change(
                entry, stage, selected_ids=selected_ids, preferred_row=row
            ),
            parent=self,
            on_cancel_translation=cancel_translation,
            cancel_translation_enabled=reset.enabled and not self._table.terminology_profile_active,
            on_dictionary_lookup=lambda: self.dictionary_lookup_requested.emit(entry.original),
            dictionary_lookup_enabled=bool(entry.original.strip()),
        )

    def _on_bulk_stage_change(self, stage_val: int) -> None:
        def apply() -> None:
            selected_entries = tuple(e for e in self._row_selection.entries() if e.id)
            if not selected_entries:
                return
            selected_ids = tuple(entry.identity for entry in selected_entries)
            self._on_stage_change(selected_entries[0], stage_val, selected_ids=selected_ids)

        if self._paging.when_ready(apply):
            apply()

    def _on_bulk_label_menu(self, anchor: QWidget) -> None:
        def show() -> None:
            selected_entries = tuple(e for e in self._row_selection.entries() if e.id)
            self._labels.show_bulk_menu(anchor, selected_entries, self._entries)

        if self._paging.when_ready(show):
            show()

    def _on_stage_change(
        self,
        entry: TranslationEntry,
        stage_val: int,
        *,
        selected_ids: tuple[str | EntryKey, ...] = (),
        preferred_row: int = -1,
    ) -> None:
        action = TranslationStageAction(
            self._ctx,
            entry,
            stage_val,
            entries=self._paging.selection_entries(self._entries),
            selected_ids=selected_ids,
            parent=self,
        )
        changes = action.run()
        if not changes:
            return
        if len(changes) == 1:
            change = changes[0]
            self._refresh_changed_entry(
                change.entry,
                preferred_row=self._table.find_entry_row(preferred_row, entry_label_key(change.entry)),
                old_stage=change.previous_stage,
            )
            return
        self._summary = StatisticsSummary.from_entries(self._entries)
        self._summary_view.set_summary(self._summary)
        self._build_stage_tags()
        if self._stage_filters and any(
            (change.previous_stage in self._stage_filters) != (change.entry.stage in self._stage_filters)
            for change in changes
        ):
            self._populate_table()
            return
        for change in changes:
            self._table.update_rendered_entry(change.entry)
        self._update_count_label()
        self._update_workflow_actions()

    def _refresh_changed_entry(
        self,
        entry: TranslationEntry,
        *,
        preferred_row: int,
        old_stage: int,
        translation_filter_may_change: bool = False,
    ) -> None:
        """Refresh counters and one row; re-filter only when membership may change."""

        self._summary = StatisticsSummary.from_entries(self._entries)
        self._summary_view.set_summary(self._summary)
        self._build_stage_tags()
        stage_membership_changed = bool(self._stage_filters) and (
            (old_stage in self._stage_filters) != (entry.stage in self._stage_filters)
        )
        needs_refilter = stage_membership_changed or (
            translation_filter_may_change
            and bool(self._search_trans.text().strip() or self._filters_view.search_all.text().strip())
        )
        if needs_refilter:
            self._populate_table()
            return
        self._table.update_rendered_entry(entry, preferred_row)
        self._update_count_label()
        self._update_workflow_actions()

    def _reload_projected_labels(self) -> None:
        self._labels.load_project()
        if getattr(self._ctx, "project_installing", False):
            return
        self._labels_changed()

    def _labels_changed(self):
        self._build_label_tags()
        self._populate_table()

    def _on_summary_filter_requested(self, key: str) -> None:
        state = self._summary.filter_state(key, self._filters_view.state())
        self.apply_filter_state(state.to_mapping())

    def _update_workflow_actions(self) -> None:
        self._workflow_binding.update(
            has_entries=bool(self._entries),
            visible_entries=self._filtered_total,
            needs_review=self._summary.needs_review,
            selected_count=len(self.selected_row_entry_ids()),
        )

    def _update_count_label(self):
        filtered = self._filtered_total
        total = len(self._entries) if self._paging.collection is None else len(self._paging.collection)
        label_text = f"有标签 {self._labeled_count} 条"
        if self._paging.collection is not None and self._paging.statistics is None:
            label_text = "标签统计中"
        if filtered == total:
            self._count_lbl.set_full_text(f"{label_text} | 共 {total} 条")
        else:
            self._count_lbl.set_full_text(f"{label_text} | 筛选结果 {filtered} 条（共 {total} 条）")

    def locate_entry(self, entry_id: str):
        """在表格中定位到指定条目（清除筛选，滚动到行并选中）。"""
        # 清除所有筛选以便目标行可见
        self._filters_view.apply_state(FilterState())
        self._focus_labeled = False
        self._filters_view.sync_focus_style()
        if self._paging.collection is not None:
            self._summary_view.set_stage_filter(frozenset())
            self._paging.request_query()
            self._paging.locate(entry_id, select=True)
            return

        # 更新标签UI
        statistics = self._ctx.workbench_statistics(self._entries)
        self._build_category_tags(statistics)
        self._build_stage_tags(statistics)
        self._build_label_tags(statistics)

        # 刷新表格
        self._pending_locate_entry_id = entry_id
        self._populate_table()

    def closeEvent(self, event) -> None:
        """Release owned debounce and incremental-render callbacks before hide."""
        for connection in self._context_connections:
            self.disconnect(connection)
        self._context_connections.clear()
        self._filters_view.search_timer.stop()
        self._paging.close()
        self._row_selection.close()
        self._table_presenter.invalidate()
        self._terminology_preview.close()
        self._dialogue_reading_order.close()
        self._table.close_rendering()
        super().closeEvent(event)
