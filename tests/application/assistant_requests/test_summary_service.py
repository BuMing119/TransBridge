"""Reopen the original transcript for context preparation without modifying the Session."""

from uuid import uuid4

import pytest

from transbridge.application.assistant_requests.models import RequestItem, UserRequest
from transbridge.application.assistant_requests.summary_service import RequestSummaryService
from transbridge.application.contracts import RequestContext
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.persistence.v2.ids import SessionId, SessionRef


@pytest.fixture
def summary_session(tmp_path):
    services = build_persistence_v2_services(
        tmp_path / "data", id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
    )
    assert services.gui_session_commands.create_and_activate("Summary", RequestContext("owner")).is_success
    context = RequestContext("owner", session_id=services.session_lifecycle.active.aggregate.ref.identity.value)
    service = services.gui_session_commands.assistant_requests
    request = UserRequest("request", context.session_id, "Explain decisions", (RequestItem("i", "explain"),))
    records = [
        {"message_id": f"m{n}", "role": "assistant", "content": f"Decision {n}: preserve this fact. " + "detail " * 90}
        for n in range(30)
    ]
    service.transact(context, lambda state: state.update(requests=[request.to_dict()]))
    service.save_history(context, records, request_id=request.request_id)
    yield services, service, context, request, records
    services.close()


def test_history_reopens_and_preparation_never_writes(summary_session, monkeypatch):
    services, _, context, request, records = summary_session
    snapshot = services.session_lifecycle.read_session(SessionRef(SessionId(context.session_id)), context)
    reopened = build_persistence_v2_services(
        services.root, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "later"
    )
    try:

        def forbid_write(*args, **kwargs):
            raise AssertionError("Reading history must not publish material")

        monkeypatch.setattr(reopened.sessions, "save", forbid_write)
        restored = RequestSummaryService(reopened.gui_session_commands.assistant_requests)
        history = restored.prepared_material(context, request.request_id)
        assert [r["content"] for r in history] == [r["content"] for r in records]
        assert [r["message_id"] for r in history] == [r["message_id"] for r in records]
        assert reopened.session_lifecycle.read_session(snapshot.ref, context).revision == snapshot.revision
    finally:
        reopened.close()
