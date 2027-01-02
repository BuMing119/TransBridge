# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Wait on the connection worker for a read, within its original grant and deadline."""

from collections.abc import Callable
from time import monotonic, sleep
from typing import Literal

from transbridge.sdk.protocol import WorkbenchError

from .ports import Check

_WAIT_SECONDS = 2.0
_INTERVAL = 0.05


def read_when_ready[T](
    sample: Callable[[], T],
    check: Check,
    *,
    kind: Literal["query", "snapshot", "reference"] = "query",
    until: float | None = None,
) -> T:
    """Only sample non-consuming reads. Never restart a page, capture or command."""
    deadline = monotonic() + _WAIT_SECONDS
    if until is not None:
        deadline = min(deadline, until)
    resamples = 2
    while True:
        check()
        try:
            data = sample()
        except WorkbenchError as error:
            # Only a fresh snapshot asks for the latest view. An explicit revision
            # or row reference must keep its original meaning during the wait.
            if monotonic() >= deadline:
                raise
            stale = (kind == "snapshot" and error.code in {"READ_STALE", "VIEW_CHANGED"}) or (
                kind == "reference" and error.retryable and error.code == "READ_STALE"
            )
            if stale and resamples:
                resamples -= 1
            elif not error.retryable or error.code not in {"BUSY", "QUERY_PENDING"}:
                raise
        else:
            if kind != "snapshot" or not isinstance(data, dict) or not data.get("source_id") or data["ready"]:
                return data
            if monotonic() >= deadline:
                return data
        check()
        sleep(min(_INTERVAL, max(0.0, deadline - monotonic())))
