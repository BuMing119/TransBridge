# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capture immutable identities from the issuing window without touching editor buffers."""

from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import accumulate

from transbridge.application.io import EntryKey
from transbridge.application.projects.source_content import source_content_identity
from transbridge.sdk.protocol import WorkbenchError
from transbridge.sdk.window_readiness import WindowIssue
from transbridge.ui.projection_types import active_source_name

from .entry_reader import readiness_error
from .state_observer import StateObserver


@dataclass(frozen=True, slots=True)
class WindowBinding:
    window: int
    generation: int
    project_id: str | None
    variant_id: str | None
    active_key: str | None
    slot: int
    source_id: str | None
    namespace: str | None
    available: bool
    loading: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class _FrozenKeys(Sequence[EntryKey]):
    """Keep immutable row indices, never model indexes or mutable entries, across threads."""

    keys: tuple[EntryKey, ...]
    order: tuple[int, ...] | range
    spans: tuple[tuple[int, int], ...]
    ends: tuple[int, ...]

    def __len__(self):
        return self.ends[-1] if self.ends else 0

    def __iter__(self):
        for start, stop in self.spans:
            for row in range(start, stop + 1):
                yield self.keys[self.order[row]]

    def __getitem__(self, index):
        if isinstance(index, slice):
            return tuple(self[i] for i in range(*index.indices(len(self))))
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        span = bisect_right(self.ends, index)
        row = self.spans[span][1] + 1 - (self.ends[span] - index)
        return self.keys[self.order[row]]


class StateReader:
    """All calls run on the window thread. Only frozen values may cross the boundary."""

    def __init__(self, ctx, step2, *, dialogue=None):
        self._ctx = ctx
        self._preview = step2
        self._surface = step2.workbench_surface
        self._dialogue = dialogue
        self._observer = StateObserver(ctx, step2)

    def registered(self, slot) -> bool:
        return bool(
            slot is not None
            and slot.source_id
            and slot.source_namespace
            and any(
                item.get("source_id") == slot.source_id and source_content_identity(item) == slot.source_namespace
                for item in self._ctx.project_sources
            )
        )

    def binding(self) -> WindowBinding:
        ctx = self._ctx
        slot = ctx.active_slot
        return WindowBinding(
            id(self._preview),
            ctx.project_open_generation,
            ctx.active_project_id,
            ctx.active_variant_id,
            ctx.active_key,
            id(slot),
            None if slot is None else slot.source_id,
            None if slot is None else slot.source_namespace,
            (
                (self.registered(slot) and ctx.collection is not None)
                or (slot is None and not ctx.slots and not ctx.project_sources)
            )
            and ctx.uses_authoritative_projection
            and ctx.active_version_identity is not None
            and not (ctx.project_opening or ctx.project_installing or ctx.project_view_failed)
            and not self._surface.paging.closed,
            ctx.project_opening or ctx.project_installing,
        )

    def describe(self) -> dict[str, str]:
        ctx = self._ctx
        if ctx.project_opening or ctx.project_installing:
            error = WindowIssue.PROJECT_LOADING.value
        elif ctx.project_view_failed:
            error = WindowIssue.PROJECT_FAILED.value
        elif not ctx.active_project_id and not ctx.slots and not self._surface.paging.closed:
            error = ""
        elif not self.binding().available:
            error = WindowIssue.UNAVAILABLE.value
        elif ctx.active_slot is None:
            error = ""
        elif not self.ready():
            error = WindowIssue.VIEW_PENDING.value
        else:
            error = readiness_error(ctx.collection)
        return {
            "project_id": ctx.active_project_id or "",
            "project": ctx.project_name or "",
            "variant": ctx.active_variant or "",
            "source": active_source_name(ctx) if ctx.active_slot is not None else "",
            "error": error,
        }

    def revision(self) -> tuple:
        ctx = self._ctx
        collection = ctx.collection
        return (
            ctx.project_revision,
            ctx.variant_revision,
            id(collection),
            None if collection is None else collection.collection_revision,
            getattr(collection, "token", None),
            getattr(getattr(collection, "change_journal", None), "version", None),
        )

    def ready(self) -> bool:
        surface = self._surface
        paging = surface.paging
        return (
            not paging.closed
            and self._ctx.collection is not None
            and not self._ctx.project_opening
            and not self._ctx.project_installing
            and not self._ctx.project_view_failed
            and not surface.filters_view.search_timer.isActive()
            and (paging.collection is None or (paging.collection is self._ctx.collection and paging.query_ready))
        )

    def _freeze(self, *, selection: bool) -> Sequence[EntryKey]:
        if self._ctx.active_slot is None and not self._ctx.slots:
            return ()
        if not self.ready():
            raise WorkbenchError("QUERY_PENDING", WindowIssue.VIEW_PENDING.value, retryable=True)
        surface = self._surface
        table = surface.table
        if surface.paging.collection is None:
            keys, order = table.key_order
        else:
            keys = surface.paging.result.rows.keys
            order = range(len(keys))
        spans = table.selected_row_spans() if selection else ((0, len(order) - 1),)
        if len(order) != table.rowCount() or (spans and spans[-1][1] >= len(order)):
            raise WorkbenchError("QUERY_PENDING", "表格正在刷新。", retryable=True)
        if not order or not spans:
            return ()
        ends = tuple(accumulate(last - first + 1 for first, last in spans))
        return _FrozenKeys(keys, order, spans, ends)

    def freeze_selection(self) -> Sequence[EntryKey]:
        return self._freeze(selection=True)

    def freeze_filtered(self) -> Sequence[EntryKey]:
        return self._freeze(selection=False)

    def selection(self) -> tuple[EntryKey, ...]:
        return tuple(self.freeze_selection())

    def filtered(self) -> tuple[EntryKey, ...]:
        return tuple(self.freeze_filtered())

    def focus(self) -> EntryKey | None:
        table = self._surface.table
        entry = table.entry_at_row(table.currentIndex().row()) if self.ready() else None
        return None if entry is None else entry.identity

    def editing(self) -> frozenset[EntryKey]:
        keys = self._surface.inline_edits.editing_keys()
        return keys if self._dialogue is None else keys | self._dialogue.editing_keys()

    def editable(self) -> bool:
        return (
            self.binding().available
            and self._ctx.editable_projection() is not None
            and self._ctx.project_commands is not None
            and self._ctx.runtime_context is not None
            and self._preview.isEnabled()
            and not self._surface.table.terminology_profile_active
        )

    def snapshot(self) -> dict:
        ctx = self._ctx
        binding = self.binding()
        surface = self._surface
        return {
            "project_id": binding.project_id,
            "project": ctx.project_name,
            "variant_id": binding.variant_id,
            "variant": ctx.active_variant,
            "source_id": binding.source_id,
            "source": active_source_name(ctx) if ctx.active_slot is not None else "",
            "source_key": binding.active_key,
            "dirty": ctx.dirty,
            "editable": self.editable(),
            "ready": self.ready(),
            "project_revision": ctx.project_revision,
            "variant_revision": ctx.variant_revision,
            "view_revision": self.view_revision(),
            "filter": ctx.filter_state,
            "sort": list(surface.paging.sort if surface.paging.collection is not None else surface.table.sorting),
        }

    def view_revision(self) -> int:
        return self._observer.view_revision()

    def intent_revision(self) -> int:
        return self._observer.intent_revision()

    def observe(self, callback: Callable[[], None], *, matches=None) -> Callable[[], None]:
        return self._observer.observe(self.binding if matches is None else matches, callback)

    def observe_window(self, changed, closed):
        return self._observer.observe(self.binding, closed, changed=changed)
