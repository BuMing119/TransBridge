# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Outstanding request priority shared by routing, restart and confirmation."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PrioritySnapshot:
    request_ids: tuple[str, ...] = ()


class RequestPriority:
    """Only the selection that observed an outstanding priority may clear it."""

    def __init__(self) -> None:
        self._snapshot = PrioritySnapshot()

    @property
    def snapshot(self) -> PrioritySnapshot:
        return self._snapshot

    def replace(self, request_ids: Iterable[str]) -> None:
        self._snapshot = PrioritySnapshot(tuple(request_ids))

    def consume(self, observed: PrioritySnapshot) -> None:
        if self._snapshot is observed:
            self.replace(())
