# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Local-only diagnostic detail lifecycle for desktop operations."""

from .events import read_events, read_requests, safe_text
from .group import LogGroup, bind_group, current_group, start_group
from .runtime import configure_logs, shutdown_logs

__all__ = [
    "LogGroup",
    "bind_group",
    "configure_logs",
    "current_group",
    "read_events",
    "read_requests",
    "safe_text",
    "shutdown_logs",
    "start_group",
]
