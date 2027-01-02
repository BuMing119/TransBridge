from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from uuid import uuid4

import pytest

from transbridge.application.local_logs.protection import group_lock
from transbridge.application.local_logs.retention import cleanup
from transbridge.filesystem_paths import extended_path


def _group(root, category, ended, *, complete=True, size=64):
    base = root / category
    directory = base / uuid4().hex[:8]
    directory.mkdir(parents=True)
    with group_lock(directory):
        manifest = {
            "format": "transbridge.local.v1",
            "category": category,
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
    older = _group(tmp_path, "export", 97)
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


def test_linked_inputs_remain_untouched(tmp_path):
    root = tmp_path / "log"
    outside = tmp_path / "outside"
    outside.mkdir()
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
    assert all((path / "events.jsonl").is_file() for path in (group, real))


def test_cleanup_ignores_all_legacy_conversation_logs(tmp_path):
    retired = _group(tmp_path / "assistant" / "id-owner", "id-s", 10, complete=False)
    summary = retired / "summary.log"
    manifest = json.loads(summary.read_text(encoding="utf-8"))
    manifest.update(category="assistant", owner="owner", session_id="s")
    summary.write_text(json.dumps(manifest), encoding="utf-8")
    marker = retired.parent / ".transbridge-deleted"
    marker.write_bytes(b"transbridge.local.v1:deleted")
    originals = {path: path.read_bytes() for path in retired.iterdir()}
    assert cleanup(tmp_path, now=10**8, max_bytes=0).removed == 0
    assert {path: path.read_bytes() for path in retired.iterdir()} == originals
    assert marker.read_bytes() == b"transbridge.local.v1:deleted"
