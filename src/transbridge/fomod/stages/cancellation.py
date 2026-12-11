# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.tasks import TaskCancelled


def raise_if_cancelled(signal: object | None) -> None:
    if signal is None:
        return
    state = getattr(signal, "is_cancelled", None)
    if state is None:
        is_set = getattr(signal, "is_set", None)
        cancelled = bool(is_set()) if callable(is_set) else False
    else:
        cancelled = bool(state() if callable(state) else state)
    if cancelled:
        raise TaskCancelled("FOMOD stage cancelled")
