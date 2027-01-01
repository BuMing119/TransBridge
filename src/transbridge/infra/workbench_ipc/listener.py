# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own one private pipe and its short-lived credentials on the launch worker."""

import logging
from secrets import token_bytes
from threading import Lock
from time import monotonic, time

from .discovery import publish, revoke
from .pipe import PipeServer

_LOG = logging.getLogger(__name__)


class Listener:
    def __init__(self, session, report):
        self._session = session
        self._report = report
        self._server = None
        self._published = False
        self._status_lock = Lock()

    def _failed(self):
        # The window queues close() on the same worker as start(). Revoke now,
        # even if publishing the credential has not yet returned on that worker.
        with self._status_lock:
            if not self._session.grant.revoked.is_set():
                self._session.grant.revoked.set()
                self._report("连接失败，请检查本机凭据和管道访问权限后重试。")

    def start(self):
        grant = self._session.grant
        if grant.revoked.is_set():
            return
        try:
            secret = token_bytes(32)
            self._server = PipeServer(
                grant.id,
                secret,
                self._session.handle,
                on_connect=self._session.connected,
                on_disconnect=self._session.disconnected,
                on_failure=self._failed,
            )
            self._server.start()
            if grant.revoked.is_set():
                return
            publish(grant.id, secret, time() + grant.deadline - monotonic())
            self._published = True
        except Exception as exc:
            _LOG.warning("Workbench listener unavailable (%s)", type(exc).__name__)
            self.close()
            self._failed()
            return
        with self._status_lock:
            if not grant.revoked.is_set():
                self._report("等待连接")

    def close(self):
        try:
            if self._server is not None:
                self._server.close()
                self._server = None
        finally:
            if self._published:
                try:
                    revoke(self._session.grant.id)
                except OSError as exc:
                    _LOG.warning("Workbench credential cleanup failed (%s)", type(exc).__name__)
                    self._report("已撤权，本机凭据清理失败，请检查系统权限。")
                else:
                    self._published = False
