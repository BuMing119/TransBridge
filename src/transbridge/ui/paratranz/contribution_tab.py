# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
ContributionTab: 贡献统计标签页。
"""

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (
    QComboBox,
    QGroupBox,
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

from transbridge.paratranz.api.paratranz_contribution_api import ParatranzScoresAPI
from transbridge.ui.foundation.components import SemanticState
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from ..workers import ApiWorker, ParaTranzOperation
from ._ui_primitives import (
    format_paratranz_timestamp,
    make_inline_filter_group,
    right_align_item,
    style_paratranz_button,
    style_paratranz_card_group,
    style_paratranz_input,
    style_paratranz_table,
    wrap_paratranz_table_surface,
)


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def _infer_operation(base: float) -> str:
    """根据 base 值推断操作类型（避免浮点等值比较）。"""
    if base >= 0.9:
        return "翻译"
    if base >= 0.4:
        return "编辑"
    return "审核"


class ContributionTab(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._project_id: int | None = None
        self._scores: list[dict] = []
        self._gen = 0
        self._init_ui()
        ctx.project_selected.connect(self._on_project_changed)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # 筛选栏
        from PyQt6.QtWidgets import QDateEdit

        filters = FilterFlowLayout()
        filters.setSpacing(8)
        self._uid_input = QLineEdit()
        self._uid_input.setPlaceholderText("留空查全部")
        style_paratranz_input(self._uid_input)
        filters.addWidget(make_inline_filter_group("用户 ID", self._uid_input, self))

        self._op_combo = QComboBox()
        for val, name in (("", "全部"), ("translate", "翻译"), ("edit", "编辑"), ("review", "审核")):
            self._op_combo.addItem(name, val)
        style_paratranz_input(self._op_combo)
        filters.addWidget(make_inline_filter_group("类型", self._op_combo, self))

        self._page_spin = QSpinBox()
        self._page_spin.setRange(1, 9999)
        self._page_spin.setKeyboardTracking(False)
        style_paratranz_input(self._page_spin)
        self._page_spin.lineEdit().returnPressed.connect(self.load_scores)
        filters.addWidget(make_inline_filter_group("页码", self._page_spin, self))

        start_wrap = QWidget(self)
        start_row = QHBoxLayout(start_wrap)
        start_row.setContentsMargins(0, 0, 0, 0)
        start_row.setSpacing(4)
        self._start_date = QDateEdit()
        self._start_date.setDisplayFormat("yyyy-MM-dd")
        self._start_date.setSpecialValueText("不限")
        self._start_date.setDate(QDate(2000, 1, 1))
        self._start_date.setMinimumDate(QDate(2000, 1, 1))
        self._start_date.setCalendarPopup(True)
        style_paratranz_input(self._start_date)
        self._start_enabled = QPushButton("启用")
        style_paratranz_button(self._start_enabled)
        self._start_enabled.setCheckable(True)
        self._start_date.setEnabled(False)
        self._start_enabled.toggled.connect(self._start_date.setEnabled)
        start_row.addWidget(self._start_date)
        start_row.addWidget(self._start_enabled)
        filters.addWidget(make_inline_filter_group("开始日期", start_wrap, self))

        end_wrap = QWidget(self)
        end_row = QHBoxLayout(end_wrap)
        end_row.setContentsMargins(0, 0, 0, 0)
        end_row.setSpacing(4)
        self._end_date = QDateEdit()
        self._end_date.setDisplayFormat("yyyy-MM-dd")
        self._end_date.setDate(QDate.currentDate())
        self._end_date.setCalendarPopup(True)
        self._end_date.setEnabled(False)
        style_paratranz_input(self._end_date)
        self._end_enabled = QPushButton("启用")
        style_paratranz_button(self._end_enabled)
        self._end_enabled.setCheckable(True)
        self._end_enabled.toggled.connect(self._end_date.setEnabled)
        end_row.addWidget(self._end_date)
        end_row.addWidget(self._end_enabled)
        filters.addWidget(make_inline_filter_group("结束日期", end_wrap, self))

        refresh_btn = QPushButton("查询")
        style_paratranz_button(refresh_btn, SemanticState.PRIMARY)
        refresh_btn.clicked.connect(self.load_scores)
        filters.addWidget(refresh_btn)
        layout.addLayout(filters)

        # 明细表格
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["时间", "用户 ID", "操作类型", "基准值", "乘数", "贡献值"])
        style_paratranz_table(
            self._table,
            fixed_widths={0: 155, 1: 95, 3: 90, 4: 90, 5: 100},
            stretch_columns=(2,),
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.itemSelectionChanged.connect(self._update_summary)
        layout.addWidget(wrap_paratranz_table_surface(self._table, self), stretch=1)

        # 汇总面板
        summary_box = style_paratranz_card_group(QGroupBox("汇总（当前筛选数据）"))
        summary_layout = FilterFlowLayout(summary_box)
        summary_layout.setContentsMargins(8, 8, 8, 8)
        summary_layout.setSpacing(8)
        self._lbl_count = _ScoreSummaryLabel("条数：—", "条数：999999")
        self._lbl_total_scores = _ScoreSummaryLabel("总贡献值：—", "总贡献值：-9999999999.99")
        summary_layout.addWidget(self._lbl_count)
        summary_layout.addWidget(self._lbl_total_scores)
        layout.addWidget(summary_box)

    def _on_project_changed(self, project):
        self._gen += 1
        self._project_id = project.get("id") if project else None
        self._scores = []
        self._table.setRowCount(0)
        self._update_summary()
        if self._project_id:
            self.load_scores()

    def load_scores(self):
        if not self._project_id:
            return
        config = self._ctx.config
        pid = self._project_id
        uid_text = self._uid_input.text().strip()
        uid = int(uid_text) if uid_text.isdigit() else None
        op = self._op_combo.currentData() or None
        self._page_spin.interpretText()
        page = self._page_spin.value()
        self._gen += 1
        gen = self._gen

        start = (
            self._start_date.date().toString("yyyy-MM-dd") + "T00:00:00Z" if self._start_enabled.isChecked() else None
        )
        end = self._end_date.date().toString("yyyy-MM-dd") + "T23:59:59Z" if self._end_enabled.isChecked() else None

        def _fetch():
            api = ParatranzScoresAPI(token=config.token, config=config)
            return _extract_list(api.get_scores(pid, page=page, uid=uid, operation=op, start=start, end=end))

        def _on_done(scores):
            if self._gen != gen:
                return
            self._on_loaded(scores)

        w = ApiWorker(ParaTranzOperation(config, _fetch))
        w.result.connect(_on_done)
        w.error.connect(lambda e: QMessageBox.warning(self, "加载失败", e) if self._gen == gen else None)
        w.start()
        self._workers.append(w)

    def _on_loaded(self, scores: list):
        self._scores = scores
        self._table.setRowCount(len(scores))
        for row, s in enumerate(scores):
            base = s.get("base", 0)
            cells = [
                format_paratranz_timestamp(s.get("createdAt")),
                str(s.get("uid", "—")),
                _infer_operation(base),
                str(base),
                str(s.get("multiplier", "—")),
                str(s.get("value", "—")),
            ]
            for col, val in enumerate(cells):
                item = right_align_item(val) if col in (1, 3, 4, 5) else QTableWidgetItem(val)
                self._table.setItem(row, col, item)
        self._update_summary()

    def _update_summary(self):
        count = len(self._scores)
        total = sum(s.get("value", 0) for s in self._scores)
        self._lbl_count.setText(f"条数：{count}")
        self._lbl_total_scores.setText(f"总贡献值：{total:.2f}")


class _ScoreSummaryLabel(QLabel):
    """Reserve numeric space at the current theme's text size, including after a font change."""

    def __init__(self, text: str, sample: str):
        super().__init__(text)
        self._sample = sample

    def sizeHint(self):  # noqa: N802 - Qt override
        hint = super().sizeHint()
        hint.setWidth(max(hint.width(), self.fontMetrics().horizontalAdvance(self._sample)))
        return hint
