from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import get_ident
from types import SimpleNamespace

import pytest

from tests.ui.fixtures.current_editing import current_project_factory
from transbridge.application.io import EntryKey, SourceNamespace
from transbridge.application.io.contracts import FormatId
from transbridge.application.projects.storage_contracts import ExtractedSource, StoredEntry
from transbridge.application.workbench_api import queries
from transbridge.application.workbench_api.queries import EntryReader, FrozenRow, Queries
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.persistence.project_store import reads
from transbridge.persistence.project_store.connection import project_connection
from transbridge.persistence.project_store.paged_reads import ProjectPagedRead, WorkbenchSource
from transbridge.persistence.project_store.repository import ProjectStore
from transbridge.persistence.v2.ids import ProjectId, VariantId
from transbridge.persistence.v2.variant import VariantEntryState
from transbridge.sdk.protocol import MAX_FRAME, WorkbenchError, encode_response
from transbridge.ui.project_rows import ProjectRowsCollection
from transbridge.ui.saved_translation_slots import saved_translation_slots
from transbridge.ui.workbench.external_control.entry_reader import freeze_reader, readiness_error

__all__ = ["current_project_factory"]
pytestmark = pytest.mark.integration
_NAMESPACE = SourceNamespace("source:active")
_FIELDS = ("original", "translation", "stage", "editing")


def _entry(index: int, text: str = "same text") -> TranslationEntry:
    key = EntryKey(_NAMESPACE, "same-key" if index < 2 else str(index), text if index < 2 else None)
    return TranslationEntry("same-id", key.local_key, text, "", 0, "BOOK:FULL", entry_key=key)


@pytest.fixture
def project(tmp_path):
    entries = [_entry(0, "token alpha"), _entry(1, "token beta"), *(_entry(i) for i in range(2, 215))]
    stored = tuple(
        StoredEntry(e.snapshot(), VariantEntryState(e.identity, tombstone=i == 4)) for i, e in enumerate(entries)
    )
    extracted = ExtractedSource(_NAMESPACE, "source.xml", FormatId.XML_XT, "a" * 64, stored)
    store = ProjectStore(tmp_path / "synthetic.sqlite3")
    variant = VariantId("variant")
    store.create(ProjectId("project"), "Demo", variant, "Default", (extracted,))
    token = store.read_token(variant)
    source = WorkbenchSource("demo", extracted.info, stored[:2], len(entries))
    reader = ProjectPagedRead(store, token, (source,))
    collection = ProjectRowsCollection(reader, source)
    ctx = SimpleNamespace(collection=collection, active_slot=SimpleNamespace(source_namespace=_NAMESPACE.value))
    return ctx, tuple(entry.identity for entry in entries), store


def _patch(collection, changes):
    token = collection.token
    collection.sync(
        {
            "persisted_project_revision": token.project_revision,
            "persisted_variant_revision": token.variant_revision,
            "variant_revision": token.variant_revision + 1,
        },
        collection.reader.authority().patched(changes),
        None,
        {},
        None,
    )


def test_source_scan_is_lazy_and_bound_to_one_frozen_overlay(project, monkeypatch):
    ctx, keys, store = project
    _patch(
        ctx.collection,
        (
            VariantEntryState(keys[1], "token 未保存", 1, ("review",)),
            VariantEntryState(keys[3], tombstone=True),
            VariantEntryState(keys[4], "恢复", 3),
        ),
    )
    requested = []
    decoded = []
    decode = reads.decode_entry

    def track_decode(row):
        record = decode(row)
        decoded.append(record.snapshot.entry_key)
        return record

    monkeypatch.setattr(reads, "decode_entry", track_decode)
    iterate = store.iter_entries
    gui_thread = get_ident()

    def observe(*args, **kwargs):
        assert get_ident() != gui_thread
        for item in iterate(*args, **kwargs):
            requested.append(item.snapshot.entry_key)
            yield item

    monkeypatch.setattr(store, "iter_entries", observe)
    reader = freeze_reader(ctx)
    assert not requested
    api = Queries()
    with ThreadPoolExecutor(max_workers=1) as worker:
        page = worker.submit(
            api.scan, reader, None, 1, fields=(*_FIELDS, "labels"), page_size=2, editing=frozenset({keys[0]})
        ).result(5)
        assert requested == list(keys[:2])
        assert decoded == requested
        first, second = page["rows"]
        assert first["original"] == "token alpha" and first["editing"]
        assert second["translation"] == "token 未保存" and second["labels"] == ["review"]
        assert api.resolve(first["ref"]) == keys[0] and api.resolve(second["ref"]) == keys[1]
        assert first["ref"] != second["ref"]
        next_page = worker.submit(api.next, page["cursor"], 1).result(5)
        assert [api.resolve(row["ref"]) for row in next_page["rows"]] == [keys[2], keys[4]]
        assert next_page["rows"][1]["translation"] == "恢复"
        _patch(ctx.collection, [VariantEntryState(keys[1], "人工修改", 1)])
        with pytest.raises(WorkbenchError, match="READ_STALE"):
            worker.submit(api.next, next_page["cursor"], 2).result(5)
        assert requested == list(keys[:5])
        assert next(iter(reader.read(keys[1:2]))).snapshot.translation == "token 未保存"
        current = api.read(freeze_reader(ctx), [second["ref"]], fields=["translation"])
        assert current["rows"] == [{"translation": "人工修改", "ref": second["ref"]}]


def test_keyed_scan_orders_offscreen_rows_and_never_uses_source_or_visible_rows(project, monkeypatch):
    ctx, keys, store = project
    batches = []
    read = store.read_entries

    def observe(variant, selected, **options):
        batches.append(tuple(selected))
        return reversed(read(variant, selected, **options))

    monkeypatch.setattr(store, "read_entries", observe)
    monkeypatch.setattr(store, "iter_entries", lambda *a, **k: pytest.fail("unexpected full scan"))
    monkeypatch.setattr(ctx.collection, "visible_rows", lambda: pytest.fail("unexpected preview"))
    reader = freeze_reader(ctx)
    api = Queries()
    assert api.scan(reader, (), 1, fields=_FIELDS) == {"rows": [], "cursor": None}
    assert not batches
    target = (keys[-1], keys[5], keys[0])
    page = api.scan(reader, target, 1, fields=_FIELDS, page_size=2, edit_scope="targets")
    assert batches == [target[:2]]
    with pytest.raises(WorkbenchError, match="READ_REQUIRED"):
        api.before("targets")
    tail = api.next(page["cursor"], 1)
    assert tail["cursor"] is None and batches == [target[:2], target[2:]]
    rows = [*page["rows"], *tail["rows"]]
    assert rows[0]["original"] == rows[1]["original"] and rows[0]["ref"] != rows[1]["ref"]
    before = api.before("targets")
    assert [before[row["ref"]].entry_key for row in rows] == list(target)
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        api.scan(reader, target, 2, fields=_FIELDS, edit_scope="targets")
    assert api.before("targets") == before
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        api.scan(reader, (keys[4],), 1, fields=_FIELDS)
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        api.read(reader, ["same-id"], fields=_FIELDS)
    api.discard_edits()
    with pytest.raises(WorkbenchError, match="READ_REQUIRED"):
        api.before("targets")
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        api.scan(reader, target, 1, fields=_FIELDS, edit_scope="targets")


def test_changed_database_token_is_checked_even_inside_a_buffered_storage_page(project):
    ctx, keys, store = project
    api = Queries()
    reader = freeze_reader(ctx)
    first = api.scan(reader, None, 1, fields=_FIELDS, page_size=1)
    with project_connection(store.path, write=True) as connection:
        connection.execute("UPDATE project SET revision = revision + 1")
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        api.next(first["cursor"], 1)
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        api.scan(reader, keys[:1], 1, fields=_FIELDS)


@pytest.mark.parametrize("reason", ["expired", "closed", "disconnect", "replayed"])
def test_cancelled_and_consumed_cursors_do_not_resume(project, monkeypatch, reason):
    ctx, keys, _store = project
    api = Queries()
    reader = freeze_reader(ctx)
    page = api.scan(reader, keys[:3], 1, fields=_FIELDS, page_size=1, edit_scope="pending")
    cursor = page["cursor"]
    if reason == "expired":
        monkeypatch.setattr(queries, "monotonic", lambda: float("inf"))
    elif reason == "closed":
        api.close(cursor)
    elif reason == "disconnect":
        api.clear()
        with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
            api.resolve(page["rows"][0]["ref"])
    else:
        assert api.next(cursor, 1)["cursor"] != cursor
    with pytest.raises(WorkbenchError, match="CURSOR_EXPIRED"):
        api.next(cursor, 1)
    with pytest.raises(WorkbenchError, match="READ_REQUIRED"):
        api.before("pending")


def test_frame_overflow_splits_whole_rows_and_never_truncates_a_single_row():
    rows = [
        FrozenRow(replace(_entry(i + 2).snapshot(), translation="译" * 200_000 if i < 2 else "X" * MAX_FRAME))
        for i in range(3)
    ]
    indexed = {row.snapshot.entry_key: row for row in rows}
    reader = EntryReader(lambda keys: (indexed[key] for key in keys), lambda: iter(rows), lambda: True)
    api = Queries()
    first = api.scan(reader, None, 1, fields=["translation"])
    assert len(encode_response("r1", first)) < MAX_FRAME
    assert first["rows"][0]["translation"] == "译" * 200_000
    with pytest.raises(WorkbenchError, match="ROW_TOO_LARGE"):
        api.next(first["cursor"], 1)
    pair = api.scan(reader, tuple(indexed)[:2], 1, fields=["translation"])
    tail = api.next(pair["cursor"], 1)
    assert tail["rows"][0]["translation"] == "译" * 200_000
    assert tail["cursor"] is None
    refs = [row["ref"] for row in [*pair["rows"], *tail["rows"]]]
    with pytest.raises(WorkbenchError, match="FRAME_TOO_LARGE"):
        api.read(reader, refs, fields=["translation"])


def test_reference_and_active_cursor_budgets_are_hard_limits(project, monkeypatch):
    ctx, keys, _ = project
    api = Queries()
    reader = freeze_reader(ctx)
    monkeypatch.setattr(api, "limits", dict(api.limits, max_refs=1, max_cursors=1))
    first = api.scan(reader, keys[:2], 1, fields=["id"], page_size=1)
    with pytest.raises(WorkbenchError, match="LIMIT_EXCEEDED"):
        api.scan(reader, keys[:1], 1, fields=_FIELDS)
    with pytest.raises(WorkbenchError, match="LIMIT_EXCEEDED"):
        api.next(first["cursor"], 1)
    assert api.resolve(first["rows"][0]["ref"]) == keys[0]


def test_unversioned_reader_freezes_small_registered_sources_only(project):
    ctx, _keys, _store = project
    ctx.active_slot.source_namespace = "source:other"
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        freeze_reader(ctx)
    ctx.collection = [_entry(2)]
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        freeze_reader(ctx)
    ctx.active_slot.source_namespace = _NAMESPACE.value
    ctx.entry_labels = {"same-id": {"label"}}
    reader = freeze_reader(ctx)
    ctx.collection.clear()
    ctx.entry_labels.clear()
    (row,) = reader.source()
    assert row.snapshot.entry_key == _entry(2).identity and row.labels == ("label",)
    ctx.collection = [_entry(i) for i in range(201)]
    with pytest.raises(WorkbenchError, match="QUERY_PENDING"):
        freeze_reader(ctx)


def test_new_source_scans_lazily_and_resolves_exact_refs_without_reopening(current_project_factory, monkeypatch):
    entries = [_entry(0, "alpha"), _entry(1, "beta"), *(_entry(i) for i in range(2, 407))]
    keys = [entry.identity for entry in entries]
    project = current_project_factory(
        entries,
        source_namespace=_NAMESPACE.value,
        labels={keys[1]: ("review",), keys[-1]: ("review",)},
        label_library={"review": {"name": "Review"}},
    )
    ctx = project.context
    gui_thread = get_ident()
    captured = []
    snapshot = TranslationEntry.snapshot

    def observe(entry):
        assert get_ident() != gui_thread
        captured.append(entry.identity)
        return snapshot(entry)

    monkeypatch.setattr(TranslationEntry, "snapshot", observe)
    monkeypatch.setattr(type(ctx), "entry_labels", property(lambda _: pytest.fail("unexpected full label projection")))
    assert readiness_error(ctx.collection) == ""
    reader = freeze_reader(ctx)
    api = Queries()
    with ThreadPoolExecutor(max_workers=1) as script:
        page = script.submit(api.scan, reader, None, 1, fields=(*_FIELDS, "labels"), page_size=200).result(5)
        assert captured == keys[:200]
        rows = list(page["rows"])
        while page["cursor"]:
            page = script.submit(api.next, page["cursor"], 1).result(5)
            rows.extend(page["rows"])
        assert [api.resolve(row["ref"]) for row in rows] == captured == keys
        assert [row["labels"] for row in (rows[0], rows[1], rows[-1])] == [[], ["review"], ["review"]]
        refs = [rows[i]["ref"] for i in (-1, 1, 0)]
        result = script.submit(api.read, freeze_reader(ctx), refs, fields=_FIELDS).result(5)
        assert [row["original"] for row in result["rows"]] == ["same text", "beta", "alpha"]
        assert captured[len(keys) :] == [keys[-1], keys[1], keys[0]]


def test_new_source_rejects_late_pages_after_an_in_place_edit(current_project_factory):
    entries = [_entry(i) for i in range(2, 205)]
    ctx = current_project_factory(entries, source_namespace=_NAMESPACE.value).context
    api = Queries()
    reader = freeze_reader(ctx)
    page = api.scan(reader, None, 1, fields=_FIELDS, page_size=1)
    with pytest.warns(DeprecationWarning):
        entries[-1].translation = "manual edit"
    assert not reader.current()
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        api.next(page["cursor"], 1)
    ctx.active_slot.source_namespace = "source:other"
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        api.scan(freeze_reader(ctx), None, 2, fields=_FIELDS)


def test_original_known_distinguishes_saved_placeholders_and_preserves_empty_source_text():
    known = EntryKey(_NAMESPACE, "empty", "")
    missing = EntryKey(_NAMESPACE, "missing")
    ((_, slot),) = saved_translation_slots(None, (), states=((known, {}), (missing, {})))
    slot.collection.add(_entry(2, ""))
    reader = freeze_reader(SimpleNamespace(collection=slot.collection, active_slot=slot, entry_labels={}))
    api = Queries()
    page = api.scan(reader, None, 1, fields=("original", "original_known"), page_size=1)
    rows = list(page["rows"])
    while page["cursor"]:
        page = api.next(page["cursor"], 1)
        rows.extend(page["rows"])
    assert [(row["original"], row["original_known"]) for row in rows] == [("", True), ("", False), ("", True)]
    ref = rows[1]["ref"]
    assert api.read(reader, [ref], fields=("original_known",))["rows"] == [{"ref": ref, "original_known": False}]
    assert api.read(reader, [ref], fields=("original",))["rows"] == [{"ref": ref, "original": ""}]


def test_scope_and_fields_must_cover_the_actual_approval_basis(project):
    ctx, keys, _store = project
    api = Queries()
    reader = freeze_reader(ctx)
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        api.scan(reader, keys[:1], 1, fields=["metadata"])
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        api.scan(reader, (keys[0], keys[0]), 1, fields=_FIELDS, edit_scope="duplicate")
    with pytest.raises(WorkbenchError, match="READ_REQUIRED"):
        api.scan(reader, keys[:1], 1, fields=["original"], edit_scope="partial")
    with pytest.raises(WorkbenchError, match="LIMIT_EXCEEDED"):
        api.scan(reader, None, 1, fields=_FIELDS, edit_scope="source")
    with pytest.raises(WorkbenchError, match="LIMIT_EXCEEDED"):
        api.scan(reader, keys, 1, fields=_FIELDS, edit_scope="large")
