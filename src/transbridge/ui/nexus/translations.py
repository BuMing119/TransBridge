# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""My translations. Paging, searching and opening the page never make network requests."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import QApplication, QCheckBox, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from transbridge.application.nexus.catalog import CatalogPort
from transbridge.application.nexus.contracts import NexusAccount
from transbridge.application.nexus.reminders import UpdateReminders
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, make_separator
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.translation_progress_legend import TranslationProgressLegend
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .changelog_dialog import ChangelogDialog, open_official_page
from .presentation import PageTitle, action, note, page_layout, section
from .translation_model import TranslationModel, checked_time, row_identity
from .translation_row import TranslationRow

if TYPE_CHECKING:
    from transbridge.application.nexus.checks import CheckResult, CheckRow, NexusChecks


class TranslationsPage(QWidget):
    def __init__(
        self,
        parent,
        *,
        jobs,
        checks: Callable[[], NexusChecks],
        catalog: Callable[[], CatalogPort],
        account: Callable[[], NexusAccount | None],
        on_open: Callable[[str], None],
        on_update: Callable[[CheckRow], None],
        notify: Callable[[str], None],
        on_release: Callable[[str], None] | None = None,
        on_browse: Callable[[], None] | None = None,
        on_settings: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._checks = checks
        self._catalog = catalog
        self._account = account
        self._on_open = on_open
        self._on_update = on_update
        self._on_release = on_release
        self._on_browse = on_browse
        self._on_settings = on_settings
        self._notify = notify
        self._request = 0
        self._cancel: Callable[[], None] | None = None
        self._online_check = False
        self._log_view: ChangelogDialog | None = None
        self.items: list[TranslationRow] = []
        layout = page_layout(self)
        self._build_header(layout)
        self.message = note()
        self.message.setAccessibleName("检查结果")
        layout.addWidget(self.message)
        self._build_list(layout)
        self.empty, empty = section("还没有关联的工程", icon="folder", hero=True)
        self.empty_hint = note()
        empty.addWidget(self.empty_hint)
        self.add = action("选择 Mod", on_browse, icon="plus", primary=True)
        empty.addWidget(self.add, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.empty)
        layout.addStretch()
        self.reset()

    def _build_header(self, layout: QVBoxLayout) -> None:
        header = QHBoxLayout()
        header.addWidget(PageTitle("我的汉化", "language"), 1)
        self.check_all = action("检查全部", lambda: self.refresh(refresh=True), icon="refresh", primary=True)
        self.stop = action("取消检查", self._cancel_check, icon="x")
        self.connect_account = action("连接账号", self._on_settings, icon="user", primary=True)
        for button in (self.connect_account, self.check_all, self.stop):
            header.addWidget(button)
        layout.addLayout(header)

    def _build_list(self, layout: QVBoxLayout) -> None:
        self.panel, content = section()
        metrics = FilterFlowLayout()
        metrics.setSpacing(8)
        self.counts = {}
        for state, icon in (("", "folder"), ("有更新", "download"), ("待发布", "cloud-upload")):
            button = action(state or "全部工程", partial(self._choose_filter, state), icon=icon)
            button.setCheckable(True)
            self.counts[state] = button
            metrics.addWidget(button)
        self.remind = QCheckBox("提醒原版更新")
        self.remind.setChecked(True)
        self.remind.setToolTip("手动检查后提醒。同一窗口内，每个工程的同一原版版本只提醒一次。")
        metrics.addWidget(self.remind)
        content.addLayout(metrics)

        toolbar = FilterFlowLayout(stretch_first=True)
        toolbar.setSpacing(6)
        self.search = QLineEdit()
        self.search.setAccessibleName("搜索工程、文件或版本")
        self.search.setPlaceholderText("搜索工程、文件或版本")
        self.search.setMinimumWidth(self.search.fontMetrics().horizontalAdvance(self.search.placeholderText()) + 44)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.status = ElidedComboBox()
        self.status.setAccessibleName("按状态筛选")
        self.status.addItem("全部状态", "")
        for state in ("有更新", "待发布", "待核实", "未确认", "检查失败", "已适配", "已发布", "已同步", "未关联"):
            self.status.addItem(state, state)
        self.order = ElidedComboBox()
        self.order.setAccessibleName("排列顺序")
        for label, key in (("按工程名称", "name"), ("名称倒序", "desc"), ("按文件名", "source"), ("最近检查", "time")):
            self.order.addItem(label, key)
        for box in (self.status, self.order):
            width = max(box.fontMetrics().horizontalAdvance(box.itemText(i)) for i in range(box.count()))
            box.setMinimumWidth(width + 64)
        self.status.currentIndexChanged.connect(self._filter)
        self.order.currentIndexChanged.connect(self._filter)
        for field in (self.search, self.status, self.order):
            ComponentStyle.apply_static(field, ComponentKind.INPUT)
            toolbar.addWidget(field)
        self.browse = action("关联 Mod", self._on_browse, icon="plus", quiet=True)
        toolbar.addWidget(self.browse)
        content.addLayout(toolbar)

        self.no_match = note("没有匹配的工程。换个关键词或状态试试。")
        content.addWidget(self.no_match)
        self._list = QVBoxLayout()
        self._list.setSpacing(8)
        content.addLayout(self._list)
        self.legend = TranslationProgressLegend()
        self.legend.setWordWrap(True)
        self.legend.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.legend.refresh_palette(QApplication.palette())
        QApplication.instance().paletteChanged.connect(self.legend.refresh_palette)
        content.addWidget(self.legend)
        self._pager = QWidget()
        pager = QHBoxLayout(self._pager)
        pager.setContentsMargins(0, 0, 0, 0)
        self.prev = action("上一页", lambda: self._turn(-1), quiet=True)
        self.next = action("下一页", lambda: self._turn(1), quiet=True)
        self.number = note()
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pager.addWidget(self.prev)
        pager.addWidget(self.number, 1)
        pager.addWidget(self.next)
        content.addWidget(self._pager)
        layout.addWidget(self.panel)

    def reset(self) -> None:
        self._request += 1
        self._online_check = False
        self._cancel = None
        self._reminders = UpdateReminders()
        if self._log_view:
            self._log_view.reject()
        self._model = TranslationModel()
        self._loaded = False
        with QSignalBlocker(self.search), QSignalBlocker(self.status):
            self.search.clear()
            self.status.setCurrentIndex(0)
        self._feedback("" if self._account() else "连接 Nexus Mods 后，可以检查原版更新。")
        self._filter()

    def _feedback(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def _controls(self) -> None:
        online = bool(self._account())
        busy = self._cancel is not None
        populated = bool(self._model.rows)
        self.stop.setVisible(busy and self._online_check)
        self.connect_account.setVisible(not online and self._on_settings is not None)
        self.check_all.setVisible(online and not self._online_check and (populated or not self._loaded))
        self.check_all.setEnabled(online and not busy)
        self.empty.setVisible(self._loaded and not populated and not busy)
        self.empty_hint.setText(
            "选择 Mod，把原版或汉化页面关联到工程。" if online else "连接账号后，即可关联原版和汉化页面。"
        )
        self.add.setVisible(online and self._on_browse is not None)
        self.browse.setVisible(online and self._on_browse is not None)
        self.remind.setVisible(online)
        self.panel.setVisible(populated)
        for item in self.items:
            item.set_busy(busy)

    def _choose_filter(self, state: str) -> None:
        with QSignalBlocker(self.status):
            self.status.setCurrentIndex(self.status.findData(state))
        self._filter()

    def _filter(self, *, new_results: bool = False) -> None:
        status = self.status.currentData()
        self._model.filter(self.search.text(), status, self.order.currentData(), reset_page=not new_results)
        for state, button in self.counts.items():
            value = self._model.project_count(state)
            label = state or "全部工程"
            button.setText(f"{label}  {value if value is not None else '—'}")
            button.setAccessibleName(button.text())
            button.setChecked(status == state)
        self._render()

    def _turn(self, offset: int) -> None:
        self._model.page += offset
        self._render()
        if self.items:
            self.items[0].main.setFocus()

    def _render(self) -> None:
        expanded = {row_identity(item.row) for item in self.items if item.expand.isChecked()}
        self.items.clear()
        while self._list.count():
            widget = self._list.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for row in self._model.visible:
            self._list.addWidget(make_separator(self.panel))
            item = TranslationRow(
                self.panel,
                row,
                title=self._model.title(row),
                invoke=self._invoke,
                online=bool(self._account()),
                can_release=self._on_release is not None,
            )
            if row_identity(row) in expanded:
                item.expand.click()
            self.items.append(item)
            self._list.addWidget(item)
        self.no_match.setVisible(not self.items)
        self.legend.setVisible(
            any(
                item.progress is not None and item.row.proofread is not None and item.row.questionable is not None
                for item in self.items
            )
        )
        self._pager.setVisible(self._model.pages > 1)
        self.number.setText(f"{self._model.page + 1} / {self._model.pages}")
        self.prev.setEnabled(self._model.page > 0)
        self.next.setEnabled(self._model.page + 1 < self._model.pages)
        self._controls()

    def _invoke(self, operation: str, row: CheckRow) -> None:
        if not any(item.row is row for item in self.items):
            return
        if operation == "open":
            self._on_open(row.project_id)
        elif operation == "check":
            file_id = row.track.file_id if row.track else row.target.file_id if row.target else None
            self._run(row.project_id, file_id, refresh=True)
        elif operation == "update":
            self._on_update(row)
        elif operation == "release" and self._on_release:
            self._on_release(row.project_id)
        elif operation == "logs" and row.track:
            self._log_view = ChangelogDialog(self, row=row, jobs=self._jobs, catalog=self._catalog)
            self._log_view.finished.connect(self._log_closed)
            self._log_view.open()
        elif operation in ("upstream", "translation"):
            page = row.track if operation == "upstream" else row.target
            if page and not open_official_page(page):
                self._feedback("无法打开网页，请检查默认浏览器设置。")

    def _log_closed(self) -> None:
        self._log_view = None

    def refresh(self, *, project_id: str | None = None, refresh: bool = False) -> None:
        if self._online_check and not refresh:
            return
        self._run(project_id, None, refresh=refresh)

    def _run(self, project_id: str | None, file_id: str | None, *, refresh: bool) -> None:
        if refresh and not self._account():
            self._feedback("连接 Nexus Mods 后，可以检查原版更新。")
            return
        self._request += 1
        token = self._request
        self._online_check = refresh
        self._feedback("正在检查更新…" if refresh else "正在读取工程…")
        checks = self._checks

        def work(cancelled, progress):
            return checks().run(
                project_id=project_id,
                file_id=file_id,
                cancelled=cancelled,
                progress=lambda done, total: progress("检查工程", done, total),
                refresh=refresh,
            )

        def done(result: CheckResult):
            if not self._finish(token):
                return
            self._loaded = not result.cancelled and not result.errors
            self._model.update(result, project_id, file_id)
            self._filter(new_results=True)
            if result.cancelled:
                message = "已取消检查，保留已完成的结果。"
            elif result.errors:
                message = result.errors[0]
            elif not self._account():
                message = "连接 Nexus Mods 后，可以检查原版更新。" if self._model.rows else ""
            elif refresh and any(row.error for row in result.rows):
                message = "部分工程检查失败，请重试。"
            elif project_id and not result.rows:
                message = "这个工程还没有关联 Mod。"
            else:
                message = ""
            self._feedback(message)
            if refresh and self.remind.isChecked():
                self._announce(result.rows)

        def failed(message: str):
            if self._finish(token):
                self._feedback(message)
                self._controls()

        cancel = self._jobs.submit("检查原版更新" if refresh else "读取我的汉化", work, done, failed)
        if token == self._request:
            self._cancel = cancel
            self.stop.setEnabled(True)
            self._controls()

    def _finish(self, token: int) -> bool:
        if token != self._request:
            return False
        self._request += 1
        self._cancel = None
        self._online_check = False
        return True

    def _announce(self, rows: tuple[CheckRow, ...]) -> None:
        fresh = self._reminders.collect(rows)
        if fresh:
            count = len({row.project_id for row in fresh})
            latest = max(fresh, key=lambda row: row.checked_at)
            self._notify(f"{count} 个工程的原版有更新 · {checked_time(latest)}")

    def _cancel_check(self) -> None:
        if self._cancel:
            self._feedback("正在取消检查…")
            self.stop.setEnabled(False)
            self._cancel()
