# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only view of the exact effective snapshot used by translation."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHeaderView, QLabel, QPushButton, QTableView, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import wrap_review_table
from transbridge.ui.foundation.components.selection_footer import SelectionFooterBar

from .empty_onboarding import TerminologyEmptyState
from .pagination_bar import PaginationBar
from .term_filters import TermFilterBar


class EffectiveTermsView(QWidget):
    query_changed = pyqtSignal(object)
    edit_requested = pyqtSignal(object)
    scheme_edit_requested = pyqtSignal(object)
    start_requested = pyqtSignal()
    extract_requested = pyqtSignal()
    import_requested = pyqtSignal()

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self._has_version = self._has_draft = self._has_profile = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.description = QLabel("", self)
        self.description.setWordWrap(True)
        self.description.hide()
        layout.addWidget(self.description)
        self.filters = TermFilterBar(self)
        self.filters.changed.connect(self.query_changed)
        layout.addWidget(self.filters)
        self.table = QTableView(self)
        self.table.setModel(model)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table_surface = wrap_review_table(self.table, self)
        layout.addWidget(self._table_surface, 1)
        self.empty_panel = QWidget(self)
        empty_layout = QVBoxLayout(self.empty_panel)
        empty_layout.setContentsMargins(16, 16, 16, 16)
        empty_layout.setSpacing(10)
        empty_layout.addStretch(1)
        self.empty = QLabel(self.empty_panel)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setProperty("tbSecondary", True)
        empty_layout.addWidget(self.empty)
        self.onboarding = TerminologyEmptyState(self.empty_panel)
        self.onboarding.extract_requested.connect(self.extract_requested)
        self.onboarding.import_requested.connect(self.import_requested)
        empty_layout.addWidget(self.onboarding)
        self.empty_action = QPushButton("导入术语…", self.empty_panel)
        self.empty_action.setProperty("tbComponentKind", "button")
        self.empty_action.clicked.connect(self.start_requested)
        self.empty_action.hide()
        empty_layout.addWidget(self.empty_action, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)
        layout.addWidget(self.empty_panel, 1)
        self.edit_button = QPushButton("编辑基础术语…", self)
        self.edit_button.clicked.connect(lambda: self._edit(self.edit_requested))
        self.scheme_edit_button = QPushButton("编辑方案译名…", self)
        self.scheme_edit_button.clicked.connect(lambda: self._edit(self.scheme_edit_requested))
        clear = QPushButton("取消选择")
        buttons = (self.edit_button, self.scheme_edit_button)
        for button in (*buttons, clear):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        clear.clicked.connect(self.table.clearSelection)
        clear.clicked.connect(self.table.setFocus)
        self.actions = SelectionFooterBar(buttons, clear, "已选生效术语操作", self)
        self.pagination = PaginationBar(model, self, selection=self.actions)
        layout.addWidget(self.pagination)
        self.table.selectionModel().selectionChanged.connect(self._render)
        model.pagination_changed.connect(self._render)
        self.table.doubleClicked.connect(
            lambda _index: self._edit(self.scheme_edit_requested if self._has_profile else self.edit_requested)
        )
        self._render()

    def set_workflow(self, state, *, has_profile=False):
        self._has_version, self._has_draft, self._has_profile = state.has_version, state.has_draft, has_profile
        self.description.setText(
            "当前译名包含方案覆盖。“编辑基础术语”修改项目原始词条；修改方案译名请使用对应按钮。"
            if has_profile
            else "后续翻译采用此处的译名。选中词条可修改基础术语，保存到草稿并发布后生效。"
        )
        self._render()

    def _render(self, *_args):
        state = self.table.model().pagination
        empty = not state.loading and not state.error and state.has_query and state.total == 0
        self._table_surface.setVisible(not empty)
        self.empty_panel.setVisible(empty)
        self.empty.setVisible(empty)
        self.description.hide()
        self.filters.setVisible(
            not empty or bool(self.filters.search.text()) or self.filters.scope.currentData() is not None
        )
        self.pagination.setVisible(not empty or bool(state.error))
        filtering = bool(self.filters.search.text()) or self.filters.scope.currentData() is not None
        first_use = False
        if filtering:
            message = "没有符合当前筛选条件的术语。\n清空搜索或选择全部范围后重新筛选。"
        elif not self._has_version and not self._has_profile:
            if self._has_draft:
                message = "草稿尚未发布，因此当前没有生效术语。\n前往编辑草稿，检查并发布后会显示在这里。"
            else:
                first_use = True
                message = "还没有可用术语。可直接从当前项目提取，或导入已有词库。"
        else:
            message = "当前选择中没有可用术语。可切换译名方案，或点击上方“导入术语…”。"
        self.empty.setText(message)
        self.onboarding.setVisible(empty and first_use)
        self.empty_action.hide()
        count = len(self.table.selectionModel().selectedRows()) if not empty else 0
        action = self.scheme_edit_button if self._has_profile else self.edit_button
        self.actions.set_selection(count, f"已选 {count} 条", actions=(action,))

    def _edit(self, signal):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            signal.emit(rows[0].data(Qt.ItemDataRole.UserRole))
