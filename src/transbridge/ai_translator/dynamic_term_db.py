# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Mutable per-ESP terminology records, their revision, and transactional publication."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import fields
from datetime import datetime
from functools import wraps
import logging
import os
import threading

from .shared_term_snapshot import FrozenTermEntry
from .term_formats import TermEntry, dump_terms_json, load_terms_json
from .term_validation import valid_term_pair

logger = logging.getLogger(__name__)


def revisioned_dynamic_mutation(method: Callable) -> Callable:
    """Version supported local-database writes, including exceptional reloads."""

    @wraps(method)
    def mutate(database, *args, **kwargs):
        with database._lock:
            try:
                return method(database, *args, **kwargs)
            finally:
                database._revision += 1

    return mutate


class DynamicTermDatabase:
    """按 ESP stem 绑定，持久化到 data/ai_translator/{stem}/{stem}_terms.json。"""

    def __init__(self, esp_path: str, *, read_only: bool = False):
        stem = os.path.splitext(os.path.basename(esp_path))[0]
        from transbridge.paratranz.config_manager import LLMConfig

        ai_dir = (
            LLMConfig.get_ai_translator_dir(stem, create=False) if read_only else LLMConfig.get_ai_translator_dir(stem)
        )
        self._path = os.path.join(ai_dir, f"{stem}_terms.json")
        self._entries: list[TermEntry] = []
        self._lock = threading.RLock()
        self._revision = 0

    @property
    def path(self) -> str:
        return self._path

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    @revisioned_dynamic_mutation
    def load(self) -> None:
        if not os.path.exists(self._path):
            self._entries = []
            return
        try:
            loaded = load_terms_json(self._path, source=None)
            current = {entry.term: entry for entry in self._entries}
            refreshed = []
            for entry in loaded:
                if not entry.source:
                    entry.source = "dynamic"
                # Managers retain these records in their merged source views.
                # Reloading before a task write must not leave those views stale.
                existing = current.get(entry.term)
                if existing is not None:
                    for field in fields(TermEntry):
                        setattr(existing, field.name, getattr(entry, field.name))
                refreshed.append(existing if existing is not None else entry)
            self._entries = refreshed
        except Exception as exc:
            logger.warning("加载动态术语库失败 %s: %s", self._path, exc)
            self._entries = []

    def save(self) -> None:
        dump_terms_json(self._path, self._entries)

    @revisioned_dynamic_mutation
    def add(self, term: str, translation: str, source: str, context: str = "") -> None:
        if not valid_term_pair(term, translation):
            return
        for e in self._entries:
            if e.term == term:
                if e.source == "manual":
                    return  # 手动条目不被自动翻译覆盖
                e.translation = translation
                e.source = source
                e.context = context
                return
        self._entries.append(
            TermEntry(
                term=term,
                translation=translation,
                source=source,
                context=context,
                created_at=datetime.now().isoformat(timespec="seconds"),
            )
        )

    def add_many_and_save(self, terms: list[tuple[str, str, str, str]]) -> None:
        """原子性批量写入并保存，加锁保证并发安全。terms: [(term, translation, source, context), ...]"""
        with self._lock:
            for term, translation, source, context in terms:
                self.add(term, translation, source, context)
            self.save()

    def as_list(self) -> list[TermEntry]:
        return list(self._entries)


@contextmanager
def dynamic_term_transaction(database: DynamicTermDatabase):
    """Keep reload/save/acknowledgement private until the write is accepted.

    Reload and add mutate records retained by manager source views. Rollback
    restores those exact objects, then invalidates lookup caches by revision.
    Files are never restored here: they may now belong to an external writer.
    """
    with database._lock:
        original_list = database._entries
        originals = tuple((entry, FrozenTermEntry.capture(entry)) for entry in original_list)
        try:
            yield
        except Exception:
            for entry, snapshot in originals:
                restored = snapshot.mutable_copy()
                for field in fields(TermEntry):
                    setattr(entry, field.name, getattr(restored, field.name))
            original_list[:] = [entry for entry, _snapshot in originals]
            database._entries = original_list
            database._revision += 1
            raise
