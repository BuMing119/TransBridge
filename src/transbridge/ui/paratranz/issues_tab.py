# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""IssuesTab: 讨论（Issues）标签页，左侧列表 + 右侧详情。"""

from contextlib import closing

from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabBar,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from transbridge.paratranz.api.paratranz_issues_api import ParatranzIssuesAPI
from transbridge.paratranz.management_queries import message_records, read_issue_detail
from transbridge.ui.foundation.components import ElidedLabel, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.paratranz_feedback import rejected, service_feedback

from ..workers import ApiWorker, ParaTranzOperation
from ._ui_primitives import style_paratranz_button, style_paratranz_input, style_paratranz_list
from .delivery_review import DeliveryReview, MessageAccount
from .new_issue_dialog import NewIssueDialog


class IssuesTab(QWidget):
    _PAGE_SIZE = 50

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._project_id: int | None = None
        self._current_issue: dict | None = None
        self._status_filter = 0  # 0=open, 1=closed
        self._page = 1
        self._gen = 0
        self._detail_gen = 0
        self._access_ok = True
        self._account = MessageAccount.capture(ctx)
        self._drafts = {}
        self._busy_issues = set()
        self._closed = False
        self._init_ui()
        ctx.project_selected.connect(self._on_project_changed)
        ctx.paratranz_permissions_changed.connect(self._refresh_permissions)
        if (changed := getattr(ctx, "user_changed", None)) is not None:
            changed.connect(self._account_changed)

    def _active(self):
        return not sip.isdeleted(self) and not self._closed and self._account.matches(self._ctx)

    def _account_changed(self, _):
        if not self._account.matches(self._ctx):
            self._on_project_changed(self._ctx.current_project)

    def closeEvent(self, event):
        self._closed = True
        self._gen += 1
        self._detail_gen += 1
        super().closeEvent(event)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setProperty("tbParaTranzSplitter", True)

        # 左侧：列表
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)

        tab_row = QHBoxLayout()
        self._tab_bar = QTabBar()
        self._tab_bar.setProperty("tbParaTranzSegmented", True)
        self._tab_bar.setDrawBase(False)
        self._tab_bar.addTab("讨论中")
        self._tab_bar.addTab("已关闭")
        self._tab_bar.currentChanged.connect(self._on_status_changed)
        tab_row.addWidget(self._tab_bar, stretch=1)
        left_layout.addLayout(tab_row)

        toolbar = QHBoxLayout()
        refresh_btn = QPushButton("刷新")
        style_paratranz_button(refresh_btn)
        refresh_btn.clicked.connect(lambda: self.load_issues())
        self._new_btn = QPushButton("新建讨论")
        style_paratranz_button(self._new_btn, SemanticState.PRIMARY)
        self._new_btn.clicked.connect(self._create_issue)
        toolbar.addWidget(refresh_btn)
        toolbar.addStretch()
        toolbar.addWidget(self._new_btn)
        left_layout.addLayout(toolbar)

        self._list = QListWidget()
        style_paratranz_list(self._list)
        self._list.currentItemChanged.connect(self._on_issue_clicked)
        left_layout.addWidget(self._list, stretch=1)
        self._list_status = QLabel("选择项目查看讨论")
        self._list_status.setProperty("tbParaTranzMuted", True)
        self._list_status.setTextFormat(Qt.TextFormat.PlainText)
        self._list_status.setWordWrap(True)
        left_layout.addWidget(self._list_status)
        paging = QHBoxLayout()
        self._previous_btn = QPushButton("上一页")
        self._next_btn = QPushButton("下一页")
        for button in (self._previous_btn, self._next_btn):
            style_paratranz_button(button)
            button.setEnabled(False)
            paging.addWidget(button)
        paging.addStretch()
        self._previous_btn.clicked.connect(lambda: self.load_issues(page=self._page - 1))
        self._next_btn.clicked.connect(lambda: self.load_issues(page=self._page + 1))
        left_layout.addLayout(paging)

        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self._title_lbl = ElidedLabel("（选择一个讨论查看详情）")
        self._title_lbl.setTextFormat(Qt.TextFormat.PlainText)
        title_font = QFont(self._title_lbl.font())
        title_font.setPointSizeF(max(11.0, title_font.pointSizeF() + 1.0))
        title_font.setWeight(QFont.Weight.DemiBold)
        self._title_lbl.setFont(title_font)
        self._title_lbl.setFixedHeight(self._title_lbl.fontMetrics().height() + 4)
        self._title_lbl.setAccessibleName("讨论标题")
        self._close_btn = QPushButton("关闭讨论")
        style_paratranz_button(self._close_btn)
        self._close_btn.clicked.connect(self._toggle_close)
        title_row.addWidget(self._title_lbl, stretch=1)
        title_row.addWidget(self._close_btn)
        right_layout.addLayout(title_row)

        self._content_view = QTextEdit()
        self._content_view.setReadOnly(True)
        self._content_view.setPlaceholderText("选择左侧讨论查看正文与回复")
        self._content_view.setMaximumHeight(120)
        style_paratranz_input(self._content_view)
        right_layout.addWidget(self._content_view)

        replies_heading = QLabel("回复列表")
        replies_heading.setProperty("tbParaTranzMuted", True)
        right_layout.addWidget(replies_heading)
        self._replies_view = QTextEdit()
        self._replies_view.setReadOnly(True)
        self._replies_view.setPlaceholderText("暂无回复内容")
        style_paratranz_input(self._replies_view)
        right_layout.addWidget(self._replies_view, stretch=1)
        self._detail_retry = QPushButton("重试加载回复")
        style_paratranz_button(self._detail_retry)
        self._detail_retry.clicked.connect(self._load_issue_detail)
        self._detail_retry.hide()
        right_layout.addWidget(self._detail_retry, alignment=Qt.AlignmentFlag.AlignRight)

        reply_heading = QLabel("发送回复")
        reply_heading.setProperty("tbParaTranzMuted", True)
        right_layout.addWidget(reply_heading)
        self._reply_input = QTextEdit()
        self._reply_input.setMaximumHeight(70)
        self._reply_input.setPlaceholderText("支持 Markdown")
        style_paratranz_input(self._reply_input)
        right_layout.addWidget(self._reply_input)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._reply_btn = QPushButton("发送回复")
        style_paratranz_button(self._reply_btn, SemanticState.PRIMARY)
        self._reply_btn.clicked.connect(self._send_reply)
        self._review = DeliveryReview(
            self._reply_btn, subject="回复是否已发布", action="查看回复", refresh=self._load_issue_detail
        )
        right_layout.addWidget(self._review)
        btn_row.addWidget(self._reply_btn)
        right_layout.addLayout(btn_row)

        splitter.addWidget(right)
        splitter.setSizes([280, 700])
        layout.addWidget(splitter)

        self._set_detail_enabled(False)

    def _set_detail_enabled(self, enabled: bool):
        self._reply_input.setEnabled(enabled)
        self._close_btn.setEnabled(enabled)
        self._review.select(self._issue_key(), enabled)

    def _set_title(self, title: str) -> None:
        self._title_lbl.set_full_text(title)
        self._title_lbl.setToolTip(literal_tooltip(title))
        self._title_lbl.setAccessibleDescription(title)

    def _on_status_changed(self, idx: int):
        self._status_filter = idx
        self.load_issues(page=1)

    def _on_project_changed(self, project):
        self._gen += 1
        self._clear_detail()
        self._account = MessageAccount.capture(self._ctx)
        self._project_id = project.get("id") if project else None
        self._page = 1
        self._list.clear()
        self._list_status.setText("选择项目查看讨论" if not project else "")
        self._previous_btn.setEnabled(False)
        self._next_btn.setEnabled(False)
        self._access_ok = True

        if project and self._project_id:
            issue_mode = project.get("issueMode", 0)
            is_admin = self._ctx.is_admin()
            is_member = self._ctx.is_member()

            if issue_mode == 2 and not is_admin:
                self._access_ok = False
                self._set_title("⚠ 讨论权限为私密，仅管理员可见")
            elif issue_mode == 1 and not is_member:
                self._access_ok = False
                self._set_title("⚠ 讨论权限为内部，仅项目成员可见")

            self._new_btn.setEnabled(self._access_ok)
            if self._access_ok:
                self.load_issues()
        else:
            self._new_btn.setEnabled(False)

    def _refresh_permissions(self):
        project = self._ctx.current_project
        if not project or project.get("id") != self._project_id:
            return
        mode = project.get("issueMode", 0)
        allowed = mode == 0 or (self._ctx.is_member() if mode == 1 else self._ctx.is_admin())
        if allowed != self._access_ok:
            self._on_project_changed(project)

    def load_issues(self, *, page: int | None = None):
        if not self._active() or not self._project_id or not self._access_ok:
            return
        config = self._account.snapshot()
        pid = self._project_id
        status = self._status_filter
        self._page = page if page is not None else self._page
        page = self._page
        self._gen += 1
        gen = self._gen
        self._clear_detail()
        self._list.clear()
        self._list_status.setText(f"正在加载第 {page} 页讨论…")
        self._previous_btn.setEnabled(False)
        self._next_btn.setEnabled(False)

        def _fetch():
            api = ParatranzIssuesAPI(token=config.token, config=config)
            try:
                payload = api.list_issues(pid, status=status, page=page, page_size=self._PAGE_SIZE)
                message_records(payload)
                return payload
            finally:
                api.close()

        def _on_done(payload):
            if not self._active() or self._gen != gen:
                return
            self._on_issues_loaded(payload)

        def _on_error(error):
            if self._active() and self._gen == gen:
                self._list_status.setText(f"第 {page} 页加载失败：{error}")
                self._previous_btn.setEnabled(page > 1)

        w = ApiWorker(ParaTranzOperation(self._ctx.config, _fetch, _on_error))
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        w.start()
        self._workers.append(w)

    def _on_issues_loaded(self, payload):
        issues = message_records(payload)
        page_count = payload.get("pageCount") if isinstance(payload, dict) else None
        has_next = self._page < page_count if type(page_count) is int else len(issues) >= self._PAGE_SIZE
        self._previous_btn.setEnabled(self._page > 1)
        self._next_btn.setEnabled(has_next)
        self._list.clear()
        message = f"第 {self._page} 页 · {len(issues)} 个讨论" if issues else f"第 {self._page} 页暂无讨论"
        self._list_status.setText(message)
        for issue in issues:
            title = issue.get("title", "（无标题）")
            item = QListWidgetItem(title)
            item.setToolTip(literal_tooltip(item.text()))
            item.setData(Qt.ItemDataRole.UserRole, issue)
            self._list.addItem(item)

    def _issue_key(self):
        if self._project_id is None or not self._current_issue:
            return None
        return self._account.draft_owner(), self._project_id, self._current_issue.get("id")

    def _clear_detail(self):
        key = self._issue_key()
        if key is not None:
            self._drafts[key] = self._reply_input.toPlainText()
        self._detail_gen += 1
        self._current_issue = None
        self._set_title("（选择一个讨论查看详情）")
        self._content_view.clear()
        self._replies_view.clear()
        self._reply_input.clear()
        self._detail_retry.hide()
        self._set_detail_enabled(False)

    def _on_issue_clicked(self, item: QListWidgetItem | None, _previous=None):
        self._clear_detail()
        if item is None:
            return
        issue = item.data(Qt.ItemDataRole.UserRole)
        if not issue or type(issue.get("id")) is not int or issue["id"] <= 0:
            self._set_title("此讨论缺少有效编号，无法打开。")
            return
        self._current_issue = issue
        self._set_title(str(issue.get("title", "—")))
        self._content_view.setPlainText(issue.get("content", "") or "")
        key = self._issue_key()
        self._reply_input.setPlainText(self._drafts.get(key, ""))
        self._set_detail_enabled(key not in self._busy_issues)
        is_closed = issue.get("status", 0) == 1
        self._close_btn.setText("重开讨论" if is_closed else "关闭讨论")
        self._load_issue_detail()

    def _load_issue_detail(self):
        if not self._active() or not self._current_issue or not self._project_id or not self._access_ok:
            return
        config = self._account.snapshot()
        pid = self._project_id
        iid = self._current_issue.get("id")
        self._detail_gen += 1
        detail_gen = self._detail_gen
        self._replies_view.setPlainText("正在加载回复…")
        self._detail_retry.hide()

        def _fetch():
            with closing(ParatranzIssuesAPI(token=config.token, config=config)) as api:
                return read_issue_detail(api, pid, iid)

        def _on_detail(detail):
            if not self._active() or self._detail_gen != detail_gen:
                return
            activities = detail.get("activities") or []
            text = ""
            for act in activities:
                user = act.get("user") or {}
                name = user.get("nickname", "—") if isinstance(user, dict) else "—"
                content = act.get("content", "")
                created = str(act.get("createdAt", ""))[:10]
                text += f"[{created}] {name}:\n{content}\n\n"
            self._replies_view.setPlainText(text or "（暂无回复）")

        def _on_error(error):
            if self._active() and self._detail_gen == detail_gen:
                self._replies_view.setPlainText(f"加载回复失败：{error}")
                self._detail_retry.show()

        w = ApiWorker(ParaTranzOperation(self._ctx.config, _fetch, _on_error))
        w.result.connect(_on_detail)
        w.error.connect(_on_error)
        w.start()
        self._workers.append(w)

    def _send_reply(self):
        key = self._issue_key()
        if (
            not self._active()
            or key is None
            or not self._access_ok
            or key in self._busy_issues
            or self._review.pending(key)
        ):
            return
        draft = self._reply_input.toPlainText()
        content = draft.strip()
        if not content:
            return
        config = self._account.snapshot()
        pid = self._project_id
        iid = self._current_issue.get("id")
        self._drafts[key] = draft
        self._busy_issues.add(key)
        self._set_detail_enabled(False)

        def _reply():
            with closing(ParatranzIssuesAPI(token=config.token, config=config)) as api:
                return api.reply_issue(pid, iid, content)

        def _on_done(_):
            self._finish_issue_operation(key)
            if self._drafts.get(key) == draft:
                self._drafts.pop(key, None)
            if self._active() and self._issue_key() == key:
                if self._reply_input.toPlainText() == draft:
                    self._reply_input.clear()
                self._load_issue_detail()

        def _on_error(error):
            self._finish_issue_operation(key)
            if sip.isdeleted(self) or self._closed:
                return
            if not rejected(error):
                self._review.uncertain(key, error)
            elif self._active() and self._issue_key() == key:
                QMessageBox.warning(self, "回复未发送", f"讨论 {iid} 的回复未发送。{service_feedback(error)}")

        w = ApiWorker(ParaTranzOperation(self._ctx.config, _reply, lambda _: self._finish_issue_operation(key)))
        w.result.connect(_on_done)
        w.exception.connect(_on_error)
        w.start()
        self._workers.append(w)

    def _toggle_close(self):
        key = self._issue_key()
        if not self._active() or key is None or not self._access_ok or key in self._busy_issues:
            return
        issue = self._current_issue
        is_closed = issue.get("status", 0) == 1
        new_status = 0 if is_closed else 1
        config = self._account.snapshot()
        pid = self._project_id
        iid = self._current_issue.get("id")
        self._busy_issues.add(key)
        self._set_detail_enabled(False)

        def _toggle():
            api = ParatranzIssuesAPI(token=config.token, config=config)
            return api.update_issue(pid, iid, {"status": new_status})

        def _on_done(_):
            self._finish_issue_operation(key)
            issue["status"] = new_status
            if self._active() and self._issue_key() == key:
                self.load_issues()

        def _on_error(error):
            self._finish_issue_operation(key)
            if self._active() and self._issue_key() == key:
                QMessageBox.warning(self, "更新讨论状态", error)

        op = ParaTranzOperation(
            self._ctx.config, _toggle, lambda _: self._finish_issue_operation(key), write_target="讨论状态是否已更新"
        )
        w = ApiWorker(op)
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        w.start()
        self._workers.append(w)

    def _finish_issue_operation(self, key):
        self._busy_issues.discard(key)
        if self._active() and self._issue_key() == key:
            self._set_detail_enabled(self._access_ok)

    def _create_issue(self):
        pid = self._project_id
        if not self._active() or not pid or not self._access_ok:
            return
        account = self._account
        dlg = NewIssueDialog(self)
        if (
            not dlg.exec()
            or not self._active()
            or account is not self._account
            or self._project_id != pid
            or not self._access_ok
        ):
            return
        data = dlg.get_data()
        config = account.snapshot()

        def _create():
            api = ParatranzIssuesAPI(token=config.token, config=config)
            return api.create_issue(pid, data["title"], data["content"])

        def current():
            return self._active() and account is self._account and self._project_id == pid

        w = ApiWorker(ParaTranzOperation(self._ctx.config, _create, write_target="讨论是否已创建"))
        w.result.connect(lambda _: self.load_issues(page=1) if current() else None)
        w.error.connect(lambda e: QMessageBox.warning(self, "新建讨论", e) if current() else None)
        w.start()
        self._workers.append(w)
