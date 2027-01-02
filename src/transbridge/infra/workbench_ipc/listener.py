# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own a private pipe and its credentials for one window or one workbench launch."""

import logging
from secrets import token_bytes
from threading import Lock

from .discovery import publish, revoke
from .pipe import PipeServer

_LOG = logging.getLogger(__name__)


class Listener:
    def __init__(self, session, report, *, window=False, owner=None, availability=None):
        self._session = session
        self._window = window
        self._grant = session if window else session.grant
        self._report = report
        self._server = None
        self._published = False
        self._status_lock = Lock()
        self._owner = owner
        self._availability = availability
        self._secret = token_bytes(32)

    def _connected(self):
        if self._availability is not None:
            self._availability.connected()
        if not self._window:
            self._session.connected()

    def _disconnected(self):
        try:
            if not self._window:
                self._session.disconnected()
        finally:
            if self._availability is not None:
                self._availability.disconnected()

    def _failed(self):
        # The window queues close() on the same worker as start(). Revoke now,
        # even if publishing the credential has not yet returned on that worker.
        with self._status_lock:
            if not self._grant.revoked.is_set():
                self._grant.revoked.set()
                self._report("连接失败，请检查本机凭据和管道访问权限后重试。")

    def start(self):
        grant = self._grant
        if grant.revoked.is_set():
            return
        try:
            self._server = PipeServer(
                grant.id,
                self._secret,
                self._session.handle,
                on_connect=self._connected,
                on_disconnect=self._disconnected,
                on_failure=self._failed,
            )
            self._server.start()
            if grant.revoked.is_set() or self._published:
                return
            if self._window:
                publish(grant.id, self._secret, window=True)
            elif self._owner is not None:
                publish(grant.id, self._secret, owner=self._owner)
            else:
                publish(grant.id, self._secret)
            self._published = True
        except Exception as exc:
            _LOG.warning("Workbench listener unavailable (%s)", type(exc).__name__)
            self.close()
            self._failed()
            return
        with self._status_lock:
            if not grant.revoked.is_set():
                self._report("等待连接")

    def suspend(self):
        """Only release the pipe thread and handle. The original credential stays registered."""
        if self._server is not None:
            self._server.close()
            self._server = None

    def close(self):
        try:
            self.suspend()
        finally:
            if self._published:
                try:
                    if self._window:
                        revoke(self._grant.id, window=True)
                    else:
                        revoke(self._grant.id)
                except OSError as exc:
                    _LOG.warning("Workbench credential cleanup failed (%s)", type(exc).__name__)
                    self._report("已撤权，本机凭据清理失败，请检查系统权限。")
                else:
                    self._published = False
