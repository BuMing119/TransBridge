"""Batch targets keep their paths when ParaTranz rejects oversized source files."""

from contextlib import closing
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import pytest

from tests.paratranz.concurrent_file_support import Backend
from tests.paratranz.test_concurrent_file_publication import upload
from tests.paratranz.test_file_publication import artifact, remote_rows
from transbridge.application.categorized_upload import UploadSource
from transbridge.application.contracts import OperationResult, RequestContext
from transbridge.application.file_upload import execute_file_upload, wire_records
from transbridge.application.projects.remote_binding import ParaTranzTargetStatus
from transbridge.paratranz.file_publication import RequestBudget
from transbridge.paratranz.project_upload import CategorizedUploadSession, Selection


def test_case_equivalent_explicit_targets_are_rejected_before_any_request():
    backend = Backend()
    files = (artifact(path="Folder/A.json"), replace(artifact(path="folder/a.json"), source_id="other"))
    with pytest.raises(ValueError, match="相同上传路径"):
        upload(backend, files, mode="orig_only")
    assert not backend.calls


@pytest.mark.parametrize("workers", [1, 5])
@pytest.mark.parametrize("related_first", [False, True])
def test_recursive_split_skips_reserved_numbers_and_only_the_owner_updates_existing_id(workers, related_first):
    source = artifact(4, "A.json")
    related = replace(artifact(path="a_1.json"), source_id="related")
    third = replace(artifact(path="A_3.json"), source_id="third")
    files = (related, third, source) if related_first else (source, related, third)
    oversized = {"A.json", "A_2.json"}

    def handle(row):
        if row["path"] in oversized:
            oversized.remove(row["path"])
            return (413, {}, {})

    backend = Backend({"A_1.json": 20}, handler=handle)
    backend.rows[20] = remote_rows(related, original="Previous source")
    result = upload(backend, files, budget=RequestBudget(0, max_concurrent=workers), mode="orig_only")

    parts = ["A_2.json", "A_4.json", "A_5.json"]
    explicit = [related.path, third.path]
    assert [row.path for row in result.files] == (explicit + parts if related_first else parts + explicit)
    assert result.succeeded == 5 and not result.retry_files
    updates = [row for row in backend.calls if row["kind"] == "source" and not row["endpoint"].endswith("/files")]
    assert [(row["path"], row["endpoint"]) for row in updates] == [(related.path, "/api/projects/7/files/20")]
    keys = [row["key"] for path in parts for row in backend.rows[backend.inventory[path]]]
    assert keys == [row["key"] for row in wire_records(source)]


def test_repeated_upload_reuses_existing_parts_and_ignores_names_in_other_directories():
    source = artifact(2, "Folder/A.json")
    unrelated = replace(artifact(path="Other/A_1.json"), source_id="other")
    backend = Backend(handler=lambda row: (413, {}, {}) if row["path"] == source.path else None)
    first = upload(backend, (source, unrelated), mode="orig_only")
    assert [row.path for row in first.files] == ["Folder/A_1.json", "Folder/A_2.json", unrelated.path]
    first_id = backend.inventory["Folder/A_1.json"]
    start = len(backend.calls)

    changed = replace(source, entries=(replace(source.entries[0], original="Revised"), source.entries[1]))
    second = upload(backend, (changed, unrelated), mode="orig_only")
    assert [row.status for row in second.files] == ["succeeded", "unchanged", "unchanged"]
    writes = [row["endpoint"] for row in backend.calls[start:] if row["kind"] == "source"]
    assert writes == ["/api/projects/7/files", f"/api/projects/7/files/{first_id}"]


def test_replanning_after_a_batch_rename_404_preserves_completed_targets():
    source = artifact(2, "A.json")

    def handle(row):
        if row["kind"] == "keys":
            del backend.inventory[source.path]
            return (404, {}, {})
        if row["path"] == source.path:
            return (413, {}, {})

    backend = Backend({"A.json": 10, "a_1.json": 20}, handler=handle)
    backend.rows[10] = remote_rows(source, file_id=10, legacy=True)
    with closing(backend.gateway()) as port:
        result = execute_file_upload(7, (source, artifact(path="B.json")), port, reserved_paths=frozenset({"A_1.json"}))
    assert [row.path for row in result.files] == ["A_2.json", "A_3.json", "B.json"]
    assert result.succeeded == 3 and not result.retry_files
    assert all("/files/20" not in row["endpoint"] for row in backend.calls)


def _session(backend, workers):
    related = replace(artifact().entries[0], original="Reserved source")
    sources = (
        UploadSource("main", "A", artifact(4).entries),
        UploadSource("related", "a_1", (related,)),
        UploadSource("other", "B", artifact().entries),
    )
    target = SimpleNamespace(
        project_id=7,
        endpoint="https://paratranz.example/api",
        account_user_id=7,
        status=ParaTranzTargetStatus.AVAILABLE,
    )
    snapshot = SimpleNamespace(sources=sources)
    context = SimpleNamespace(
        project_commands=SimpleNamespace(
            categorized_upload_snapshot=lambda *args, **kwargs: OperationResult.completed(snapshot),
            categorized_upload_current=lambda *args: OperationResult.completed(True),
        ),
        uses_authoritative_projection=True,
        runtime_context=RequestContext("test"),
        active_project_id="local",
        active_variant_id="current",
        config=SimpleNamespace(),
        resolve_paratranz_target=lambda: target,
    )

    def gateway(config, *, cancel, status):
        return backend.gateway(budget=RequestBudget(0, max_concurrent=workers), cancel=cancel)

    return CategorizedUploadSession(context, categorized=False, gateway_factory=gateway)


@pytest.mark.parametrize("workers", [1, 5])
def test_manual_retry_keeps_completed_targets_reserved_and_retries_only_the_failed_part(workers):
    busy = {"A.json", "B.json", "A_3.json"}

    def handle(row):
        if row["path"] in busy:
            busy.remove(row["path"])
            return (423, {}, {})
        if row["path"] == "A.json":
            return (413, {}, {})

    backend = Backend(handler=handle)
    session = _session(backend, workers)
    selection = Selection(("main", "related", "other"), ("main:plain", "related:plain", "other:plain"))

    def progress(*args):
        pass

    first = session.upload(selection, progress, Event())
    assert (first.success_count, first.retry_count) == (1, 2)
    main, other = session.last_receipt.retry_files
    assert (main.path, other.path) == ("A.json", "B.json")
    start = len(backend.calls)

    second = session.retry_upload(progress, Event())
    assert [row.path for row in session.last_receipt.files] == ["A_2.json", "A_3.json", "B.json"]
    assert (second.success_count, second.retry_count) == (2, 1)
    assert all(row["kind"] != "download" for row in backend.calls[start:])
    (pending,) = session.last_receipt.retry_files
    assert pending.path == "A_3.json" and pending.source_id == main.source_id
    assert wire_records(pending) == wire_records(main)[2:]

    start = len(backend.calls)
    final = session.retry_upload(progress, Event())
    assert (final.success_count, final.retry_count) == (1, 0)
    assert [row["path"] for row in backend.calls[start:] if row["kind"] == "source"] == ["A_3.json"]
    assert backend.rows[backend.inventory["a_1.json"]][0]["original"] == "Reserved source"
