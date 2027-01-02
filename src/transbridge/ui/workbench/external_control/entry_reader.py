# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Pin one workbench revision on Qt and read rows on the connection worker."""

from transbridge.application.workbench_api.queries import EntryReader, FrozenRow
from transbridge.application.workbench_filters import entry_label_key
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.persistence.project_store.format import ProjectStorageConflict, ProjectStoreError
from transbridge.sdk.protocol import MAX_PAGE_SIZE, WorkbenchError
from transbridge.sdk.window_readiness import WindowIssue
from transbridge.ui.project_rows import ProjectRowsCollection


def _paged_reader(collection: ProjectRowsCollection) -> EntryReader:
    read = collection.freeze_query_rows()
    store, token = collection.reader.store, collection.token

    def rows(keys=None):
        try:
            for entry, _label_key, labels in read(keys):
                yield FrozenRow(entry.snapshot(), tuple(sorted(labels)))
        except ProjectStorageConflict as exc:
            raise WorkbenchError("READ_STALE", "工程存储版本已改变。") from exc
        except (ProjectStoreError, OSError) as exc:
            raise WorkbenchError("READ_FAILED", "读取本地工程失败。") from exc

    def current():
        try:
            return store.read_token(token.variant_id) == token
        except (ProjectStoreError, OSError) as exc:
            raise WorkbenchError("READ_FAILED", "无法核对工程存储版本。") from exc

    return EntryReader(rows, rows, current)


def _materialized_reader(collection: TranslationEntryCollection, namespace: str, labels_for_entry) -> EntryReader:
    # The journal publishes a new index on replacement. Legacy in-place edits advance
    # its version under the same lock. Never retain the lock across rows or IPC calls.
    journal = collection.change_journal
    with journal.lock:
        entries, version = journal.entries, journal.version

    def current():
        with journal.lock:
            return journal.version == version

    def rows(keys=None):
        source = entries.values() if keys is None else (entries.get(key.serialize()) for key in keys)
        for entry in source:
            if entry is None:
                continue
            with journal.lock:
                if journal.version != version:
                    raise WorkbenchError("READ_STALE", "工作副本已变化。")
                if entry.identity.namespace.value != namespace:
                    raise WorkbenchError("BINDING_EXPIRED", "当前来源已改变。")
                row = FrozenRow(entry.snapshot(), tuple(sorted(labels_for_entry(entry))))
            yield row

    return EntryReader(rows, rows, current)


def readiness_error(collection) -> str:
    if collection is None or isinstance(collection, (ProjectRowsCollection, TranslationEntryCollection)):
        return ""
    if len(collection) > MAX_PAGE_SIZE:
        return WindowIssue.UNPAGED.value
    return ""


def _label_lookup(ctx):
    if freeze := getattr(ctx, "freeze_entry_labels", None):
        return freeze()
    labels = {key: tuple(value) for key, value in ctx.entry_labels.items()}
    return lambda entry: labels.get(entry_label_key(entry), ())


def freeze_reader(ctx) -> EntryReader:
    collection = ctx.collection
    slot = ctx.active_slot
    if collection is None or slot is None or not slot.source_namespace:
        raise WorkbenchError("BINDING_EXPIRED", "当前没有可读取的本地来源。")
    if isinstance(collection, ProjectRowsCollection):
        if collection.source.info.namespace.value != slot.source_namespace:
            raise WorkbenchError("BINDING_EXPIRED", "当前来源已改变。")
        return _paged_reader(collection)

    if isinstance(collection, TranslationEntryCollection):
        return _materialized_reader(collection, slot.source_namespace, _label_lookup(ctx))

    # A small source without a journal can still be frozen completely on Qt.
    if error := readiness_error(collection):
        raise WorkbenchError("QUERY_PENDING", error)
    if any(entry.identity.namespace.value != slot.source_namespace for entry in collection):
        raise WorkbenchError("BINDING_EXPIRED", "当前来源已改变。")
    labels_for_entry = _label_lookup(ctx)
    rows = {entry.identity: FrozenRow(entry.snapshot(), tuple(sorted(labels_for_entry(entry)))) for entry in collection}
    return EntryReader(
        read=lambda keys: (rows[key] for key in keys if key in rows),
        source=lambda: iter(rows.values()),
        current=lambda: True,
    )
