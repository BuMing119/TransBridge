# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
TermsTab: 术语管理标签页。
"""

from contextlib import closing
import math

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.paratranz.api.paratranz_history_api import ParatranzHistoryAPI
from transbridge.paratranz.api.paratranz_terms_api import ParatranzTermsAPI
from transbridge.ui.foundation.components import SemanticState, reserve_text_width
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from ..workers import ApiWorker, ParaTranzOperation
from ._delete_confirmation import confirm_cloud_removal
from ._ui_primitives import (
    ParaTranzSelectionBar,
    style_paratranz_button,
    style_paratranz_input,
    style_paratranz_table,
    wrap_paratranz_table_surface,
)
from .term_dialogs import TermFormDialog, TermHistoryDialog


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


class TermsTab(QWidget):
    _PAGE_SIZE = 50

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._history_request: tuple[int, ApiWorker] | None = None
        self._terms: list[dict] = []
        self._project_id: int | None = None
        self._gen = 0
        self._context_gen = 0
        self._page = 1
        self._total = 0
        self._active_search = ""
        self._init_ui()
        ctx.project_selected.connect(self._on_project_changed)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # 工具栏（默认保留 刷新 -> 添加术语 -> 搜索框；选中项操作由选择条承担）
        toolbar = FilterFlowLayout()
        toolbar.setSpacing(6)
        self._refresh_btn = QPushButton("刷新")
        style_paratranz_button(self._refresh_btn)
        self._refresh_btn.clicked.connect(self.load_terms)
        self._add_btn = QPushButton("添加术语")
        style_paratranz_button(self._add_btn, SemanticState.PRIMARY)
        self._add_btn.clicked.connect(self._add_term)
        self._edit_btn = QPushButton("编辑")
        style_paratranz_button(self._edit_btn)
        self._edit_btn.clicked.connect(self._edit_term)
        self._edit_btn.setEnabled(False)
        self._del_btn = QPushButton("删除")
        self._del_btn.setAccessibleName("删除所选 ParaTranz 术语")
        style_paratranz_button(self._del_btn, SemanticState.ERROR)
        self._del_btn.clicked.connect(self._delete_term)
        self._del_btn.setEnabled(False)
        self._history_btn = QPushButton("查看历史")
        style_paratranz_button(self._history_btn)
        self._history_btn.clicked.connect(self._view_history)
        self._history_btn.setEnabled(False)
        for btn in (self._refresh_btn, self._add_btn):
            toolbar.addWidget(btn)
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("搜索术语…")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setMinimumWidth(140)
        self._search_input.setAccessibleName("搜索术语")
        style_paratranz_input(self._search_input)
        self._search_input.returnPressed.connect(self._apply_search)
        self._search_input.textChanged.connect(self._on_search_text_changed)
        toolbar.addWidget(self._search_input)
        layout.addLayout(toolbar)

        # 术语表
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["原文", "译文", "词性", "注释", "变体", "大小写敏感"])
        style_paratranz_table(
            self._table,
            fixed_widths={2: 68, 3: 150, 4: 115, 5: 84},
            stretch_columns=(0, 1),
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setToolTip("双击术语可快速编辑")
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        self._table.itemDoubleClicked.connect(lambda _item: self._edit_term())

        self._selection_bar = ParaTranzSelectionBar(
            self,
            actions=(self._edit_btn, self._history_btn, self._del_btn),
            on_clear=self._table.clearSelection,
            accessible_name="已选术语操作",
        )
        layout.addWidget(self._selection_bar)
        layout.addWidget(wrap_paratranz_table_surface(self._table, self), stretch=1)

        # 翻页栏（左侧固定锚定上下页+页码标签，右侧提供页码跳转）
        page_bar = QHBoxLayout()
        page_bar.setSpacing(8)
        self._prev_btn = QPushButton("上一页")
        style_paratranz_button(self._prev_btn)
        self._prev_btn.setEnabled(False)
        self._prev_btn.clicked.connect(self._go_prev)
        self._page_label = QLabel("第 1 页")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_label_width = reserve_text_width(
            self._page_label,
            ("第 1 页", "第 9999 页 / 共 999999999 条"),
        )
        self._page_label.setFixedWidth(page_label_width)
        self._next_btn = QPushButton("下一页")
        style_paratranz_button(self._next_btn)
        self._next_btn.setEnabled(False)
        self._next_btn.clicked.connect(self._go_next)
        page_bar.addWidget(self._prev_btn)
        page_bar.addWidget(self._page_label)
        page_bar.addWidget(self._next_btn)
        page_bar.addStretch()
        jump_lbl = QLabel("跳至")
        jump_lbl.setProperty("tbParaTranzMuted", True)
        self._page_spin = QSpinBox()
        self._page_spin.setRange(1, 9999)
        self._page_spin.setKeyboardTracking(False)
        self._page_spin.setMinimumWidth(64)
        self._page_spin.setEnabled(False)
        style_paratranz_input(self._page_spin)
        if (line_edit := self._page_spin.lineEdit()) is not None:
            line_edit.returnPressed.connect(self._jump_to_page)
        self._jump_btn = QPushButton("跳转")
        style_paratranz_button(self._jump_btn)
        self._jump_btn.setEnabled(False)
        self._jump_btn.clicked.connect(self._jump_to_page)
        page_bar.addWidget(jump_lbl)
        page_bar.addWidget(self._page_spin)
        page_bar.addWidget(self._jump_btn)
        layout.addLayout(page_bar)

    def _on_project_changed(self, project):
        self._gen += 1
        self._context_gen += 1
        self._history_request = None
        self._project_id = project.get("id") if project else None
        self._page = 1
        self._total = 0
        self._active_search = ""
        self._search_input.clear()
        self._table.setRowCount(0)
        self._terms = []
        self._on_selection_changed()
        self._update_page_controls()
        if self._project_id:
            self.load_terms()

    def _apply_search(self):
        if not self._project_id:
            return
        self._active_search = self._search_input.text().strip()
        self._page = 1
        self.load_terms()

    def _on_search_text_changed(self, text: str):
        if not text.strip() and self._active_search and self._project_id:
            self._active_search = ""
            self._page = 1
            self.load_terms()

    def load_terms(self):
        if not self._project_id:
            return
        config = self._ctx.config
        pid = self._project_id
        page = self._page
        keyword = self._active_search
        self._gen += 1
        gen = self._gen

        def _fetch():
            api = ParatranzTermsAPI(token=config.token, config=config)
            kwargs = {"page": page, "page_size": self._PAGE_SIZE}
            if keyword:
                kwargs["text"] = keyword
            return api.list_terms(pid, **kwargs)

        def _on_done(resp):
            if self._gen != gen:
                return
            terms = _extract_list(resp)
            total = resp.get("rowCount", 0) if isinstance(resp, dict) else 0
            self._on_loaded(terms, total)

        w = ApiWorker(ParaTranzOperation(config, _fetch))
        w.result.connect(_on_done)
        w.error.connect(
            lambda e: QMessageBox.warning(self, "加载失败", f"{e}\n\n点击“刷新”重试。") if self._gen == gen else None
        )
        w.start()
        self._workers.append(w)

    def _on_loaded(self, terms: list, total: int):
        self._terms = terms
        self._total = total
        self._table.setRowCount(len(terms))
        for row, t in enumerate(terms):
            variants = ", ".join(t.get("variants") or [])
            cells = [
                t.get("term", ""),
                t.get("translation", ""),
                t.get("pos") or "—",
                (t.get("note") or "")[:60],
                variants or "—",
                "是" if t.get("caseSensitive") else "否",
            ]
            for col, val in enumerate(cells):
                item = QTableWidgetItem(val)
                item.setData(Qt.ItemDataRole.UserRole, t)
                self._table.setItem(row, col, item)
        self._on_selection_changed()
        self._update_page_controls()

    def _update_page_controls(self):
        total_pages = max(1, math.ceil(self._total / self._PAGE_SIZE)) if self._total else 1
        self._page_label.setText(f"第 {self._page} 页 / 共 {self._total} 条")
        self._prev_btn.setEnabled(self._page > 1)
        self._next_btn.setEnabled(self._page < total_pages)
        self._page_spin.setRange(1, total_pages)
        self._page_spin.setValue(min(self._page, total_pages))
        can_jump = bool(self._project_id) and total_pages > 1
        self._page_spin.setEnabled(can_jump)
        self._jump_btn.setEnabled(can_jump)

    def _jump_to_page(self):
        self._page_spin.interpretText()
        target = self._page_spin.value()
        if target != self._page and self._project_id:
            self._page = target
            self.load_terms()

    def _go_prev(self):
        if self._page > 1:
            self._page -= 1
            self.load_terms()

    def _go_next(self):
        total_pages = max(1, math.ceil(self._total / self._PAGE_SIZE)) if self._total else 1
        if self._page < total_pages:
            self._page += 1
            self.load_terms()

    def _reset_and_load(self):
        """增删后回到第 1 页重新加载。"""
        self._page = 1
        self.load_terms()

    def _selected_term(self) -> dict | None:
        rows = self._table.selectedItems()
        return rows[0].data(Qt.ItemDataRole.UserRole) if rows else None

    def _on_selection_changed(self):
        term = self._selected_term()
        tid = term.get("id") if term else None
        if self._history_request is not None and self._history_request[0] != tid:
            self._history_request = None
        self._edit_btn.setEnabled(term is not None)
        self._del_btn.setEnabled(term is not None)
        self._history_btn.setEnabled(tid is not None and self._history_request is None)
        self._history_btn.setText("查看历史" if self._history_request is None else "加载中…")
        self._selection_bar.update_selection(1 if term is not None else 0, label="已选 1 条术语")

    def _add_term(self):
        pid, context_gen = self._project_id, self._context_gen
        dlg = TermFormDialog(parent=self)
        if not dlg.exec() or self._context_gen != context_gen:
            return
        data = dlg.get_data()
        config = self._ctx.config

        def _create():
            api = ParatranzTermsAPI(token=config.token, config=config)
            return api.create_term(pid, data)

        w = ApiWorker(ParaTranzOperation(config, _create))
        w.result.connect(lambda _: self._reset_and_load() if self._context_gen == context_gen else None)
        w.error.connect(
            lambda e: QMessageBox.critical(self, "添加失败", e) if self._context_gen == context_gen else None
        )
        w.start()
        self._workers.append(w)

    def _edit_term(self):
        pid, context_gen = self._project_id, self._context_gen
        t = self._selected_term()
        if not t:
            return
        dlg = TermFormDialog(t, parent=self)
        if not dlg.exec() or self._context_gen != context_gen:
            return
        data = dlg.get_data()
        config = self._ctx.config
        tid = t.get("id")

        def _update():
            api = ParatranzTermsAPI(token=config.token, config=config)
            return api.update_term(pid, tid, data)

        w = ApiWorker(ParaTranzOperation(config, _update))
        w.result.connect(lambda _: self.load_terms() if self._context_gen == context_gen else None)
        w.error.connect(
            lambda e: QMessageBox.critical(self, "编辑失败", e) if self._context_gen == context_gen else None
        )
        w.start()
        self._workers.append(w)

    def _delete_term(self):
        pid, context_gen = self._project_id, self._context_gen
        t = self._selected_term()
        if not t:
            return
        reply = confirm_cloud_removal(
            self,
            f"确定要删除术语「{t.get('term', '')}」吗？",
            action_text="删除术语",
        )
        if reply != QMessageBox.StandardButton.Yes or self._context_gen != context_gen:
            return
        config = self._ctx.config
        tid = t.get("id")

        def _delete():
            api = ParatranzTermsAPI(token=config.token, config=config)
            return api.delete_term(pid, tid)

        w = ApiWorker(ParaTranzOperation(config, _delete))
        w.result.connect(lambda _: self._reset_and_load() if self._context_gen == context_gen else None)
        w.error.connect(
            lambda e: QMessageBox.critical(self, "删除失败", e) if self._context_gen == context_gen else None
        )
        w.start()
        self._workers.append(w)

    def _view_history(self):
        t = self._selected_term()
        if not t or t.get("id") is None or self._project_id is None or self._history_request is not None:
            return
        config = self._ctx.config.copy_for_execution()
        pid = self._project_id
        tid = t["id"]
        term_name = t.get("term", str(tid))

        def _fetch():
            with closing(ParatranzHistoryAPI(token=config.token, config=config)) as api:
                return _extract_list(api.get_term_history(pid, tid))

        def _finish_current():
            if self._history_request is not request:
                return False
            self._history_request = None
            self._on_selection_changed()
            return True

        def _on_done(history):
            if _finish_current():
                TermHistoryDialog(term_name, history, parent=self).exec()

        def _on_error(e):
            if _finish_current():
                QMessageBox.warning(self, "加载失败", e)

        w = ApiWorker(_fetch, route_http_errors=False)
        request = (tid, w)
        self._history_request = request
        self._on_selection_changed()
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        self._workers.append(w)
        w.finished.connect(lambda: self._workers.remove(w))
        w.start()
