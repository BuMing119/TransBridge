# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Check and edit one FOMOD translation without changing the open workbench."""

from PyQt6.QtCore import QItemSelectionModel, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.fomod.review import ReviewDecision, ReviewReport
from transbridge.fomod.xml_translation import valid_translation
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    StatusBadge,
    WrappingLabel,
    configure_dialog,
)
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import style_readonly_field, wrap_review_table
from transbridge.ui.tools.terminology.async_row_filter import AsyncRowFilter

from .installer_preview import InstallerPage, InstallerPreview
from .review_editor import ReviewEditor
from .review_navigation import ReviewNavigation
from .review_table import SOURCES, ReviewTableModel, describe_source, file_cells, file_size, review_table, search_row


class ReviewDialog(QDialog):
    output_requested = pyqtSignal()

    def __init__(
        self,
        report: ReviewReport,
        parent=None,
        *,
        read_only=False,
        dictionary_context=None,
        can_continue=True,
        initial_filter="",
        ai_enabled=True,
    ):
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("翻译记录" if read_only else "检查翻译")
        self.resize(1060, 690)
        self.report = report
        self._dictionary_context = dictionary_context
        self.retry_failed = False
        self.save_personal = False
        self._read_only = read_only
        self._can_continue = can_continue
        self._ai_enabled = ai_enabled
        self._choices: dict[str, ReviewDecision] = {}
        self._invalid: set[str] = set()
        self._pending = {row.key for row in report.rows if row.needs_review}
        self._failures = {row.key for row in report.rows if row.source == "failed"}
        self._rows = tuple(sorted(report.rows, key=lambda row: (not row.needs_review, row.source != "failed")))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.tabs = QStackedWidget(self)
        self._build_entries()
        self.tree = InstallerPreview(report.rows, self)
        self.installer = InstallerPage(self.tree, report.images, read_only=read_only)
        self.tabs.addWidget(self.installer)
        self._build_files()
        if report.notices:
            notices = QPlainTextEdit()
            notices.setPlainText("\n\n".join(report.notices))
            style_readonly_field(notices)
            self.tabs.addWidget(notices)
            notices.setAccessibleName("翻译和打包提醒")
        header = QFrame()
        header.setObjectName("tbDialogHeaderBar")
        bar = QHBoxLayout(header)
        bar.setContentsMargins(16, 10, 16, 10)
        self.navigation = ReviewNavigation(
            self.tabs, has_installer=bool(self.tree.topLevelItemCount()), notice_count=len(report.notices)
        )
        bar.addWidget(self.navigation)
        bar.addStretch()
        self.summary = StatusBadge()
        bar.addWidget(self.summary)
        outer.addWidget(header)
        content = QHBoxLayout()
        content.setContentsMargins(16, 14, 16, 14)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        content.addWidget(split)
        outer.addLayout(content, 1)
        split.addWidget(self.tabs)
        self.editor = ReviewEditor(
            self,
            read_only=read_only,
            lookup=dictionary_context is not None,
            images=report.images,
            ai_enabled=ai_enabled,
        )
        split.addWidget(self.editor)
        split.setSizes([570, 420])
        self._build_actions(outer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.tabs.currentChanged.connect(self._selection)
        self.editor.action_requested.connect(self._apply)
        self.editor.lookup_requested.connect(self._lookup)
        self.tree.currentItemChanged.connect(self._selection)
        self.entries.selectionModel().selectionChanged.connect(self._selection)
        self.entries.doubleClicked.connect(self._focus_editor)
        self.tree.itemDoubleClicked.connect(self._focus_editor)
        self.installer.edit_requested.connect(self._focus_editor)
        for keys, handler in (
            ("Ctrl+F", self._focus_search),
            ("F2", self._focus_editor),
            ("Ctrl+Return", self._use_next),
        ):
            QShortcut(QKeySequence(keys), self).activated.connect(handler)
        self._search.set_rows(self._rows, search_row)
        self._update_summary()
        if initial_filter:
            self.apply_filter(initial_filter)

    @property
    def decisions(self) -> tuple[ReviewDecision, ...]:
        return tuple(self._choices.values())

    def set_can_continue(self, enabled):
        self._can_continue = enabled
        self.retry_failed = self.save_personal = False
        self._update_summary()

    def set_ai_enabled(self, enabled):
        self._ai_enabled = enabled
        self.editor.set_ai_enabled(enabled)
        if not enabled:
            self._choices = {key: value for key, value in self._choices.items() if value.action != "translate"}
            self.model.refresh()
        self._selection()
        self._update_summary()

    def _build_entries(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        bar = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setAccessibleName("搜索原文、译文或文件")
        self.query.setPlaceholderText("搜索翻译")
        self.query.setToolTip("搜索原文、译文或文件  Ctrl+F")
        self.query.setClearButtonEnabled(True)
        self.query.setMinimumWidth(60)
        bar.addWidget(self.query, 1)
        self.filter = ElidedComboBox()
        self.filter.setAccessibleName("翻译状态")
        self.filter.addItem("全部状态", "")
        types = {row.kind for row in self._rows}
        statuses = {row.source for row in self._rows if row.kind != "pair"}
        if self._pending:
            self.filter.addItem("需要确认", "review")
        for source, label in SOURCES.items():
            if source in statuses:
                self.filter.addItem(label, source)
        bar.addWidget(self.filter)
        self.kind = ElidedComboBox()
        self.kind.setAccessibleName("内容类型")
        self.kind.addItem("全部类型", "")
        for kind, label in (("pair", "选旧插件"), ("plugin", "插件"), ("xml", "安装界面")):
            if kind in types:
                self.kind.addItem(label, kind)
        self.kind.setVisible(len(types) > 1)
        bar.addWidget(self.kind)
        for combo in (self.filter, self.kind):
            combo.setMinimumContentsLength(8)
        for control in (self.query, self.filter, self.kind):
            ComponentStyle.apply_static(control, ComponentKind.INPUT)
        layout.addLayout(bar)
        self.entries = review_table(self, multiple=True)
        self.entries.setAccessibleName("原文和译文")
        self.entries.setAccessibleDescription("Ctrl+A 全选，F2 编辑，Ctrl+Enter 确认并前往下一条")
        self.model = ReviewTableModel(self.entries, ("状态", "文件", "原文", "译文"), self._rows, self._cells)
        self.entries.setModel(self.model)
        layout.addWidget(wrap_review_table(self.entries), 1)
        self.search_hint = WrappingLabel()
        self.search_hint.setProperty("tbTaskHint", True)
        layout.addWidget(self.search_hint)
        self.tabs.addWidget(page)
        self._search = AsyncRowFilter(self)
        self._search.matches_changed.connect(self._show_matches)
        self._search.status_changed.connect(self._search_status)
        self.query.textChanged.connect(self._filter_entries)
        self.filter.currentIndexChanged.connect(self._filter_entries)
        self.kind.currentIndexChanged.connect(self._filter_entries)

    def _build_files(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        files = self.report.files
        keep = [item for item in files if item["action"] == "keep"]
        size = sum(item["size"] for item in keep)
        summary = f"打包 {len(keep):,} 个文件    压缩前 {file_size(size)}" if files else "没有文件记录"
        if len(keep) < len(files):
            summary += f"    不打包 {len(files) - len(keep):,} 个"
        names = {"added": "新增", "removed": "移除", "changed": "修改", "unchanged": "未变"}
        summary += "".join(f"    {names[k]} {v:,}" for k, v in self.report.diff if k in names and v)
        layout.addWidget(WrappingLabel(summary))
        self.files = review_table(page)
        self.files.setAccessibleName("打包文件")
        self.files.setModel(ReviewTableModel(self.files, ("打包方式", "文件", "原因", "大小"), files, file_cells))
        layout.addWidget(wrap_review_table(self.files), 1)
        self.tabs.addWidget(page)

    def _build_actions(self, layout):
        footer = QFrame()
        footer.setObjectName("tbDialogFooterBar")
        bar = QHBoxLayout(footer)
        bar.setContentsMargins(16, 10, 16, 10)
        layout.addWidget(footer)
        self.back_button = QPushButton("关闭" if self._read_only else "返回")
        self.back_button.clicked.connect(self.reject)
        bar.addWidget(self.back_button)
        self.find_invalid = QPushButton("查看格式错误")
        self.find_invalid.setProperty("tbStartBrowse", True)
        self.find_invalid.clicked.connect(lambda: self._jump_to(self._invalid))
        bar.addWidget(self.find_invalid)
        self.hint = WrappingLabel()
        self.hint.setProperty("tbTaskHint", True)
        bar.addWidget(self.hint, 1)
        self.retry = QPushButton("用 AI 重试")
        self.retry.setToolTip("只重试翻译失败的内容，完成后再检查译文")
        self.retry.clicked.connect(self._retry)
        bar.addWidget(self.retry)
        self.personal = QPushButton("存入个人词典")
        self.personal.setVisible(
            not self._read_only
            and self.report.status == "published"
            and any(row.kind == "plugin" and row.reusable for row in self._rows)
        )
        self.personal.clicked.connect(self._save)
        self.personal.setToolTip("只保存已打包且已核实的插件译文")
        bar.addWidget(self.personal)
        self.continue_button = QPushButton()
        self.continue_button.setVisible(not self._read_only)
        self.continue_button.clicked.connect(self._continue)
        bar.addWidget(self.continue_button)
        for button in (self.back_button, self.find_invalid, self.retry, self.personal, self.continue_button):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)

    def _cells(self, row):
        status, text = describe_source(row), row.translation
        if decision := self._choices.get(row.key):
            status = {"keep": "跳过" if row.kind == "pair" else "保留原文", "use": "已确认", "translate": "等待 AI"}[
                decision.action
            ]
            text = decision.text
        elif not text and len(row.candidates) == 1 and row.source in {"inferred", "changed"}:
            text = f"旧译  {row.candidates[0]}"
        if row.key in self._invalid:
            status = "格式有误"
        return status, row.path, row.original, text

    def apply_filter(self, source):
        if source in {"notices", "files"}:
            self.tabs.setCurrentIndex(3 if source == "notices" and self.report.notices else 2)
            return
        self.tabs.setCurrentIndex(0)
        with QSignalBlocker(self.query), QSignalBlocker(self.filter), QSignalBlocker(self.kind):
            self.query.clear()
            self.filter.setCurrentIndex(max(0, self.filter.findData(source)))
            self.kind.setCurrentIndex(max(0, self.kind.findData(source)))
        self._filter_entries()

    def _filter_entries(self):
        source = self.filter.currentData()
        facets = ("review", "") if source == "review" else ("", source)
        self._search.set_query(self.query.text(), (*facets, self.kind.currentData()))

    def _show_matches(self, matches):
        self.model.replace_matches(matches)
        if self.model.rowCount() and not self.entries.selectionModel().hasSelection():
            self.entries.selectRow(0)
        self._selection()

    def _search_status(self, pending, error):
        count = self.model.rowCount()
        message = f"共 {count:,} 条" if count else ("没有匹配项" if self._rows else "没有需要翻译的内容")
        self.search_hint.setText(error or ("正在搜索…" if pending else message))
        self.entries.setEnabled(not pending)
        self._selection()

    def _selected(self):
        if self.tabs.currentIndex() == 0 and not self._search.is_pending:
            return [self.model.item(index.row()) for index in self.entries.selectionModel().selectedRows()]
        if self.tabs.currentIndex() == 1 and (row := self.tree.current_row()):
            return [row]
        return []

    def _selection(self):
        page = self.tabs.currentIndex()
        self.editor.setVisible(page < 2)
        self.editor.set_installer_visible(page == 1)
        if page == 1:
            self.installer.refresh()
        self.editor.show_rows(self._selected(), self._choices)

    def _apply(self, action, text):
        rows = self._selected()
        if not rows or self._read_only or (action == "translate" and not self._ai_enabled):
            return
        editing = action == "edit"
        if editing:
            action = "use" if text.strip() else "revert"
        for row in rows:
            self._invalid.discard(row.key)
            if action == "revert":
                self._choices.pop(row.key, None)
            else:
                choice = row.candidates[0] if action == "use" and len(rows) > 1 else text
                self._choices[row.key] = row.decide(action, choice)
                if row.kind == "xml" and action == "use" and not valid_translation(row.original, choice):
                    self._invalid.add(row.key)
            decision = self._choices.get(row.key)
            self.tree.update_translation(row.key, decision.text if decision else row.translation)
        self.model.refresh()
        self._update_summary()
        if self.tabs.currentIndex() == 1:
            self.installer.refresh()
        if editing:
            self.editor.revert.setEnabled(rows[0].key in self._choices)
        elif action == "use" and len(rows) == 1 and rows[0].key not in self._invalid:
            self._next_row()
        else:
            self._selection()

    def _update_summary(self):
        remaining = len(self._pending.difference(self._choices))
        failed = len(self._failures.difference(self._choices))
        if self._read_only:
            self.summary.set_status("翻译记录", SemanticState.INFO)
        elif self._invalid:
            self.summary.set_status(f"{len(self._invalid)} 条格式有误", SemanticState.ERROR)
        elif remaining:
            self.summary.set_status(f"待确认 {remaining:,} 条", SemanticState.WARNING)
        else:
            label = "已打包" if self.report.status == "published" else "翻译预览"
            if self._choices:
                label = f"已修改 {len(self._choices):,} 条"
            self.summary.set_status(label, SemanticState.INFO)
        retry_blocked = any(choice.action == "translate" for choice in self._choices.values())
        self.retry.setVisible(bool(failed) and not self._read_only and self._ai_enabled)
        self.retry.setText(f"用 AI 重试 {failed:,} 条")
        self.retry.setEnabled(self._can_continue and not retry_blocked and not self._invalid)
        self.personal.setEnabled(not self._choices)
        self.continue_button.setEnabled(not self._invalid)
        self.find_invalid.setVisible(bool(self._invalid))
        if remaining:
            label = "下一条待确认"
        elif not self._can_continue:
            label = "选择保存位置"
        elif self.report.status == "published":
            label = "重新打包"
        else:
            label = "翻译并打包" if self._ai_enabled else "打包"
        state = SemanticState.DEFAULT if remaining else SemanticState.PRIMARY
        if self.continue_button.property("tbSemanticState") != state:
            ComponentStyle.apply_state(self.continue_button, state)
        self.continue_button.setText(label)
        self.continue_button.setAccessibleName(label)
        hint = ""
        if self._invalid:
            hint = "格式有误，请检查文件名、换行和标记。"
        elif failed and not self._read_only:
            hint = f"有 {failed:,} 条翻译失败，打包时将保留原文。"
        self.hint.setText(hint)

    def _continue(self):
        if self._invalid or self._read_only:
            return
        if remaining := self._pending.difference(self._choices):
            self._jump_to(remaining)
        elif not self._can_continue:
            self.output_requested.emit()
        else:
            self.accept()

    def _jump_to(self, keys):
        selection = self._selected()
        start = self._rows.index(selection[0]) + 1 if selection else 0
        self.apply_filter("")
        for offset in range(len(self._rows)):
            index = (start + offset) % len(self._rows)
            if self._rows[index].key in keys:
                self._select(index)
                self._focus_editor()
                return

    def _focus_search(self):
        self.tabs.setCurrentIndex(0)
        self.query.setFocus()
        self.query.selectAll()

    def _focus_editor(self):
        if self.editor.text.isVisible() and not self.editor.text.isReadOnly():
            self.editor.text.setFocus()
            self.editor.text.selectAll()

    def _use_next(self):
        if self.editor.use.isVisible() and self.editor.use.isEnabled() and len(self._selected()) == 1:
            self.editor.use.click()

    def _select(self, row):
        index = self.model.index(row, 0)
        if index.isValid():
            flags = QItemSelectionModel.SelectionFlag
            self.entries.selectionModel().setCurrentIndex(index, flags.ClearAndSelect | flags.Rows)
            self.entries.scrollTo(index)

    def _next_row(self):
        if self.tabs.currentIndex() == 0:
            self._select(self.entries.currentIndex().row() + 1)
        else:
            node = self.tree.itemBelow(self.tree.currentItem())
            while node and node.data(0, Qt.ItemDataRole.UserRole) is None:
                node.setExpanded(True)
                node = self.tree.itemBelow(node)
            if node:
                self.tree.setCurrentItem(node)
        self._selection()

    def _retry(self):
        self.retry_failed = True
        self.accept()

    def _save(self):
        self.save_personal = True
        self.accept()

    def _lookup(self, text):
        from transbridge.ui.tools.dictionary_lookup import DictionaryLookupDialog

        dialog = DictionaryLookupDialog(self._dictionary_context, self)
        dialog.focus_query(text)
        dialog.exec()
        dialog.deleteLater()
