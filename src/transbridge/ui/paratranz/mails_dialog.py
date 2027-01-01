# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
MailsDialog: 私信（Mails）对话框，左侧对话列表 + 右侧消息流。
"""

from contextlib import closing

from PyQt6 import sip
from PyQt6.QtCore import QSignalBlocker, Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from transbridge.paratranz.api.paratranz_mails_api import ParatranzMailsAPI
from transbridge.paratranz.management_queries import message_records
from transbridge.ui.foundation.components import ElidedLabel, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.paratranz_feedback import rejected, service_feedback

from ..workers import ApiWorker, ParaTranzOperation, get_http_error_bus
from ._ui_primitives import style_paratranz_button, style_paratranz_input, style_paratranz_list
from .delivery_review import DeliveryReview, MessageAccount
from .mail_presentation import mail_contacts, mail_row


class MailsDialog(QDialog):
    _INBOX_PAGE_SIZE = 100
    _CONVERSATION_PAGE_SIZE = 50

    @classmethod
    def for_account(cls, ctx, parent):
        """Resume unsent drafts only within the same desktop window and verified account."""
        owner = MessageAccount.capture(ctx).draft_owner()
        for dialog in parent.findChildren(cls, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if dialog._ctx is ctx and dialog._closed and dialog._account.draft_owner() == owner:
                dialog._closed = False
                dialog._suspended = True
                dialog._account_changed(None)
                return dialog
        return cls(ctx, parent)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._account = MessageAccount.capture(ctx)
        self._suspended = False
        self._workers: list[ApiWorker] = []
        self._current_uid: int | None = None
        self._current_name: str = ""
        self._my_uid = (ctx.current_user or {}).get("id")
        self._mail_gen = 0
        self._conv_gen = 0
        self._mails: list[dict] = []
        self._mails_page = 0
        self._has_more_mails = False
        self._messages: list[dict] = []
        self._before: int | None = None
        self._retry_before: int | None = None
        self._drafts: dict[int, str] = {}
        self._sending_uids: set[int] = set()
        self._closed = False
        self.setWindowTitle("私信")
        self.resize(820, 560)
        self._init_ui()
        self.finished.connect(self._on_finished)
        for signal in ("user_changed", "config_changed"):
            if (changed := getattr(ctx, signal, None)) is not None:
                changed.connect(self._account_changed)
        self._load_mails()

    def _active(self):
        return not sip.isdeleted(self) and not self._closed and self._account.matches(self._ctx)

    def _mail_worker(self, request, release, *, recipient=None):
        account = self._account

        def unauthorized(message):
            release(message)
            if self._active() and account is self._account:
                self._login_btn.show()

        return ApiWorker(
            ParaTranzOperation(self._ctx.config, request, unauthorized, private_mail=True, recipient_id=recipient)
        )

    def _start_worker(self, worker):
        self._workers.append(worker)
        if (finished := getattr(worker, "finished", None)) is not None:
            finished.connect(lambda: self._workers.remove(worker))
        worker.start()

    def _account_changed(self, _):
        if self._closed:
            return
        if self._suspended:
            account = MessageAccount.capture(self._ctx)
            if self._active() or (account.user_id and account.draft_owner() == self._account.draft_owner()):
                self._account = account
                self._suspended = False
                self._login_btn.hide()
                self._refresh_btn.setEnabled(True)
                self._new_btn.setEnabled(True)
                self._send_input.show()
                self._load_mails()
                uid = self._current_uid
                if uid is not None:
                    self._current_uid = None
                    self._activate_conversation(uid, self._current_name)
                    self._load_conversation(uid)
                else:
                    self._conversation_status.clear()
        elif not self._active():
            self._suspended = True
            self._login_btn.hide()
            self._refresh_btn.setEnabled(False)
            self._new_btn.setEnabled(False)
            self._mail_gen += 1
            self._conv_gen += 1
            if self._current_uid is not None:
                self._drafts[self._current_uid] = self._send_input.toPlainText()
            self._conv_list.clear()
            self._clear_messages()
            self._conv_label.set_full_text("")
            self._conv_label.setToolTip("")
            self._conversation_status.setText("账号已切换，原对话已隐藏。")
            self._send_input.clear()
            self._send_input.hide()
            self._review.select(None, False)
            self._more_mails_btn.setEnabled(False)
            self._more_messages_btn.setEnabled(False)
            self._retry_btn.hide()

    def _init_ui(self):
        layout = QVBoxLayout(self)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setProperty("tbParaTranzSplitter", True)
        splitter.setChildrenCollapsible(False)

        # 左侧：对话列表
        left = QWidget()
        left.setMinimumWidth(180)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self._refresh_btn = refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(lambda: self._load_mails())
        self._new_btn = new_btn = QPushButton("新建私信")
        new_btn.clicked.connect(self._new_mail)
        for button in (refresh_btn, new_btn):
            style_paratranz_button(button)
            button.setAutoDefault(False)
        toolbar.addWidget(refresh_btn)
        toolbar.addStretch()
        toolbar.addWidget(new_btn)
        left_layout.addLayout(toolbar)
        self._conv_list = QListWidget()
        style_paratranz_list(self._conv_list)
        self._conv_list.currentItemChanged.connect(self._on_conv_clicked)
        left_layout.addWidget(self._conv_list, stretch=1)
        self._more_mails_btn = QPushButton("加载更多对话")
        style_paratranz_button(self._more_mails_btn)
        self._more_mails_btn.setAutoDefault(False)
        self._more_mails_btn.clicked.connect(lambda: self._load_mails(page=self._mails_page + 1))
        left_layout.addWidget(self._more_mails_btn)
        self._login_btn = QPushButton("登录已失效 · 重新登录")
        style_paratranz_button(self._login_btn, SemanticState.PRIMARY)
        self._login_btn.setAutoDefault(False)
        self._login_btn.clicked.connect(lambda: get_http_error_bus().relogin_requested.emit(self._ctx, None))
        self._login_btn.hide()
        left_layout.addWidget(self._login_btn)
        splitter.addWidget(left)

        # 右侧：对话详情
        right = QWidget()
        right.setMinimumWidth(400)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(4, 0, 0, 0)

        self._conv_label = ElidedLabel("（选择联系人查看对话）")
        self._conv_label.setTextFormat(Qt.TextFormat.PlainText)
        conversation_font = QFont(self._conv_label.font())
        conversation_font.setWeight(QFont.Weight.DemiBold)
        self._conv_label.setFont(conversation_font)
        self._conv_label.setAccessibleName("当前私信对话")
        right_layout.addWidget(self._conv_label)
        self._conversation_status = QLabel("")
        self._conversation_status.setWordWrap(True)
        self._conversation_status.setTextFormat(Qt.TextFormat.PlainText)
        right_layout.addWidget(self._conversation_status)
        message_actions = QHBoxLayout()
        message_actions.addStretch()
        self._more_messages_btn = QPushButton("加载更早消息")
        self._more_messages_btn.setEnabled(False)
        self._more_messages_btn.clicked.connect(lambda: self._load_conversation(self._current_uid, before=self._before))
        self._retry_btn = QPushButton("重试加载")
        self._retry_btn.clicked.connect(lambda: self._load_conversation(self._current_uid, before=self._retry_before))
        for button in (self._more_messages_btn, self._retry_btn):
            style_paratranz_button(button)
            button.setAutoDefault(False)
            message_actions.addWidget(button)
        self._retry_btn.hide()
        right_layout.addLayout(message_actions)

        # 消息流（滚动区域，最新消息在底部）
        self._msg_scroll = QScrollArea()
        self._msg_scroll.setWidgetResizable(True)
        self._msg_container = QWidget()
        self._msg_layout = QVBoxLayout(self._msg_container)
        self._msg_layout.addStretch()
        self._msg_scroll.setWidget(self._msg_container)
        right_layout.addWidget(self._msg_scroll, stretch=3)

        # 发送区
        right_layout.addWidget(QLabel("消息："))
        self._send_input = QTextEdit()
        self._send_input.setAcceptRichText(False)
        style_paratranz_input(self._send_input)
        self._send_input.setPlaceholderText("支持 Markdown")
        self._send_input.setEnabled(False)
        right_layout.addWidget(self._send_input, stretch=1)

        send_row = QHBoxLayout()
        send_row.addStretch()
        self._send_btn = QPushButton("发送")
        style_paratranz_button(self._send_btn, SemanticState.PRIMARY)
        self._send_btn.setAutoDefault(False)
        self._send_btn.setEnabled(False)
        self._send_btn.clicked.connect(self._send_message)
        self._review = DeliveryReview(
            self._send_btn,
            subject="私信是否已送达",
            action="查看会话",
            refresh=lambda: self._load_conversation(self._current_uid),
        )
        right_layout.addWidget(self._review)
        send_row.addWidget(self._send_btn)
        right_layout.addLayout(send_row)

        splitter.addWidget(right)
        splitter.setSizes([240, 560])
        layout.addWidget(splitter)

    def _load_mails(self, *, page: int = 1):
        if not self._active():
            return
        config = self._account.snapshot()
        self._mail_gen += 1
        gen = self._mail_gen
        self._more_mails_btn.setEnabled(False)

        def _fetch():
            api = ParatranzMailsAPI(token=config.token, config=config)
            try:
                payload = api.list_mails(page=page, page_size=self._INBOX_PAGE_SIZE)
                message_records(payload)
                return payload
            finally:
                api.close()

        def _on_done(payload):
            if not self._active() or self._mail_gen != gen:
                return
            mails = message_records(payload)
            page_count = payload.get("pageCount") if isinstance(payload, dict) else None
            self._mails_page = page
            self._has_more_mails = page < page_count if type(page_count) is int else len(mails) >= self._INBOX_PAGE_SIZE
            self._more_mails_btn.setEnabled(self._has_more_mails)
            if page == 1:
                self._mails.clear()
            self._mails.extend(mails)
            self._on_mails_loaded(self._mails)

        def _auth_failed(_):
            if self._active() and self._mail_gen == gen:
                self._more_mails_btn.setEnabled(self._has_more_mails)

        def _on_error(error):
            _auth_failed(error)
            if self._active() and self._mail_gen == gen:
                QMessageBox.warning(self, "加载失败", error)

        w = self._mail_worker(_fetch, _auth_failed)
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        self._start_worker(w)

    def _on_mails_loaded(self, mails: list):
        scrollbar = self._conv_list.verticalScrollBar()
        scroll_position = scrollbar.value()
        with QSignalBlocker(self._conv_list):
            self._conv_list.clear()
            for info in mail_contacts(mails, self._my_uid):
                last = info["last"]
                name = info["name"]
                preview = str(last.get("content") or "")
                unread_count = last.get("unreadCount")
                unread = unread_count > 0 if type(unread_count) is int else last.get("status") == 0
                heading = f"{'[未读] ' if unread else ''}{name}"
                item = QListWidgetItem(f"{heading}\n{' '.join(preview.splitlines())}")
                item.setToolTip(literal_tooltip(f"{heading}\n{preview}"))
                item.setData(Qt.ItemDataRole.UserRole, {"uid": info["uid"], "name": name})
                self._conv_list.addItem(item)
                if info["uid"] == self._current_uid:
                    self._conv_list.setCurrentItem(item)
        scrollbar.setValue(scroll_position)

    def _on_conv_clicked(self, item: QListWidgetItem | None, _previous=None):
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if data is None:
            return
        uid = data["uid"]
        name = data["name"]
        self._activate_conversation(uid, name)
        self._load_conversation(uid)

    def _activate_conversation(self, uid: int, name: str):
        if self._current_uid is not None:
            self._drafts[self._current_uid] = self._send_input.toPlainText()
        self._conv_gen += 1
        self._current_uid = uid
        self._current_name = name
        self._conv_label.set_full_text(name)
        self._conv_label.setToolTip(literal_tooltip(name))
        self._send_input.setPlainText(self._drafts.get(uid, ""))
        self._send_input.setEnabled(True)
        self._review.select(uid, uid not in self._sending_uids)
        self._messages.clear()
        self._before = None
        self._retry_before = None
        self._more_messages_btn.setEnabled(False)
        self._clear_messages()
        self._conversation_status.clear()
        self._retry_btn.hide()

    def _load_conversation(self, uid: int | None, *, before: int | None = None):
        if not self._active() or uid is None or uid != self._current_uid:
            return
        config = self._account.snapshot()
        self._conv_gen += 1
        gen = self._conv_gen
        self._conversation_status.setText("正在加载更早消息…" if before is not None else "正在加载对话…")
        self._more_messages_btn.setEnabled(False)
        self._retry_btn.hide()

        def _fetch():
            api = ParatranzMailsAPI(token=config.token, config=config)
            try:
                return message_records(api.get_conversation(uid, before=before, limit=self._CONVERSATION_PAGE_SIZE))
            finally:
                api.close()

        def _on_done(messages):
            if not self._active() or self._conv_gen != gen:
                return
            self._on_conversation_loaded(messages, before=before)

        def _on_error(error):
            if self._active() and self._conv_gen == gen:
                self._conversation_status.setText(f"加载对话失败：{error}")
                self._retry_before = before
                self._retry_btn.show()

        w = self._mail_worker(_fetch, _on_error)
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        self._start_worker(w)

    def _clear_messages(self):
        while self._msg_layout.count() > 1:
            it = self._msg_layout.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()

    def _on_conversation_loaded(self, page, *, before: int | None):
        page_by_id = {msg["id"]: msg for msg in page if type(msg.get("id")) is int and msg["id"] > 0}
        if before is not None:
            older = {msg_id: msg for msg_id, msg in page_by_id.items() if msg_id < before}
            self._messages.extend(older.values())
            self._before = min(older) if older and len(page) >= self._CONVERSATION_PAGE_SIZE else None
        elif page_by_id.keys() & {msg.get("id") for msg in self._messages}:
            # A refresh after sending can overlap already loaded history.
            self._messages = [msg for msg in self._messages if msg.get("id") not in page_by_id] + page
        else:
            self._messages = page
            self._before = min(page_by_id) if page_by_id and len(page) >= self._CONVERSATION_PAGE_SIZE else None
        self._more_messages_btn.setEnabled(self._before is not None)
        self._render_messages(keep_position=before is not None)

    def _render_messages(self, *, keep_position: bool):
        scrollbar = self._msg_scroll.verticalScrollBar()
        offset_from_bottom = scrollbar.maximum() - scrollbar.value() if keep_position else 0
        self._clear_messages()
        my_uid = self._my_uid
        # 按时间升序排列（最新消息在底部）
        msgs = sorted(self._messages, key=lambda msg: (msg.get("createdAt") or "", msg.get("id") or 0))
        self._conversation_status.setText(f"共 {len(msgs)} 条消息" if msgs else "（暂无消息）")
        self._retry_btn.hide()
        for msg in msgs:
            wrapper = mail_row(msg, outgoing=msg.get("from") == my_uid)
            # 插入到 stretch 之前，保持时间顺序从上到下
            self._msg_layout.insertWidget(self._msg_layout.count() - 1, wrapper)

        generation = self._conv_gen

        def _restore_scroll():
            if self._active() and self._conv_gen == generation:
                # QScrollArea recomputes its range when the content layout's new
                # height reaches it. The zero timer can run before that request.
                self._msg_layout.activate()
                self._msg_container.adjustSize()
                scrollbar.setValue(scrollbar.maximum() - offset_from_bottom)

        QTimer.singleShot(0, _restore_scroll)

    def _send_message(self):
        if not self._active() or self._current_uid is None or self._current_uid in self._sending_uids:
            return
        if self._review.pending(self._current_uid):
            return
        draft = self._send_input.toPlainText()
        content = draft.strip()
        if not content:
            return
        config = self._account.snapshot()
        to_uid = self._current_uid
        name = self._current_name
        self._drafts[to_uid] = draft
        self._sending_uids.add(to_uid)
        self._send_btn.setEnabled(False)

        def _send():
            with closing(ParatranzMailsAPI(token=config.token, config=config)) as api:
                return api.send_mail(to_uid, content)

        def _on_done(_):
            self._sending_uids.discard(to_uid)
            if self._drafts.get(to_uid) == draft:
                self._drafts.pop(to_uid, None)
            if self._active() and self._current_uid == to_uid:
                if self._send_input.toPlainText() == draft:
                    self._send_input.clear()
                self._send_btn.setEnabled(True)
                self._load_conversation(to_uid)

        def _auth_failed(_):
            self._sending_uids.discard(to_uid)
            if self._active() and self._current_uid == to_uid:
                self._send_btn.setEnabled(True)

        def _on_error(error):
            _auth_failed(error)
            if sip.isdeleted(self):
                return
            if not rejected(error):
                self._review.uncertain(to_uid, error)
            elif self._active() and self._current_uid == to_uid:
                QMessageBox.warning(self, "私信未发送", f"发给 {name} 的私信未发送。{service_feedback(error)}")

        w = self._mail_worker(_send, _auth_failed, recipient=to_uid)
        w.result.connect(_on_done)
        w.exception.connect(_on_error)
        self._start_worker(w)

    def _new_mail(self):
        if not self._active():
            return
        uid_str, ok = QInputDialog.getText(self, "新建私信", "输入对方用户 ID（整数）：")
        if not self._active() or not ok or not uid_str.strip():
            return
        try:
            uid = int(uid_str.strip())
        except ValueError:
            QMessageBox.warning(self, "输入错误", "用户 ID 必须是整数")
            return
        with QSignalBlocker(self._conv_list):
            self._conv_list.setCurrentRow(-1)
        self._activate_conversation(uid, f"用户 {uid}（新对话）")
        self._conversation_status.setText("新对话，输入消息后发送。")

    def _on_finished(self, _result):
        if not self._suspended and self._current_uid is not None:
            self._drafts[self._current_uid] = self._send_input.toPlainText()
        self._review.select(None, False)
        self._closed = True
        self._mail_gen += 1
        self._conv_gen += 1
