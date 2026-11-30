# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
HistoryTab: 历史记录标签页，含词条变更历史和文件上传历史两个子标签。
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from transbridge.paratranz.api.paratranz_history_api import ParatranzHistoryAPI
from transbridge.paratranz.management_queries import read_file_revision_page

from ..workers import ApiWorker, ParaTranzOperation
from ._layout_stability import configure_stable_table_columns
from .history_pager import HistoryPager


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


class HistoryTab(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._project_id: int | None = None
        self._hist_gen = 0
        self._rev_gen = 0
        self._init_ui()
        ctx.project_selected.connect(self._on_project_changed)

    def _init_ui(self):
        layout = QVBoxLayout(self)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_history_tab(), "词条变更历史")
        self._tabs.addTab(self._build_revision_tab(), "文件上传历史")
        layout.addWidget(self._tabs)

    def _build_history_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # 筛选栏
        filters = QFormLayout()
        filters.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        filter_row = QHBoxLayout()
        self._type_combo = QComboBox()
        for val, name in (("", "全部"), ("text", "词条"), ("term", "术语"), ("import", "导入"), ("comment", "评论")):
            self._type_combo.addItem(name, val)
        filter_row.addWidget(self._type_combo, 1)

        self._uid_input = QLineEdit()
        self._uid_input.setPlaceholderText("可选")

        self._tid_input = QLineEdit()
        self._tid_input.setPlaceholderText("可选")
        self._tid_input.setToolTip("仅词条历史支持按词条 ID 查询；指定后不分页。")

        self._hist_refresh_btn = QPushButton("查询")
        self._hist_refresh_btn.clicked.connect(self.load_history)
        filter_row.addWidget(self._hist_refresh_btn)
        filters.addRow("类型", filter_row)
        filters.addRow("用户 ID", self._uid_input)
        filters.addRow("词条 ID", self._tid_input)
        layout.addLayout(filters)

        self._hist_table = QTableWidget(0, 7)
        self._hist_table.setHorizontalHeaderLabels([
            "时间",
            "操作者",
            "操作类型",
            "词条键名",
            "修改字段",
            "修改前",
            "修改后",
        ])
        configure_stable_table_columns(
            self._hist_table,
            fixed_widths={0: 150, 1: 140, 2: 110, 3: 220, 4: 100},
            stretch_columns=(5, 6),
        )
        self._hist_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._hist_table.itemDoubleClicked.connect(self._on_hist_row_double_clicked)
        layout.addWidget(self._hist_table, stretch=1)
        self._hist_pager = HistoryPager(w)
        self._page_spin = self._hist_pager.page
        self._hist_pager.page_requested.connect(self._request_history_page)
        layout.addWidget(self._hist_pager)
        for signal in (self._type_combo.currentIndexChanged, self._uid_input.textChanged, self._tid_input.textChanged):
            signal.connect(self._history_filter_changed)
        return w

    def _build_revision_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        rev_toolbar = QHBoxLayout()
        self._rev_refresh_btn = QPushButton("刷新")
        self._rev_refresh_btn.clicked.connect(self.load_revisions)
        rev_toolbar.addWidget(self._rev_refresh_btn)
        rev_toolbar.addStretch()
        layout.addLayout(rev_toolbar)

        self._rev_table = QTableWidget(0, 7)
        self._rev_table.setHorizontalHeaderLabels(["时间", "文件", "操作类型", "操作者 ID", "新增", "更新", "删除"])
        configure_stable_table_columns(
            self._rev_table,
            fixed_widths={0: 150, 2: 110, 3: 110, 4: 80, 5: 80, 6: 80},
            stretch_columns=(1,),
        )
        self._rev_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self._rev_table, stretch=1)
        self._rev_pager = HistoryPager(w)
        self._rev_pager.page_requested.connect(self._request_revision_page)
        layout.addWidget(self._rev_pager)
        return w

    def _on_project_changed(self, project):
        self._hist_gen += 1
        self._rev_gen += 1
        self._project_id = project.get("id") if project else None
        self._hist_table.setRowCount(0)
        self._rev_table.setRowCount(0)
        self._hist_pager.reset()
        self._rev_pager.reset()
        if self._project_id:
            self.load_history()
            self.load_revisions()

    def _history_filter_changed(self, *_args):
        self._hist_gen += 1
        self._hist_table.setRowCount(0)
        self._hist_pager.reset("筛选已更改，点击查询查看结果" if self._project_id else "请先选择项目")

    def _request_history_page(self, page: int) -> None:
        self._hist_pager.set_page(page)
        self.load_history()

    def _request_revision_page(self, page: int) -> None:
        self._rev_pager.set_page(page)
        self.load_revisions()

    def load_history(self):
        if not self._project_id:
            return
        config = self._ctx.config
        pid = self._project_id
        history_type = self._type_combo.currentData() or None
        uid_text = self._uid_input.text().strip()
        uid = int(uid_text) if uid_text.isdigit() else None
        tid_text = self._tid_input.text().strip()
        tid = int(tid_text) if tid_text.isdigit() else None
        page = self._page_spin.value()
        # ParaTranz returns a single unpaged history when a text ID is specified.
        paginated = not (tid is not None and history_type in (None, "text"))
        if not paginated:
            page = 1
        self._hist_gen += 1
        gen = self._hist_gen
        self._hist_table.setRowCount(0)
        self._hist_pager.loading(page)

        def _fetch():
            api = ParatranzHistoryAPI(token=config.token, config=config)
            return _extract_list(
                api.get_project_history(
                    pid, page=page, page_size=HistoryPager.PAGE_SIZE, uid=uid, tid=tid, history_type=history_type
                )
            )

        def _on_done(records):
            if self._hist_gen != gen:
                return
            self._on_history_loaded(records)
            self._hist_pager.show_result(page, len(records), paginated=paginated)

        def failed(message):
            if self._hist_gen == gen:
                self._hist_pager.show_error(page, message, paginated=paginated)

        w = ApiWorker(ParaTranzOperation(config, _fetch, failed))
        w.result.connect(_on_done)
        w.error.connect(failed)
        w.start()
        self._workers.append(w)

    def _on_history_loaded(self, records: list):
        self._hist_table.setRowCount(len(records))
        for row, r in enumerate(records):
            user = r.get("user") or {}
            target = r.get("target") or {}
            from_full = str(r.get("from", ""))
            to_full = str(r.get("to", ""))
            cells = [
                str(r.get("createdAt", ""))[:19],
                user.get("nickname", str(r.get("uid", "—"))) if isinstance(user, dict) else "—",
                str(r.get("operation", "—")),
                target.get("key", "—") if isinstance(target, dict) else "—",
                str(r.get("field", "—")),
                from_full[:60],
                to_full[:60],
            ]
            for col, val in enumerate(cells):
                cell_item = QTableWidgetItem(val)
                # 第5、6列存储完整内容供双击详情使用
                if col == 5:
                    cell_item.setData(Qt.ItemDataRole.UserRole, from_full)
                elif col == 6:
                    cell_item.setData(Qt.ItemDataRole.UserRole, to_full)
                self._hist_table.setItem(row, col, cell_item)

    def load_revisions(self):
        if not self._project_id:
            return
        config = self._ctx.config
        pid = self._project_id
        page = self._rev_pager.page.value()
        self._rev_gen += 1
        gen = self._rev_gen
        self._rev_table.setRowCount(0)
        self._rev_pager.loading(page)

        def _fetch():
            api = ParatranzHistoryAPI(token=config.token, config=config)
            return read_file_revision_page(api, pid, page)

        def _on_done(records):
            if self._rev_gen != gen:
                return
            self._on_revisions_loaded(records)
            self._rev_pager.show_result(page, len(records))

        def failed(message):
            if self._rev_gen == gen:
                self._rev_pager.show_error(page, message)

        w = ApiWorker(ParaTranzOperation(config, _fetch, failed))
        w.result.connect(_on_done)
        w.error.connect(failed)
        w.start()
        self._workers.append(w)

    def _on_revisions_loaded(self, records: list):
        self._rev_table.setRowCount(len(records))
        for row, r in enumerate(records):
            cells = [
                str(r.get("createdAt", ""))[:19],
                r.get("name", "—"),
                str(r.get("type", "—")),
                str(r.get("uid", "—")),
                str(r.get("insert", 0)),
                str(r.get("update", 0)),
                str(r.get("remove", 0)),
            ]
            for col, val in enumerate(cells):
                self._rev_table.setItem(row, col, QTableWidgetItem(val))

    def _on_hist_row_double_clicked(self, item: QTableWidgetItem):
        row = item.row()
        from_text = self._hist_table.item(row, 5)
        to_text = self._hist_table.item(row, 6)
        from_val = from_text.data(Qt.ItemDataRole.UserRole) if from_text else ""
        to_val = to_text.data(Qt.ItemDataRole.UserRole) if to_text else ""

        dlg = QDialog(self)
        dlg.setWindowTitle("变更详情")
        dlg.resize(700, 400)
        layout = QVBoxLayout(dlg)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_box = QWidget()
        left_layout = QVBoxLayout(left_box)
        left_layout.addWidget(QLabel("修改前："))
        left_edit = QTextEdit()
        left_edit.setReadOnly(True)
        left_edit.setPlainText(from_val or "（空）")
        left_layout.addWidget(left_edit)
        splitter.addWidget(left_box)

        right_box = QWidget()
        right_layout = QVBoxLayout(right_box)
        right_layout.addWidget(QLabel("修改后："))
        right_edit = QTextEdit()
        right_edit.setReadOnly(True)
        right_edit.setPlainText(to_val or "（空）")
        right_layout.addWidget(right_edit)
        splitter.addWidget(right_box)

        layout.addWidget(splitter)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()
