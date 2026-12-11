# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from typing import Protocol

from ..models import HistoryQuery, HistorySearchPage, HistorySearchScope, IndexStatus


class HistorySearchQueryPort(Protocol):
    def query(self, request: HistoryQuery) -> HistorySearchPage: ...

    def scopes(self) -> tuple[HistorySearchScope, ...]: ...

    def status(self) -> IndexStatus: ...


class HistorySearchService:
    """Read-only application boundary used by desktop and future entrypoints."""

    def __init__(self, index: HistorySearchQueryPort) -> None:
        self._index = index

    def query(self, request: HistoryQuery) -> HistorySearchPage:
        return self._index.query(request)

    def scopes(self) -> tuple[HistorySearchScope, ...]:
        return self._index.scopes()

    def status(self) -> IndexStatus:
        return self._index.status()
