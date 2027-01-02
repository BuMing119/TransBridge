# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Recover receipts over the original launch without resubmitting a lost command."""

from types import SimpleNamespace

import pytest

from transbridge import sdk
from transbridge.application.workbench_api.scopes import Grant
from transbridge.application.workbench_api.session import WorkbenchSession
from transbridge.sdk import _discovery, _pipe, operations, tasks
from transbridge.sdk.protocol import decode_request, encode_response


class Desktop:
    def __init__(self):
        self.grant = Grant("project", (), window_bound=True)
        port = SimpleNamespace(verify=lambda check: check())
        self.server = WorkbenchSession(self.grant, port, None, lambda _: None, tasks=self)
        self.requests = []
        self.runs = []
        self.receipts = {}
        self.interrupt = None
        self.busy = False
        self.observed = "completed"

    def handle(self, owner, method, params, identifier, check, request_check):
        if method == "tasks.start":
            self.runs.append((identifier, params["params"]))
            record = {"id": identifier, "action": params["action"], "status": "running"}
            self.receipts[owner, identifier] = record
            return record
        if self.busy:
            self.busy = False
            raise sdk.WorkbenchError("BUSY", retryable=True)
        record = self.receipts.get((owner, params["id"]))
        if record is None:
            raise sdk.WorkbenchError("TASK_NOT_FOUND")
        return {**record, "status": self.observed, "result": {"confirmed": True}}

    def exchange(self, payload, *, timeout):
        request = decode_request(payload)
        self.requests.append(request)
        response = self.server.handle(payload)
        if self.interrupt is not None and request["method"] != "hello":
            interrupt, self.interrupt = self.interrupt, None
            if interrupt == "timeout":
                return encode_response(request["request_id"], error=sdk.WorkbenchError("TIMEOUT"))
            if interrupt == "switch":
                self.grant.begin_visit()
                self.grant.finish_transition("other")
            if interrupt == "revoke":
                self.grant.revoked.set()
            raise BrokenPipeError()
        return response

    def open(self, launch_id, secret, *, deadline=None):
        assert launch_id == self.grant.id
        assert secret == b"test"
        self.server.connected()
        return SimpleNamespace(exchange=self.exchange, close=self.server.disconnected)


@pytest.fixture
def desktop(monkeypatch):
    desktop = Desktop()
    monkeypatch.setattr(_discovery, "resolve", lambda launch: {desktop.grant.id: b"test"}[launch])
    monkeypatch.setattr(_pipe, "connect_pipe", desktop.open)
    try:
        yield desktop
    finally:
        desktop.server.close()


@pytest.mark.parametrize("interrupt", ["lost", "timeout"])
def test_missing_launch_receipt_uses_only_original_request_and_grant(desktop, interrupt):
    with sdk.connect(desktop.grant.id) as app:
        desktop.interrupt = interrupt
        result = app.ops.tasks.start("project.create", {"name": "A"}, operation_id="create").wait()
        assert result.result.confirmed
        sent = desktop.requests[1]
        assert desktop.requests[-1]["params"] == {"id": "create", "start_request_id": sent["request_id"]}
        assert desktop.runs == [("create", {"name": "A"})]
        assert all(item["method"] in {"hello", "tasks.status"} for item in desktop.requests[2:])


def test_missing_conflict_reply_does_not_claim_an_earlier_task_with_same_action_and_id(desktop):
    with sdk.connect(desktop.grant.id) as app:
        app.ops.tasks.start("project.create", {"name": "A"}, operation_id="create")
        desktop.interrupt = "lost"
        with pytest.raises(sdk.WorkbenchError, match="DISCONNECTED") as error:
            app.ops.tasks.start("project.create", {"name": "B"}, operation_id="create")
        assert error.value.__cause__.code == "UNCONFIRMED_START"
        assert error.value.operation_id == "create"
        assert desktop.runs == [("create", {"name": "A"})]


@pytest.mark.parametrize("interrupt", ["lost", "timeout"])
def test_wait_recovers_read_only_poll_and_transient_busy(desktop, interrupt, monkeypatch):
    with sdk.connect(desktop.grant.id) as app:
        job = app.ops.tasks.start("labels.create", {"name": "one"}, operation_id="create")
        desktop.interrupt = interrupt
        desktop.busy = True
        done = job.wait()
        assert done.result.confirmed
        assert desktop.runs == [("create", {"name": "one"})]
        assert all(item["method"] in {"hello", "tasks.status"} for item in desktop.requests[2:])
        desktop.busy = True
        assert app.ops.tasks.status(job.id).status == "completed"
        clock = [0.0]
        timer = SimpleNamespace(monotonic=lambda: clock[-1], sleep=lambda duration: clock.append(clock[-1] + duration))
        monkeypatch.setattr(tasks, "time", timer)
        monkeypatch.setattr(operations, "time", timer)
        desktop.busy = True
        with pytest.raises(sdk.WorkbenchError, match="TIMEOUT") as error:
            job.wait(timeout=0.01)
        assert error.value.operation_id == job.id
        assert clock == [0.0, 0.01]
        assert app.ops.tasks.status(job.id).status == "completed"


@pytest.mark.parametrize(("interrupt", "code"), [("revoke", "BINDING_EXPIRED"), ("switch", "TASK_NOT_FOUND")])
def test_wait_does_not_follow_revoked_grant_or_previous_visit(desktop, interrupt, code):
    with sdk.connect(desktop.grant.id) as app:
        job = app.ops.tasks.start("labels.create", {"name": "one"}, operation_id="create")
        desktop.interrupt = interrupt
        with pytest.raises(sdk.WorkbenchError, match=code):
            job.wait()
        assert desktop.runs == [("create", {"name": "one"})]


def test_explicit_close_is_never_reversed_by_a_poll(desktop):
    with sdk.connect(desktop.grant.id) as app:
        job = app.ops.tasks.start("project.list", {}, operation_id="query")
    with pytest.raises(sdk.WorkbenchError, match="DISCONNECTED"):
        job.wait()
    assert [item["method"] for item in desktop.requests] == ["hello", "tasks.start"]


@pytest.mark.parametrize("observed", ["completed", "cancelled", "failed", "running"])
def test_cancel_is_not_replayed_after_a_disconnect(desktop, observed):
    with sdk.connect(desktop.grant.id) as app:
        job = app.ops.tasks.start("project.list", {}, operation_id="query")
        desktop.interrupt = "lost"
        desktop.observed = observed
        if observed == "running":
            with pytest.raises(sdk.WorkbenchError, match="DISCONNECTED") as error:
                app.ops.tasks.cancel(job.id, operation_id="cancel")
            assert error.value.operation_id == "cancel"
        else:
            assert app.ops.tasks.cancel(job.id).status == observed
        assert desktop.requests[-1]["method"] == "tasks.status"
        assert [item["method"] for item in desktop.requests].count("tasks.cancel") == 1
