from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import pytest

from transbridge.application.assistant_requests.conversation_visibility import clear_conversation
from transbridge.application.contracts import RequestContext
from transbridge.application.local_logs import configure_logs, shutdown_logs, start_group
from transbridge.application.local_logs.paths import assistant_directory
from transbridge.application.local_logs.protection import group_lock, read_lock
from transbridge.application.local_logs.retention import cleanup, is_deleted
from transbridge.application.local_logs.session_deletion import delete_session_logs
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.filesystem_paths import extended_path


def _group(root, category, ended, *, complete=True, owner="owner", session="s", size=64):
    base = assistant_directory(root, owner, session) if category == "assistant" else root / category
    directory = base / uuid4().hex[:8]
    directory.mkdir(parents=True)
    with group_lock(directory):
        manifest = {
            "format": "transbridge.local.v1",
            "category": category,
            "owner": owner,
            "session_id": session,
            "run_id": directory.name,
            "operation": "翻译",
            "started_at": 1,
            "ended_at": ended,
            "complete": complete,
            "status": "active" if ended is None else "finished",
            "files": ["events.jsonl"],
        }
        (directory / "summary.log").write_text(json.dumps(manifest), encoding="utf-8")
        (directory / "events.jsonl").write_bytes(b"x" * size)
    return directory


def _size(directory):
    return sum(file.stat().st_size for file in directory.iterdir())


def test_expiry_then_quota_use_end_time_globally_and_protect_latest_complete_task(tmp_path):
    newest = _group(tmp_path, "translation", 99)
    oldest = _group(tmp_path, "export", 3)
    interrupted = _group(tmp_path, "project", 100, complete=False)
    older = _group(tmp_path, "assistant", 97)
    recent = _group(tmp_path, "paratranz", 98)
    runtime = _group(tmp_path, "application", 101)
    first = cleanup(tmp_path, now=101, max_age_seconds=10)
    assert first.removed == 1 and not oldest.exists()
    assert first.remaining_bytes == sum(map(_size, (newest, interrupted, older, recent, runtime)))
    second = cleanup(tmp_path, now=101, max_bytes=first.remaining_bytes - _size(older))
    assert second.removed == 1 and not older.exists() and recent.exists()
    final = cleanup(tmp_path, now=101, max_bytes=1)
    assert final.removed == 3 and final.remaining_bytes == _size(newest)
    assert final.protected == extended_path(newest, force=True)
    assert cleanup(tmp_path, now=10**8, max_bytes=1).removed == 0
    replacement = _group(tmp_path, "export", 102)
    assert cleanup(tmp_path, now=10**8, max_bytes=1).removed == 1
    assert replacement.exists() and not newest.exists()


def test_only_registered_files_are_removed_and_an_abandoned_unfinished_group_expires(tmp_path):
    interrupted = _group(tmp_path, "translation", None, complete=False)
    extra = _group(tmp_path, "translation", 10, complete=False)
    user_file = extra / "unrelated.log"
    user_file.write_text("unchanged")
    legacy = tmp_path / "translation" / "old"
    legacy.mkdir()
    (legacy / "proofread_call_1.log").write_text("recoverable")
    invalid = _group(tmp_path, "translation", 10, complete=False)
    summary = invalid / "summary.log"
    manifest = json.loads(summary.read_text())
    manifest["files"].append("../old/proofread_call_1.log")
    summary.write_text(json.dumps(manifest))
    assert cleanup(tmp_path, now=time.time() + 15 * 86400).removed == 2
    assert not interrupted.exists()
    assert list(extra.iterdir()) == [user_file] and user_file.read_text() == "unchanged"
    assert (legacy / "proofread_call_1.log").read_text() == "recoverable"
    assert (invalid / "events.jsonl").exists()


@pytest.mark.parametrize("lease", ["read_lock", "group_lock"])
def test_active_group_between_appends_and_concurrent_readers_survive_until_process_exit(tmp_path, lease):
    directory = _group(tmp_path, "project", 10 if lease == "read_lock" else None, complete=False)
    script = f"""
from pathlib import Path
import sys
from transbridge.application.local_logs.protection import {lease}
with {lease}(Path(sys.argv[1])):
    print("ready", flush=True)
    sys.stdin.readline()
"""
    with subprocess.Popen(
        [sys.executable, "-c", script, str(directory)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as worker:
        try:
            assert worker.stdout.readline().strip() == "ready"
            assert cleanup(tmp_path, max_bytes=0).removed == 0
            assert (directory / "events.jsonl").exists()
        finally:
            worker.communicate("\n", timeout=10)
    assert cleanup(tmp_path, max_bytes=0).removed == 1
    assert not directory.exists()


def test_linked_inputs_and_foreign_session_remain_untouched(tmp_path):
    root = tmp_path / "log"
    outside = tmp_path / "outside"
    outside.mkdir()
    foreign = _group(root, "assistant", 10, complete=False)
    summary = foreign / "summary.log"
    summary.write_text(json.dumps({**json.loads(summary.read_text()), "owner": "other"}))
    group = _group(root, "project", 11, complete=False)
    try:
        (outside / "hardlink").hardlink_to(group / "events.jsonl")
    except PermissionError:
        pytest.skip("This filesystem cannot create hardlinks for the isolated fixture")
    real = _group(outside, "translation", 12, complete=False)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside / "translation"), str(root / "translation"))
    else:
        (root / "translation").symlink_to(outside / "translation", target_is_directory=True)
    assert cleanup(root, max_bytes=0).removed == 0
    assert all((path / "events.jsonl").is_file() for path in (foreign, group, real))


def test_delete_commits_after_storage_success_and_allows_input_again_on_rollback(tmp_path, monkeypatch):
    services = build_persistence_v2_services(
        tmp_path / "db", id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
    )
    logs = extended_path(tmp_path / "log", force=True)
    try:
        commands = services.gui_session_commands
        assert commands.create_and_activate("name", RequestContext("owner")).is_success
        ref = services.session_lifecycle.active.aggregate.ref
        session = ref.identity.value
        context = RequestContext("owner", session_id=session)
        directory = _group(logs, "assistant", time.time(), session=session)
        other_owner = _group(logs, "assistant", time.time(), owner="Owner", session=session)
        other_session = _group(logs, "assistant", time.time())
        configure_logs(logs)
        clear_conversation(commands.assistant_requests, context, [])
        assert directory.exists() and not is_deleted(logs, "owner", session)

        def refuse(*args, **kwargs):
            raise PermissionError("locked")

        with monkeypatch.context() as patch:
            patch.setattr(services.sessions, "delete", refuse)
            assert not commands.delete(ref, context).is_success
        assert not is_deleted(logs, "owner", session) and directory.exists()
        commands.assistant_requests.accept_input(context, "new input", selection={})

        with read_lock(directory):
            assert commands.delete(ref, context).is_success
            assert is_deleted(logs, "owner", session)
            shutdown_logs()
            assert (directory / "events.jsonl").exists()
        configure_logs(logs)
        late = start_group("assistant", "late", owner="owner", session_id=session)
        late.event("child", text="must not survive")
        late.close("finished")
        shutdown_logs()
        assert not directory.exists() and not list(directory.parent.glob("*/events.jsonl"))
        assert other_owner.exists() and other_session.exists()
        assert not commands.list_sessions()
    finally:
        shutdown_logs()
        services.close()


def test_delete_during_active_request_blocks_queued_and_late_children(tmp_path):
    configure_logs(tmp_path)
    try:
        active = start_group("assistant", "active", owner="o", session_id="s")
        active.event("request", text="private")
        assert delete_session_logs("o", "s")
        active.event("late", text="private")
        active.close("complete")
    finally:
        shutdown_logs()
    assert is_deleted(tmp_path, "o", "s") and not list(tmp_path.rglob("events.jsonl"))


def test_full_disk_prevents_new_writes_and_marker_is_retried_when_available(tmp_path, monkeypatch):
    original = Path.open

    def full(path, *args, **kwargs):
        if path.name == ".transbridge-deleted":
            raise OSError("disk full")
        return original(path, *args, **kwargs)

    configure_logs(tmp_path)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "open", full)
            assert not delete_session_logs("owner", "s")
            assert is_deleted(tmp_path, "owner", "s")
            late = start_group("assistant", "late", owner="owner", session_id="s")
            late.event("child", text="private")
            late.close("finished")
            shutdown_logs()
        cleanup(tmp_path)
        marker = assistant_directory(tmp_path, "owner", "s") / ".transbridge-deleted"
        assert marker.is_file() and b"private" not in marker.read_bytes()
        assert not list(tmp_path.rglob("events.jsonl"))
    finally:
        shutdown_logs()
