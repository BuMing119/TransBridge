# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Manage one previously issued automatic launch. Never search other windows for it."""

import json
import logging
from time import monotonic

from ._discovery import record_path
from ._pipe import validate_launch_id
from ._rendezvous import _exchange
from .protocol import WorkbenchError

_LOG = logging.getLogger(__name__)


def command(action: str, launch_id: str) -> bytes:
    if action not in ("abandon", "wake"):
        raise ValueError("Invalid launch control")
    validate_launch_id(launch_id)
    return json.dumps({"method": action, "launch": launch_id}, separators=(",", ":")).encode("ascii")


def parse_control(payload: bytes) -> tuple[str, str] | None:
    if len(payload) < 128 and payload.startswith((b'{"method":"abandon",', b'{"method":"wake",')):
        try:
            data = json.loads(payload.decode("ascii"))
            action, identifier = data["method"], data["launch"]
            if command(action, identifier) == payload:
                return action, identifier
        except (ValueError, KeyError, TypeError):
            pass
        raise WorkbenchError("INVALID_REQUEST", "无效的会话控制请求。")
    return None


def abandon(window_id: str, launch_id: str) -> None:
    """A failed probe has no usable receipt. Preserve its original error during cleanup."""
    try:
        _exchange(window_id, command("abandon", launch_id), deadline=monotonic() + 1)
    except (OSError, ValueError, WorkbenchError) as error:
        _LOG.warning("Could not release unclaimed workbench launch (%s)", type(error).__name__)


def wake(launch_id: str, *, deadline: float | None = None) -> None:
    """Only address the issuing window recorded beside the private endpoint."""
    with record_path(launch_id).with_name("window").open("rb") as stream:
        window_id = stream.read(33).decode("ascii")
    validate_launch_id(window_id)
    if deadline is not None and monotonic() >= deadline:
        raise TimeoutError("Launch wake deadline expired")
    if _exchange(window_id, command("wake", launch_id), deadline=deadline) != {"ready": True}:
        raise WorkbenchError("INVALID_RESPONSE", "工作台没有确认原会话已就绪。")
