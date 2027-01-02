# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capabilities supplied by one live window to the connection worker."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import TYPE_CHECKING, Protocol

from transbridge.application.io import EntryKey, EntrySnapshot

if TYPE_CHECKING:
    from .queries import EntryReader
    from .references import References

type Check = Callable[[], None]


class WorkbenchPort(Protocol):
    """Check the deadline and binding on the owning thread before accessing the view."""

    def verify(self, check: Check, *, revision: object = None, view: int | None = None) -> None: ...
    def observe(self, check: Check) -> dict: ...
    def snapshot(self, check: Check, *, expected_view: int | None = None) -> dict: ...
    def keys(
        self, scope: str, check: Check, *, expected_view: int | None = None, wait_for_query: bool = False
    ) -> Sequence[EntryKey]: ...
    def revision(self, check: Check) -> object: ...
    def reader(self, check: Check) -> EntryReader: ...
    def editing(self, check: Check) -> frozenset[EntryKey]: ...
    def references(self, check: Check) -> References: ...
    def change_view(
        self, method: str, params: dict, keys: Collection[EntryKey], check: Check, *, read_revision: object = None
    ) -> int: ...


class TaskPort(Protocol):
    """Keep long-running tasks bound to one visit after the submitting request expires."""

    def verify_receipt(self, receipt: dict) -> None: ...

    def handle(
        self,
        grant_id: str,
        method: str,
        params: dict,
        operation_id: str | None,
        check: Check,
        request_check: Check,
        *,
        keys: tuple[EntryKey, ...] | None = None,
    ) -> dict: ...


class EditPort(Protocol):
    """Apply edits and process operation history requests for the bound workbench."""

    def apply(
        self,
        grant_id: str,
        operation_id: str,
        before: dict[str, EntrySnapshot],
        params: dict,
        check: Check,
        *,
        request_check: Check,
    ) -> dict: ...

    def command(
        self,
        grant_id: str,
        operation_id: str | None,
        method: str,
        params: dict,
        check: Check,
        *,
        request_check: Check,
    ) -> dict: ...
