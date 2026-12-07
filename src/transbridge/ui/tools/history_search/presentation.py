# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Background query/probe runnables and display formatting for HistorySearchView."""

from __future__ import annotations

from PyQt6.QtCore import QObject, QRunnable, pyqtSignal

from transbridge.application.history_search import (
    HistoryEntryKind,
    HistorySearchHit,
    HistorySourceRef,
    HistorySourceType,
)
from transbridge.application.io.stage_policy import Stage
from transbridge.application.terminology.models import DecisionStatus
from transbridge.converter.translation_entry import STAGE_LABELS

_STAGE_TEXT = {stage.name: STAGE_LABELS[stage.value] for stage in Stage}
_TERM_STATUS_TEXT = {
    DecisionStatus.ADOPTED.value: "已采纳",
    DecisionStatus.MANUAL_CONFIRMED.value: "人工确认",
    DecisionStatus.REVIEW_REQUIRED.value: "待复核",
    DecisionStatus.UNRESOLVED.value: "未解决",
}
_HIDDEN_DETAIL_KEYS = frozenset({"entry_key", "record_id", "source_id", "project_id", "variant_id", "locator", "key"})
_STATUS_DETAIL_KEYS = frozenset({"stage", "status"})


class _QuerySignals(QObject):
    succeeded = pyqtSignal(int, object)
    failed = pyqtSignal(int, object)


class _ProbeSignals(QObject):
    succeeded = pyqtSignal(int, object, object, bool, bool)
    failed = pyqtSignal(int, object)


class _QueryRunnable(QRunnable):
    def __init__(self, generation, call, signals, cancelled) -> None:
        super().__init__()
        self._generation = generation
        self._call = call
        self._signals = signals
        self._cancelled = cancelled

    def run(self) -> None:
        if self._cancelled.is_set():
            return
        try:
            result = self._call()
        except Exception as exc:  # noqa: BLE001 - query adapter boundary
            if not self._cancelled.is_set():
                self._signals.failed.emit(self._generation, exc)
            return
        if not self._cancelled.is_set():
            self._signals.succeeded.emit(self._generation, result)


class _ProbeRunnable(QRunnable):
    def __init__(self, generation, index, signals, cancelled, *, auto_refresh: bool, from_refresh: bool) -> None:
        super().__init__()
        self._generation = generation
        self._index = index
        self._signals = signals
        self._cancelled = cancelled
        self._auto_refresh = auto_refresh
        self._from_refresh = from_refresh

    def run(self) -> None:
        if self._cancelled.is_set():
            return
        try:
            status = self._index.status()
            if self._cancelled.is_set():
                return
            scopes = self._index.scopes() if status.ready else ()
        except Exception as exc:  # noqa: BLE001 - probe adapter boundary
            if not self._cancelled.is_set():
                self._signals.failed.emit(self._generation, exc)
            return
        if not self._cancelled.is_set():
            self._signals.succeeded.emit(self._generation, status, scopes, self._auto_refresh, self._from_refresh)


def _source_ids(hit: HistorySearchHit) -> str:
    values = []
    for source in hit.sources:
        if source.source_type is HistorySourceType.PROJECT_VARIANT:
            value = source.plugin_id or source.project_id or source.source_id
        elif source.source_type is HistorySourceType.TERMINOLOGY:
            value = source.plugin_id or source.project_id or source.source_id
        else:
            value = source.dictionary_id or source.plugin_id or source.source_id
        if value not in values:
            values.append(value)
    return ", ".join(values)


def _source_type_prefix(source_type: HistorySourceType) -> str:
    if source_type is HistorySourceType.PROJECT_VARIANT:
        return "工程"
    if source_type is HistorySourceType.TERMINOLOGY:
        return "术语"
    return "词典"


def localize_status(text: str, *, kind: HistoryEntryKind | None = None) -> str:
    parts = []
    for chunk in text.split("/"):
        token = chunk.strip()
        if kind is HistoryEntryKind.TERM:
            parts.append(_TERM_STATUS_TEXT.get(token.casefold(), token))
        elif kind is HistoryEntryKind.TRANSLATION:
            parts.append(_STAGE_TEXT.get(token.upper(), token))
        else:
            parts.append(_STAGE_TEXT.get(token.upper()) or _TERM_STATUS_TEXT.get(token.casefold(), token))
    return " / ".join(parts)


def format_source_detail(source: HistorySourceRef) -> str:
    kind = _source_type_prefix(source.source_type)
    entry_kind = (
        HistoryEntryKind.TERM if source.source_type is HistorySourceType.TERMINOLOGY else HistoryEntryKind.TRANSLATION
    )
    label = source.label or source.plugin_id or source.dictionary_id or source.project_name or source.source_id
    details = [
        f"{key}={localize_status(str(value), kind=entry_kind) if key.casefold() in _STATUS_DETAIL_KEYS else value}"
        for key, value in source.details
        if key not in _HIDDEN_DETAIL_KEYS and value
    ]
    return f"{kind}｜{label}" if not details else f"{kind}｜{label}（{'；'.join(details)}）"


def _status_label(hit: HistorySearchHit) -> str:
    values = []
    if hit.has_alternatives:
        values.append("存在不同译法")
    if len(hit.sources) > 1:
        values.append(f"{len(hit.sources)} 个来源")
    if hit.status:
        values.append(localize_status(hit.status, kind=hit.kind))
    return "；".join(values) or "—"


__all__ = [
    "_ProbeRunnable",
    "_ProbeSignals",
    "_QueryRunnable",
    "_QuerySignals",
    "_source_ids",
    "_status_label",
    "format_source_detail",
    "localize_status",
]
