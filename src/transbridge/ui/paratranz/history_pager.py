# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Page navigation for cloud history endpoints that do not expose a total."""

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget

from transbridge.paratranz.management_queries import HISTORY_LAST_PAGE, HISTORY_PAGE_SIZE
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from ._ui_primitives import style_paratranz_button, style_paratranz_input


class _PageSpinBox(QSpinBox):
    """Report arrow or wheel steps without treating focus-out text commits as queries."""

    stepped = pyqtSignal(int)

    def stepBy(self, steps):  # noqa: N802 - Qt override
        previous = self.value()
        super().stepBy(steps)
        if self.value() != previous:
            self.stepped.emit(self.value())


class HistoryPager(QWidget):
    page_requested = pyqtSignal(int)
    PAGE_SIZE = HISTORY_PAGE_SIZE

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.status = QLabel("请先选择项目", self)
        self.status.setProperty("tbParaTranzMuted", True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = FilterFlowLayout()
        row.setSpacing(6)
        self.previous = QPushButton("上一页", self)
        style_paratranz_button(self.previous)
        self.next = QPushButton("下一页", self)
        style_paratranz_button(self.next)
        self.page = _PageSpinBox(self)
        self.page.setRange(1, HISTORY_LAST_PAGE)
        self.page.setKeyboardTracking(False)
        self.page.setAccessibleName("历史记录页码")
        style_paratranz_input(self.page)
        page_group = QWidget(self)
        page_layout = QHBoxLayout(page_group)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(4)
        page_layout.addWidget(QLabel("第", page_group))
        page_layout.addWidget(self.page)
        page_layout.addWidget(QLabel("页", page_group))
        row.addWidget(self.previous)
        row.addWidget(page_group)
        row.addWidget(self.next)
        layout.addLayout(row)
        self.previous.clicked.connect(lambda: self._request_offset(-1))
        self.next.clicked.connect(lambda: self._request_offset(1))
        self.page.lineEdit().returnPressed.connect(lambda: self._request_offset(0))
        self.page.stepped.connect(self.page_requested.emit)
        self.reset()

    def input_page(self) -> int:
        self.page.interpretText()
        return self.page.value()

    def _request_offset(self, offset: int) -> None:
        target = self.input_page() + offset
        self.page_requested.emit(min(self.page.maximum(), max(self.page.minimum(), target)))

    def set_page(self, page: int) -> None:
        with QSignalBlocker(self.page):
            self.page.setValue(page)

    def reset(self, message: str = "请先选择项目") -> None:
        self.set_page(1)
        self.status.setText(message)
        self.status.setToolTip("")
        for widget in (self.previous, self.next, self.page):
            widget.setEnabled(False)

    def loading(self, page: int) -> None:
        self.reset(f"正在加载第 {page} 页…")
        self.set_page(page)

    def show_result(self, page: int, count: int, *, paginated: bool = True) -> None:
        self.set_page(page)
        self.previous.setEnabled(paginated and page > 1)
        self.next.setEnabled(paginated and count >= self.PAGE_SIZE and page < self.page.maximum())
        self.page.setEnabled(paginated)
        if not paginated:
            message = f"指定词条的历史 · {count} 条记录（此查询不分页）"
        elif not count:
            message = "没有匹配的历史记录" if page == 1 else f"第 {page} 页没有更多记录，可返回上一页"
        else:
            message = f"第 {page} 页 · 本页 {count} 条记录"
        self.status.setText(message)
        self.status.setToolTip("")

    def show_error(self, page: int, message: str, *, paginated: bool = True) -> None:
        self.show_result(page, 0, paginated=paginated)
        self.status.setText(f"第 {page} 页加载失败，请点击查询或刷新重试。\n{message}")
        self.status.setToolTip(message)
