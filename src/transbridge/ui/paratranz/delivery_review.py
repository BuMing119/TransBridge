# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Hold a message for manual verification without inferring delivery from matching text."""

from copy import copy
from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from transbridge.ui.paratranz_feedback import service_feedback
from transbridge.ui.workers import ParaTranzRequestConnection

from ._ui_primitives import style_paratranz_button


@dataclass(frozen=True, repr=False)
class MessageAccount:
    connection: ParaTranzRequestConnection
    user_id: int | None

    @classmethod
    def capture(cls, ctx):
        return cls(ParaTranzRequestConnection.capture(ctx.config), cls._user_id(ctx))

    @staticmethod
    def _user_id(ctx):
        if hasattr(ctx, "current_user"):
            return (ctx.current_user or {}).get("id")
        return getattr(ctx.config, "user_id", None)

    def matches(self, ctx):
        return self.connection.matches(ctx.config) and self.user_id == self._user_id(ctx)

    def snapshot(self):
        config = self.connection.config
        return config.copy_for_execution() if hasattr(config, "copy_for_execution") else copy(config)

    def draft_owner(self):
        # A refreshed login for a known user may recover their own drafts.
        return self.connection.endpoint, self.user_id if self.user_id else self.connection.started


class DeliveryReview(QWidget):
    def __init__(self, send_button, *, subject, action, refresh):
        super().__init__()
        self._send_button = send_button
        self._subject = subject
        self._pending = {}
        self._key = None
        self._enabled = False
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.check = QPushButton(action)
        self.check.clicked.connect(refresh)
        self.checked = QPushButton("已核对")
        self.checked.setToolTip("解除发送限制，不会发送或清空草稿。")
        self.checked.clicked.connect(self._acknowledge)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.status, 1)
        for button in (self.check, self.checked):
            style_paratranz_button(button)
            button.setAutoDefault(False)
            row.addWidget(button)
        self.hide()

    def pending(self, key):
        return key in self._pending

    def uncertain(self, key, error):
        self._pending[key] = f"{service_feedback(error)}还不能确认{self._subject}。"
        if self._key == key:
            self.select(key, self._enabled)

    def select(self, key, enabled):
        self._key, self._enabled = key, enabled
        self.status.setText(self._pending.get(key, ""))
        self.setVisible(self.pending(key))
        self._send_button.setEnabled(enabled and not self.pending(key))

    def _acknowledge(self):
        self._pending.pop(self._key, None)
        self.select(self._key, self._enabled)
