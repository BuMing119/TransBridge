# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from transbridge.application.history_search import (
    HistoryDiagnostic,
    HistoryEntryKind,
    HistorySourceRef,
    HistorySourceType,
    ProviderResult,
    SourceRecord,
)
from transbridge.translation_memory.library import DictionaryLibraryError, iter_library_history

from .source_scope import raise_if_cancelled


class DictionaryHistoryProvider:
    name = "翻译词典"

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def collect(self, cancellation) -> ProviderResult:
        records: list[SourceRecord] = []
        diagnostics: list[HistoryDiagnostic] = []
        try:
            for game, src, dst, name, record_id, mod, original, translation in iter_library_history(self._root):
                raise_if_cancelled(cancellation)
                library_id = json.dumps([game, src, dst, name], ensure_ascii=False)
                records.append(
                    SourceRecord(
                        HistoryEntryKind.TRANSLATION,
                        original,
                        translation,
                        HistorySourceRef(
                            HistorySourceType.DICTIONARY,
                            f"library:{library_id}:{record_id}",
                            name or "个人库",
                            plugin_id=mod,
                            dictionary_id=library_id,
                            details=(("game", game), ("library", name or "个人库")),
                        ),
                        source_locale=src,
                        target_locale=dst,
                    )
                )
        except (DictionaryLibraryError, OSError, ValueError) as exc:
            diagnostics.append(HistoryDiagnostic("HISTORY_DICTIONARY_INVALID", f"词典读取失败：{exc}", self.name))
        return ProviderResult(tuple(records), tuple(diagnostics))
