"""Exercise both sides of actual pipes without calling Codex or a model."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import textwrap
import threading
import time
from types import SimpleNamespace

import pytest

from transbridge.application.translation.ai_request_budget import AiRequestCancelledError
from transbridge.infra.codex_app_server import rpc as transport
from transbridge.infra.codex_app_server.rpc import CodexRpc, CodexRpcError, UnsupportedRpc

_SERVER = """
import json, sys, time
from pathlib import Path

def send(value):
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=False).encode("utf-8") + b"\\n")

def read():
    return json.loads(sys.stdin.buffer.readline().decode("utf-8"))
"""


def _rpc(tmp_path: Path, script: str, *, cancel: threading.Event | None = None, timeout: float = 5) -> CodexRpc:
    # On Windows the virtualenv launcher can spawn a second process which holds
    # the pipe handles open even after the launcher itself is killed.
    python = str(Path(sys.base_prefix) / "python.exe") if os.name == "nt" else sys.executable
    return CodexRpc(
        command=[python, "-I", "-S", "-u", "-c", _SERVER + textwrap.dedent(script)],
        cwd=str(tmp_path),
        env={key: os.environ[key] for key in ("SystemRoot", "PATH") if key in os.environ},
        timeout=timeout,
        cancelled=cancel or threading.Event(),
    )


def test_call_preserves_early_notifications_and_unicode(tmp_path):
    script = """
        first = read()
        send({"method": "event", "params": {"index": 1}})
        send({"id": first["id"], "result": first["params"]})
        ready = read()
        second = read()
        send({"method": "event", "params": {"index": 2}})
        send({"id": second["id"], "result": {"ready": ready, "freshId": second["id"] != first["id"]}})
        send({"method": "event", "params": {"index": 3}})
        if not sys.stdin.buffer.read():
            Path("closed").touch()
    """
    payload = {"text": "世界\n🌍" * 50_000}
    with _rpc(tmp_path, script) as rpc:
        assert rpc.call("initialize", payload) == payload
        rpc.notify("initialized")
        assert rpc.call("turn/start", {}) == {"ready": {"method": "initialized"}, "freshId": True}
        assert [rpc.receive()["params"]["index"] for _ in range(3)] == [1, 2, 3]
    assert (tmp_path / "closed").exists()


def _wait_for_idle_frames(rpc, count=1):
    deadline = time.monotonic() + 3
    while rpc._incoming.qsize() < count:
        assert time.monotonic() < deadline, "server did not send its idle frames"
        time.sleep(0.01)


def test_new_request_renews_deadline_and_cancellation_without_replaying_frames(tmp_path, monkeypatch):
    script = """
        first = read()
        send({"method": "event", "params": {"index": 1}})
        send({"id": first["id"], "result": {}})
        send({"method": "event", "params": {"index": 2}})
        second = read()
        send({"method": "event", "params": {"index": 3}})
        send({"id": second["id"], "result": {"newId": second["id"] > first["id"], "params": second["params"]}})
        sys.stdin.buffer.read()
    """
    now = 0.0
    monkeypatch.setattr(transport, "time", SimpleNamespace(monotonic=lambda: now))
    old, fresh = threading.Event(), threading.Event()
    with _rpc(tmp_path, script, cancel=old) as rpc:
        assert rpc.call("thread/unsubscribe", {"threadId": "old"}) == {}
        _wait_for_idle_frames(rpc)
        old.set()
        now = 10.0
        assert rpc.is_alive()
        rpc.begin_request(timeout=2, cancelled=fresh)
        assert rpc.call("thread/start", {"input": "new"}) == {"newId": True, "params": {"input": "new"}}
        assert rpc.receive()["params"] == {"index": 3}
        fresh.set()
        with pytest.raises(AiRequestCancelledError):
            rpc.notify("cancelled")
    assert not rpc.is_alive()


def test_short_cleanup_deadline_replaces_the_original_timeout(tmp_path, monkeypatch):
    now = 0.0
    monkeypatch.setattr(transport, "time", SimpleNamespace(monotonic=lambda: now))
    with _rpc(tmp_path, 'send({"method":"ready"})\nsys.stdin.buffer.read()', timeout=180) as rpc:
        assert rpc.receive()["method"] == "ready"
        for invalid in (0, -1, float("inf"), float("nan")):
            with pytest.raises(ValueError):
                rpc.begin_request(timeout=invalid, cancelled=threading.Event())
        rpc.begin_request(timeout=1, cancelled=threading.Event())
        now = 2.0
        with pytest.raises(TimeoutError):
            rpc.notify("expired")


@pytest.mark.parametrize(
    ("frame", "match"),
    [
        ({"method": "account/updated", "params": {"authMode": "apikey"}}, "ChatGPT"),
        ({"id": 100, "result": {}}, "Unexpected"),
        ({"method": "item/commandExecution/requestApproval", "id": "req"}, "unsupported client action"),
    ],
)
def test_new_request_does_not_discard_idle_protocol_violations(tmp_path, frame, match):
    script = f"""
        send({frame!r})
        Path("received").write_bytes(sys.stdin.buffer.read())
    """
    with _rpc(tmp_path, script) as rpc:
        _wait_for_idle_frames(rpc)
        with pytest.raises(RuntimeError, match=match):
            rpc.begin_request(timeout=2, cancelled=threading.Event())
    received = (tmp_path / "received").read_bytes()
    if frame.get("id") == "req":
        assert json.loads(received)["error"]["code"] == -32601
    else:
        assert not received


def test_idle_child_exit_makes_connection_unavailable(tmp_path):
    rpc = _rpc(tmp_path, 'send({"method":"ready"})')
    assert not rpc.is_alive()
    with pytest.raises(CodexRpcError):
        rpc.begin_request(timeout=2, cancelled=threading.Event())
    with rpc:
        assert rpc.receive()["method"] == "ready"
        rpc._process.wait(timeout=2)
        assert not rpc.is_alive()
        with pytest.raises(CodexRpcError):
            rpc.begin_request(timeout=2, cancelled=threading.Event())


def test_idle_connection_closes_with_backpressure_on_stdout(tmp_path):
    script = """
        while True:
            send({"method": "thread/closed", "params": {"threadId": "old"}})
    """
    with _rpc(tmp_path, script) as rpc:
        _wait_for_idle_frames(rpc, rpc._incoming.maxsize)
        assert rpc.is_alive()
    assert rpc._process.poll() is not None
    assert not rpc._reader.is_alive()
    assert not rpc._writer.is_alive()


@pytest.mark.parametrize(
    ("response", "match"),
    [
        ("pass", "closed stdout"),
        ("sys.stdout.buffer.write(b'private-data')", "incomplete"),
        ("sys.stdout.buffer.write(b'private-data\\xff\\n')", "Invalid JSON"),
        ("sys.stdout.buffer.write(b'private-data\\n')", "Invalid JSON"),
        ("send([])", "JSON object"),
        ('send({"id": "private-data", "result": {}})', "response ID"),
        ('send({"id": True, "result": {}})', "response ID"),
        ('send({"id": req["id"], "error": {"code": -42, "message": "private-data"}})', "turn/start failed .*42"),
        ('send({"id": req["id"], "result": ["private-data"]})', "Invalid .*result"),
        ('send({"method": "private-data", "params": []})', "Invalid notification"),
    ],
)
def test_protocol_failures_do_not_echo_server_data(tmp_path, response, match):
    script = 'req = read()\nsys.stderr.write("private-data" * 100_000)\n' + response
    with _rpc(tmp_path, script) as rpc, pytest.raises(CodexRpcError, match=match) as error:
        rpc.call("turn/start", {"input": "private-data"})
    assert "private-data" not in str(error.value)


def test_unterminated_oversized_frame_fails_without_waiting_for_newline(tmp_path):
    script = "sys.stdout.buffer.write(b'x' * (16 * 1024 * 1024 + 1))\ntime.sleep(5)"
    with _rpc(tmp_path, script) as rpc, pytest.raises(CodexRpcError, match="Oversized"):
        rpc.receive()


def test_denies_server_action_then_fails_closed(tmp_path):
    script = """
        send({"id": "req", "method": "item/commandExecution/requestApproval", "params": {}})
        Path("denial").write_text(json.dumps(read()))
    """
    with _rpc(tmp_path, script) as rpc, pytest.raises(CodexRpcError, match="unsupported client action"):
        rpc.receive()
    reply = json.loads((tmp_path / "denial").read_text())
    assert reply["id"] == "req"
    assert reply["error"]["code"] == -32601
    assert "result" not in reply


@pytest.mark.parametrize("code", [-32601, -32602])
def test_protocol_incompatibility_is_distinct_from_service_error(tmp_path, code):
    script = f'send({{"id":read()["id"], "error":{{"code":{code}}}}})'
    with _rpc(tmp_path, script) as rpc, pytest.raises(UnsupportedRpc):
        rpc.call("thread/start", {})


def test_login_change_during_handshake_stops_immediately(tmp_path):
    script = """
        req = read()
        send({"method": "account/updated", "params": {"authMode": "apikey"}})
        send({"id": req["id"], "result": {}})
    """
    with _rpc(tmp_path, script) as rpc, pytest.raises(RuntimeError, match="ChatGPT"):
        rpc.call("thread/start", {})


def test_write_to_closed_pipe_reports_failure_in_caller(tmp_path):
    with _rpc(tmp_path, 'send({"method":"ready"})') as rpc:
        assert rpc.receive()["method"] == "ready"
        rpc._process.wait(timeout=2)
        with pytest.raises(CodexRpcError, match="stdin"):
            rpc.notify("initialized")


@pytest.mark.parametrize("cancelled", [True, False])
def test_interrupt_after_cancel_or_timeout_does_not_need_a_reply(tmp_path, cancelled):
    script = """
        req = read()
        send({"id": req["id"], "result": {}})
        Path("interrupt").write_text(json.dumps(read()))
    """
    cancel = threading.Event()
    with _rpc(tmp_path, script, cancel=cancel, timeout=1) as rpc:
        assert rpc.call("turn/start", {}) == {}
        if cancelled:
            cancel.set()
        with pytest.raises(AiRequestCancelledError if cancelled else TimeoutError):
            rpc.receive()
        rpc.interrupt("thread", "turn")
    interrupt = json.loads((tmp_path / "interrupt").read_text())
    assert interrupt["method"] == "turn/interrupt"
    assert interrupt["params"] == {"threadId": "thread", "turnId": "turn"}


@pytest.mark.parametrize("cancelled", [True, False])
def test_blocked_pipe_write_is_bounded_and_process_reaped(tmp_path, cancelled):
    cancel = threading.Event()
    started = time.monotonic()
    timer = threading.Timer(0.25, cancel.set)
    try:
        with _rpc(tmp_path, "time.sleep(5)", cancel=cancel, timeout=5 if cancelled else 0.8) as rpc:
            if cancelled:
                timer.start()
            with pytest.raises(AiRequestCancelledError if cancelled else TimeoutError):
                rpc.call("turn/start", {"input": "x" * 2_000_000})
    finally:
        timer.cancel()
    assert time.monotonic() - started < 3
    assert rpc._process.poll() is not None
    assert not rpc._writer.is_alive()
    assert not rpc._reader.is_alive()


def test_cancel_before_start_takes_precedence_over_missing_executable(tmp_path):
    cancel = threading.Event()
    cancel.set()
    for error in (AiRequestCancelledError, CodexRpcError):
        with (
            pytest.raises(error),
            CodexRpc(command=[str(tmp_path / "missing.exe")], cwd=str(tmp_path), env={}, timeout=1, cancelled=cancel),
        ):
            pytest.fail("unexpected process start")
        cancel.clear()
