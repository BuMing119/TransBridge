from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.conftest import make_entry
from transbridge.application.workbench_api import session
from transbridge.application.workbench_api.queries import EntryReader, FrozenRow
from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError, decode_response, encode_request


@pytest.fixture
def connection():
    row = FrozenRow(make_entry("stable", "token 原文").snapshot())
    grant = Grant("one", "selection", (row.snapshot.entry_key,), control=True, propose=True, result_view=False)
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
        propose=lambda grant, identifier, before, *args, **kwargs: (
            changes.append(before) or {"status": "awaiting_review"}
        )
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
    assert "workbench.select" in methods and "workbench.show_results" not in methods
    assert statuses[-1] == "已连接"
    server.grant.revoked.set()
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        call("context.snapshot")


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
    edit = [{"ref": row["ref"], "translation": "建议"}]
    with pytest.raises(WorkbenchError, match="READ_REQUIRED"):
        call("translation.propose", operation_id="late", scope_id=late, changes=edit)
    assert not changes
    assert call("translation.propose", operation_id="good", scope_id=good, changes=edit)["status"] == "awaiting_review"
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
