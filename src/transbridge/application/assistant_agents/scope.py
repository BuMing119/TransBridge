# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read a frozen, explicitly selected set of identities through a bound reader."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import InitVar, dataclass, field, replace
from itertools import batched

from transbridge.application.dialogue.index import build_dialogue_index
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.terminology.effective import EffectiveTermResolution, TerminologyLookupContext
from transbridge.application.translation.terminology_run_snapshot import (
    FrozenEffectiveTerminologyPort,
    FrozenTerminologyRunSnapshot,
)
from transbridge.application.workbench_filters import FilterState, filtered_rows
from transbridge.converter.translation_entry import TranslationEntry


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentScope:
    source_id: str
    version: str
    keys: tuple[EntryKey, ...] | None
    read_batch: InitVar[Callable[[tuple[EntryKey, ...]], Iterable[TranslationEntry]]]
    current: Callable[[], bool] = field(repr=False)
    terminology: FrozenTerminologyRunSnapshot | None = field(default=None, repr=False)
    plugin_id: str | None = None
    _authorized: frozenset[EntryKey] = field(init=False, repr=False)
    _read_batch: Callable[[tuple[EntryKey, ...]], Iterable[TranslationEntry]] = field(init=False, repr=False)
    _terms: FrozenEffectiveTerminologyPort | None = field(init=False, repr=False)

    def __post_init__(self, read_batch):
        if not self.source_id or not self.version:
            raise ValueError("缺少调查来源或版本")
        SourceNamespace(self.source_id)
        if self.keys is not None:
            object.__setattr__(self, "keys", tuple(dict.fromkeys(self.keys)))
            if len({key.namespace for key in self.keys}) > 1:
                raise ValueError("选区包含多个来源")
        object.__setattr__(self, "_authorized", frozenset(self.keys or ()))
        object.__setattr__(self, "_read_batch", read_batch)
        terms = FrozenEffectiveTerminologyPort(self.terminology) if self.terminology is not None else None
        object.__setattr__(self, "_terms", terms)

    def restricted_to(self, authorized: Callable[[], bool]) -> AgentScope:
        """Retain the frozen reader and add a revocable request grant to every access."""
        return replace(self, read_batch=self._read_batch, current=lambda: authorized() and self.current())

    def require_current(self) -> None:
        if not self.current():
            raise ValueError("调查来源或版本已失效，请重新核对选区")

    def _rows(self, keys: tuple[EntryKey, ...]) -> tuple[TranslationEntry, ...]:
        self.require_current()
        if not keys:
            return ()
        if not self._authorized.issuperset(keys):
            raise ValueError("词条不在授权选区内")
        rows = {entry.identity: entry for entry in self._read_batch(keys)}
        self.require_current()
        if rows.keys() != set(keys):
            raise ValueError("授权词条缺失或来源不符")
        return tuple(rows[key] for key in keys)

    def read(self, keys: Iterable[EntryKey]) -> tuple[EntrySnapshot, ...]:
        snapshots = tuple(row.snapshot() for row in self._rows(tuple(keys)))
        self.require_current()
        return snapshots

    def matching(self, filters: FilterState = FilterState()) -> Iterator[EntrySnapshot]:
        self.require_current()
        if self.keys is None:
            raise ValueError("没有已确认的授权选区")
        for keys in batched(self.keys, 200):
            for entry, _key, _labels in filtered_rows(self._rows(keys), filters):
                yield entry.snapshot()
        self.require_current()

    def dialogue(self, key: EntryKey) -> Iterator[EntryKey]:
        """Only explicit topic links among authorized rows, never adjacent UI rows."""
        index = build_dialogue_index(self._rows((key,)))
        if key not in index.locations:
            return
        quest, topic, _ = index.locations[key]
        target = index.quests[quest].topics[topic]
        if target.kind != "DIAL" or target.identity[-1] in {"unknown", ""}:
            return
        for keys in batched(self.keys or (), 200):
            page = build_dialogue_index(self._rows(keys))
            for group in page.quests:
                for related in group.topics:
                    if related.identity == target.identity:
                        yield from (other for other in related.entries if other != key)
        self.require_current()

    def resolve(self, term: str) -> EffectiveTermResolution:
        self.require_current()
        if self.terminology is None or self._terms is None:
            raise ValueError("本次调查没有获准使用的术语快照")
        ref = self.terminology.ref
        context = TerminologyLookupContext(
            ref.local_project_id, ref.local_variant_id, plugin_id=self.plugin_id, version_id=ref.version_id
        )
        return self._terms.resolve(term, context)
