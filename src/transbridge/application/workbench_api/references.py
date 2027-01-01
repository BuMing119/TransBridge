# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only evidence for one explicitly authorised source, independent of assistant sessions."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import batched
import re

from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.dialogue.index import build_dialogue_index
from transbridge.application.io import EntryKey, EntrySnapshot, SourceNamespace
from transbridge.application.terminology.effective import (
    EffectiveSnapshotStatus,
    TerminologyLookupContext,
    resolve_snapshot,
)
from transbridge.application.translation.terminology_run_snapshot import (
    TerminologyRunSnapshotError,
    TerminologyRunSnapshotFactory,
    TerminologyRunSnapshotSource,
)
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.sdk.protocol import MAX_FRAME, MAX_PAGE_SIZE, WorkbenchError

from .queries import EntryReader


def _dialogue_entry(item: EntrySnapshot) -> TranslationEntry:
    return TranslationEntry(
        id=item.legacy_id,
        key=item.entry_key.local_key,
        entry_key=item.entry_key,
        original=item.original,
        translation=item.translation,
        stage=item.stage,
        context=item.context,
        metadata=item.metadata,
    )


def _stale() -> WorkbenchError:
    return WorkbenchError("READ_STALE", "参考资料在读取期间已变更。", retryable=True, next_step="请重新查询。")


@dataclass(frozen=True, slots=True, kw_only=True)
class References:
    """Run on a worker. The caller verifies the target ref and grants before dispatch."""

    identity: tuple[str, str]
    namespace: SourceNamespace
    plugin_id: str | None
    terms: TerminologyRunSnapshotSource | None
    reader: EntryReader
    check: Callable[[], None]

    def lookup(self, term: str) -> dict:
        self.check()
        if self.terms is None:
            return {"status": "missing", "reason": "no_terminology_source", "version": None, "rows": []}
        try:
            frozen = TerminologyRunSnapshotFactory(self.terms).freeze(*self.identity)
            self.check()
            ref = frozen.ref
            context = TerminologyLookupContext(*self.identity, plugin_id=self.plugin_id, version_id=ref.version_id)
            resolution = resolve_snapshot(frozen.effective_snapshot(), term, context)
            # Restoring the old revision would still succeed after a profile switch.
            # Compare the live effective line instead, before releasing any text.
            self.check()
            latest = self.terms.snapshot(*self.identity)
            self.check()
            if latest.snapshot_identity != ref.snapshot_identity or latest.decisions != frozen.decisions:
                raise _stale()
        except TerminologyRunSnapshotError as exc:
            raise WorkbenchError("REFERENCE_UNAVAILABLE", "无法读取有效术语，请检查当前版本的术语方案。") from exc

        result = {"version": ref.version_id, "rows": []}
        if ref.status is not EffectiveSnapshotStatus.READY:
            return dict(result, status="missing", reason=ref.status.value)
        if resolution.blocks_legacy_fallback:
            return dict(result, status="blocked", reason="no_effective_decision")
        decision = resolution.decision
        if decision is None:
            return dict(result, status="not_found", reason="no_matching_term")
        row = {"original": decision.original, "translation": decision.translation, "scope": decision.scope.kind.value}
        return dict(result, status="found", reason="", rows=[row])

    def context(self, key: EntryKey) -> dict:
        self.check()
        if key.namespace != self.namespace:
            raise WorkbenchError("SCOPE_DENIED", "目标不属于已授权来源。")
        targets = tuple(row.snapshot for row in self.reader.read((key,)))
        self._require_current()
        if len(targets) != 1 or targets[0].entry_key != key:
            raise _stale()
        target = _dialogue_entry(targets[0])
        index = build_dialogue_index((target,))
        location = index.locations.get(key)
        topic = None if location is None else index.quests[location[0]].topics[location[1]]
        if topic is None or topic.kind != "DIAL" or not re.fullmatch("[0-9A-F]{8}", topic.identity[-1]):
            return {"status": "missing", "reason": "no_explicit_topic", "relation": None, "evidence": None, "rows": []}

        rows = []
        size = 0
        found_target = False
        for page in batched(self.reader.source(), MAX_PAGE_SIZE - 1):
            self.check()
            entries = {key: target}
            for row in page:
                item = row.snapshot
                if item.entry_key.namespace != self.namespace:
                    raise _stale()
                if item.entry_key == key:
                    if found_target or item != targets[0]:
                        raise _stale()
                    found_target = True
                elif item.context and item.context.startswith(("DIAL", "INFO")):
                    entries[item.entry_key] = _dialogue_entry(item)
            if len(entries) == 1:
                continue
            for entry in self._related(key, entries):
                size += len(entry.original) + len(entry.translation)
                if size > MAX_FRAME or len(rows) >= MAX_PAGE_SIZE:
                    raise WorkbenchError("LIMIT_EXCEEDED", "同主题关联内容过多，无法完整返回。")
                # The stored topic link is not evidence of a speaker or a narrative order.
                rows.append({"original": entry.original, "translation": entry.translation, "speaker": None})
        self._require_current()
        if not found_target:
            raise _stale()
        _, quest_id, topic_id = topic.identity
        if not re.fullmatch("[0-9A-F]{8}", quest_id):
            quest_id = None
        return {
            "status": "found" if rows else "not_found",
            "reason": "" if rows else "no_related_rows",
            "relation": "same_topic",
            "evidence": {"topic_id": topic_id, "quest_id": quest_id},
            "rows": rows,
        }

    def _require_current(self) -> None:
        self.check()
        if not self.reader.current():
            raise _stale()
        self.check()

    def _related(self, target: EntryKey, entries: dict[EntryKey, TranslationEntry]) -> Iterable[TranslationEntry]:
        def current() -> bool:
            self.check()
            return True

        scope = AgentScope(
            source_id=self.namespace.value,
            version=self.identity[1],
            keys=tuple(entries),
            read_batch=lambda keys: (entries[key] for key in keys),
            current=current,
        )
        for key in scope.dialogue(target):
            yield entries[key]
