# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Discover authenticated live windows. A window ID is never a script launch."""

from contextlib import closing
import json
from time import monotonic, sleep

from . import _discovery
from ._pipe import connect_pipe, validate_launch_id
from .protocol import WorkbenchError, decode_response
from .window_readiness import normalize_window_error

_WINDOW_FIELDS = {"window_id", "ticket", "project_id", "project", "variant_id", "variant", "source", "error"}


def window_request(ticket: str | None = None) -> bytes:
    if ticket is None:
        return b'{"method":"describe"}'
    validate_launch_id(ticket)
    return json.dumps({"method": "open", "ticket": ticket}, separators=(",", ":")).encode("ascii")


def parse_window_request(payload: bytes) -> str | None:
    """Parse only discovery and new session requests. Existing grants use separate controls."""
    if payload == window_request():
        return None
    if len(payload) < 128:
        try:
            request = json.loads(payload.decode("ascii"))
            if isinstance(request, dict) and (ticket := request.get("ticket")) and payload == window_request(ticket):
                return ticket
        except (ValueError, RecursionError):
            pass
    raise WorkbenchError("INVALID_REQUEST", "窗口发现请求无效。")


def _exchange(identifier: str, payload: bytes, *, deadline: float | None = None) -> dict:
    secret = _discovery.resolve(identifier, window=True)
    options = {} if deadline is None else {"deadline": deadline}
    with closing(connect_pipe(identifier, secret, **options)) as pipe:
        timeout = 15.0 if deadline is None else min(15.0, deadline - monotonic())
        if timeout <= 0:
            raise TimeoutError("Window request deadline expired")
        response = pipe.exchange(payload, timeout=timeout)
    return decode_response(response, request_id=identifier)


def _describe(identifier: str) -> dict:
    # Only the read-only request may be repeated. A lost session reply is ambiguous.
    deadline = monotonic() + 3.0
    for attempt in range(3):
        try:
            return _exchange(identifier, window_request(), deadline=deadline)
        except (WorkbenchError, TimeoutError) as exc:
            if isinstance(exc, WorkbenchError) and exc.code not in {"BUSY", "TIMEOUT"}:
                raise
            if attempt == 2 or monotonic() >= deadline:
                raise
            sleep(0.1)


def discover(*, window_id: str | None = None) -> list[dict]:
    """Read only the named window, or account for every live window before inferring a target."""
    windows = []
    identifiers = [window_id] if window_id is not None else _discovery.window_ids()
    for identifier in identifiers:
        try:
            info = _describe(identifier)
        except FileNotFoundError:
            # Closed during discovery, or stale data left behind after a crash.
            continue
        except WorkbenchError as exc:
            if exc.code in {"NOT_INITIALIZED", "BINDING_EXPIRED"}:
                continue
            raise
        if (
            info.keys() != _WINDOW_FIELDS
            or info["window_id"] != identifier
            or not all(isinstance(value, str) for value in info.values())
        ):
            raise WorkbenchError("INVALID_RESPONSE", "工作台窗口信息无效。")
        validate_launch_id(info["ticket"])
        windows.append({**info, "error": normalize_window_error(info["error"])})
    return windows


def request_session(window: dict) -> str:
    """Create one independent session. Never retry a lost response against another window."""
    try:
        result = _exchange(window["window_id"], window_request(window["ticket"]))
    except FileNotFoundError:
        raise WorkbenchError("WINDOW_NOT_FOUND", "原工作台窗口已关闭。") from None
    if result.keys() != {"launch_id"}:
        raise WorkbenchError("INVALID_RESPONSE", "没有收到有效的工作台连接标识。")
    validate_launch_id(result["launch_id"])
    return result["launch_id"]
