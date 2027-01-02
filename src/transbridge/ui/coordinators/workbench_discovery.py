# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Answer window discovery on an authenticated pipe, without exposing a business session."""

import logging
from threading import Event
from time import monotonic
from uuid import uuid4

from transbridge.infra.workbench_ipc.listener import Listener
from transbridge.sdk._rendezvous import parse_window_request
from transbridge.sdk._reservation import parse_control
from transbridge.sdk.protocol import WorkbenchError, encode_response

from . import agent_workspace

_LOG = logging.getLogger(__name__)


class WindowDiscovery:
    """The Qt thread owns the target ticket. A switch invalidates it even on a round trip."""

    def __init__(self, state, dispatch, worker, *, open_session, retire, control):
        self._state = state
        self._dispatch = dispatch
        self._worker = worker
        self._open = open_session
        self._retire = retire
        self._control = control
        self.id = uuid4().hex
        self.revoked = Event()
        self._ticket = uuid4().hex
        self._binding = state.binding()
        self._detach = state.observe_window(self._change, self.close)
        self._listener = Listener(self, self._report, window=True)
        worker.submit(self._listener.start)

    def _report(self, status):
        if status != "等待连接":
            _LOG.warning("TransBridge window discovery unavailable: %s", status)

    def _change(self, binding):
        self._binding = binding
        self._ticket = uuid4().hex

    def close(self):
        if self._detach is None:
            return
        self.revoked.set()
        self._detach()
        self._detach = None
        self._worker.submit(self._listener.close)

    def _describe(self):
        binding = self._state.binding()
        if binding != self._binding:
            self._change(binding)
        return {
            **self._state.describe(),
            "variant_id": binding.variant_id or "",
            "ticket": self._ticket,
            "window_id": self.id,
        }

    def _current(self, ticket):
        info = self._describe()
        if ticket != info["ticket"]:
            raise WorkbenchError("TARGET_CHANGED", "发现窗口后工作台目标已改变。")
        if info["error"]:
            raise WorkbenchError("UNAVAILABLE", info["error"])
        return info

    def _create(self, ticket):
        self._current(ticket)
        return self._open()

    def _admit(self, callback, check):
        """Only a busy listener pool can defer admission. Allocation has not begun yet."""
        deadline = monotonic() + 1
        while True:
            try:
                return self._dispatch.call(callback, check)
            except WorkbenchError as error:
                if error.code != "LIMIT_EXCEEDED" or not error.retryable or monotonic() >= deadline:
                    raise
            self.revoked.wait(0.05)

    def _request(self, ticket, check):
        if agent_workspace.initialized_workspace() is None:
            raise WorkbenchError("NOT_INITIALIZED", "工作区尚未初始化。")
        if ticket is None:
            return self._dispatch.call(self._describe, check)
        info = self._dispatch.call(lambda: self._current(ticket), check)
        if project := info["project_id"]:
            try:
                agent_workspace.ensure_project_knowledge(project)
            except (OSError, ValueError) as exc:
                _LOG.warning("Could not prepare workbench project knowledge (%s)", type(exc).__name__)
        grant, started = self._admit(lambda: self._create(ticket), check)
        try:
            started.result(timeout=5)
            grant.check()
            self._dispatch.call(lambda: self._current(ticket), check)
            check()
            return {"launch_id": grant.id}
        except Exception:
            # Publication may finish after a timeout. Never let the unclaimed launch continue.
            grant.revoked.set()
            self._dispatch.call(lambda: self._retire(grant.id), self._check)
            raise

    def _check(self):
        if self.revoked.is_set():
            raise WorkbenchError("BINDING_EXPIRED", "工作台已关闭。")

    def handle(self, payload):
        deadline = monotonic() + 12.0

        def check():
            self._check()
            if monotonic() >= deadline:
                raise WorkbenchError("TIMEOUT", "请求窗口连接超时。")

        try:
            check()
            if control := parse_control(payload):
                wake = self._admit(lambda: self._control(*control), check)
                if wake is not None:
                    grant, started = wake
                    if started is not None:
                        started.result(timeout=5)
                    grant.check()
                result = {"ready": wake is not None}
            else:
                result = self._request(parse_window_request(payload), check)
            return encode_response(self.id, result)
        except WorkbenchError as error:
            return encode_response(self.id, error=error)
        except Exception as exc:
            _LOG.warning("Window discovery request failed (%s)", type(exc).__name__)
            return encode_response(self.id, error=WorkbenchError("UNAVAILABLE", "工作台无法建立连接。"))
