"""A stopped upload retains the exact unsent 413 branches for manual retry."""

from contextlib import closing
from threading import Event

import pytest
import requests

from tests.paratranz.concurrent_file_support import Backend
from tests.paratranz.test_concurrent_file_publication import upload
from tests.paratranz.test_file_publication import artifact, remote_rows
from tests.paratranz.test_h5_split_upload_paths import _session
from transbridge.application import file_upload_parallel
from transbridge.application.file_upload import execute_file_upload, wire_records
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.paratranz.file_publication import RequestBudget
from transbridge.paratranz.project_upload import Selection


def _writes(backend, start=0):
    return [row["path"] for row in backend.calls[start:] if row["kind"] == "source"]


@pytest.mark.parametrize("workers", [1, 5])
@pytest.mark.parametrize("status", [401, 403, 429])
def test_refused_first_part_stops_siblings_and_queued_files(workers, status):
    def handle(row):
        if row["path"] == "A.json":
            return 413, {}, {}
        if row["path"] == "A_2.json":
            return status, {}, {"Retry-After": "0"}

    backend = Backend(handler=handle)
    source, reserved = artifact(4, "A.json"), artifact(path="a_1.json")
    result = upload(backend, (source, reserved), budget=RequestBudget(0, max_concurrent=workers), mode="orig_only")

    assert _writes(backend) == ["A.json"] + ["A_2.json"] * (3 if status == 429 else 1)
    assert [(row.path, row.status, row.http_status) for row in result.files] == [
        ("A_2.json", "failed", status),
        ("A_3.json", "skipped", None),
        ("a_1.json", "skipped", None),
    ]
    assert result.succeeded == 0 and result.failed == 1
    assert not any(row.source_applied or row.translation_applied for row in result.files)
    failed, unsent, queued = result.retry_files
    assert [failed.path, unsent.path, queued.path] == [row.path for row in result.files]
    assert wire_records(failed) + wire_records(unsent) == wire_records(source)
    assert queued == reserved


def test_parallel_receipt_stops_upload_even_without_gateway_notification():
    def handle(row):
        if row["path"] == "A.json":
            return 413, {}, {}
        if row["path"] == "A_1.json":
            return 403, {}, {}

    backend = Backend(handler=handle)
    with closing(backend.gateway()) as port:
        fork = port.fork
        port.fork = lambda *, admission, on_global_failure: fork(admission=admission)
        result = execute_file_upload(7, (artifact(4, "A.json"), artifact(path="A_9.json")), port)

    assert _writes(backend) == ["A.json", "A_1.json"]
    assert [row.status for row in result.files] == ["failed", "skipped", "skipped"]
    assert [file.path for file in result.retry_files] == ["A_1.json", "A_2.json", "A_9.json"]


@pytest.mark.parametrize("workers", [1, 5])
def test_nested_split_retry_preserves_unsent_path_and_never_resends_confirmed_part(workers):
    refusals = {"A.json": 413, "A_2.json": 413, "A_3.json": 403}

    def handle(row):
        if row["path"] in refusals:
            return refusals.pop(row["path"]), {}, {}

    backend = Backend(handler=handle)
    session = _session(backend, workers)
    selection = Selection(("main", "related"), ("main:plain", "related:plain"))

    def progress(*args):
        pass

    first = session.upload(selection, progress, Event())
    assert _writes(backend) == ["A.json", "A_2.json", "A_2.json", "A_3.json"]
    assert (first.success_count, first.retry_count) == (1, 3)
    assert [(row.path, row.status, row.source_applied) for row in session.last_receipt.files] == [
        ("A_2.json", "succeeded", True),
        ("A_3.json", "failed", False),
        ("A_4.json", "skipped", False),
        ("a_1.json", "skipped", False),
    ]
    failed, unsent, reserved = session.last_receipt.retry_files
    assert [failed.path, unsent.path, reserved.path] == ["A_3.json", "A_4.json", "a_1.json"]
    start = len(backend.calls)
    second = session.retry_upload(progress, Event())
    assert (second.success_count, second.retry_count) == (3, 0)
    assert _writes(backend, start) == ["A_3.json", "A_4.json", "a_1.json"]
    parts = ("A_2.json", "A_3.json", "A_4.json")
    keys = [row["key"] for path in parts for row in backend.rows[backend.inventory[path]]]
    assert keys == [row["key"] for row in wire_records(artifact(4))]
    assert backend.rows[backend.inventory["a_1.json"]][0]["original"] == "Reserved source"


@pytest.mark.parametrize("workers", [1, 5])
def test_late_cancel_keeps_confirmed_part_and_cancels_the_remainder(workers):
    cancel = Event()

    def handle(row):
        if row["path"] == "A.json":
            return 413, {}, {}
        if row["path"] == "A_1.json":
            cancel.set()

    backend = Backend(handler=handle)
    files = (artifact(4, "A.json"), artifact(path="A_9.json"))
    result = upload(backend, files, budget=RequestBudget(0, max_concurrent=workers), cancel=cancel, mode="orig_only")
    assert _writes(backend) == ["A.json", "A_1.json"]
    assert [row.status for row in result.files] == ["succeeded", "cancelled", "cancelled"]
    assert result.files[0].source_applied and result.succeeded == 1
    unsent, queued = result.retry_files
    assert unsent.path == "A_2.json" and wire_records(unsent) == wire_records(files[0])[2:]
    assert queued == files[1]


def test_translation_refusal_preserves_first_part_source_commit():
    def handle(row):
        if row["path"] == "A.json":
            return 413, {}, {}
        if row["kind"] == "translation":
            return 403, {}, {}

    backend = Backend(handler=handle)
    result = upload(backend, (artifact(4, "A.json"),), mode="both")
    assert _writes(backend) == ["A.json", "A_1.json"]
    first, second = result.files
    assert first.http_status == 403 and first.source_applied and not first.translation_applied
    assert second.status == "skipped" and not second.source_applied
    assert [file.path for file in result.retry_files] == ["A_1.json", "A_2.json"]


@pytest.mark.parametrize("refusal", [401, 403, 429, "port_cancel", "cancel_before_refresh"])
def test_stop_blocks_unsent_sibling_and_deferred_rename(refusal):
    cancel = Event()

    def handle(row):
        if row["path"] == "A.json":
            return 413, {}, {}
        if row["path"] == "A_1.json":
            if refusal == "port_cancel":
                return ExternalServiceError(ExternalServiceCategory.CANCELLED, "cancelled by port")
            if refusal == "cancel_before_refresh":
                cancel.set()
            return 404, {}, {}
        if row["kind"] == "inventory" and _writes(backend):
            return refusal, {}, {"Retry-After": "0"}

    pending = artifact(path="B.json")
    backend = Backend({pending.path: 10}, handler=handle)
    backend.rows[10] = remote_rows(pending, file_id=10, legacy=True)
    session = _session(backend, workers=1)
    selection = Selection(("other", "main"), ("other:plain", "main:plain"))
    summary = session.upload(selection, lambda *_: None, cancel)
    result = session.last_receipt
    assert _writes(backend) == ["A.json", "A_1.json"]
    assert not any(row["kind"] == "keys" for row in backend.calls)
    assert summary.success_count == 0 and summary.retry_count == 3
    assert {file.path for file in result.retry_files} == {"A_1.json", "A_2.json", "B.json"}
    if refusal in {"port_cancel", "cancel_before_refresh"}:
        assert sum(row["kind"] == "inventory" for row in backend.calls) == 1
        assert all(row.status == "cancelled" for row in result.files)
        assert (summary.failed_count, summary.pending_count, summary.cancelled_count) == (0, 0, 3)
    else:
        assert [(row.path, row.status, row.http_status) for row in result.files] == [
            ("B.json", "skipped", None),
            ("A_1.json", "failed", refusal),
            ("A_2.json", "skipped", None),
        ]
        assert (summary.failed_count, summary.pending_count, summary.cancelled_count) == (1, 2, 0)


@pytest.mark.parametrize("response", [423, 429, "timeout"])
def test_non_global_failures_and_recovered_rate_limit_allow_next_part(response):
    def handle(row):
        if row["path"] == "A.json":
            return 413, {}, {}
        if row["path"] == "A_1.json" and _writes(backend).count("A_1.json") == 1:
            if response == "timeout":
                return requests.Timeout("lost response")
            return response, {}, {"Retry-After": "0"}

    backend = Backend(handler=handle)
    result = upload(backend, (artifact(4, "A.json"),), mode="orig_only")
    assert _writes(backend) == ["A.json"] + ["A_1.json"] * (2 if response == 429 else 1) + ["A_2.json"]
    expected = {423: "failed", 429: "succeeded", "timeout": "uncertain"}
    assert [row.status for row in result.files] == [expected[response], "succeeded"]
    assert [file.path for file in result.retry_files] == ([] if response == 429 else ["A_1.json"])


@pytest.mark.parametrize(
    ("workers", "timeout_at_reply"), [(1, False), (5, False), (5, True)], ids=["1", "5", "5-timeout-at-reply"]
)
def test_target_check_failure_after_split_blocks_already_deferred_rename(workers, timeout_at_reply, monkeypatch):
    deferred, split = Event(), Event()

    if timeout_at_reply:
        # The owner publishes the error between a timed-out wait and the worker's next instruction.
        class LateReply(Event):
            expired = False

            def wait(self, timeout=None):
                if self.expired:
                    return super().wait(timeout)
                self.expired = True
                assert super().wait(5)
                return False

        monkeypatch.setattr(file_upload_parallel, "Event", LateReply)

    def handle(row):
        if row["path"] == "A.json":
            assert deferred.wait(5)
            split.set()
            return 413, {}, {}

    def progress(done, total, message):
        if done and message.startswith("B.json"):
            deferred.set()

    def check_current():
        if split.is_set():
            split.clear()
            raise ValueError("target switched")

    pending = artifact(path="B.json")
    backend = Backend({pending.path: 10}, handler=handle)
    backend.rows[10] = remote_rows(pending, file_id=10, legacy=True)
    with closing(backend.gateway(budget=RequestBudget(0, max_concurrent=workers))) as port:
        result = execute_file_upload(
            7,
            (pending, artifact(4, "A.json")),
            port,
            progress=progress,
            check_current=check_current,
            reserved_paths=frozenset({"a_1.json"}),
        )
    assert _writes(backend) == ["A.json"]
    assert not any(row["kind"] == "keys" for row in backend.calls)
    assert [row.status for row in result.files] == ["skipped", "failed", "skipped"]
    assert all("target switched" in row.message for row in result.files)
    assert result.failed == 1
    assert {file.path for file in result.retry_files} == {"B.json", "A_2.json", "A_3.json"}


def test_parallel_refusal_while_split_source_in_flight_preserves_commit_without_reporting_user_cancel():
    sending, refused = Event(), Event()

    def handle(row):
        if row["path"] == "A.json":
            return 413, {}, {}
        if row["path"] == "A_1.json":
            sending.set()
            assert refused.wait(5)
        if row["path"] == "B.json":
            assert sending.wait(5)
            return 403, {}, {}

    def progress(done, total, message):
        if done and message.startswith("B.json"):
            refused.set()

    backend = Backend(handler=handle)
    session = _session(backend, workers=5)
    selection = Selection(("main", "other"), ("main:plain", "other:plain"), translation_mode="both")
    summary = session.upload(selection, progress, Event())
    first, unsent, denied = session.last_receipt.files
    assert denied.http_status == 403
    assert first.source_applied and not first.translation_applied
    assert first.status == unsent.status == "skipped"
    assert "已提交" in first.message and "取消" not in first.message
    assert not any(row["kind"] == "translation" for row in backend.calls)
    assert "A_2.json" not in _writes(backend)
    assert [file.path for file in session.last_receipt.retry_files] == ["A_1.json", "A_2.json", "B.json"]
    assert (summary.failed_count, summary.pending_count, summary.cancelled_count) == (1, 2, 0)
