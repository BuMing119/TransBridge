from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.conftest import make_entry
from transbridge import sdk
from transbridge.application.workbench_api import session
from transbridge.application.workbench_api.queries import EntryReader, FrozenRow
from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError, decode_response, encode_request
from transbridge.sdk.session import Session


@pytest.fixture
def connection():
    row = FrozenRow(make_entry("stable", "token 原文").snapshot())
    grant = Grant("one", (row.snapshot.entry_key,), result_view=False)
    reader = EntryReader(lambda keys: [row], lambda: [row], lambda: True)
    port = SimpleNamespace(
        verify=lambda check, **kwargs: check(),
        keys=lambda scope, check, **kwargs: grant.launch,
        editing=lambda check: frozenset(),
        revision=lambda check: 1,
        reader=lambda check: reader,
    )
    changes = []
    flow = SimpleNamespace(
        apply=lambda grant, identifier, before, *args, **kwargs: changes.append(before) or {"status": "staged"},
    )
    statuses = []
    server = session.WorkbenchSession(grant, port, flow, statuses.append)

    def call(method, *, owner=grant.id, operation_id=None, **params):
        payload = encode_request(method, params, grant_id=owner, request_id=method, operation_id=operation_id)
        return decode_response(server.handle(payload), request_id=method)

    server.connected()
    try:
        yield call, server, statuses, changes
    finally:
        server.close()


def test_only_correct_handshake_establishes_connection(connection):
    call, server, statuses, _ = connection
    with pytest.raises(WorkbenchError, match="HANDSHAKE_REQUIRED"):
        call("context.snapshot")
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        call("hello", owner=uuid4().hex)
    assert statuses == ["正在连接"]
    info = call("hello")
    methods = info["capabilities"]
    assert info["limits"]["max_selection"] == 200
    assert info["scope"] == "source" and info["can_edit"]
    assert {"translation.apply", "history.undo", "terminology.lookup", "dialogue.context"} <= set(methods)
    assert "workbench.select" in methods and "workbench.show_results" not in methods
    assert not any(method.startswith("tasks.") for method in methods)
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        call("tasks.actions")
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        call("workbench.restore_view", operation_id="restore", expected_view=1)
    assert statuses[-1] == "已连接"
    server.grant.revoked.set()
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        call("context.snapshot")


def test_same_launch_can_reconnect_the_next_day_until_the_source_changes(connection, monkeypatch):
    call, server, _, _ = connection
    info = call("hello")
    assert "grant_seconds" not in info["limits"]
    assert info["limits"]["pipe_idle_seconds"] > 0
    server.disconnected()

    tomorrow = session.monotonic() + 86400
    monkeypatch.setattr(session, "monotonic", lambda: tomorrow)
    server.connected()
    assert call("hello") == info
    assert call("context.capture_selection", at="launch", for_edit=False)["count"] == 1

    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        server.grant.verify("another source")
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        server.grant.verify("one")
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        call("context.capture_selection", at="launch", for_edit=False)


def test_tasks_use_the_launch_operation_namespace_and_separate_grant_from_request_deadline(monkeypatch):
    grant = Grant("one", ())
    calls = []

    def handle(owner, method, params, identifier, check, request_check):
        request_check()
        calls.append((owner, method, params, identifier, check, request_check))
        if method == "tasks.actions":
            return {"nexus.lookup": {"description": "查询文件"}}
        return {"id": params.get("id", identifier), "status": "cancelled" if method == "tasks.cancel" else "running"}

    server = session.WorkbenchSession(
        grant, SimpleNamespace(verify=lambda check: check()), None, lambda _: None, tasks=SimpleNamespace(handle=handle)
    )
    channel = SimpleNamespace(exchange=lambda payload, **kw: server.handle(payload), close=server.disconnected)
    now = [1]
    monkeypatch.setattr(session, "monotonic", lambda: now[0])
    server.connected()
    with sdk.Client(Session(grant.id, channel)) as app:
        assert {"tasks.actions", "tasks.start", "tasks.status", "tasks.cancel"} <= set(app.info.capabilities)
        assert set(app.ops.tasks.actions()) == {"nexus.lookup"}
        app.ops.tasks.start("nexus.lookup", {"page": 1}, operation_id="job")
        owner, method, params, identifier, check, request_check = calls[-1]
        assert owner == grant.id and method == "tasks.start" and identifier == "job"
        assert params == {"action": "nexus.lookup", "params": {"page": 1}}
        now[0] += 11
        with pytest.raises(WorkbenchError, match="TIMEOUT"):
            request_check()
        check()
    server.connected()
    with sdk.Client(Session(grant.id, channel)) as app:
        assert app.ops.tasks.status("job").status == "running"
        with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
            app.ops.tasks.start("nexus.lookup", {"page": True}, operation_id="job")
        with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
            app.ops.tasks.cancel("job", operation_id="job")
        with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
            app.ops.history.cancel("job", operation_id="job")
        assert app.ops.tasks.cancel("job", operation_id="cancel").status == "cancelled"
        with pytest.raises(WorkbenchError, match="OPERATION_CONFLICT"):
            app.ops.tasks.cancel("other", operation_id="cancel")
    assert [(method, identifier) for _, method, _, identifier, *_ in calls] == [
        ("tasks.actions", None),
        ("tasks.start", "job"),
        ("tasks.status", None),
        ("tasks.cancel", "cancel"),
    ]
    server.close()
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        check()


def test_full_file_access_never_turns_an_ordinary_read_into_edit_evidence(connection):
    call, _, _, changes = connection
    call("hello")
    capture = call("context.capture_selection", at="launch", for_edit=False)
    assert capture["count"] == 1 and not capture["partial"]
    (row,) = call("entries.scan", scope="source", fields=["original", "translation", "stage"], page_size=1)["rows"]
    with pytest.raises(WorkbenchError, match="READ_REQUIRED"):
        call(
            "translation.apply",
            operation_id="unproven",
            scope_id=capture["scope_id"],
            changes=[{"ref": row["ref"], "translation": "译文"}],
        )
    assert not changes


def test_timeout_after_encoding_does_not_authorize_unreturned_page(connection, monkeypatch):
    call, _, _, changes = connection
    call("hello")
    good, late = (call("context.capture_selection", at="launch", for_edit=True)["scope_id"] for _ in range(2))
    fields = ["original", "translation", "stage"]
    (row,) = call("entries.scan", scope=good, fields=fields, page_size=1)["rows"]
    now = [1]
    encode = session.encode_response

    def slow_response(*args, **kwargs):
        response = encode(*args, **kwargs)
        now[0] += 11
        return response

    with monkeypatch.context() as patch:
        patch.setattr(session, "monotonic", lambda: now[0])
        patch.setattr(session, "encode_response", slow_response)
        with pytest.raises(WorkbenchError, match="TIMEOUT"):
            call("entries.scan", scope=late, fields=fields, page_size=1)
    edit = [{"ref": row["ref"], "translation": "译文"}]
    with pytest.raises(WorkbenchError, match="READ_REQUIRED"):
        call("translation.apply", operation_id="late", scope_id=late, changes=edit)
    assert not changes
    assert call("translation.apply", operation_id="good", scope_id=good, changes=edit)["status"] == "staged"
    assert changes[0][row["ref"]].original == "token 原文"


def test_reconnection_cannot_resolve_an_older_scripts_handles(connection):
    call, server, _, _ = connection
    call("hello")
    capture = call("context.capture_selection", at="launch", for_edit=False)
    (row,) = call("entries.scan", scope=capture["scope_id"], fields=["original"], page_size=1)["rows"]
    server.disconnected()
    server.connected()
    call("hello")
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        call("entries.read", refs=[row["ref"]], fields=["original"])
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        call("entries.scan", scope=capture["scope_id"], fields=["original"], page_size=1)
