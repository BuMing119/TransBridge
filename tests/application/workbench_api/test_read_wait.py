"""Recheck the original target and deadline without consuming a second page."""

from types import SimpleNamespace

import pytest

from tests.conftest import make_entry
from transbridge.application.workbench_api import live_context, read_wait, session
from transbridge.application.workbench_api.live_context import LiveContext
from transbridge.application.workbench_api.queries import EntryReader, FrozenRow
from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError, decode_response, encode_request


@pytest.mark.parametrize("failure", ["BINDING_EXPIRED", "SOURCE_CHANGED", "TIMEOUT"])
def test_snapshot_wait_never_extends_a_request_or_changes_target(monkeypatch, failure):
    grant = Grant("one", (), window_bound=True)
    now = [1.0]
    monkeypatch.setattr(session, "monotonic", lambda: now[0])

    def interrupt(seconds):
        if failure == "BINDING_EXPIRED":
            grant.revoked.set()
        elif failure == "SOURCE_CHANGED":
            grant.begin_transition()
            grant.finish_transition("two")
        else:
            now[0] += 11

    monkeypatch.setattr(read_wait, "sleep", interrupt)
    port = SimpleNamespace(
        observe=lambda check: {"content": 1},
        snapshot=lambda check: {"focus": None, "source_id": "original", "ready": False, "view_revision": 1},
        verify=lambda check, **kwargs: check(),
    )
    server = session.WorkbenchSession(grant, port, None, lambda _: None)

    def call(method):
        payload = encode_request(method, {}, grant_id=grant.id, request_id=method)
        return decode_response(server.handle(payload), request_id=method)

    server.connected()
    try:
        call("hello")
        with pytest.raises(WorkbenchError, match=failure):
            call("context.snapshot")
    finally:
        server.close()


def test_busy_after_advancing_a_page_retries_only_the_revision_check():
    rows = [FrozenRow(make_entry(str(i), f"Line {i}").snapshot()) for i in range(3)]
    busy = False

    def verify(check, **kwargs):
        nonlocal busy
        if busy:
            busy = False
            raise WorkbenchError("BUSY", retryable=True)

    reader = EntryReader(lambda keys: (), lambda: iter(rows), lambda: True)
    port = SimpleNamespace(
        revision=lambda check: 1,
        editing=lambda check: frozenset(),
        reader=lambda check: reader,
        verify=verify,
    )
    context = LiveContext(port)
    options = {"scope": "source", "fields": ["original"], "page_size": 1}
    page = context.read("entries.scan", options, lambda: None)
    results = []
    while True:
        results.extend(item["original"] for item in page["rows"])
        if not page["cursor"]:
            break
        busy = True
        page = context.read("entries.next", {"cursor": page["cursor"]}, lambda: None)
    assert results == ["Line 0", "Line 1", "Line 2"]


def test_reference_may_be_resampled_but_must_match_the_initial_revision():
    revision = 1
    ready = False

    def lookup(term):
        nonlocal ready
        if not ready:
            ready = True
            raise WorkbenchError("READ_STALE", retryable=True)
        return {"term": term, "version": revision}

    def verify(check, **expected):
        if expected["revision"] != revision:
            raise WorkbenchError("READ_STALE")

    def read():
        return context.read("terminology.lookup", {"term": "stone"}, lambda: None)

    port = SimpleNamespace(
        references=lambda check: SimpleNamespace(lookup=lookup),
        revision=lambda check: 1,
        verify=verify,
    )
    context = LiveContext(port)
    assert read() == {"term": "stone", "version": 1}
    ready = False
    revision = 2
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        read()


def test_pending_wait_is_bounded_and_non_retryable_failures_are_immediate(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(read_wait, "monotonic", lambda: now[0])

    def advance(seconds):
        now[0] += seconds

    def pending():
        raise WorkbenchError("QUERY_PENDING", retryable=transient)

    monkeypatch.setattr(read_wait, "sleep", advance)
    transient = False
    with pytest.raises(WorkbenchError, match="QUERY_PENDING"):
        read_wait.read_when_ready(pending, lambda: None)
    assert now[0] == 0.0
    transient = True
    with pytest.raises(WorkbenchError, match="QUERY_PENDING"):
        read_wait.read_when_ready(pending, lambda: None)
    assert 0 < now[0] < 3


def test_change_poll_recovers_from_a_busy_queue_only_within_the_requested_timeout(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(live_context, "monotonic", lambda: now[0])
    monkeypatch.setattr(read_wait, "monotonic", lambda: now[0])

    def advance(seconds):
        now[0] += seconds

    def observe(check):
        if now[0] < 0.02:
            raise WorkbenchError("BUSY", retryable=True)
        return {"view": 2}

    monkeypatch.setattr(read_wait, "sleep", advance)
    context = LiveContext(SimpleNamespace(observe=observe))
    with pytest.raises(WorkbenchError, match="BUSY"):
        context.changes(0, 0, lambda: None)
    assert now[0] == 0
    assert context.changes(0, 20, lambda: None)["view_revision"] == 2
    assert now[0] == pytest.approx(0.02)
