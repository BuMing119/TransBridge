# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Inline recovery for a ParaTranz string query and its filter list."""

from copy import copy
from datetime import datetime, timedelta
from math import ceil

from PyQt6 import sip
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from transbridge.application.ports.paratranz import ExternalServiceError
from transbridge.paratranz.paratranz_client import RetryCooldown
from transbridge.ui.foundation.components import SemanticState
from transbridge.ui.workers import get_http_error_bus

from ._ui_primitives import style_paratranz_button


def connection(config):
    return getattr(config, "base_url", None), config.token, getattr(config, "user_id", None)


class StringQueryFeedback(QWidget):
    waiting = pyqtSignal(int, float)

    def __init__(self, tab):
        super().__init__(tab)
        self.tab = tab
        self._scope = None
        self._cooldown = None
        self._failed_query = None
        self._login_attempt = None
        self.status = QLabel("选择项目查看词条", self)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setAccessibleName("词条查询状态")
        self.login = QPushButton("重新登录", self)
        style_paratranz_button(self.login, SemanticState.PRIMARY)
        self.login.clicked.connect(self._relogin)
        self.cancel = QPushButton("取消", self)
        style_paratranz_button(self.cancel)
        self.cancel.clicked.connect(tab._cancel_query)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.status, 1)
        layout.addWidget(self.cancel)
        layout.addWidget(self.login)
        self.cancel.hide()
        self.login.hide()
        self.waiting.connect(self._show_wait)

    def cooldown(self, config):
        scope = connection(config)
        if scope != self._scope:
            self._scope, self._cooldown = scope, RetryCooldown()
        return self._cooldown

    def clear(self):
        self.cancel.hide()
        self._failed_query = None
        if not self.login.isHidden():
            self.login.hide()
            get_http_error_bus().inline_auth_changed.emit(self.tab._ctx)

    def new_query(self):
        self._login_attempt = None
        self.clear()

    def project_changed(self, project):
        # Saving a new token clears browsing before the verified account arrives.
        if project or self._login_attempt == connection(self.tab._ctx.config):
            self._login_attempt = None
        self.clear()

    def _show_wait(self, generation, seconds):
        if (
            generation != self.tab._strings_gen
            or self._failed_query
            or self._scope != connection(self.tab._ctx.config)
            or not 5 <= seconds <= 60
        ):
            return
        delay = "约 1 分钟" if ceil(seconds) == 60 else f"约 {ceil(seconds)} 秒"
        self.status.setText(f"ParaTranz 请求过于频繁，{delay}后重试")
        self.cancel.show()

    def failed(self, error, query):
        self.cancel.hide()
        if not isinstance(error, ExternalServiceError):
            return False
        if error.status == 401:
            self._failed_query = query.copy()
            self.status.setText("登录已失效")
            self.login.show()
            get_http_error_bus().inline_auth_changed.emit(self.tab._ctx)
            return True
        if error.status == 429 and error.retry_after is not None:
            try:
                retry_at = datetime.now().astimezone() + timedelta(seconds=ceil(error.retry_after))
            except (OverflowError, ValueError):
                self.status.setText("ParaTranz 请求过于频繁，请稍后重试。")
            else:
                self.status.setText(f"ParaTranz 请求过于频繁，可于 {retry_at:%m-%d %H:%M:%S} 重试。")
            return True
        return False

    def _relogin(self):
        tab = self.tab
        ctx = tab._ctx
        if self._failed_query is None or ctx.current_project is None:
            return
        original = connection(ctx.config)
        uid = (ctx.current_user or {}).get("id") or original[2]
        project = copy(ctx.current_project)
        project.pop("_members", None)
        query = self._failed_query.copy()
        file_index = tab._file_combo.findData(query["file_id"])
        filename = tab._file_combo.itemText(file_index) if file_index >= 0 else str(query["file_id"])
        self._login_attempt = original

        def verified(config, user):
            if sip.isdeleted(tab) or self._login_attempt is not original:
                return
            self._login_attempt = None
            if (
                ctx.config is not config
                or getattr(config, "base_url", None) != original[0]
                or not uid
                or user.get("id") != uid
            ):
                return
            current = ctx.current_project
            if current is not None and current.get("id") != project["id"]:
                return
            tab._restored_query = (query, filename)
            if current is None:
                ctx.current_project = project
            else:
                tab._on_project_changed(current)

        get_http_error_bus().relogin_requested.emit(ctx, verified)
