"""Keep the SDK discovery channel separate from business commands and private script launches."""

from uuid import uuid4

import pytest

from transbridge.sdk import _discovery, _rendezvous
from transbridge.sdk.protocol import WorkbenchError, encode_response
from transbridge.sdk.window_readiness import WindowIssue


@pytest.mark.parametrize(
    "payload",
    [
        b"{}",
        b'{"method":"tasks.start"}',
        b'{"method":"describe","params":{}}',
        b'{"method":"open","ticket":"not-an-id"}',
        b'{"method":"open","ticket":null}',
        b'{"method":"open","ticket":0,"ticket":"' + b"a" * 32 + b'"}',
        b'{"method":"open","ticket":"' + b"a" * 32 + b'","script":"test.py"}',
        b"x" * 4096,
    ],
)
def test_discovery_only_accepts_its_two_bounded_messages(payload):
    ticket = uuid4().hex
    assert _rendezvous.parse_window_request(_rendezvous.window_request()) is None
    assert _rendezvous.parse_window_request(_rendezvous.window_request(ticket)) == ticket
    with pytest.raises(WorkbenchError, match="INVALID_REQUEST"):
        _rendezvous.parse_window_request(payload)


def _offer(identifier):
    return {
        "window_id": identifier,
        "ticket": uuid4().hex,
        "project_id": "",
        "project": "",
        "variant_id": "",
        "variant": "",
        "source": "",
        "error": "",
    }


def test_closed_record_does_not_hide_live_windows_or_admit_private_fields(monkeypatch):
    identifier, retired = uuid4().hex, uuid4().hex
    monkeypatch.setattr(_discovery, "window_ids", lambda: [retired, identifier])
    offer = _offer(identifier)
    calls = []

    def exchange(window, payload, *, deadline):
        calls.append(window)
        assert _rendezvous.parse_window_request(payload) is None
        if window == retired:
            raise FileNotFoundError
        return offer

    monkeypatch.setattr(_rendezvous, "_exchange", exchange)
    assert _rendezvous.discover() == [offer]
    assert calls == [retired, identifier]
    offer["launch_id"] = "private"
    with pytest.raises(WorkbenchError, match="INVALID_RESPONSE"):
        _rendezvous.discover()


def test_unreadable_live_window_prevents_silent_single_window_selection(monkeypatch):
    active, busy = uuid4().hex, uuid4().hex
    monkeypatch.setattr(_discovery, "window_ids", lambda: [active, busy])

    def exchange(window, payload, *, deadline):
        if window == busy:
            raise WorkbenchError("BUSY")
        return _offer(window)

    monkeypatch.setattr(_rendezvous, "_exchange", exchange)
    monkeypatch.setattr(_rendezvous, "sleep", lambda _: None)
    with pytest.raises(WorkbenchError, match="BUSY"):
        _rendezvous.discover()


def test_named_window_is_reached_without_probing_other_windows(monkeypatch):
    active, busy = uuid4().hex, uuid4().hex
    monkeypatch.setattr(_discovery, "window_ids", lambda: [busy, active])
    offer = _offer(active)

    def exchange(window, payload, *, deadline):
        assert window == active and payload == _rendezvous.window_request()
        return offer

    monkeypatch.setattr(_rendezvous, "_exchange", exchange)
    assert _rendezvous.discover(window_id=active) == [offer]


@pytest.mark.parametrize(
    ("legacy", "issue"),
    [
        ("工程正在加载，请等待工作台恢复后再连接。", WindowIssue.PROJECT_LOADING),
        ("请等待工作台筛选和选区准备完成后再连接。", WindowIssue.VIEW_PENDING),
        ("当前工程未能加载，请重新打开工程后再连接。", WindowIssue.PROJECT_FAILED),
        ("请先打开本地翻译工程并核对当前来源。", WindowIssue.UNAVAILABLE),
        ("此来源尚未启用分页，请先保存并重新打开工程。", WindowIssue.UNPAGED),
    ],
)
def test_readiness_from_a_running_older_desktop_is_normalized(monkeypatch, legacy, issue):
    active = uuid4().hex
    offer = {**_offer(active), "error": legacy}
    monkeypatch.setattr(_rendezvous, "_exchange", lambda *_, **options: offer)
    (window,) = _rendezvous.discover(window_id=active)
    assert window["error"] == issue and "请" not in window["error"]


@pytest.mark.parametrize("failure", [WorkbenchError("BUSY"), TimeoutError()])
def test_transient_discovery_failure_recovers_without_replaying_open(monkeypatch, failure):
    active, busy = uuid4().hex, uuid4().hex
    monkeypatch.setattr(_discovery, "window_ids", lambda: [active, busy])
    offers = [_offer(active), _offer(busy)]
    calls = []

    def exchange(window, payload, *, deadline):
        assert payload == _rendezvous.window_request()
        calls.append(window)
        if window == busy and calls.count(busy) == 1:
            raise failure
        return offers[int(window == busy)]

    monkeypatch.setattr(_rendezvous, "_exchange", exchange)
    monkeypatch.setattr(_rendezvous, "sleep", lambda _: None)
    assert _rendezvous.discover() == offers
    assert calls == [active, busy, busy]


def test_lost_session_reply_closes_discovery_pipe_without_opening_a_second_session(monkeypatch):
    offer = _offer(uuid4().hex)
    opened, closed = [], []

    class Pipe:
        def exchange(self, payload, *, timeout):
            assert _rendezvous.parse_window_request(payload) == offer["ticket"]
            opened.append(offer["window_id"])
            return encode_response(uuid4().hex, {"launch_id": uuid4().hex})

        def close(self):
            closed.append(True)

    def resolve(identifier, *, window):
        assert identifier == offer["window_id"] and window
        return b"x" * 32

    monkeypatch.setattr(_discovery, "resolve", resolve)
    monkeypatch.setattr(_rendezvous, "connect_pipe", lambda *_: Pipe())
    with pytest.raises(WorkbenchError, match="INVALID_RESPONSE"):
        _rendezvous.request_session(offer)
    assert opened == [offer["window_id"]] and closed == [True]
