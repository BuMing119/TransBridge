# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Synchronization workbench composed from bounded review and result views."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from PyQt6.QtCore import Qt, QThreadPool, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from transbridge.application.contracts import JobRef
from transbridge.application.tasks import JobSnapshot, JobState
from transbridge.application.tasks.activity import TaskActivityViewState
from transbridge.application.terminology_sync.models import TerminologySyncMode
from transbridge.application.terminology_sync.use_case import TerminologySyncPlanStaleError
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState

from .sync_copy import MAPPING_ACTIONS, STATUS_LABELS, error_text, impact_text, label, target_text
from .sync_details import SyncDetailsTable, plan_rows
from .sync_dispatch import SyncCall, SyncSignals
from .sync_inbound_view import SyncInboundReviewPanel
from .sync_presenter import TerminologySyncPresenter, TerminologySyncViewState


@dataclass(frozen=True, slots=True)
class TerminologySyncActionDescriptor:
    mode: TerminologySyncMode
    label: str
    accessible_name: str
    description: str


SYNC_ACTIONS = (
    TerminologySyncActionDescriptor(
        TerminologySyncMode.BACKUP,
        "备份已发布版本",
        "备份当前项目术语已发布版本到 ParaTranz",
        "仅把当前已发布术语版本备份到已验证的 ParaTranz 目标。",
    ),
    TerminologySyncActionDescriptor(
        TerminologySyncMode.BIDIRECTIONAL,
        "双向同步",
        "双向同步当前项目术语与 ParaTranz",
        "同时核对本地和远端变化。下载的变化需要复核，不会自动发布。",
    ),
)


class TerminologySyncView(Protocol):
    def render_sync(self, state: TerminologySyncViewState) -> None: ...


class TerminologySyncPanel(QFrame):
    """Mount workflow controls while the presenter owns application state."""

    draft_committed = pyqtSignal(object)

    def __init__(self, presenter: TerminologySyncPresenter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.presenter = presenter
        self._cancel_handler: Callable[[JobRef], JobSnapshot] | None = None
        self.setProperty("tbTerminologySoftCard", True)
        self.setAccessibleName("ParaTranz 术语备份与双向同步")
        self._pool = QThreadPool.globalInstance()
        self._signals = SyncSignals()
        self._signals.completed.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self._signals.failed.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self._signals.activity.connect(self.render_activity, Qt.ConnectionType.QueuedConnection)
        self.destroyed.connect(self._signals.close)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        title = QLabel("ParaTranz 备份与双向同步", self)
        title.setProperty("tbTerminologySectionTitle", True)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        self.summary.hide()
        self.target = QLabel(self)
        self.target.hide()
        self.target.setWordWrap(True)
        self.target.setAccessibleName("本次同步目标")
        self.confirmation = QLabel(self)
        self.confirmation.hide()
        self.confirmation.setWordWrap(True)
        self.confirmation.setAccessibleName("远端变更确认说明")
        for dynamic_label in (self.summary, self.target, self.confirmation):
            dynamic_label.setTextFormat(Qt.TextFormat.PlainText)
        for widget in (title, self.summary, self.target, self.confirmation):
            layout.addWidget(widget)
        self.backup_button = QPushButton("备份已发布版本…", self)
        self.backup_button.setAccessibleName(SYNC_ACTIONS[0].accessible_name)
        self.bidirectional_button = QPushButton("双向同步…", self)
        self.bidirectional_button.setAccessibleName(SYNC_ACTIONS[1].accessible_name)
        self.activate_button = QPushButton("关联当前翻译版本", self)
        self.decline_button = QPushButton("保留原关联", self)
        self.confirm_button = QPushButton("确认以上变化并同步", self)
        self.execute_button = QPushButton("开始同步", self)
        self.inbound_button = QPushButton("复核远端变化", self)
        self.retry_button = QPushButton("重试失败项", self)
        self.retry_button.setAccessibleName("重试已确定失败的术语同步项")
        self.reconcile_button = QPushButton("核对未知远端结果", self)
        self.reconcile_button.setAccessibleName("核对术语同步中未知的远端结果")
        self.cancel_button = QPushButton("停止同步", self)
        for buttons in (
            (self.backup_button, self.bidirectional_button, self.inbound_button),
            (self.activate_button, self.decline_button),
            (self.confirm_button, self.execute_button, self.retry_button, self.reconcile_button, self.cancel_button),
        ):
            row = QHBoxLayout()
            for button in buttons:
                ComponentStyle.apply_static(button, ComponentKind.BUTTON)
                row.addWidget(button)
            row.addStretch(1)
            layout.addLayout(row)
        ComponentStyle.apply_state(self.execute_button, SemanticState.PRIMARY)
        ComponentStyle.apply_state(self.confirm_button, SemanticState.PRIMARY)
        for button in (
            self.activate_button,
            self.decline_button,
            self.confirm_button,
            self.execute_button,
            self.retry_button,
            self.reconcile_button,
            self.cancel_button,
        ):
            button.hide()
        self.plan_details = SyncDetailsTable("逐项同步影响", ("操作", "变更前", "变更后", "原因 / 影响"), self)
        self.result_details = SyncDetailsTable("执行逐项结果", ("术语", "操作", "结果", "原因 / 建议"), self)
        for details in (self.plan_details, self.result_details):
            details.hide()
            layout.addWidget(details)
        self.inbound_review = SyncInboundReviewPanel(
            presenter,
            lambda pending, call: self._run(pending, call),
            lambda error: self._failed(error),
            self,
        )
        layout.addWidget(self.inbound_review)
        self.inbound_review.draft_committed.connect(self.draft_committed)
        # Keep the mounted panel's existing public review controls available to hosts.
        self.inbound_section = self.inbound_review
        self.inbound_notice = self.inbound_review.notice
        self.inbound_selector = self.inbound_review.selector
        self.inbound_table = self.inbound_review.table
        self.previous_inbound_button = self.inbound_review.previous_button
        self.next_inbound_button = self.inbound_review.next_button
        self.inbound_page_label = self.inbound_review.page_label
        self.preview_inbound_button = self.inbound_review.preview_button
        self.commit_inbound_button = self.inbound_review.commit_button

        self.backup_button.clicked.connect(lambda: self._plan(TerminologySyncMode.BACKUP))
        self.bidirectional_button.clicked.connect(lambda: self._plan(TerminologySyncMode.BIDIRECTIONAL))
        self.activate_button.clicked.connect(self._activate)
        self.decline_button.clicked.connect(lambda: self.render_sync(self.presenter.decline_replacement()))
        self.confirm_button.clicked.connect(
            lambda: self._run("execute", lambda: self.presenter.submit_review(confirm=True))
        )
        self.execute_button.clicked.connect(
            lambda: self._run("execute", lambda: self.presenter.submit_review(confirm=False))
        )
        self.inbound_button.clicked.connect(lambda: self._run("inbound", self.presenter.load_inbound))
        self.retry_button.clicked.connect(lambda: self._run("retry", self.presenter.retry))
        self.reconcile_button.clicked.connect(lambda: self._run("reconcile", self.presenter.reconcile))
        self.cancel_button.clicked.connect(self._cancel)
        self.plan_details.page_requested.connect(self._page_plan)

    def set_cancel_handler(self, handler: Callable[[JobRef], JobSnapshot]) -> None:
        self._cancel_handler = handler
        self._render_cancel(self.presenter.state)

    def render_sync(self, state: TerminologySyncViewState) -> None:
        if self._signals.closed:
            return
        self._set_busy(state.busy)
        message = _summary_text(state)
        if state.review_changed and state.job_ref is None:
            message = "同步目标或术语已变化，请重新核对。" + message
        self._set_summary(message)
        target = getattr(state.summary, "target", None) or getattr(state.preflight, "target", None)
        self.target.setText(target_text(target))
        self.target.setVisible(target is not None or state.summary is not None)
        self.confirmation.setText(state.confirmation_copy or "")
        self.confirmation.setVisible(state.confirmation_copy is not None and state.job_ref is None)
        show_activate = state.preflight is not None and state.preflight.can_activate
        self.activate_button.setVisible(show_activate)
        self.activate_button.setEnabled(show_activate and not state.busy)
        replacing = state.preflight is not None and state.preflight.requires_replacement
        self.decline_button.setVisible(replacing)
        self.decline_button.setEnabled(replacing and not state.busy)
        if show_activate:
            self.activate_button.setText(MAPPING_ACTIONS[state.preflight.mapping_status])
        confirm = state.can_review and not state.can_execute
        self.confirm_button.setVisible(confirm)
        self.confirm_button.setEnabled(confirm)
        self.execute_button.setVisible(state.can_execute)
        self.execute_button.setEnabled(state.can_execute)
        self.retry_button.setVisible(state.retry_token is not None)
        self.retry_button.setEnabled(state.can_retry)
        self.reconcile_button.setVisible(state.retry_token is not None and bool(state.retry_token.unknown_item_ids))
        self.reconcile_button.setEnabled(state.can_reconcile)
        self._render_cancel(state)
        self.plan_details.setVisible(state.summary is not None)
        self.plan_details.set_page(
            plan_rows(state.items),
            offset=state.plan_offset,
            total=state.plan_total,
            previous=state.plan_offset > 0,
            following=state.next_cursor is not None,
            busy=state.busy,
        )
        self.result_details.setVisible(state.result is not None)
        self.result_details.set_projection(state.result_projection, busy=state.busy)
        self.inbound_review.render(state)

    def render_activity(self, activity: TaskActivityViewState) -> None:
        if self._signals.closed:
            return
        ref = JobRef(activity.job_id, activity.owner.owner_id, activity.run_id)
        if not self.presenter.observe_activity(ref, activity.state, terminal=activity.is_terminal):
            return
        self._set_summary(f"{activity.display_context.title}：{label(activity.state, STATUS_LABELS)}")
        self._set_busy(not activity.is_terminal)
        self._render_cancel(self.presenter.state)
        if activity.is_terminal:
            self._run("result", lambda: self.presenter.complete_job(ref))

    @property
    def activity_sink(self) -> Callable[[TaskActivityViewState], None]:
        return self._signals.post_activity

    def dispose(self) -> None:
        if self._signals.closed:
            return
        self._signals.close()
        self._signals.completed.disconnect(self._completed)
        self._signals.failed.disconnect(self._failed)
        self._signals.activity.disconnect(self.render_activity)

    def _plan(self, mode: TerminologySyncMode) -> None:
        self.inbound_review.remember_page()
        self._run("plan", lambda: self.presenter.prepare(mode))

    def _activate(self) -> None:
        mode = self.presenter.state.mode
        if mode is not None:
            self._run("activate", lambda: self.presenter.prepare(mode, activate=True))

    def _page_plan(self, direction: int) -> None:
        self._run("page", self.presenter.load_previous_page if direction < 0 else self.presenter.load_next_page)

    def _cancel(self) -> None:
        ref, handler = self.presenter.state.job_ref, self._cancel_handler
        if ref is not None and handler is not None:
            self._run("cancel", lambda: self.presenter.update_job(handler(ref)))

    def _render_cancel(self, state: TerminologySyncViewState) -> None:
        active = state.job_state in (JobState.QUEUED, JobState.RUNNING, JobState.PAUSED, JobState.CANCELLING)
        self.cancel_button.setVisible(self._cancel_handler is not None and state.job_ref is not None and active)
        self.cancel_button.setText("正在停止…" if state.job_state is JobState.CANCELLING else "停止同步")
        self.cancel_button.setEnabled(state.job_state is not JobState.CANCELLING)

    def _run(self, pending: str, call) -> None:
        if self._signals.closed:
            return
        self._set_busy(True)
        messages = {
            "plan": "正在核对同步目标和术语变化…",
            "inbound": "正在读取待复核远端变化…",
            "preview-inbound": "正在预览草稿变更…",
            "commit-inbound": "正在提交到待发布草稿…",
            "page": "正在读取同步明细…",
            "activate": "正在关联当前翻译版本…",
            "cancel": "正在请求停止同步…",
        }
        if pending in messages:
            self._set_summary(messages[pending])
        self._pool.start(SyncCall(call, self._signals))

    def _set_summary(self, text: str) -> None:
        self.summary.setText(text)
        self.summary.setVisible(bool(text))

    def _completed(self, value: object) -> None:
        if self._signals.closed:
            return
        if isinstance(value, TerminologySyncViewState):
            current = self.presenter.state
            if value.job_ref is not None and current.job_ref is not None and value.job_ref != current.job_ref:
                return
            self.render_sync(current if isinstance(self.presenter, TerminologySyncPresenter) else value)
        elif isinstance(value, JobRef):
            self._run("result", lambda: self.presenter.complete_job(value))
        else:
            self._set_busy(False)

    def _failed(self, error: object) -> None:
        if self._signals.closed:
            return
        report = getattr(self.presenter, "report_error", None)
        state = (
            report(error) if callable(report) else replace(self.presenter.state, busy=False, error=error_text(error))
        )
        self.render_sync(state)

    def _set_busy(self, busy: bool) -> None:
        for button in (self.backup_button, self.bidirectional_button, self.activate_button, self.inbound_button):
            button.setEnabled(not busy)
        self.inbound_review.set_busy(busy)
        if busy:
            for button in (
                self.confirm_button,
                self.decline_button,
                self.execute_button,
                self.retry_button,
                self.reconcile_button,
                self.plan_details.previous_button,
                self.plan_details.next_button,
            ):
                button.setEnabled(False)

    def _preview_inbound(self) -> None:
        self.inbound_review.preview()


def _summary_text(state: TerminologySyncViewState) -> str:
    if state.error:
        return f"操作未完成：{state.error}"
    if state.result is not None:
        projection = state.result_projection
        counts, detail = projection.counts, projection.detail
        prefix = "同步完成"
        if projection.partial:
            prefix = "同步部分完成" if counts.get("succeeded", 0) + counts.get("reconciled", 0) else "同步未完成"
        if state.job_state is JobState.CANCELLED:
            prefix = "同步已停止；已确认的成功项会保留"
        if state.result.reconcile_required:
            prefix = "同步结果含未知远端状态，必须先核对"
        recovery = "；可重试失败项，成功项不会重复执行。" if state.can_retry else "。"
        return f"{prefix}：{detail}{recovery}请在下方查看逐项结果。"
    if state.job_state in (JobState.FAILED, JobState.CANCELLED):
        prefix = "同步失败" if state.job_state is JobState.FAILED else "同步已停止"
        if state.failure is not None and state.failure.code == TerminologySyncPlanStaleError.code:
            return f"{prefix}。同步目标或术语已变化，请重新核对。"
        return f"{prefix}。未取得逐项结果，请先核对远端内容。"
    if state.job_state is not None:
        return f"同步任务：{label(state.job_state, STATUS_LABELS)}。可关闭窗口，后台任务仍会继续。"
    if state.summary is not None:
        return impact_text(state.summary)
    if state.preflight is not None:
        return "" if state.preflight.available else "；".join(state.preflight.diagnostics)
    return ""


__all__ = ["SYNC_ACTIONS", "TerminologySyncActionDescriptor", "TerminologySyncPanel", "TerminologySyncView"]
