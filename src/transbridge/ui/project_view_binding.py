# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own the Qt-thread projection binding and atomic project-open handoff."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import logging
from threading import Condition

from PyQt6.QtCore import QThread

from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult
from transbridge.application.projections.models import DeferredProjectRows, copy_projection_value
from transbridge.application.projects.nexus_binding import NexusProjectBinding
from transbridge.application.projects.source_content import source_content_identity
from transbridge.ui.entry_projection import EntryProjectionUpdate, prepare_projected_entries, sync_projected_entries
from transbridge.ui.project_labels import project_entry_labels
from transbridge.ui.project_rows import ProjectRowsCollection, sync_paged_collections
from transbridge.ui.projection_consistency import PreparedProjectionConsistency, ProjectionConsistency
from transbridge.ui.projection_types import CollectionSlot

_UNSET = object()
_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProjectViewState:
    dirty: bool = False
    revision: int | None = None
    project_revision: int | None = None
    variant_revision: int | None = None
    project_id: str | None = None
    name: str | None = None
    sources: tuple[dict, ...] = ()
    variants: tuple[dict, ...] = ()
    variant_id: str | None = None
    binding: dict | None = None
    nexus_binding: NexusProjectBinding | None = None
    label_library: dict = field(default_factory=dict)
    entry_labels: dict = field(default_factory=dict)
    exact_labels: dict = field(default_factory=dict)
    snapshot: object = field(default=None, repr=False, compare=False)
    consistency: PreparedProjectionConsistency | None = field(default=None, repr=False, compare=False)
    initial_source_key: str | None = None

    @classmethod
    def capture(cls, snapshot, previous_labels):
        if snapshot is None:
            return cls()
        values = snapshot.values
        binding = copy_projection_value(values.get("paratranz_binding"))
        nexus = copy_projection_value(values.get("nexus_binding"))
        if isinstance(binding, dict):
            int(binding["project_id"])
        rows = values.get("entries", ())
        labels, exact = project_entry_labels(
            rows.prepared() if isinstance(rows, DeferredProjectRows) else rows, previous_labels
        )
        return cls(
            dirty=snapshot.dirty,
            revision=snapshot.revision,
            project_revision=_optional(values.get("project_revision"), int),
            variant_revision=_optional(values.get("variant_revision"), int),
            project_id=_optional(values.get("project_id"), str),
            name=_optional(values.get("project_name"), str),
            sources=tuple(copy_projection_value(item) for item in values.get("sources", ())),
            variants=tuple(copy_projection_value(item) for item in values.get("variants", ())),
            variant_id=_optional(values.get("variant_id") or values.get("active_variant_id"), str),
            binding=None if not isinstance(binding, dict) else binding,
            nexus_binding=None if nexus is None else NexusProjectBinding.from_mapping(nexus),
            label_library={
                str(key): copy_projection_value(value) for key, value in (values.get("label_library") or {}).items()
            },
            entry_labels=labels,
            exact_labels=exact,
            snapshot=snapshot,
        )

    @property
    def project_identity(self):
        return self.project_id, self.name, self.sources, self.variants

    def committed(self, snapshot):
        """Retarget prepared data to the acknowledged revision without recapturing entries."""
        values = snapshot.values
        expected = (self.project_id, self.project_revision, self.variant_id, self.variant_revision, self.revision)
        observed = (
            values.get("project_id"),
            values.get("project_revision"),
            values.get("variant_id") or values.get("active_variant_id"),
            values.get("variant_revision"),
            snapshot.revision,
        )
        if observed != expected:
            raise ValueError("The committed project changed after its workbench view was prepared")
        return replace(self, dirty=snapshot.dirty, snapshot=snapshot)


def _optional(value, convert):
    return None if value is None else convert(value)


def prepare_project_view(snapshot):
    """Capture metadata and label indices before the worker hands ownership to Qt."""
    return ProjectViewState.capture(snapshot, {})


def _snapshot_identity(snapshot):
    if snapshot is None:
        return None
    return (
        snapshot.stream_id,
        snapshot.revision,
        snapshot.persisted_revision,
        snapshot.values.get("variant_id") or snapshot.values.get("active_variant_id"),
    )


def _same_entry_scope(previous, current):
    if previous is None or current is None:
        return False
    project = previous.values.get("project_id")
    variant = previous.values.get("variant_id") or previous.values.get("active_variant_id")
    return (
        project is not None
        and variant is not None
        and previous.stream_id == current.stream_id
        and project == current.values.get("project_id")
        and variant == (current.values.get("variant_id") or current.values.get("active_variant_id"))
    )


class ProjectViewBinding:
    """Keep queued notifications outside the GUI's project installation transaction."""

    def __init__(self, context, store):
        self.context, self.store = context, store
        self.state = ProjectViewState()
        self.installing = False
        self.failed = False
        self._subscription = None
        self._lock = Condition()
        self._generation = 0
        self._token = None
        self._installed = False
        self._installed_snapshot = None
        self._pending = _UNSET
        self._sequence = 0
        self._applied_sequence = 0
        self._deliveries = 0
        self._closed = False
        self._consistency = ProjectionConsistency()

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    @property
    def opening(self):
        with self._lock:
            return self._token is not None

    def start(self):
        if self.store is not None:
            self._subscription = self.store.subscribe(self.receive)

    def close(self):
        with self._lock:
            self._closed = True
            self._token = None
            self._pending = _UNSET
            self._lock.notify_all()
        subscription, self._subscription = self._subscription, None
        if subscription is not None:
            subscription.close()

    def receive(self, snapshot):
        with self._lock:
            if self._closed:
                return
            self._sequence += 1
            sequence = self._sequence
            if self._token is not None:
                self._pending = (sequence, snapshot)
                return
        if QThread.currentThread() != self.context.thread():
            previous = self.state.snapshot
            prepared = None
            if not self.installing and _same_entry_scope(previous, snapshot) and (slots := self._materialized_slots()):
                try:
                    prepared = prepare_projected_entries(slots, previous, snapshot)
                except Exception:
                    # A preparation failure must not strand queued delivery or
                    # a background save waiting for it. Retain the cause and
                    # reconcile the current view at the normal Qt boundary.
                    _logger.exception("Unable to prepare project entries; retrying reconciliation on Qt delivery")
            with self._lock:
                if self._closed:
                    return
            self.context.safe_mutate(lambda: self._deliver(sequence, snapshot, prepared))
        else:
            self._deliver(sequence, snapshot)

    def _deliver(self, sequence, snapshot, prepared=None):
        with self._lock:
            if self._closed or sequence <= self._applied_sequence:
                return
            if self._token is not None:
                if self._pending is _UNSET or sequence > self._pending[0]:
                    self._pending = (sequence, snapshot)
                return
            self._applied_sequence = sequence
            self._deliveries += 1
        try:
            self.apply(snapshot, prepared=prepared)
        finally:
            with self._lock:
                self._deliveries -= 1
                self._lock.notify_all()

    def begin(self):
        self._require_gui_thread()
        with self._lock:
            if self._closed:
                raise RuntimeError("The project projection binding is closed")
            if self._token is not None:
                raise RuntimeError("A project is already opening")
            self._generation += 1
            self._token = self._generation
            self._installed = False
            self._installed_snapshot = None
            self._pending = _UNSET
            self._lock.notify_all()
            token = self._token
        self.context.project_editability_changed.emit()
        return token

    def install_working_sources(self, identity, *, additions=(), removals=(), view_token=None):
        """Install a pending catalogue from the working copy without reopening SQLite."""
        self._require_gui_thread()
        context = self.context
        snapshot = None if self.store is None else self.store.snapshot()
        if snapshot is None or identity != context.active_version_identity:
            return False
        values = snapshot.values
        if identity != (values.get("project_id"), values.get("variant_id")):
            return False
        registered = {source["source_id"]: source_content_identity(source) for source in values.get("sources", ())}
        if registered.keys() & set(removals):
            return False
        for key, slot in additions:
            source_id = slot.source_id or key
            namespace = slot.source_namespace
            if source_id not in registered or (namespace is not None and registered[source_id] != namespace):
                return False
        slots = {
            key: slot
            for key, slot in context.slots.items()
            if key not in removals and (slot.source_id is None or slot.source_id in registered)
        }
        if additions:
            keys = (entry.identity for _, slot in additions for entry in slot.collection)
            update = EntryProjectionUpdate.from_snapshot(snapshot, keys=keys)
            for key, slot in additions:
                if slots.get(key) is not slot:
                    slot.collection = update.collection(slot.collection)
                slots[key] = slot
        preferred = additions[-1][0] if additions else context.active_key
        state = replace(ProjectViewState.capture(snapshot, context._entry_labels_exact), initial_source_key=preferred)
        owns_token = view_token is None
        if owns_token and self.opening:
            return False
        token = self.begin() if owns_token else view_token
        installed = False
        try:
            if self.store.snapshot() is snapshot:
                installed = self.install(
                    token, snapshot, tuple(slots.items()), state=state, recover_source_update=True, working_sources=True
                )
        finally:
            if owns_token:
                self.finish(token)
        return installed and not self.failed

    def install(self, token, snapshot, slots, *, state=None, recover_source_update=False, working_sources=False):
        with self._lock:
            if self._closed or token != self._token or self._installed:
                return False
        self._require_gui_thread()
        # Validate and derive everything before changing any visible reference.
        prepared_slots = {}
        for key, slot in slots:
            if not isinstance(key, str) or not key or key in prepared_slots or not isinstance(slot, CollectionSlot):
                raise ValueError("Project slots require unique non-empty source identities and CollectionSlot values")
            prepared_slots[key] = slot
        if state is not None and (not isinstance(state, ProjectViewState) or state.snapshot is not snapshot):
            raise ValueError("Prepared project view must belong to the exact installation snapshot")
        next_state = state or ProjectViewState.capture(snapshot, self.context._entry_labels_exact)
        context = self.context
        preserved = (
            tuple(slot for key, slot in prepared_slots.items() if context.slots.get(key) is slot)
            if working_sources
            else ()
        )
        with self._lock:
            if self._closed or token != self._token:
                return False
            if self._pending is not _UNSET:
                queued = self._pending[1]
                if _snapshot_identity(queued) != _snapshot_identity(snapshot) and not (
                    recover_source_update
                    and _same_entry_scope(queued, snapshot)
                    and queued.revision <= snapshot.revision
                    and queued.persisted_revision <= snapshot.persisted_revision
                ):
                    return False
            if next_state.consistency is not None:
                consistency = next_state.consistency.take(snapshot, prepared_slots.values())
                if consistency is not None:
                    self._consistency = consistency
                next_state = replace(next_state, consistency=None)
            self._installed = True
            self._installed_snapshot = snapshot
            self._applied_sequence = self._sequence
            self._pending = _UNSET
            self.installing = True
            context.install_project_slots(prepared_slots, initial_key=next_state.initial_source_key)
            self.failed = False
        try:
            self._apply_state(next_state, preserved_slots=preserved)
            context.collection_list_changed.emit()
        finally:
            with self._lock:
                self.installing = False
                self._lock.notify_all()
        context.project_installed.emit()
        context.collection_changed.emit(context.collection)
        return True

    def finish(self, token):
        with self._lock:
            if self._closed or token != self._token:
                return False
        self._require_gui_thread()
        with self._lock:
            if self._closed or token != self._token:
                return False
            self._token = None
            pending, self._pending = self._pending, _UNSET
            if self._installed and pending is not _UNSET and pending[1] is self._installed_snapshot:
                self._applied_sequence = max(self._applied_sequence, pending[0])
                pending = _UNSET
            elif self._installed and pending is not _UNSET:
                if _snapshot_identity(pending[1]) != _snapshot_identity(self._installed_snapshot):
                    self.failed = True
        if pending is not _UNSET:
            self._deliver(*pending)
        with self._lock:
            self._lock.notify_all()
        self.context.project_editability_changed.emit()
        return True

    def _require_gui_thread(self):
        if QThread.currentThread() != self.context.thread():
            raise RuntimeError("Project view installation must run on the GUI thread")

    def edit_rejection(self):
        if self.opening:
            code, message = "PROJECT_OPEN_IN_PROGRESS", "工程仍在加载，请等待工作台恢复后再编辑。"
        elif self.failed:
            code, message = "PROJECT_VIEW_UNAVAILABLE", "工作台尚未恢复，请重新打开工程后再编辑。"
        else:
            return None
        return OperationResult.failed(DomainError(ErrorCategory.PREREQUISITE, code, message))

    def apply(self, snapshot, *, prepared=None):
        self._apply_state(ProjectViewState.capture(snapshot, self.context._entry_labels_exact), prepared=prepared)

    def _apply_state(self, state, *, prepared=None, preserved_slots=()):
        context, old = self.context, self.state
        entries_changed = False
        previous_collection = context.collection
        paged = self._paged()
        same_scope = _same_entry_scope(old.snapshot, state.snapshot)
        if paged and state.snapshot is not None and (self.installing or same_scope):
            previous = old.snapshot if not self.installing or preserved_slots else None
            entries_changed = sync_paged_collections(paged, state.snapshot, previous)
        slots = (
            tuple(slot for slot in preserved_slots if not isinstance(slot.collection, ProjectRowsCollection))
            if self.installing
            else self._materialized_slots()
        )
        if same_scope and slots:
            applied = None
            if prepared is not None and prepared.matches(slots, old.snapshot):
                applied = prepared.apply()
            entries_changed |= (
                sync_projected_entries(slots, old.snapshot, state.snapshot) if applied is None else applied
            )
        labels_changed = (
            context._label_library != state.label_library
            or context._entry_labels != state.entry_labels
            or context._entry_labels_exact != state.exact_labels
        )
        self.state = state
        if not paged:
            self._consistency.diverged(state.snapshot, tuple(context.slots.values()))
        context._label_library = state.label_library
        context._entry_labels = state.entry_labels
        context._entry_labels_exact = state.exact_labels
        context.paratranz_project_id = None if state.binding is None else int(state.binding["project_id"])
        if labels_changed:
            context.label_data_changed.emit()
        if old.dirty != state.dirty or (old.revision is not None and state.revision != old.revision and state.dirty):
            context.dirty_changed.emit()
        if old.project_identity != state.project_identity:
            context.project_changed.emit()
        if old.project_id != state.project_id and not self.opening:
            context.project_editability_changed.emit()
        if old.variant_id != state.variant_id and state.variant_id is not None:
            context.variant_changed.emit(state.variant_id)
        if old.binding != state.binding:
            context.paratranz_binding_changed.emit(context.paratranz_binding)
        if old.nexus_binding != state.nexus_binding:
            context.nexus_binding_changed.emit(state.nexus_binding)
        if entries_changed and not self.installing and (paged or context.collection is not previous_collection):
            context.collection_changed.emit(context.collection)

    def _paged(self):
        return tuple(
            slot.collection
            for slot in self.context.slots.values()
            if isinstance(slot.collection, ProjectRowsCollection)
        )

    def _materialized_slots(self):
        return tuple(
            slot for slot in self.context.slots.values() if not isinstance(slot.collection, ProjectRowsCollection)
        )

    def diverged(self):
        if self.store is None:
            return False
        if self._paged():
            # Paged collections create detached TranslationEntry read objects.
            # Editable authority is the lifecycle's sparse patch.
            return False
        if QThread.currentThread() == self.context.thread():
            snapshot = self.state.snapshot if self.opening else self.store.snapshot()
            return self._consistency.diverged(snapshot, tuple(self.context.slots.values()))
        # The durable commit can precede its queued Qt delivery. A background
        # save waits for that delivery instead of treating the old view as an
        # unsubmitted edit and pausing autosave. Never wait on the Qt thread.
        while True:
            with self._lock:
                self._lock.wait_for(
                    lambda: (
                        self._closed
                        or (
                            not self.installing
                            and self._deliveries == 0
                            and (self._token is not None or self._sequence <= self._applied_sequence)
                        )
                    )
                )
                if self._closed:
                    raise DomainError(
                        ErrorCategory.PREREQUISITE, "PROJECT_VIEW_UNAVAILABLE", "工程视图已关闭，无法核验保存。"
                    )
                sequence = self._sequence
                token = self._token
                installed = self.state.snapshot
                consistency = self._consistency
                slots = tuple(self.context.slots.values())
            # Creation checks the old workbench inside its own open transaction.
            # That transaction can only finish after this worker returns. Its
            # authority is the installed view, not the pending next project.
            snapshot = installed if token is not None else self.store.snapshot()
            diverged = consistency.diverged(snapshot, slots)
            with self._lock:
                if (
                    not self._closed
                    and not self.installing
                    and self._token == token
                    and sequence == self._sequence
                    and self._deliveries == 0
                    and self.state.snapshot is installed
                ):
                    return diverged
