# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from transbridge.application.history_search import (
    HistorySearchRefreshService,
    HistorySearchService,
    HistorySearchTaskEntrypoint,
)
from transbridge.persistence.history_search import SqliteHistorySearchIndex

from .dictionary import DictionaryHistoryProvider
from .project_variant import ProjectVariantHistoryProvider
from .terminology import TerminologyHistoryProvider


@dataclass(frozen=True, slots=True)
class ProductionHistorySearch:
    index: SqliteHistorySearchIndex
    query: HistorySearchService
    refresh: HistorySearchRefreshService
    tasks: HistorySearchTaskEntrypoint


def build_production_history_search(
    *,
    persistence,
    task_runtime,
    translation_memory_root: str | Path,
) -> ProductionHistorySearch:
    index = SqliteHistorySearchIndex(Path(persistence.root) / "history-search" / "history.sqlite3")
    providers = (
        ProjectVariantHistoryProvider(persistence.project_catalog, persistence.projects),
        DictionaryHistoryProvider(translation_memory_root),
        TerminologyHistoryProvider(persistence.root, persistence.project_catalog, persistence.projects),
    )
    refresh = HistorySearchRefreshService(index, providers)
    query = HistorySearchService(index)
    return ProductionHistorySearch(index, query, refresh, HistorySearchTaskEntrypoint(task_runtime, refresh))
