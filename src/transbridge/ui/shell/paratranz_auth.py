# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One user-initiated sign-in action for the current ParaTranz connection."""

from time import monotonic_ns

from PyQt6 import sip
from PyQt6.QtCore import QObject

from transbridge.ui.foundation.components import make_primary_button
from transbridge.ui.workers import get_http_error_bus


class ParaTranzAuthNotice(QObject):
    def __init__(self, host, tools, status_bar, page):
        super().__init__(host)
        self._context = host.context
        self._tools = tools
        self._status_bar = status_bar
        self._page = page
        self._failure = None
        self._verified_at = 0
        self._editing = False
        self._login_attempt = None
        self.button = make_primary_button("ParaTranz 登录已失效 · 重新登录", status_bar)
        status_bar.addPermanentWidget(self.button)
        self.button.hide()
        self.button.clicked.connect(self._open_current)
        bus = get_http_error_bus()
        bus.paratranz_unauthorized.connect(self._failed)
        bus.relogin_requested.connect(self._relogin)
        bus.inline_auth_changed.connect(self._render)
        self._context.config_changed.connect(self._connection_changed)

    def _failed(self, connection):
        if connection.started > self._verified_at and connection.matches(self._context.config):
            self._failure = connection
            self._render(self._context)

    def _connection_changed(self, config):
        if self._failure is not None and not self._failure.matches(config):
            self._failure = None
            self._render(self._context)

    def _render(self, context):
        if context is self._context:
            visible = self._failure is not None and not self._page.has_relogin_action()
            self.button.setVisible(visible)
            self._status_bar.setVisible(visible)

    def _open_current(self):
        if self._failure is not None and self._failure.matches(self._context.config):
            self._relogin(self._context, None)

    def _relogin(self, context, on_verified):
        if context is not self._context or self._editing:
            return
        self._login_attempt = attempt = object()
        self._page.set_project_recovery_pending(on_verified is not None)

        def finished():
            if self._login_attempt is attempt and not sip.isdeleted(self):
                self._login_attempt = None
                self._page.set_project_recovery_pending(False)

        def verified(config, user):
            if self._login_attempt is not attempt or sip.isdeleted(self):
                return
            self._verified_at = monotonic_ns()
            self._failure = None
            self._render(context)
            try:
                if on_verified is not None:
                    on_verified(config, user)
            finally:
                finished()

        self._editing = True
        try:
            self._tools.show_ui_settings("paratranz", on_verified=verified, on_verification_finished=finished)
        except Exception:
            finished()
            raise
        finally:
            self._editing = False
