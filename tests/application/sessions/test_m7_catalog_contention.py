"""M7: a busy directory must not turn a committed conversation into a failed save."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import count
from uuid import uuid4

import pytest

from transbridge.application.assistant_requests.transcript import TranscriptManifest
from transbridge.application.contracts import DiagnosticSeverity, OperationOutcome, RequestContext
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.persistence.v2.session_write_lease import persistence_write_lease, session_write_lease


def _services(root):
    seconds = count()
    return build_persistence_v2_services(
        root, id_factory=lambda: uuid4().hex, timestamp_factory=lambda: f"2026-12-12T00:00:{next(seconds):02}Z"
    )


@pytest.fixture
def conversation(tmp_path):
    with closing(_services(tmp_path)) as services:
        context = RequestContext("owner", run_id="save-message")
        assert services.gui_session_commands.create_and_activate("", context).is_success
        ref = services.session_lifecycle.active.aggregate.ref
        messages = [{"role": "user", "content": "检查译名", "message_id": "input-1"}]
        yield services, context, ref, messages


def test_catalog_lock_preserves_one_committed_message_and_reactivation_repairs_index(conversation):
    services, context, ref, messages = conversation
    commands = services.gui_session_commands
    assert commands.create_and_activate("Other", context).is_success
    assert commands.switch(ref, context).is_success
    assert commands.list_sessions()[1]["message_count"] == 0
    with ThreadPoolExecutor(max_workers=1) as pool:
        with persistence_write_lease(services.root, "session-catalog", services.filesystem, "SESSION_CATALOG_BUSY"):
            result = pool.submit(commands.save_conversation, ref, messages, messages, context).result(timeout=5)
            assert result.outcome is OperationOutcome.COMPLETED
            assert result.run_id == context.run_id
            (warning,) = result.diagnostics
            assert warning.code == "SESSION_CATALOG_BUSY"
            assert warning.severity is DiagnosticSeverity.WARNING
            assert "已保存" in warning.message and "无需重发" in warning.message
            assert not services.session_lifecycle.active.dirty
            assert services.session_projection.snapshot().to_dict()["values"]["messages"] == messages
            assert services.session_catalog.list()[1].message_count == 0
            first = commands.list_sessions()[0]
            assert first["session_id"] == ref.identity.value
            assert first["message_count"] == 1
            assert first["name"] == "检查译名"
            assert first["last_active_at"] == "2026-12-12T00:00:02Z"
            assert commands.read_conversation(ref, context).value["messages"] == messages

    before = services.sessions.read_snapshot(ref).envelope
    with closing(_services(services.root)) as restarted:
        restored = restarted.gui_session_commands
        assert restored.list_sessions()[0] == first
        assert restarted.session_catalog.list()[1].message_count == 0
        assert restored.read_conversation(ref, context).value["messages"] == messages
        activated = restored.switch(ref, context)
        assert activated.is_success and not activated.diagnostics
        entry = restarted.session_catalog.list()[0]
        assert entry.session_id == ref.identity.value and entry.message_count == 1
        assert entry.name == first["name"]
        assert restarted.sessions.read_snapshot(ref).envelope == before
        assert restored.save_conversation(ref, messages, messages, context).is_success
        snapshot = restarted.session_lifecycle.active.aggregate.snapshot()
        assert list(snapshot.visible_messages()) == list(snapshot.backend_messages()) == messages
        manifest = TranscriptManifest.from_dict(snapshot.transcript_data())
        transcript = restored.assistant_requests.transcript_store.read(ref.identity.value, manifest)
        assert [item.message_id for item in transcript] == ["input-1"]


def test_session_writer_lock_rejects_save_without_publishing_a_message(conversation):
    services, context, ref, messages = conversation
    commands = services.gui_session_commands
    before = services.sessions.read_snapshot(ref)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with session_write_lease(services.root, ref.identity.value, services.filesystem):
            result = pool.submit(commands.save_conversation, ref, messages, messages, context).result(timeout=5)
    assert result.outcome is OperationOutcome.FAILED
    (failure,) = result.diagnostics
    assert failure.code == "SESSION_WRITER_BUSY"
    assert failure.severity is DiagnosticSeverity.ERROR and failure.retryable
    assert "未保存" in failure.message and "重试" in failure.message
    assert services.sessions.read_snapshot(ref) == before
    assert commands.list_sessions()[0]["message_count"] == 0
    assert services.session_projection.snapshot().to_dict()["values"]["messages"] == []
    assert commands.save_conversation(ref, messages, messages, context).is_success
    assert commands.read_conversation(ref, context).value["messages"] == messages


def test_catalog_io_failure_does_not_leak_paths_or_reject_a_committed_save_or_switch(conversation, monkeypatch):
    services, context, ref, messages = conversation
    commands = services.gui_session_commands

    def deny_write(_entry):
        raise PermissionError("private-path")

    with monkeypatch.context() as patch:
        patch.setattr(services.session_catalog, "upsert", deny_write)
        saved = commands.save_conversation(ref, messages, messages, context)
        switched = commands.switch(ref, context)
        for result in (saved, switched):
            assert result.is_success
            (warning,) = result.diagnostics
            assert warning.code == "SESSION_CATALOG_UPDATE_FAILED"
            assert warning.severity is DiagnosticSeverity.WARNING
            assert "private-path" not in warning.message
        assert commands.list_sessions()[0]["message_count"] == 1
    assert commands.save_conversation(ref, messages, messages, context).is_success
    assert services.session_catalog.list()[0].message_count == 1
