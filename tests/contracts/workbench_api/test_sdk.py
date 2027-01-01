# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Public client behavior across framed replies, including ambiguous delivery."""

from dataclasses import FrozenInstanceError
from itertools import islice
from uuid import uuid4

import pytest

from transbridge import sdk as tb
from transbridge.sdk import _discovery, _pipe
from transbridge.sdk.client import Client
from transbridge.sdk.protocol import decode_request, encode_response
from transbridge.sdk.session import Session


class Endpoint:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []
        self.closed = False

    def exchange(self, payload, *, timeout):
        assert not self.closed
        assert timeout > 0
        request = decode_request(payload)
        self.requests.append(request)
        method, result = next(self.responses)
        assert method == request["method"]
        if isinstance(result, tb.WorkbenchError):
            return encode_response(request["request_id"], error=result)
        if isinstance(result, OSError):
            raise result
        return encode_response(request["request_id"], result)

    def close(self):
        self.closed = True


def _client(peer):
    return Client(Session(uuid4().hex, peer))


HELLO = ("hello", {"capabilities": ["context.snapshot"], "limits": {"max_page_size": 200}})


def test_launch_binding_handshake_and_immutable_data(monkeypatch):
    peer = Endpoint(HELLO, ("context.snapshot", {"view_revision": 5}))
    explicit = uuid4().hex
    with pytest.raises(tb.WorkbenchError, match="MISSING_LAUNCH"):
        tb.connect()
    monkeypatch.setattr(tb, "_launch_id", uuid4().hex)
    monkeypatch.setattr(_discovery, "resolve", lambda launch: {explicit: b"secret"}[launch])
    monkeypatch.setattr(_pipe, "connect_pipe", lambda launch, secret: {(explicit, b"secret"): peer}[launch, secret])
    with tb.connect(launch_id=explicit) as app:
        assert app.info.capabilities == ("context.snapshot",)
        with pytest.raises(FrozenInstanceError):
            app.info.limits.max_page_size = 100
        assert app.info["limits"]["max_page_size"] == 200
        assert app.context.snapshot().view_revision == 5
    assert peer.closed
    assert all(request["grant_id"] == explicit for request in peer.requests)
    with pytest.raises(tb.WorkbenchError, match="DISCONNECTED"):
        app.context.snapshot()


def test_discovery_errors_are_safe_and_failed_handshake_closes(monkeypatch):
    def denied(_):
        raise PermissionError("sensitive path")

    monkeypatch.setattr(_discovery, "resolve", denied)
    with pytest.raises(tb.WorkbenchError, match="ACCESS_DENIED") as error:
        tb.connect(uuid4().hex)
    assert "sensitive path" not in str(error.value)
    peer = Endpoint(("hello", tb.WorkbenchError("VERSION_MISMATCH")))
    with pytest.raises(tb.WorkbenchError, match="VERSION_MISMATCH"):
        _client(peer)
    assert peer.closed


def test_scans_release_latest_cursor_and_never_treat_failure_as_end_of_data():
    peer = Endpoint(
        HELLO,
        ("entries.scan", {"rows": [{"ref": "a", "translation": "token 原值"}], "cursor": "page1"}),
        ("entries.next", {"rows": [{"ref": "b", "translation": ""}], "cursor": "page2"}),
        ("entries.close", {}),
        ("entries.scan", {"rows": [{"ref": "c"}], "cursor": "page3"}),
        ("entries.next", tb.WorkbenchError("READ_STALE")),
        ("entries.close", {}),
    )
    with _client(peer) as app:
        with app.data.entries.scan(scope="source", fields=("translation",), page_size=1) as rows:
            assert next(rows).translation == "token 原值"
            assert peer.requests[-1]["method"] == "entries.scan"
            assert next(rows).translation == ""
        assert peer.requests[-1]["params"] == {"cursor": "page2"}
        with app.data.entries.scan(scope="launch") as rows:
            assert next(rows).ref == "c"
            with pytest.raises(tb.WorkbenchError, match="READ_STALE"):
                next(rows)
            with pytest.raises(tb.WorkbenchError, match="READ_STALE"):
                next(rows)


def test_filter_wait_and_capture_keeps_actual_view_revision():
    peer = Endpoint(
        HELLO,
        ("workbench.filter", {"id": "filter", "status": "pending"}),
        ("history.status", {"id": "filter", "status": "completed", "view_revision": 44, "count": 3, "partial": False}),
        ("context.capture_filtered", {"scope_id": "scope", "count": 3, "for_edit": False, "partial": False}),
        ("entries.scan", {"rows": [{"ref": "a"}, {"ref": "b"}], "cursor": "page"}),
        ("entries.close", {}),
        ("workbench.select", {"id": "select", "status": "completed", "view_revision": 45}),
        ("workbench.focus", {"id": "focus", "status": "failed", "error": {"code": "VIEW_CHANGED"}}),
    )
    with _client(peer) as app:
        workbench = app.ops.workbench
        op = workbench.filter(search_field="original", search_query="Dwemer", expected_view=43, operation_id="filter")
        with pytest.raises(tb.WorkbenchError, match="TIMEOUT"):
            op.wait(timeout=0)
        view = op.wait(timeout=10)
        assert not view.partial and view.count == 3
        scope = app.context.capture_filtered(expected_view=view.view_revision)
        assert not scope.partial and scope.count == 3
        refs = [row.ref for row in islice(scope.entries(), 2)]
        selected = workbench.select(refs, mode="replace", expected_view=view.view_revision).wait(timeout=10)
        with pytest.raises(tb.WorkbenchError, match="VIEW_CHANGED"):
            workbench.focus(refs[0], select=False, expected_view=selected.view_revision).wait(timeout=10)
    assert peer.requests[2]["params"] == {"id": "filter"}
    assert peer.requests[4]["params"]["scope"] == "scope"
    assert peer.requests[6]["params"]["refs"] == ["a", "b"]
    assert peer.requests[7]["params"] == {"ref": "a", "select": False, "expected_view": 45}


def test_task_catalog_and_wait_observe_only_the_started_task():
    action = "fomod.analyze"
    params = {"new_archive": "原版.zip"}
    schema = {"type": "object", "required": ["new_archive"]}
    running = {
        "id": "job",
        "action": action,
        "status": "running",
        "progress": "正在分析",
        "result": None,
        "error": None,
    }
    peer = Endpoint(
        HELLO,
        ("tasks.actions", {action: {"description": "分析", "parameters": schema, "write": False}}),
        ("tasks.start", running),
        ("tasks.status", {**running, "status": "completed", "result": {"status": "analysis"}}),
    )
    with _client(peer) as app:
        actions = app.ops.tasks.actions()
        assert isinstance(actions, tb.Record)
        assert set(actions) == {action} and actions[action].parameters.required == ("new_archive",)
        job = app.ops.tasks.start(action, params, operation_id="job")
        assert isinstance(job, tb.Task) and (job.id, job.action, job.status) == ("job", action, "running")
        assert job.progress == "正在分析" and job.result is None
        with pytest.raises(tb.WorkbenchError, match="TIMEOUT"):
            job.wait(timeout=0)
        assert peer.requests[-1]["method"] == "tasks.start"
        assert peer.requests[-1]["operation_id"] == "job"
        assert peer.requests[-1]["params"] == {"action": action, "params": params}
        result = job.wait()
        assert result.status == "completed" and result.result.status == "analysis"
        assert peer.requests[-1]["params"] == {"id": "job"}


def test_task_cancel_has_an_independent_operation_id_and_failures_are_structured():
    task = {"id": "job", "action": "nexus.check", "progress": "", "result": None, "error": None}
    error = {"code": "LOGIN_REQUIRED", "message": "请先登录。"}
    peer = Endpoint(
        HELLO,
        ("tasks.cancel", {**task, "status": "cancelled"}),
        ("tasks.cancel", {**task, "status": "cancelled"}),
        ("tasks.status", {**task, "status": "failed", "error": error}),
    )
    with _client(peer) as app:
        assert app.ops.tasks.cancel("job").wait().status == "cancelled"
        assert peer.requests[-1]["operation_id"] != "job"
        assert app.ops.tasks.cancel("job", operation_id="stop").status == "cancelled"
        assert peer.requests[-1]["operation_id"] == "stop"
        failure = app.ops.tasks.status("job")
        assert failure.status == "failed" and failure.error.code == error["code"]
        with pytest.raises(tb.WorkbenchError, match="LOGIN_REQUIRED") as caught:
            failure.wait()
        assert caught.value.message == error["message"]
        assert all(request["params"] == {"id": "job"} for request in peer.requests[1:])


def test_publish_large_results_only_after_all_parts():
    refs = [f"ref{i}" for i in range(401)]
    peer = Endpoint(
        HELLO,
        *[("workbench.stage_results", {})] * 3,
        ("workbench.show_results", {"id": "results", "status": "completed", "count": 401}),
    )

    def generate_hits():
        yield from refs[:201]
        assert peer.requests[-1]["method"] == "workbench.stage_results"
        yield from refs[201:]

    with _client(peer) as app:
        view = app.ops.workbench.show_results(generate_hits(), title="异译", expected_view=9, operation_id="results")
        assert view.wait().count == 401
    parts = peer.requests[1:-1]
    assert [part["params"]["index"] for part in parts] == [0, 1, 2]
    assert [ref for part in parts for ref in part["params"]["refs"]] == refs
    assert all(part["params"]["batch_id"] == "results" for part in parts)
    assert len({part["operation_id"] for part in peer.requests[1:]}) == 4
    published = peer.requests[-1]["params"]
    assert "refs" not in published and published["batch_id"] == "results" and published["parts"] == 3
    interrupted = Endpoint(HELLO, ("workbench.stage_results", {}), ("workbench.stage_results", TimeoutError()))
    with _client(interrupted) as app, pytest.raises(tb.WorkbenchError, match="TIMEOUT"):
        app.ops.workbench.show_results(refs, title="中断", expected_view=9)
    assert interrupted.closed and interrupted.requests[-1]["method"] == "workbench.stage_results"


def test_apply_and_undo_return_results_without_a_review_round_trip():
    peer = Endpoint(
        HELLO,
        ("context.capture_selection", {"scope_id": "target", "count": 1, "for_edit": True, "partial": False}),
        ("entries.scan", {"rows": [{"ref": "a", "translation": "矮人遗迹"}], "cursor": None}),
        ("translation.apply", {"id": "edit", "status": "staged", "count": 1}),
        ("history.undo", {"id": "inverse", "status": "staged", "count": 1}),
    )
    with _client(peer) as app:
        target = app.context.capture_selection(at="current", for_edit=True)
        (row,) = target.entries()
        edit = app.ops.translation.apply(target, [tb.TranslationEdit(row.ref, "锻莫遗迹")], operation_id="edit")
        assert (edit.id, edit.status, edit.count) == ("edit", "staged", 1)
        undo = app.ops.history.undo(edit.id, operation_id="inverse")
        assert (undo.id, undo.status, undo.count) == ("inverse", "staged", 1)
    assert peer.requests[-1]["params"] == {"id": "edit"}
    assert peer.requests[-1]["operation_id"] == "inverse"


@pytest.mark.parametrize("code", ["TIMEOUT", "RECEIPT_PENDING"])
def test_undo_exposes_the_generated_id_if_the_worker_cannot_confirm_the_result(code):
    peer = Endpoint(HELLO, ("history.undo", tb.WorkbenchError(code)))
    with _client(peer) as app, pytest.raises(tb.WorkbenchError, match=code) as error:
        app.ops.history.undo("edit")
    identifier = peer.requests[-1]["operation_id"]
    assert error.value.__notes__ == [f"operation_id={identifier}"]


def test_lost_apply_response_is_recovered_by_status_only():
    peer = Endpoint(
        HELLO,
        ("context.capture_selection", {"scope_id": "target", "count": 1, "for_edit": True, "partial": False}),
        ("entries.scan", {"rows": [{"ref": "a", "translation": "矮人遗迹"}], "cursor": None}),
        ("translation.apply", BrokenPipeError()),
    )
    identifier = tb.new_operation_id()
    with _client(peer) as app:
        target = app.context.capture_selection(at="launch", for_edit=True)
        edits = [
            tb.TranslationEdit(row.ref, row.translation.replace("矮人遗迹", "锻莫遗迹")) for row in target.entries()
        ]
        with pytest.raises(tb.WorkbenchError, match="DISCONNECTED") as error:
            app.ops.translation.apply(target, edits, operation_id=identifier)
        assert error.value.__notes__ == [f"operation_id={identifier}"]
    assert peer.requests[1]["params"] == {"at": "launch", "for_edit": True}
    assert peer.requests[-1]["operation_id"] == identifier
    assert peer.requests[-1]["params"] == {"scope_id": "target", "changes": [{"ref": "a", "translation": "锻莫遗迹"}]}
    second = Endpoint(HELLO, ("history.status", {"id": identifier, "status": "staged"}))
    with Client(Session(peer.requests[0]["grant_id"], second)) as app:
        assert app.ops.history.status(identifier).status == "staged"
        with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
            app.ops.translation.apply(target, edits, operation_id=identifier)
    assert second.requests[-1]["params"] == {"id": identifier}


def test_changes_and_references_preserve_missing_or_denied_data():
    peer = Endpoint(
        HELLO,
        ("events.changes_since", {"cursor": 42, "changes": ["view"]}),
        ("events.changes_since", tb.WorkbenchError("EVENTS_LOST")),
        ("entries.read", {"rows": [{"ref": "a", "editing": True}]}),
        ("terminology.lookup", {"status": "missing", "rows": []}),
        ("dialogue.context", tb.WorkbenchError("SCOPE_DENIED")),
    )
    with _client(peer) as app:
        result = app.events.changes_since(41, timeout=1.5)
        assert result.changes == ("view",)
        assert peer.requests[-1]["timeout_ms"] > peer.requests[-1]["params"]["timeout_ms"] == 1500
        with pytest.raises(tb.WorkbenchError, match="EVENTS_LOST"):
            app.events.changes_since(0)
        (row,) = app.data.entries.read(["a"], fields=("editing",))
        assert dict(row) == {"ref": "a", "editing": True}
        assert app.data.terminology.lookup("Dwemer").status == "missing"
        with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
            app.data.dialogue.context(row.ref)
