# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read an actual three-way conflict through fresh desktop SDK connections."""

import os
from threading import Event

import pytest

from tests.integration.workbench_api.test_codex_workflow import (
    TRANSLATION_OUTPUT_SCHEMA,
    _action,
    _finish,
    _offline_provider,
    _scripts,
    _seed_memory,
    _translate,
    _wait_until,
    desktop as desktop_fixture,
)
from transbridge.smart_assistant.tools.translation_task_results import DesktopTaskResults

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop entry point")]
desktop = desktop_fixture


def test_reconnect_after_manual_edit_and_inspect_merge_history_without_applying(desktop, monkeypatch):
    app, window, transport = desktop
    waiting, release = Event(), Event()

    def before_reply(schema):
        if schema == TRANSLATION_OUTPUT_SCHEMA:
            waiting.set()
            assert release.wait(15)

    calls = _offline_provider(monkeypatch, before_reply=before_reply)
    context = window.context
    _seed_memory(context)
    script = _scripts(app, transport)
    entry = next(row for row in context.collection if row.original.startswith("Open"))
    key = entry.identity
    try:
        started = script(_translate)
        _wait_until(app, waiting.is_set)
        edited = context.project_commands.update_entry(key, context.runtime_context, translation="人工改动", stage=3)
        assert edited.is_success
    finally:
        release.set()
    script(_finish, started)
    before_calls = list(calls)
    before_revision = context.variant_revision

    def inspect(client, kind):
        assert not client.ops.tasks.actions()["translation.merge_history"].write
        return _action(client, "translation.merge_history", result_id=started.result_id, kind=kind, limit=1)

    applications = script(inspect, "applications")
    assert applications.total == 1 and applications.rows[0].candidate_count == 1
    conflicts = script(inspect, "conflicts")
    (row,) = conflicts.rows
    assert row.identity == key.serialize() and row.decision == "keep_current"
    assert row.base.translation == "" and row.current.translation == "人工改动"
    assert row.incoming.translation.startswith("请关") and not row.applied
    evidence = script(inspect, "evidence")
    assert evidence.rows[0].generation == row.generation
    assert evidence.rows[0].incoming == row.incoming
    assert context.collection.get(key).translation == "人工改动" and context.variant_revision == before_revision
    assert calls == before_calls and window.tool_windows.assistant_panel is None


def test_sdk_reads_validated_results_after_disk_failure_even_when_storage_recovers(desktop, monkeypatch):
    app, window, transport = desktop
    _offline_provider(monkeypatch)
    _seed_memory(window.context)
    script = _scripts(app, transport)
    key = next(row.identity for row in window.context.collection if row.original.startswith("Open"))
    attempts = []
    save = DesktopTaskResults.retry_save

    def fail(*args):
        raise OSError(r"disk full D:\private\path token=private")

    def fail_save(task):
        attempts.append(task)
        with monkeypatch.context() as patch:
            patch.setattr(task.store, "save_results", fail)
            save(task)

    with monkeypatch.context() as patch:
        patch.setattr(DesktopTaskResults, "retry_save", fail_save)
        started = script(_translate)
        _wait_until(app, lambda: bool(attempts) and bool(attempts[0].persistence_error))
    (task,) = attempts
    try:
        history = script(_action, "translation.history")
        (row,) = history.rows
        assert row.state == "persistence_failed" and not row.durable and row.result_id == started.result_id
        result = script(_action, "translation.results", result_id=started.result_id)
        assert not result.durable and result.rows[0].text.startswith("请关")
        assert result.rows[0].identity == key.serialize() and not result.rows[0].applied
        assert "private" not in str(result) and "disk full" in result.error
        assert task.persistence_error and not window.context.collection.get(key).translation
    finally:
        task.retry_save()
    assert script(_action, "translation.results", result_id=started.result_id).durable
    assert not window.context.collection.get(key).translation
