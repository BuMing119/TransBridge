# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Account-scoped Nexus releases. Opening or refreshing never repeats a write."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSignalBlocker, Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QBoxLayout, QDialog, QHBoxLayout, QListWidget, QVBoxLayout, QWidget

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.journal import ReleaseJournal, ReleaseRecord
from transbridge.ui.foundation.components import WrappingLabel, make_separator
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .fomod_summary import coverage_rows, review_notices
from .history_row import STATES, STEPS, HistoryRowDelegate, history_item, outcome, page_title, when
from .manual_review import ManualReviewDialog
from .presentation import PageTitle, action, badge, heading, human_size, note, page_layout, section, set_badge
from .release_review import ReleaseReview, review_rows

if TYPE_CHECKING:
    from transbridge.application.nexus.release import ReleaseService
    from transbridge.config.nexus import NexusConfig


def _file_options(record: ReleaseRecord) -> str:
    metadata = record.intent.plan().metadata
    return "、".join(
        label
        for label, selected in (
            ("归档旧版本", metadata.archive_previous),
            ("同步页面版本号", metadata.sync_version),
        )
        if selected
    )


def _detail_fields(record: ReleaseRecord) -> Iterator[tuple[str, str]]:
    plan = record.intent.plan()
    scope, metadata = plan.scope, plan.metadata
    yield "账号", plan.account.name
    yield "汉化包", f"{Path(plan.archive.path).name} · {human_size(plan.archive.size)}"
    if plan.archive.fomod is not None:
        yield from coverage_rows(plan.archive.fomod)
        if notices := review_notices(plan.archive.fomod):
            yield "审校提醒", "\n".join(notices)
    elif scope.project_id:
        yield "工程编号", scope.project_id
        yield "翻译版本编号", scope.translation_version or "未记录"
        yield "方案编号", scope.scheme_id or "默认"
        if scope.adapted_versions:
            yield "适用的原版", "、".join(f"{key} / {version}" for key, version in scope.adapted_versions)
    else:
        yield "来源", "本地汉化包，未关联工程"
    page = plan.selection.page
    yield "汉化页面", page.url
    file_id = record.file_id or (plan.selection.file.file_id if plan.selection.file else "")
    if file_id:
        yield "文件编号", file_id
    if record.version_id:
        yield "版本编号", record.version_id
    if options := _file_options(record):
        yield "发布选项", options
    for step in record.steps:
        if step.detail:
            yield STEPS[step.step], step.detail
    if metadata.changelog:
        yield "更新日志", metadata.changelog
    if metadata.summary is not None:
        yield "页面简介", metadata.summary
    if metadata.page_description is not None:
        yield "页面正文", metadata.page_description


def _next_action(record: ReleaseRecord, *, expired: bool) -> tuple[str, str]:
    """Explain what the next click can do, without inferring a remote outcome."""
    step = record.next_step
    if not step:
        return "", ""
    if record.status == "unknown":
        message = {
            "upload": "还不确定汉化包是否上传成功。",
            "file": "还不确定文件是否已发布。",
            "changelog": "汉化包已发布，更新日志还需核实。",
            "page": "汉化包已发布，页面修改还需核实。",
        }[step.step]
        return message + "检查结果不会重新提交。", ""
    if expired:
        if record.status == "pending":
            return "账号已重新连接。检查后可重新选择汉化包。", "重新检查"
        return "账号已重新连接，请重新选择汉化包。", ""
    if record.state("file") == "done":
        if step.step == "changelog":
            also_page = record.state("page") == "pending"
            return "汉化包已发布，更新日志未保存。", "保存日志和页面" if also_page else "保存更新日志"
        return "汉化包已发布，页面修改未保存。", "更新页面"
    if record.status == "pending":
        message = "汉化包还没有发布。"
    elif record.status == "cancelled":
        message = "发布已取消，文件未发布。"
    else:
        message = "汉化包没有上传成功。" if step.step == "upload" else "已上传汉化包，文件未发布。"
    if options := _file_options(record):
        message += f"发布时会{options}。"
    return message, "重试" if record.status == "failed" else "继续发布"


class HistoryPage(QWidget):
    def __init__(
        self,
        parent: QWidget | None,
        *,
        jobs,
        config: NexusConfig,
        journal: Callable[[], ReleaseJournal],
        service: Callable[[], ReleaseService],
        on_settings: Callable[[], None] | None = None,
        on_open_release: Callable[[], None] | None = None,
    ):
        super().__init__(parent)
        self._jobs = jobs
        self._config = config
        self._journal = journal
        self._service = service
        self._epoch = 0
        self._busy = False
        self._run_id = ""
        self._dialog: QDialog | None = None
        self._generation = config.generation
        self._on_settings = on_settings
        self._on_open_release = on_open_release

        layout = page_layout(self)
        top = QHBoxLayout()
        top.addWidget(PageTitle("发布记录", "clock-hour-3"), 1)
        self._refresh = action("刷新", lambda: self.refresh(), icon="refresh", quiet=True)
        top.addWidget(self._refresh)
        layout.addLayout(top)
        self._notice = note()
        layout.addWidget(self._notice)

        self._empty, empty = section(hero=True)
        self._empty_title = heading("")
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.addWidget(self._empty_title)
        self._connect = action("连接账号", on_settings, icon="user", primary=True)
        self._first = action("发布汉化包", on_open_release, icon="cloud-upload", primary=True)
        for button in (self._connect, self._first):
            empty.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._empty)

        self._body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._body.setSpacing(18)
        self._records = QListWidget()
        self._records.setObjectName("startCenterProjectList")
        self._records.setAccessibleName("发布记录")
        self._records.setItemDelegate(HistoryRowDelegate(self._records))
        self._records.setUniformItemSizes(True)
        self._records.setMouseTracking(True)
        self._records.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._records.currentItemChanged.connect(self._selection_changed)
        self._body.addWidget(self._records, alignment=Qt.AlignmentFlag.AlignTop)
        self._summary, card = section(hero=True)
        self._build_summary(card)
        self._body.addWidget(self._summary, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(self._body)
        layout.addStretch()
        self.reset()

    def _build_summary(self, card: QVBoxLayout) -> None:
        top = QHBoxLayout()
        self._state = badge()
        self._time = note()
        self._time.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self._state)
        top.addWidget(self._time, 1)
        card.addLayout(top)
        self._page_name = heading("")
        self._file = WrappingLabel()
        self._hint = note()
        card.addWidget(self._page_name)
        card.addWidget(self._file)
        card.addWidget(self._hint)

        actions = FilterFlowLayout()
        actions.setSpacing(6)
        self._verify = action("检查结果", lambda: self._operate("verify"), icon="refresh", primary=True)
        self._manual = action("手动核对", lambda: self._operate("resolve"), quiet=True)
        self._resume = action("重试", lambda: self._operate("resume"), icon="cloud-upload", primary=True)
        self._restart = action("重新选择", self._on_open_release, icon="package", primary=True)
        self._web = action("查看汉化页面", self._open_page, icon="cloud", quiet=True)
        for button in (self._verify, self._resume, self._restart, self._web, self._manual):
            actions.addWidget(button)
        card.addLayout(actions)
        card.addWidget(make_separator())
        self._steps = {}
        for step, text in STEPS.items():
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(WrappingLabel(text), 1)
            time = note()
            time.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            state = badge()
            line.addWidget(time, 1)
            line.addWidget(state)
            card.addWidget(row)
            self._steps[step] = row, time, state

        self._toggle = action("查看详情", None, icon="list-details", quiet=True)
        self._toggle.setCheckable(True)
        self._toggle.toggled.connect(self._expand)
        card.addWidget(self._toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        self._details = QWidget()
        self._fields = QVBoxLayout(self._details)
        self._fields.setContentsMargins(0, 0, 0, 0)
        card.addWidget(self._details)
        self._details.hide()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._reflow()

    def _reflow(self) -> None:
        compact = self.width() < 740
        self._body.setDirection(QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        self._body.setStretch(0, 0 if compact else 2)
        self._body.setStretch(1, 0 if compact else 3)
        if self._records.count():
            rows = min(self._records.count(), 3 if compact else 7)
            height = rows * self._records.sizeHintForRow(0) + 2 * self._records.frameWidth()
            self._records.setMinimumHeight(height)
            self._records.setMaximumHeight(height)

    def _expand(self, expanded: bool) -> None:
        self._toggle.setText("收起详情" if expanded else "查看详情")
        self._toggle.setAccessibleName(self._toggle.text())
        while self._fields.count():
            old = self._fields.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        record = self._selected()
        if expanded and record:
            fields = QWidget()
            grid = review_rows(tuple(_detail_fields(record)))
            grid.setContentsMargins(0, 0, 0, 0)
            fields.setLayout(grid)
            self._fields.addWidget(fields)
        self._details.setVisible(expanded and record is not None)

    def _message(self, text: str) -> None:
        self._notice.setText(text)
        self._notice.setVisible(bool(text))

    def _empty_state(self, text: str, *, connect: bool = False, release: bool = False) -> None:
        self._empty.setVisible(bool(text))
        self._empty_title.setText(text)
        self._connect.setText("切换账号" if self._config.account else "连接账号")
        self._connect.setVisible(connect and self._on_settings is not None)
        self._first.setVisible(release and self._on_open_release is not None)

    def reset(self) -> None:
        self._epoch += 1
        if self._dialog is not None:
            self._dialog.reject()
        self._generation = self._config.generation
        self._run_id = ""
        self._busy = False
        self._populate((), None)
        self._message("")
        if not self._config.account:
            self._empty_state("连接账号后，可查看这台电脑上的发布记录。", connect=True)
        else:
            self._empty_state("")

    def refresh(self, *, run_id: str = "") -> None:
        if self._config.generation != self._generation or not self._config.account:
            self.reset()
        if not self._config.account:
            return
        self._run_id = run_id
        if not self._busy:
            self._read()

    def _read(self, message: str = "") -> None:
        self._epoch += 1
        epoch = self._epoch
        account = self._config.account
        run_id = self._run_id
        selected = self._selected()
        self._message("正在读取发布记录…")
        self._empty_state("")
        self._populate((), None)
        self._refresh.setEnabled(False)

        def read(_cancelled, _progress):
            journal = self._journal()
            return journal.by_run(account.account_id, run_id) if run_id else journal.list_records(account.account_id)

        def loaded(records: tuple[ReleaseRecord, ...]) -> None:
            if not self._current(epoch):
                return
            notice = ""
            if records:
                label = "本次发布" if run_id else "全部记录"
                notice = f"{account.name} · {label} · {len(records)} 条"
            elif run_id:
                self._empty_state("这个账号下没有这次发布的记录。", connect=True)
            else:
                self._empty_state(f"{account.name} 还没有发布记录。", release=True)
            self._message(message or notice)
            self._populate(records, selected)

        def failed(reason: str) -> None:
            if self._current(epoch):
                self._message(reason)
                self._refresh.setEnabled(True)

        self._jobs.submit("读取发布记录", read, loaded, failed)

    def _current(self, epoch: int) -> bool:
        return epoch == self._epoch and self._generation == self._config.generation

    def _populate(self, records: tuple[ReleaseRecord, ...], selected: ReleaseRecord | None) -> None:
        position = 0
        with QSignalBlocker(self._records):
            self._records.clear()
            for row, record in enumerate(records):
                self._records.addItem(history_item(record))
                if selected and selected.release_id == record.release_id:
                    position = row
            if records:
                self._records.setCurrentRow(position)
        self._records.setVisible(len(records) > 1)
        self._reflow()
        self._selection_changed()

    def _selected(self) -> ReleaseRecord | None:
        item = self._records.currentItem()
        if item and self._generation == self._config.generation:
            return item.data(Qt.ItemDataRole.UserRole)
        return None

    def _selection_changed(self) -> None:
        record = self._selected()
        self._toggle.setChecked(False)
        self._refresh.setText("全部记录" if self._run_id else "刷新")
        self._refresh.setVisible(self._config.account is not None)
        self._refresh.setEnabled(self._config.account is not None and not self._busy)
        self._records.setEnabled(not self._busy)
        self._summary.setVisible(record is not None)
        if record is None:
            for field in (self._state, self._time, self._page_name, self._file, self._hint):
                field.clear()
            return
        plan = record.intent.plan()
        set_badge(self._state, *outcome(record))
        self._time.setText(when(record.created_at))
        self._page_name.setText(page_title(plan.selection.page))
        self._file.setText(f"{plan.metadata.name} · {plan.metadata.version}")
        for key, (row, time, state) in self._steps.items():
            step = next((entry for entry in record.steps if entry.step == key), None)
            row.setVisible(step is not None)
            if step:
                time.setText(when(step.updated_at)[-5:] if step.state != "pending" else "")
                time.setToolTip(when(step.updated_at) if step.state != "pending" else "")
                set_badge(state, *STATES[step.state])
        unknown = record.status == "unknown"
        expired = record.state("file") != "done" and plan.scope.generation != self._generation
        message, caption = _next_action(record, expired=expired)
        step = record.next_step
        if not expired and step and step.state == "failed" and step.detail:
            message += "\n" + (step.detail if len(step.detail) <= 100 else "请展开详情查看原因。")
        self._hint.setVisible(bool(message) and not self._busy)
        self._hint.setText(message)
        self._resume.setText(caption)
        restart = expired and not unknown and not caption and self._on_open_release is not None
        for button, visible in (
            (self._resume, bool(caption)),
            (self._verify, unknown),
            (self._manual, unknown),
            (self._restart, restart),
        ):
            button.setEnabled(visible and not self._busy)
            button.setVisible(visible)

    def _open_page(self) -> None:
        record = self._selected()
        if record and not QDesktopServices.openUrl(QUrl(record.intent.plan().selection.page.url)):
            self._message("无法打开浏览器，请在 Nexus Mods 网站按页面编号查找。")

    def _operate(self, action: str) -> None:
        record = self._selected()
        if not record or self._busy or record.next_step is None:
            return
        epoch = self._epoch
        decision = {}
        if action == "resolve":
            dialog = ManualReviewDialog(self, record, STEPS[record.next_step.step])
            self._dialog = dialog
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            self._dialog = None
            decision = dialog.decision()
            dialog.deleteLater()
            if not accepted or not self._current(epoch) or record != self._selected():
                return
        elif (
            action == "resume"
            and record.state("file") == "done"
            and record.intent.plan().scope.generation != self._generation
        ):
            self._dialog = ReleaseReview(self, record, supplement=True)
            accepted = self._dialog.exec() == QDialog.DialogCode.Accepted
            self._dialog = None
            if not accepted or not self._current(epoch) or record != self._selected():
                return
        try:
            service = self._service()
        except NexusError as exc:
            self._message(str(exc))
            return
        self._busy = True
        self._selection_changed()
        title = {"resolve": "保存核对结果", "verify": "检查发布结果", "resume": self._resume.text()}[action]
        self._message(f"正在{title}…")

        def work(cancelled, progress):
            identifiers = {"run_id": progress.run_id, "expected_run_id": record.run_id}
            if action == "verify":
                return service.verify(record.release_id, **identifiers)
            if action == "resolve":
                return service.resolve(
                    record.release_id, expected_step=record.next_step.step, **identifiers, **decision
                )
            return service.resume(
                record.release_id,
                cancelled=cancelled,
                progress=progress,
                expected_step=record.next_step.step,
                **identifiers,
            )

        def finish(message: str) -> None:
            if self._current(epoch):
                self._busy = False
                self._read(message)

        def completed(result: ReleaseRecord) -> None:
            if action == "verify" and result.status == "unknown":
                finish("还不能确定发布结果。请打开汉化页面，核对后选择“手动核对”。")
            elif action == "resolve":
                finish("已保存核对结果。")
            else:
                finish("")

        self._jobs.submit(title, work, completed, finish, job_type="nexus.release")
