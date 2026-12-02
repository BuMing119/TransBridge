# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Task context browsing and a full-text translation editor."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QContextMenuEvent, QKeySequence, QShortcut, QTextCursor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QTabWidget,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_LABELS,
    STAGE_LOCKED,
    STAGE_QUESTIONABLE,
    STAGE_REVIEWED,
    STAGE_TRANSLATED,
    STAGE_UNTRANSLATED,
)
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState

from .models import DialogueTableModel, TopicTreeModel
from .quest_picker import QuestPicker
from .record_view import RecordFieldsView
from .table_delegate import ContextTableStageDelegate


def _label(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class _LookupTextEdit(QPlainTextEdit):
    lookup_requested = pyqtSignal(str)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 - Qt override
        query = self.textCursor().selectedText().replace("\u2029", "\n").strip()
        if not query:
            super().contextMenuEvent(event)
            return
        menu = self.createStandardContextMenu(event.pos())
        menu.addSeparator()
        action = menu.addAction("查询词典…")
        event.accept()
        chosen = menu.exec(event.globalPos())
        menu.deleteLater()
        if chosen is action:
            self.lookup_requested.emit(query)


class DialogueEditorView(QWidget):
    quest_selected = pyqtSignal(int, int)
    topic_selected = pyqtSignal(int)
    entry_selected = pyqtSignal(int)
    record_entry_selected = pyqtSignal(int)
    browse_mode_changed = pyqtSignal(str)
    draft_changed = pyqtSignal(str)
    dictionary_lookup_requested = pyqtSignal(str)
    apply_requested = pyqtSignal(bool)
    confirm_requested = pyqtSignal()
    stage_apply_requested = pyqtSignal(int, object)
    save_only_requested = pyqtSignal()
    discard_requested = pyqtSignal()
    move_requested = pyqtSignal(int)
    close_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("tbDialogueEditor")
        self.setAccessibleName("词条编辑器")
        self._entry_key = None
        self._entry_stage = STAGE_UNTRANSLATED
        self._is_last_entry = False
        self._original_text = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(8)
        self.source_label = _label("", self)
        self.source_label.setWordWrap(False)
        header.addWidget(self.source_label)
        self.stage_badge = QLabel("", self)
        self.stage_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.stage_badge.setProperty("tbStageBadge", "true")
        self.stage_badge.hide()
        header.addWidget(self.stage_badge)
        header.addStretch(1)
        self.copy_key_button = self._inline_button("复制 Key", self._copy_key, "复制当前词条 Key 到剪贴板")
        self.copy_key_button.setEnabled(False)
        header.addWidget(self.copy_key_button)
        layout.addLayout(header)
        self.context_reason = _label("", self)
        layout.addWidget(self.context_reason)
        self.message = _label("", self)
        self.message.hide()
        layout.addWidget(self.message)
        self.body = QWidget(self)
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        self.context_panel = QWidget(self)
        context_layout = QVBoxLayout(self.context_panel)
        context_layout.setContentsMargins(0, 0, 8, 0)
        context_layout.addWidget(_label("任务记录 · DIAL / SCEN", self))
        self.quest_combo = QuestPicker(self)
        self.quest_combo.setAccessibleName("查找任务、话题或场景")
        self.quest_combo.setMinimumContentsLength(20)
        self.quest_combo.setSizeAdjustPolicy(QuestPicker.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        context_layout.addWidget(self.quest_combo)
        vertical = QSplitter(Qt.Orientation.Vertical, self)
        horizontal = QSplitter(Qt.Orientation.Horizontal, self)
        self.context_splitter = horizontal
        self.vertical_splitter = vertical
        self._context_available = True
        self._context_tab_visible = True
        self._show_context_reason = False
        self._record_available = False
        self._record_row_count = 0
        self._last_browse_index = 1
        self._context_sizes = [270, 850]
        self._vertical_sizes = [420, 260]
        self.tree = QTreeView(self)
        self.tree.setAccessibleName("当前任务的话题与场景记录")
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumWidth(180)
        self.tree_model = TopicTreeModel(self.tree)
        self.tree.setModel(self.tree_model)
        context_layout.addWidget(self.tree, 1)
        horizontal.addWidget(self.context_panel)
        self.table = QTableView(self)
        self.table.setAccessibleName("话题原文与译文")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table_model = DialogueTableModel(self.table)
        self.table.setModel(self.table_model)
        self._table_delegate = ContextTableStageDelegate(self.table)
        self.table.setItemDelegate(self._table_delegate)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        horizontal.addWidget(self.table)
        horizontal.setStretchFactor(1, 1)
        horizontal.setSizes([270, 850])
        self.browse_tabs = QTabWidget(self)
        self.browse_tabs.setAccessibleName("词条浏览方式")
        self.record_page = RecordFieldsView(self.browse_tabs)
        self.record_table = self.record_page.table
        self.record_model = self.record_page.model
        self.record_heading = self.record_page.heading
        self.browse_tabs.addTab(self.record_page, "ESP 记录")
        self.browse_tabs.addTab(horizontal, "话题与对话")
        self.browse_tabs.setTabVisible(0, False)
        self.browse_tabs.setCurrentIndex(1)
        vertical.addWidget(self.browse_tabs)
        self.editor_panel = QWidget(self)
        editor_layout = QVBoxLayout(self.editor_panel)
        editor_layout.setContentsMargins(0, 4, 0, 0)
        editor_layout.setSpacing(6)
        self.entry_label = _label("", self)
        self.entry_label.setProperty("tbSecondary", "true")
        self.entry_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        editor_layout.addWidget(self.entry_label)
        fields = QSplitter(Qt.Orientation.Horizontal, self)
        self.original = _LookupTextEdit(self)
        self.original.setReadOnly(True)
        self.original.setProperty("tbReadOnlyField", "true")
        self.original.setAccessibleName("完整原文（只读）")
        self.original.setPlaceholderText("原文（只读）")
        self.translation = _LookupTextEdit(self)
        self.translation.setAccessibleName("译文草稿")
        self.original_label = _label("原文（只读）", self)
        self.translation_label = _label("译文草稿", self)
        self.copy_original_button = self._inline_button("复制原文", self._copy_original, "复制原文到剪贴板")
        self.use_original_button = self._inline_button(
            "代入原文", self._use_original, "将原文代入到译文框 (Ctrl+Shift+C)"
        )
        self.char_count_label = _label("0 → 0 字", self)
        self.char_count_label.setProperty("tbSecondary", "true")
        self.char_count_label.setWordWrap(False)
        for index, (label, field) in enumerate((
            (self.original_label, self.original),
            (self.translation_label, self.translation),
        )):
            field.lookup_requested.connect(self.dictionary_lookup_requested.emit)
            panel = QWidget(fields)
            field_layout = QVBoxLayout(panel)
            field_layout.setContentsMargins(0, 0, 0, 0)
            field_layout.setSpacing(4)
            label.setBuddy(field)
            header_row = QHBoxLayout()
            header_row.setSpacing(6)
            header_row.addWidget(label)
            header_row.addStretch(1)
            if index == 0:
                header_row.addWidget(self.copy_original_button)
                header_row.addWidget(self.use_original_button)
            else:
                header_row.addWidget(self.char_count_label)
            field_layout.addLayout(header_row)
            field_layout.addWidget(field, 1)
            fields.addWidget(panel)
        fields.setChildrenCollapsible(False)
        fields.setSizes([400, 600])
        editor_layout.addWidget(fields, 1)
        draft_status = QHBoxLayout()
        draft_status.setSpacing(10)
        self.draft_label = _label("", self)
        draft_status.addWidget(self.draft_label, 1)
        self.auto_advance_checkbox = QCheckBox("自动下一条", self)
        self.auto_advance_checkbox.setChecked(True)
        self.auto_advance_checkbox.setToolTip("确认翻译或审核后自动跳转到下一条")
        self.auto_advance_checkbox.toggled.connect(lambda _checked: self._update_confirm_button())
        draft_status.addWidget(self.auto_advance_checkbox)
        self.navigation_label = _label("", self)
        self.navigation_label.setWordWrap(False)
        draft_status.addWidget(self.navigation_label)
        editor_layout.addLayout(draft_status)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.previous_button = self._button("上一条", lambda: self.move_requested.emit(-1))
        self.previous_button.setToolTip("查看上一条 (Alt+↑)")
        self.next_button = self._button("下一条", lambda: self.move_requested.emit(1))
        self.next_button.setToolTip("查看下一条 (Alt+↓)")
        actions.addWidget(self.previous_button)
        actions.addWidget(self.next_button)
        actions.addStretch(1)
        self.discard_button = self._button("放弃草稿", self.discard_requested.emit)
        self.apply_button = self._button("应用并返回", lambda: self.apply_requested.emit(False))
        self.apply_button.setToolTip("应用当前译文并返回工作台")
        self.apply_next_button = self._button("应用并下一条", self.confirm_requested.emit)
        self.apply_next_button.setProperty("tbStageAction", "true")
        self.confirm_menu_button = self._build_confirm_menu_button()
        confirm_group = QHBoxLayout()
        confirm_group.setSpacing(2)
        confirm_group.addWidget(self.apply_next_button)
        confirm_group.addWidget(self.confirm_menu_button)
        for button in (self.discard_button, self.apply_button):
            actions.addWidget(button)
        actions.addLayout(confirm_group)
        editor_layout.addLayout(actions)
        vertical.addWidget(self.editor_panel)
        vertical.setSizes([420, 260])
        vertical.setChildrenCollapsible(False)
        horizontal.setChildrenCollapsible(False)
        body_layout.addWidget(vertical, 1)
        layout.addWidget(self.body, 1)
        ComponentStyle.apply_static(self.table, ComponentKind.TABLE)
        for field in (self.original, self.translation, self.quest_combo):
            ComponentStyle.apply_static(field, ComponentKind.INPUT)
        self.quest_combo.record_chosen.connect(self.quest_selected.emit)
        self.tree.selectionModel().currentChanged.connect(self._tree_selected)
        self.table.selectionModel().currentRowChanged.connect(
            lambda current, _old: self.entry_selected.emit(current.row())
        )
        self.record_page.entry_selected.connect(self.record_entry_selected.emit)
        self.browse_tabs.currentChanged.connect(self._browse_changed)
        self.translation.textChanged.connect(self._translation_changed)
        self._register_shortcuts()
        self._update_confirm_button()
        self.body.setEnabled(False)

    def _button(self, text, callback):
        button = QPushButton(text, self)
        button.setAccessibleName(text)
        button.clicked.connect(callback)
        ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        return button

    def _inline_button(self, text: str, callback, tooltip: str) -> QPushButton:
        button = self._button(text, callback)
        button.setProperty("tbInlineAction", "true")
        button.setToolTip(tooltip)
        return button

    def _build_confirm_menu_button(self) -> QToolButton:
        button = QToolButton(self)
        button.setText("▾")
        button.setAccessibleName("更多提交与状态操作")
        button.setToolTip("选择目标状态（F1 已翻译 / F2 已审核 / F3 有疑问）")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setProperty("tbStageAction", "true")
        button.setProperty("tbSplitTrigger", "true")
        ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        menu = QMenu(button)
        menu.addAction("存为已翻译并下一条 (F1)", lambda: self.stage_apply_requested.emit(STAGE_TRANSLATED, None))
        menu.addAction("审核通过并下一条 (F2)", lambda: self.stage_apply_requested.emit(STAGE_REVIEWED, None))
        menu.addAction("标为有疑问并下一条 (F3)", lambda: self.stage_apply_requested.emit(STAGE_QUESTIONABLE, None))
        menu.addSeparator()
        menu.addAction("仅保存译文（不改状态、不跳转）", self.save_only_requested.emit)
        button.setMenu(menu)
        return button

    def _register_shortcuts(self) -> None:
        bindings = (
            ("Ctrl+Return", self.apply_next_button.click),
            ("Ctrl+Enter", self.apply_next_button.click),
            ("F1", lambda: self._emit_stage_shortcut(STAGE_TRANSLATED)),
            ("F2", lambda: self._emit_stage_shortcut(STAGE_REVIEWED)),
            ("F3", lambda: self._emit_stage_shortcut(STAGE_QUESTIONABLE)),
            ("Alt+Up", lambda: self.previous_button.isEnabled() and self.move_requested.emit(-1)),
            ("Alt+Down", lambda: self.next_button.isEnabled() and self.move_requested.emit(1)),
            ("Ctrl+Shift+C", self._use_original),
        )
        for sequence, handler in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)

    def _emit_stage_shortcut(self, stage: int) -> None:
        if self.editor_panel.isEnabled() and self.apply_next_button.isEnabled():
            self.stage_apply_requested.emit(stage, None)

    @property
    def auto_advance_enabled(self) -> bool:
        return self.auto_advance_checkbox.isChecked()

    def _copy_key(self) -> None:
        if text := self.entry_label.text():
            QApplication.clipboard().setText(text)

    def _copy_original(self) -> None:
        if self._original_text:
            QApplication.clipboard().setText(self._original_text)

    def _use_original(self) -> None:
        if not self.editor_panel.isEnabled() or not self._original_text:
            return
        cursor = self.translation.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(self._original_text)
        self.translation.setTextCursor(cursor)
        self.translation.setFocus()

    def _translation_changed(self) -> None:
        text = self.translation.toPlainText()
        self._update_char_count(text)
        self.draft_changed.emit(text)

    def _update_char_count(self, translation_text: str) -> None:
        self.char_count_label.setText(f"{len(self._original_text)} → {len(translation_text)} 字")

    def _snapshot_dialogue_sizes(self) -> None:
        if self._last_browse_index == 1 and self.context_splitter.isVisible():
            horizontal = self.context_splitter.sizes()
            vertical = self.vertical_splitter.sizes()
            if any(horizontal):
                self._context_sizes = horizontal
            if any(vertical):
                self._vertical_sizes = vertical

    def _restore_dialogue_sizes(self) -> None:
        if self._context_sizes and any(self._context_sizes):
            self.context_splitter.setSizes(self._context_sizes)
        if self._vertical_sizes and any(self._vertical_sizes):
            self.vertical_splitter.setSizes(self._vertical_sizes)

    def _tree_selected(self, current, _old) -> None:
        if current.isValid():
            self.topic_selected.emit(current.row())

    def show_quests(self, index, selected: int) -> None:
        self.quest_combo.set_dialogue_index(index, selected)

    def show_message(self, message: str) -> None:
        self.message.setText(message)
        self.message.setVisible(bool(message))

    def set_context_available(
        self, available: bool, reason: str = "", *, show_reason: bool = False, tab_visible: bool | None = None
    ) -> None:
        restore_sizes = available and not self._context_available
        if self._context_available and not available:
            self._snapshot_dialogue_sizes()
        show_tab = available if tab_visible is None else tab_visible
        with QSignalBlocker(self.browse_tabs):
            self.browse_tabs.setTabVisible(1, show_tab)
        self._context_available = available
        self._context_tab_visible = show_tab
        self._show_context_reason = show_reason
        self.context_panel.setEnabled(available)
        self.context_panel.setToolTip(reason)
        self.context_panel.setAccessibleDescription(reason)
        self.context_reason.setText(reason)
        self._refresh_browse_visibility()
        if restore_sizes:
            self._restore_dialogue_sizes()
        if not available:
            self.quest_combo.set_dialogue_index(None)
            with QSignalBlocker(self.tree.selectionModel()):
                self.tree_model.set_quest(None)

    @property
    def browsing_mode(self) -> str:
        return "record" if self.browse_tabs.currentIndex() == 0 else "dialogue"

    def set_record_available(self, available: bool) -> None:
        self._record_available = available
        with QSignalBlocker(self.browse_tabs):
            self.browse_tabs.setTabVisible(0, available)
        self._refresh_browse_visibility()

    def set_browse_mode(self, mode: str) -> None:
        index = 0 if mode == "record" else 1
        if index != self._last_browse_index:
            self._snapshot_dialogue_sizes()
        if self.browse_tabs.isTabVisible(index):
            with QSignalBlocker(self.browse_tabs):
                self.browse_tabs.setCurrentIndex(index)
        self._refresh_browse_visibility()
        if index == 1 and index != self._last_browse_index:
            self._restore_dialogue_sizes()
        self._last_browse_index = self.browse_tabs.currentIndex()

    def _refresh_browse_visibility(self) -> None:
        self.browse_tabs.setVisible(self._context_tab_visible or self._record_available)
        dialogue = self.browsing_mode == "dialogue" and self._context_tab_visible
        self.context_reason.setVisible(
            bool(self.context_reason.text()) and (self._show_context_reason or not self._record_available or dialogue)
        )

    def _browse_changed(self, index: int) -> None:
        if index == 0 and self._last_browse_index == 1:
            vertical = self.vertical_splitter.sizes()
            if any(vertical):
                self._vertical_sizes = vertical
        self._refresh_browse_visibility()
        if index == 1 and self._last_browse_index == 0:
            self._restore_dialogue_sizes()
        self._last_browse_index = index
        self.browse_mode_changed.emit(self.browsing_mode)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self.browsing_mode == "record" and self._record_row_count:
            self.fit_record_height()

    def show_record(self, entries, row: int, *, record_type="", editor_id="", form_id="") -> None:
        self._record_row_count = len(entries)
        self.record_page.show_record(entries, row, record_type=record_type, editor_id=editor_id, form_id=form_id)
        self.fit_record_height()

    def fit_record_height(self) -> None:
        if self.browsing_mode != "record" or self._record_row_count <= 0:
            return
        row_count = min(max(self._record_row_count, 1), 6)
        total = sum(self.vertical_splitter.sizes()) or max(self.vertical_splitter.height(), 640)
        upper = min(max(135, 108 + row_count * 34), min(280, max(135, total - 260)))
        self.vertical_splitter.setSizes([upper, max(240, total - upper)])

    def show_quest(self, quest, topic_row: int) -> None:
        with QSignalBlocker(self.tree.selectionModel()):
            self.tree_model.set_quest(quest)
            current = self.tree_model.index(topic_row, 0)
            self.tree.setCurrentIndex(current)
            self.tree.scrollTo(current)

    def show_entries(self, entries, row: int) -> None:
        with QSignalBlocker(self.table.selectionModel()):
            self.table_model.set_entries(entries)
            self.table.selectRow(row)
            self.table.scrollTo(self.table_model.index(row, 0))

    def show_entry(self, entry, text: str) -> None:
        enabled = entry is not None
        self.editor_panel.setEnabled(enabled)
        self.entry_label.setText("" if entry is None else entry.key)
        self.copy_key_button.setEnabled(enabled)
        self._original_text = "" if entry is None else entry.original
        self.original.setPlainText(self._original_text)
        self.copy_original_button.setEnabled(bool(self._original_text))
        self.use_original_button.setEnabled(enabled and bool(self._original_text))
        self._entry_stage = STAGE_UNTRANSLATED if entry is None else entry.stage
        self._update_stage_badge(entry)
        with QSignalBlocker(self.translation):
            key = None if entry is None else entry.identity
            # An index result may arrive while typing. Preserve cursor and undo
            # for the same draft, but never carry undo history into another entry.
            if self._entry_key != key or self.translation.toPlainText() != text:
                self.translation.setPlainText(text)
            self._entry_key = key
        self._update_char_count(self.translation.toPlainText())
        self._update_confirm_button()

    def _update_stage_badge(self, entry) -> None:
        if entry is None:
            self.stage_badge.setText("")
            self.stage_badge.hide()
            return
        self.stage_badge.setText(STAGE_LABELS.get(entry.stage, str(entry.stage)))
        state = {
            STAGE_REVIEWED: SemanticState.SUCCESS,
            STAGE_TRANSLATED: SemanticState.INFO,
            STAGE_CHECKED: SemanticState.INFO,
            STAGE_QUESTIONABLE: SemanticState.WARNING,
            STAGE_LOCKED: SemanticState.ERROR,
        }.get(entry.stage, SemanticState.DEFAULT)
        ComponentStyle.apply_state(self.stage_badge, state)
        self.stage_badge.show()

    def _update_confirm_button(self) -> None:
        auto_advance = self.auto_advance_checkbox.isChecked()
        review_mode = self._entry_stage in (STAGE_TRANSLATED, STAGE_CHECKED)
        if review_mode:
            state = SemanticState.SUCCESS
            text = ("审核并返回" if self._is_last_entry else "审核并下一条") if auto_advance else "审核通过"
            tip = (
                "标为已审核（已到最后一条）"
                if self._is_last_entry and auto_advance
                else "标为已审核并处理下一条 (Ctrl+Enter)"
            )
        else:
            state = SemanticState.PRIMARY
            text = ("应用并返回" if self._is_last_entry else "应用并下一条") if auto_advance else "保存译文"
            tip = (
                "已到最后一条，应用后返回工作台"
                if self._is_last_entry and auto_advance
                else "应用后继续编辑下一条 (Ctrl+Enter)"
            )
        ComponentStyle.apply_state(self.apply_next_button, state)
        ComponentStyle.apply_state(self.confirm_menu_button, state)
        self.apply_next_button.setText(text)
        self.apply_next_button.setAccessibleName(text)
        self.apply_next_button.setToolTip(tip)

    def show_draft_state(self, changed: bool, count: int) -> None:
        self.draft_label.setText(f"未应用草稿 {count} 条" if count else "译文已应用到工程")
        self.apply_button.setEnabled(changed)
        self.discard_button.setEnabled(changed)

    def show_navigation(self, position: int, count: int, has_context: bool, *, scope: str | None = None) -> None:
        scope = scope or ("任务／场景" if has_context else "打开时列表")
        self.navigation_label.setText(f"{scope} · {position + 1} / {count}")
        self._is_last_entry = position + 1 == count
        self._update_confirm_button()
