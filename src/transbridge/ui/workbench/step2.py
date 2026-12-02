# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
步骤2：解析结果预览。
显示解析进度、状态筛选和词条预览表格。
支持多选标签筛选、文本搜索、行内编辑、三态标记（★/?/✓）。
"""

from PyQt6.QtCore import QModelIndex, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.io.identity import EntryKey
from transbridge.application.workbench_labels import WorkbenchLabels
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.project_labels import entry_label_key
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.workbench.dialogue_reading_order import DialogueReadingOrderCoordinator
from transbridge.ui.workbench.entry_action_scope import resolve_entry_action_scope
from transbridge.ui.workbench.entry_menu import build_entry_menu
from transbridge.ui.workbench.entry_refresh import EntryRefresh
from transbridge.ui.workbench.filters_presenter import (
    FiltersPresenter,
    FilterState,
    entry_category,
)
from transbridge.ui.workbench.filters_view import FiltersView
from transbridge.ui.workbench.inline_edit import InlineEditController
from transbridge.ui.workbench.labels_view import (
    PRESET_COLORS,
    LabelManagerDialog,
)
from transbridge.ui.workbench.progress_view import ProgressView
from transbridge.ui.workbench.project_paging import WorkbenchProjectPaging
from transbridge.ui.workbench.row_selection import WorkbenchRowSelection
from transbridge.ui.workbench.selection_actions_bar import SelectionActionsBar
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
    WorkflowActionsView,
)
from transbridge.ui.workbench.workflow_mixin import WorkflowPresentationMixin
from transbridge.ui.workbench.workflow_presenter import (
    StatisticsSummary,
    WorkbenchWorkflowPresenter,
)

# Compatibility alias used by older internal consumers. New code imports the
# public ``entry_category`` function from filters_presenter.
_entry_category = entry_category


# ────────────────────────────── 步骤2 主 Widget ──────────────────────────────

# 表格列常量由 translation_table 统一定义。
_COL_CHECK = _COL_MARK  # 向后兼容别名

# 标签预设颜色
_PRESET_COLORS = PRESET_COLORS
_LabelManagerDialog = LabelManagerDialog


class Step2PreviewWidget(WorkflowPresentationMixin, QWidget):
    intent_requested = pyqtSignal(str)
    entry_edit_requested = pyqtSignal(object)
    summary_changed = pyqtSignal(object)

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
        self._labels_presenter = WorkbenchLabels(self._commit_labels)
        self._entries: list[TranslationEntry] = []  # 全部词条
        self._category_filters: set[str] = set()  # 多选分类标签
        self._stage_filters: set[int] = set()  # 多选翻译状态标签（0=未翻译,1=有疑问,2=已翻译）
        self._label_library: dict[str, dict] = {}  # label_id → {name, color}
        self._entry_labels: dict[str, set[str]] = {}  # entry_id → set[label_id]
        self._labeled_count = 0
        self._label_filters: set[str] = set()  # 标签筛选
        self._focus_labeled: bool = False  # 只看有标签条目
        self._filtered_total = 0
        self._render_generation = 0
        self._render_entries: tuple[TranslationEntry, ...] = ()
        self._pending_locate_entry_id: str | None = None
        self._filter_scope: tuple[object, ...] | None = None
        self._filters_presenter = FiltersPresenter()
        self._workflow_presenter = WorkbenchWorkflowPresenter()
        self._summary = StatisticsSummary(0, 0, 0, 0)
        self._tag_buttons: dict[str | int | None, QPushButton] = {}  # 标签按钮
        self._workflow_actions = workflow_actions or WorkflowActionsView(self)
        self._init_ui(show_workflow_actions=workflow_actions is None)
        self._dialogue_reading_order = DialogueReadingOrderCoordinator(self)
        ctx.project_changed.connect(self._dialogue_reading_order.invalidate_context)
        ctx.variant_changed.connect(self._dialogue_reading_order.invalidate_context)
        self._terminology_preview = TerminologyPreviewCoordinator(
            self,
            identity=lambda: preview_identity(ctx, self._filter_scope),
            alignment_identity=lambda: preview_identity(ctx, None),
        )
        self._terminology_preview.changed.connect(
            lambda: (
                self._paging.refresh_terminology_projection()
                if self._paging.collection is not None
                else self._populate_table()
            )
        )
        ctx.project_changed.connect(self._terminology_preview.invalidate_context)
        ctx.variant_changed.connect(self._terminology_preview.invalidate_context)
        self._entry_refresh = EntryRefresh(self)
        self._paging = WorkbenchProjectPaging(self)
        self._row_selection = WorkbenchRowSelection(self)
        ctx.filter_changed.connect(self.apply_filter_state)
        self.apply_filter_state(ctx.filter_state)
        ctx.collection_changed.connect(self.refresh)
        ctx.collection_list_changed.connect(self._update_workflow_actions)
        if getattr(ctx, "uses_authoritative_projection", False):
            ctx.label_data_changed.connect(self._reload_projected_labels)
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

        self._project_read_error = QLabel(self)
        self._project_read_error.setTextFormat(Qt.TextFormat.PlainText)
        self._project_read_error.setWordWrap(True)
        self._project_read_error.hide()
        outer.addWidget(self._project_read_error)
        self._terminology_status = QLabel(self)
        self._terminology_status.setWordWrap(True)
        self._terminology_status.hide()
        outer.addWidget(self._terminology_status)

        # 可点击的紧凑摘要；它只改变 FilterState，不直接操作数据。
        self._summary_view = StatisticsSummaryView(self)
        self._summary_view.filter_requested.connect(self._on_summary_filter_requested)
        self._summary_view.summary_changed.connect(self.summary_changed)

        self._filters_view = FiltersView(
            on_changed=self._on_filters_changed,
            on_manage_labels=self._on_manage_labels,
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
        self._table_presenter = TablePresenter(self._table)
        self._table.doubleClicked.connect(self._on_double_clicked)
        self._table.entry_edit_requested.connect(lambda key: self._paging.open_entry(key))
        self._table.translation_edit_requested.connect(self._on_translation_edit_requested)
        self._table.selectionModel().selectionChanged.connect(self._on_table_selection_changed)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_context_menu)

        self._workflow_actions.intent_requested.connect(self.intent_requested.emit)
        self._selection_bar = SelectionActionsBar(self)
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
        else:
            outer.addWidget(self._workflow_actions.status_view)
        outer.addWidget(self._selection_bar)
        table_layout.addWidget(self._progress)
        table_layout.addWidget(self._table, stretch=1)
        outer.addWidget(self._table_surface, stretch=1)
        self._inline_edits = InlineEditController(
            self._ctx, self._table, refresh_entry=self._refresh_changed_entry, parent=self
        )
        outer.addWidget(self._inline_edits.view)

        # 底部计数与编辑快捷键提示。模型包含全部条目，视图只绘制可见行。
        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(2, 0, 2, 0)
        footer_row.setSpacing(12)
        self._count_lbl = QLabel("已选 0 条 / 共 0 条")
        count_font = self._count_lbl.font()
        count_font.setPointSize(9)
        self._count_lbl.setFont(count_font)
        self._count_lbl.setAccessibleName("Workbench 词条计数")
        footer_row.addWidget(self._count_lbl)
        footer_row.addStretch(1)
        self._shortcut_hint = QLabel("双击编辑 · F2 行内编辑 · Ctrl+S 保存")
        self._shortcut_hint.setProperty("tbSecondary", True)
        self._shortcut_hint.setFont(count_font)
        self._shortcut_hint.setAccessibleName("工作台编辑快捷键提示")
        footer_row.addWidget(self._shortcut_hint)
        outer.addLayout(footer_row)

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
        if self._paging.collection is not None:
            return list(self._paging.marked_entries())
        result = []
        id_to_entry = {entry_label_key(e): e for e in self._entries if e.id}
        for entry_id in self._entry_labels:
            if entry_id in id_to_entry and self._entry_labels[entry_id]:
                result.append(id_to_entry[entry_id])
        return result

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
        return self._render_entries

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

    def refresh(self, collection: TranslationEntryCollection | None):
        filter_scope = self._current_filter_scope(collection)
        content_changed = filter_scope != self._filter_scope
        self._filter_scope = filter_scope
        if self._paging.refresh(collection):
            if content_changed and self._paging.statistics is None:
                self._build_label_tags()
            return
        if not content_changed and self._entry_refresh.try_refresh(collection):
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
            self._entry_labels.clear()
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
            self._render_entries = ()
            self._terminology_preview.set_entries(())
            self._terminology_status.hide()
            self._table.set_terminology_projection({}, profile_label=self._terminology_preview.profile_label)
            self._table.set_labels_column_visible(False)
            session = self._table_presenter.render((), {}, {})
            self._render_generation = session.generation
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

        existing_ids = {entry_label_key(e) for e in collection if e.id}
        self._entry_labels = {eid: ls for eid, ls in self._entry_labels.items() if eid in existing_ids}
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

    def _on_manage_labels(self):
        dlg = _LabelManagerDialog(self._label_library, self, theme_view=self._theme_view)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_library = dlg.get_label_library()
            removed = set(self._label_library) - set(new_library)
            new_entry_labels = {key: set(value) for key, value in self._entry_labels.items()}
            for labels in new_entry_labels.values():
                labels.difference_update(removed)
            if not self._commit_labels(new_entry_labels, new_library):
                return
            self._entry_labels = new_entry_labels
            self._label_library = new_library
            self._build_label_tags()
            self._populate_table()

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
            self._label_library,
            self._entry_labels,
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
            self._summary_view.set_stage_filter(frozenset(self._stage_filters))
            self._paging.request_query()
            return
        statistics = self._ctx.workbench_statistics(self._entries)
        self._build_category_tags(statistics)
        self._build_stage_tags(statistics)
        self._build_label_tags(statistics)
        self._populate_table()

    # ── 表格填充 ──────────────────────────────────────────────────────────────

    def _populate_table(self):
        if getattr(self._ctx, "project_installing", False):
            return
        self._terminology_status.setText(self._terminology_preview.message)
        self._terminology_status.setVisible(bool(self._terminology_preview.message))
        self._filters_view.refresh_active_summary()
        self._filters_presenter.update(self._filters_view.state())
        self._ctx.filter_state = self._filters_presenter.state.to_mapping()
        projection = getattr(self._ctx, "project_projection", None)
        snapshot = projection.snapshot() if projection is not None else None
        self._table.set_terminology_projection(
            self._terminology_projection,
            profile_label=self._terminology_preview.profile_label,
            pending=self._terminology_preview.pending,
            error=self._terminology_preview.error,
        )
        revision = getattr(snapshot, "revision", None)
        if self._paging.collection is not None:
            total, rows, scope = self._paging.table_range()
            self._filtered_total = total
            session = self._table_presenter.render_logical(
                total, rows, self._entry_labels, self._label_library, projection_revision=revision, content_scope=scope
            )
            self._render_entries = session.entries
        else:
            self._render_entries = tuple(self._filters_presenter.apply(self._entries, self._entry_labels))
            self._filtered_total = len(self._render_entries)
            session = self._table_presenter.render(
                self._render_entries,
                self._entry_labels,
                self._label_library,
                projection_revision=revision,
                content_scope=self._filter_scope,
            )
        self._render_generation = session.generation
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
        return (
            {key: set(value) for key, value in self._entry_labels.items()},
            {key: dict(value) for key, value in self._label_library.items()},
        )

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
            return tuple(entry.identity for entry in self._paging.selection_entries())
        return self._entry_refresh.navigation_keys()

    def return_from_editor(self, key) -> None:
        self._entry_refresh.return_to_preview(key)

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
        entries = self._paging.selection_entries()
        reset = TranslationResetAction(self._ctx, entry, entries=entries, selected_ids=selected_ids, parent=self)
        scope = resolve_entry_action_scope(entry, entries, selected_ids)
        targets = {entry_label_key(selected): selected.identity for selected in scope if selected.id}
        target_entry_ids = tuple(targets)
        origin = self._current_filter_scope(self._ctx.collection)
        labels = self._paging.selection_labels()
        common_labels = set(labels.get(target_entry_ids[0], ()))
        for entry_id in target_entry_ids[1:]:
            common_labels.intersection_update(labels.get(entry_id, ()))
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
            label_library=self._label_library,
            assigned_labels=common_labels,
            label_error=self._paging.label_target_error(targets),
            on_label_toggle=lambda lid, checked: self._on_label_toggle(targets, lid, checked, origin),
            on_manage_labels=self._on_manage_labels,
            on_create_label=lambda: self._on_quick_create_label(targets, origin),
            on_stage_change=lambda stage: self._on_stage_change(
                entry, stage, selected_ids=selected_ids, preferred_row=row
            ),
            parent=self,
            on_cancel_translation=cancel_translation,
            cancel_translation_enabled=reset.enabled and not self._table.terminology_profile_active,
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
            if not selected_entries:
                return
            targets = {entry_label_key(selected): selected.identity for selected in selected_entries}
            origin = self._current_filter_scope(self._ctx.collection)
            labels = self._paging.selection_labels()
            target_ids = tuple(targets)
            common_labels = set(labels.get(target_ids[0], ()))
            for entry_id in target_ids[1:]:
                common_labels.intersection_update(labels.get(entry_id, ()))
            label_error = self._paging.label_target_error(targets)
            menu = QMenu(self)
            if label_error:
                menu.addAction(label_error).setEnabled(False)
            elif not self._label_library:
                menu.addAction("暂无标签，请先创建").setEnabled(False)
            else:
                for label_id, info in self._label_library.items():
                    action = menu.addAction(f"● {info['name']}")
                    action.setCheckable(True)
                    action.setChecked(label_id in common_labels)
                    action.toggled.connect(
                        lambda checked, value=label_id: self._on_label_toggle(targets, value, checked, origin)
                    )
            menu.addSeparator()
            menu.addAction("管理标签…", self._on_manage_labels)
            menu.addAction("+ 新建标签…", lambda: self._on_quick_create_label(targets, origin)).setEnabled(
                not label_error
            )
            try:
                menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
            finally:
                menu.deleteLater()

        if self._paging.when_ready(show):
            show()

    def _on_label_toggle(self, targets, lid: str, checked: bool, origin):
        if self._current_filter_scope(self._ctx.collection) != origin:
            return
        entry_labels = self._labels_presenter.toggle_many(
            self._paging.selection_labels(),
            self._label_library,
            targets,
            lid,
            checked,
        )
        if entry_labels is None:
            return
        self._entry_labels = entry_labels
        self._build_label_tags()
        self._populate_table()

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
            entries=self._paging.selection_entries(),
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

    def _on_quick_create_label(self, targets, origin):
        from PyQt6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, "新建标签", "标签名称：")
        if not ok or not name.strip() or self._current_filter_scope(self._ctx.collection) != origin:
            return
        result = self._labels_presenter.create_many(
            self._paging.selection_labels(),
            self._label_library,
            targets,
            name.strip(),
            tuple(_PRESET_COLORS),
        )
        if result is None:
            return
        entry_labels, library = result
        self._label_library = library
        self._entry_labels = entry_labels
        self._build_label_tags()
        self._populate_table()

    def _commit_labels(
        self,
        entry_labels: dict[str, set[str]],
        label_library: dict[str, dict],
        exact_changes=None,
    ) -> bool:
        if self._ctx.project_commands is None or self._ctx.runtime_context is None:
            QMessageBox.warning(self, "标签未修改", "请先打开工程，再修改标签。")
            return False
        result = self._ctx.replace_projected_labels(entry_labels, label_library, exact_changes=exact_changes)
        return result.is_success

    def _reload_projected_labels(self) -> None:
        self._label_library = self._ctx.label_library
        self._entry_labels = self._ctx.entry_labels
        if getattr(self._ctx, "project_installing", False):
            return
        if hasattr(self, "_filters_view"):
            self._build_label_tags()
        if hasattr(self, "_table"):
            self._populate_table()

    def _update_count_label(self):
        filtered = self._filtered_total
        total = len(self._entries) if self._paging.collection is None else len(self._paging.collection)
        label_text = f"有标签 {self._labeled_count} 条"
        if self._paging.collection is not None and self._paging.statistics is None:
            label_text = "标签统计中"
        if filtered == total:
            self._count_lbl.setText(f"{label_text} | 共 {total} 条")
        else:
            self._count_lbl.setText(f"{label_text} | 筛选结果 {filtered} 条（共 {total} 条）")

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
        self._filters_view.search_timer.stop()
        self._paging.close()
        self._row_selection.close()
        self._render_entries = ()
        self._table_presenter.invalidate()
        self._terminology_preview.close()
        self._dialogue_reading_order.close()
        self._table.close_rendering()
        super().closeEvent(event)
