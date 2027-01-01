# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capture immutable workbench reads on Qt. The connection worker performs store I/O."""

from transbridge.application.workbench_api.queries import EntryReader, FrozenRow
from transbridge.application.workbench_filters import entry_label_key
from transbridge.persistence.project_store.format import ProjectStorageConflict, ProjectStoreError
from transbridge.sdk.protocol import MAX_PAGE_SIZE, WorkbenchError
from transbridge.ui.project_rows import ProjectRowsCollection


def _paged_reader(collection: ProjectRowsCollection) -> EntryReader:
    read = collection.freeze_query_rows()
    store, token = collection.reader.store, collection.token

    def rows(keys=None):
        try:
            for entry, _label_key, labels in read(keys):
                yield FrozenRow(entry.snapshot(), tuple(sorted(labels)))
        except ProjectStorageConflict as exc:
            raise WorkbenchError("READ_STALE", "工程存储版本已改变，请重新读取。") from exc
        except (ProjectStoreError, OSError) as exc:
            raise WorkbenchError("READ_FAILED", "读取本地工程失败，请检查工程文件并重试。") from exc

    def current():
        try:
            return store.read_token(token.variant_id) == token
        except (ProjectStoreError, OSError) as exc:
            raise WorkbenchError("READ_FAILED", "无法核对工程存储版本，请重新打开工程。") from exc

    return EntryReader(rows, rows, current)


def readiness_error(collection) -> str:
    if not isinstance(collection, ProjectRowsCollection) and len(collection) > MAX_PAGE_SIZE:
        return "此来源尚未启用分页，请先保存并重新打开工程。"
    return ""


def freeze_reader(ctx) -> EntryReader:
    collection = ctx.collection
    slot = ctx.active_slot
    if collection is None or slot is None or not slot.source_namespace:
        raise WorkbenchError("BINDING_EXPIRED", "请打开本地工程并选择来源。")
    if isinstance(collection, ProjectRowsCollection):
        if collection.source.info.namespace.value != slot.source_namespace:
            raise WorkbenchError("BINDING_EXPIRED", "当前来源已改变，请重新连接。")
        return _paged_reader(collection)

    # Newly imported sources may still consist of mutable in-memory entries. Bound the Qt copy
    # to one page and never send a live collection or a draft editor across the thread boundary.
    if error := readiness_error(collection):
        raise WorkbenchError("QUERY_PENDING", error)
    if any(entry.identity.namespace.value != slot.source_namespace for entry in collection):
        raise WorkbenchError("BINDING_EXPIRED", "当前来源已改变，请重新连接。")
    labels = ctx.entry_labels
    rows = {
        entry.identity: FrozenRow(entry.snapshot(), tuple(sorted(labels.get(entry_label_key(entry), ()))))
        for entry in collection
    }
    return EntryReader(
        read=lambda keys: (rows[key] for key in keys if key in rows),
        source=lambda: iter(rows.values()),
        current=lambda: True,
    )
