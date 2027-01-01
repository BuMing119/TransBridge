# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Synthetic byte frames only, never connect to a real project or existing launch."""

from contextlib import closing, contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest

from transbridge.infra.workbench_ipc import listener as launch
from transbridge.infra.workbench_ipc.pipe import PipeServer, _create_listener
from transbridge.sdk import _pipe
from transbridge.sdk._pipe_security import current_user_sid

if os.name == "nt":
    import _winapi

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows named pipes")]
PROBE = Path(__file__).resolve().parents[3] / "scripts" / "probe_workbench_connection.py"


@pytest.fixture(scope="module")
def local_access():
    # A restricted process can create an owner-only object but cannot open it.
    # Check the effective ACL independently even when the OS denies a connection.
    name = _pipe.pipe_name(secrets.token_hex(16))
    listener_handle = _create_listener(name)
    try:
        try:
            handle = _pipe._open(name)
        except PermissionError as exc:
            if exc.winerror != _winapi.ERROR_ACCESS_DENIED:
                raise
            pytest.skip("This Windows logon cannot open owner-only named pipes (WinError 5)")
        _winapi.CloseHandle(handle)
    finally:
        _winapi.CloseHandle(listener_handle)


@contextmanager
def listener(handler=lambda payload: payload):
    launch_id, secret = secrets.token_hex(16), secrets.token_bytes(32)
    connected, disconnected, failed = Event(), Event(), Event()
    server = PipeServer(
        launch_id, secret, handler, on_connect=connected.set, on_disconnect=disconnected.set, on_failure=failed.set
    )
    with closing(server):
        server.start()
        yield server, launch_id, secret, connected, disconnected
    assert not failed.is_set()


@pytest.mark.parametrize("during_publish", [True, False])
def test_fatal_listener_exit_revokes_and_reports_failure_once(monkeypatch, during_publish):
    failure, reported = Event(), Event()
    grant = SimpleNamespace(id=secrets.token_hex(16), revoked=Event(), deadline=monotonic() + 60)
    session = SimpleNamespace(grant=grant, handle=bytes, connected=lambda: None, disconnected=lambda: None)
    statuses, retired = [], []

    def report(status):
        statuses.append(status)
        if status.startswith("连接失败"):
            reported.set()

    def fail_accept(*args, **kwargs):
        failure.wait(2)
        raise RuntimeError("Synthetic listener failure")

    def publish(*args):
        if during_publish:
            failure.set()
            reported.wait(1)

    monkeypatch.setattr(_winapi, "ConnectNamedPipe", fail_accept)
    monkeypatch.setattr(launch, "publish", publish)
    monkeypatch.setattr(launch, "revoke", retired.append)
    with closing(launch.Listener(session, report)) as transport:
        transport.start()
        if not during_publish:
            assert statuses == ["等待连接"]
            failure.set()
        assert reported.wait(1)
        assert grant.revoked.is_set()
        assert statuses[-1].startswith("连接失败")
        assert len(statuses) == (1 if during_publish else 2)
    assert retired == [grant.id]


def test_control_uses_two_processes(local_access):
    result = subprocess.run([sys.executable, "-I", str(PROBE)], capture_output=True, check=True, text=True, timeout=30)
    info, client, reply, elapsed = map(json.loads, result.stdout.splitlines())
    assert info == client
    assert reply == {"count": 3}
    assert elapsed["shutdown_ms"] < 1000


def test_listener_has_only_a_local_user_access_rule():
    # Read the kernel object's effective ACL. The default pipe ACL would include Everyone.
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    get_security = api.GetKernelObjectSecurity
    get_security.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD]
    convert = api.ConvertSecurityDescriptorToStringSecurityDescriptorW
    convert.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPWSTR),
        wintypes.LPDWORD,
    ]
    name = _pipe.pipe_name(secrets.token_hex(16))
    handle = _create_listener(name)
    try:
        with pytest.raises(OSError):
            _create_listener(name)
        data = ctypes.create_string_buffer(4096)
        size = wintypes.DWORD()
        dacl = 4
        assert get_security(handle, dacl, data, len(data), ctypes.byref(size))
        sddl = wintypes.LPWSTR()
        assert convert(data, 1, dacl, ctypes.byref(sddl), None)
        try:
            assert sddl.value.count("(") == 1
            assert f"(A;;0x{_pipe.PIPE_ACCESS:x};;;{current_user_sid()})" in sddl.value
        finally:
            ctypes.WinDLL("kernel32").LocalFree(sddl)
    finally:
        _winapi.CloseHandle(handle)


def test_grants_authenticate_independently_and_reconnect_without_logging_payload(local_access, caplog):
    with listener(lambda _: b"one") as first, listener(lambda _: b"two") as second:
        _, one, key, connected, disconnected = first
        _, two, other_key, *_ = second
        with pytest.raises(OSError):
            _pipe.connect_pipe(one, other_key)
        assert not connected.is_set()
        with closing(_pipe.connect_pipe(one, key)) as a, closing(_pipe.connect_pipe(two, other_key)) as b:
            assert a.exchange(b"token phrase") == b"one"
            assert b.exchange(b"token phrase") == b"two"
            assert connected.is_set()
        assert disconnected.wait(1)
        for _ in range(10):
            with closing(_pipe.connect_pipe(one, key)) as client:
                assert client.exchange(b"token phrase") == b"one"
        assert key.hex() not in caplog.text
        assert "token phrase" not in caplog.text


@pytest.mark.parametrize("stage", ["accept", "authentication", "idle"])
def test_close_interrupts_all_waits(local_access, stage):
    with listener() as (server, launch_id, secret, connected, disconnected):
        if stage == "authentication":
            handle = _pipe._open(_pipe.pipe_name(launch_id))
        elif stage == "idle":
            client = _pipe.connect_pipe(launch_id, secret)
            assert connected.wait(1)
        try:
            start = monotonic()
            server.close()
            assert monotonic() - start < 1
            if stage == "idle":
                assert disconnected.wait(1)
                with pytest.raises(OSError):
                    client.exchange(b"{}")
        finally:
            if stage == "authentication":
                _winapi.CloseHandle(handle)
            elif stage == "idle":
                client.close()
        with pytest.raises(OSError):
            _pipe.connect_pipe(launch_id, secret)


def test_half_open_session_expires_and_releases_listener(local_access, monkeypatch):
    monkeypatch.setattr(_pipe, "AUTH_TIMEOUT", 0.3)
    with listener() as (_, launch_id, secret, connected, _):
        handle = _pipe._open(_pipe.pipe_name(launch_id))
        try:
            with closing(_pipe.connect_pipe(launch_id, secret)) as client:
                assert client.exchange(b"{}") == b"{}"
                assert connected.is_set()
        finally:
            _winapi.CloseHandle(handle)


def test_client_authenticates_server_before_sending_requests(local_access, monkeypatch):
    monkeypatch.setattr(_pipe, "AUTH_TIMEOUT", 0.1)
    launch_id = secrets.token_hex(16)
    # A listening endpoint that never sends its challenge cannot hang a script.
    handle = _create_listener(_pipe.pipe_name(launch_id))
    try:
        start = monotonic()
        with pytest.raises(TimeoutError):
            _pipe.connect_pipe(launch_id, secrets.token_bytes(32))
        assert monotonic() - start < 1
    finally:
        _winapi.CloseHandle(handle)


def test_close_interrupts_response_to_unresponsive_client(local_access):
    received = Event()

    def handle(_request):
        received.set()
        return b"x" * _pipe.MAX_FRAME

    with listener(handle) as (server, launch_id, secret, _, disconnected):
        with closing(_pipe.connect_pipe(launch_id, secret)) as client:
            client._frames.send_bytes(b"{}")
            assert received.wait(1)
            server.close()
            assert disconnected.wait(1)


def test_timed_out_exchange_cannot_be_reused(local_access):
    finish = Event()

    def handle(request):
        finish.wait(1)
        return request

    with listener(handle) as (_, launch_id, secret, _, disconnected):
        with closing(_pipe.connect_pipe(launch_id, secret)) as client:
            try:
                with pytest.raises(TimeoutError):
                    client.exchange(b"{}", timeout=0.1)
                with pytest.raises(ConnectionAbortedError):
                    client.exchange(b"{}")
            finally:
                finish.set()
        assert disconnected.wait(1)


def test_message_boundary_and_oversized_raw_frame(local_access):
    payload = b"x" * _pipe.MAX_FRAME
    requests = []

    def handle(data):
        requests.append(len(data))
        return data

    with listener(handle) as (_, launch_id, secret, _, disconnected):
        with closing(_pipe.connect_pipe(launch_id, secret)) as client:
            assert client.exchange(payload) == payload
            with pytest.raises(ValueError):
                client.exchange(payload + b"!")
        assert disconnected.wait(1)
        disconnected.clear()
        # Bypass the client's size check to verify enforcement at the receiving end too.
        with closing(_pipe.connect_pipe(launch_id, secret)) as client:
            operation, _ = _winapi.WriteFile(client._frames._handle, payload + b"!", overlapped=True)
            assert disconnected.wait(2)
            assert _winapi.WaitForSingleObject(operation.event, 1000) == _winapi.WAIT_OBJECT_0
        assert requests == [_pipe.MAX_FRAME]
        with closing(_pipe.connect_pipe(launch_id, secret)) as client:
            assert client.exchange(b"{}") == b"{}"
