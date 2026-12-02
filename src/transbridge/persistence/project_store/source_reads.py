# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Purpose-specific source reads for sync and task conflict validation."""

from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from transbridge.application.contracts import DomainError, ErrorCategory
from transbridge.application.io.identity import SourceNamespace
from transbridge.application.io.plugin_dialogue_order import dialogue_order_from_snapshot
from transbridge.application.projects.source_extraction import hydrate_extracted, reconstructed_source_snapshot
from transbridge.application.projects.source_hydration_cache import SourceReadHydration
from transbridge.application.translation.result_merge import source_locator_signature
from transbridge.parser.plugin.dialogue_order_binary import DialogueOrderCancelled
from transbridge.persistence.v2.ids import ProjectId, VariantId
from transbridge.persistence.v2.variant import SourceFingerprint

from .connection import project_connection
from .format import ProjectStorageConflict
from .reads import iter_source_read_entries, read_entries, read_namespace_counts, read_sources, require_variant

_CACHE_LIMIT = 16
_CACHE_ROW_LIMIT = 50_000

type _DatabaseSignature = tuple[int, int, bytes]
type _SourceCacheKey = tuple[Path, ProjectId, VariantId, SourceNamespace]


@dataclass(frozen=True, slots=True)
class _CachedSourceRead:
    signature: _DatabaseSignature
    hydration: SourceReadHydration
    includes_dialogue_order: bool


def _db_file_signature(path: Path) -> _DatabaseSignature | None:
    try:
        stat = path.stat()
        if stat.st_size < 28:
            return None
        with path.open("rb") as stream:
            stream.seek(24)
            counter = stream.read(4)
        return (stat.st_size, stat.st_mtime_ns, counter) if len(counter) == 4 else None
    except OSError:
        return None


class ProjectSourceReads:
    def __init__(self, projects, lifecycle) -> None:
        self.projects = projects
        self.lifecycle = lifecycle
        self._cache: OrderedDict[_SourceCacheKey, _CachedSourceRead] = OrderedDict()
        self._cache_lock = RLock()

    def source(self, variant, namespace, *, include_dialogue_order=False, cancellation=None) -> SourceReadHydration:
        _check_cancelled(cancellation)
        fingerprint = next(item for item in variant.source_fingerprints if item.namespace == namespace)
        draft = self._drafts(variant).get(namespace)
        if draft is not None:
            hydration = hydrate_extracted(draft, None)
            entries = hydration.entries
            metadata = hydration.source_snapshot
            try:
                dialogue = (
                    dialogue_order_from_snapshot(metadata, cancellation=cancellation)
                    if include_dialogue_order and metadata is not None
                    else None
                )
            except DialogueOrderCancelled as exc:
                raise DomainError(
                    ErrorCategory.CANCELLED, "DIALOGUE_ORDER_CANCELLED", "已取消对话排序准备。", cause=exc
                ) from exc
            return SourceReadHydration(SourceFingerprint(namespace, fingerprint.sha256), tuple(entries), dialogue)

        path = self.projects.store_for(variant.ref.project_id).path
        cache_key = (path, variant.ref.project_id, variant.ref.identity, namespace)
        with self._cache_lock:
            signature = _db_file_signature(path)
            cached = self._cache.get(cache_key)
            if cached is not None:
                if cached.signature != signature:
                    del self._cache[cache_key]
                elif cached.hydration.fingerprint == fingerprint and (
                    not include_dialogue_order or cached.includes_dialogue_order
                ):
                    self._cache.move_to_end(cache_key)
                    if not include_dialogue_order and cached.includes_dialogue_order:
                        return SourceReadHydration(fingerprint, cached.hydration.entries, None)
                    return cached.hydration

        with project_connection(path) as connection:
            require_variant(connection, variant.ref.identity)
            sources = read_sources(connection, namespace, native_fields=include_dialogue_order)
            if len(sources) != 1 or sources[0].fingerprint != fingerprint.sha256:
                raise ProjectStorageConflict("source changed before its translation facts could be loaded")
            entries = []
            for entry in iter_source_read_entries(connection, namespace):
                _check_cancelled(cancellation)
                entries.append(entry)
        metadata = (
            reconstructed_source_snapshot(sources[0], ())
            if include_dialogue_order and sources[0].format_id.value == "plugin.sse"
            else None
        )
        try:
            dialogue = (
                dialogue_order_from_snapshot(metadata, cancellation=cancellation)
                if include_dialogue_order and metadata is not None
                else None
            )
        except DialogueOrderCancelled as exc:
            raise DomainError(
                ErrorCategory.CANCELLED, "DIALOGUE_ORDER_CANCELLED", "已取消对话排序准备。", cause=exc
            ) from exc
        hydration = SourceReadHydration(SourceFingerprint(namespace, fingerprint.sha256), tuple(entries), dialogue)
        if signature is not None and len(hydration.entries) <= _CACHE_ROW_LIMIT:
            self._publish_cached_source(cache_key, _CachedSourceRead(signature, hydration, include_dialogue_order))
        return hydration

    def _publish_cached_source(self, key: _SourceCacheKey, candidate: _CachedSourceRead) -> None:
        with self._cache_lock:
            # Validate at publication so an earlier read cannot displace a newer result.
            if _db_file_signature(key[0]) != candidate.signature:
                return
            previous = self._cache.get(key)
            if (
                previous is not None
                and previous.signature == candidate.signature
                and previous.hydration.fingerprint == candidate.hydration.fingerprint
                and previous.includes_dialogue_order
                and not candidate.includes_dialogue_order
            ):
                return
            self._cache[key] = candidate
            self._cache.move_to_end(key)
            rows = sum(len(item.hydration.entries) for item in self._cache.values())
            while len(self._cache) > _CACHE_LIMIT or rows > _CACHE_ROW_LIMIT:
                _, removed = self._cache.popitem(last=False)
                rows -= len(removed.hydration.entries)

    def namespace_counts(self, variant) -> Counter[SourceNamespace]:
        """Count visible entries per namespace via SQL aggregation plus in-memory overlay."""
        path = self.projects.store_for(variant.ref.project_id).path
        drafts = self._drafts(variant)
        pending = variant.entries.pending() if hasattr(variant.entries, "pending") else ()
        non_draft_pending = [entry for entry in pending if entry.entry_key.namespace not in drafts]
        with project_connection(path) as connection:
            counts = Counter(read_namespace_counts(connection, variant.ref.identity))
            if non_draft_pending:
                saved_rows = read_entries(
                    connection,
                    variant.ref.identity,
                    (entry.entry_key for entry in non_draft_pending),
                )
                stored_by_key = {row.snapshot.entry_key: row.state for row in saved_rows}
                for entry in non_draft_pending:
                    stored = stored_by_key.get(entry.entry_key)
                    was_visible = stored is not None and not stored.tombstone
                    now_visible = not entry.tombstone
                    if was_visible != now_visible:
                        counts[entry.entry_key.namespace] += 1 if now_visible else -1
        for ns, draft in drafts.items():
            draft_states = {item.snapshot.entry_key: item.state for item in draft.entries}
            for entry in pending:
                if entry.entry_key.namespace == ns:
                    draft_states[entry.entry_key] = entry
            counts[ns] = sum(1 for state in draft_states.values() if not state.tombstone)
        for ns in tuple(counts):
            if counts[ns] <= 0:
                del counts[ns]
        return counts

    def result_texts(self, project, variant, keys, _context):
        fingerprints = {item.namespace: item.sha256 for item in variant.source_fingerprints}
        selected = set(keys)
        if not selected:
            return {}
        drafts = self._drafts(variant)
        draft_rows = {
            item.snapshot.entry_key: item.snapshot
            for source in drafts.values()
            for item in source.entries
            if item.snapshot.entry_key in selected
        }
        path = self.projects.store_for(ProjectId(project.envelope.identity)).path
        with project_connection(path) as connection:
            saved_rows = read_entries(
                connection,
                variant.ref.identity,
                (key for key in selected if key.namespace not in drafts),
            )
        entries = {row.snapshot.entry_key: row.snapshot for row in saved_rows}
        entries.update(draft_rows)
        return {
            key: (
                entry.original,
                entry.context or "",
                source_locator_signature(entry.metadata, entry.string_id, fingerprints[key.namespace]),
            )
            for key, entry in entries.items()
            if key.namespace in fingerprints
        }

    def _drafts(self, variant):
        active = self.lifecycle.active
        if active is None or active.formal_variant_ref != variant.ref:
            return {}
        fingerprints = {item.namespace: item.sha256 for item in variant.source_fingerprints}
        return {
            item.namespace: item
            for item in active.source_additions
            if fingerprints.get(item.namespace) == item.fingerprint
        }


def _check_cancelled(cancellation):
    if cancellation is not None and cancellation.is_cancelled:
        raise DomainError(ErrorCategory.CANCELLED, "DIALOGUE_ORDER_CANCELLED", "已取消来源读取。")
