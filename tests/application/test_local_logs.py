from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from transbridge.application.local_logs import (
    bind_group,
    configure_logs,
    current_group,
    read_events,
    read_requests,
    shutdown_logs,
    start_group,
)
from transbridge.application.local_logs.paths import assistant_directory, create_directory
from transbridge.application.local_logs.runtime import logging_incomplete
from transbridge.application.security import SecretValue
from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.filesystem_paths import extended_path


@pytest.fixture
def logs(tmp_path):
    configure_logs(tmp_path)
    try:
        yield tmp_path
    finally:
        shutdown_logs()


def test_restore_protocol_inputs_after_mutation_and_cross_call_dedup(logs):
    group = start_group("assistant", "检查", owner="session:A", session_id="A", run_id="request")
    history = [{"role": "user", "content": "token=password 游戏原文"}]
    expected = []
    with bind_group(group, task="review"):
        current_group().event("conversation", messages=history)
        for index in range(10):
            actual = {
                "tools": [{"name": "lookup", "description": "最初定义" if index < 7 else "更新定义"}],
                "system": "静态系统提示",
                "messages": [*history, {"role": "user", "content": f"临时提示 {index}"}],
                "stream": True,
                "max_tokens": 1024,
            }
            current_group().request(str(index), actual)
            expected.append((str(index), json.loads(json.dumps(actual))))
            actual["messages"].clear()
    history.clear()
    assert not current_group().enabled
    group.close("completed")
    shutdown_logs()
    (events,) = extended_path(logs, force=True).rglob("events.jsonl")
    text = events.read_text(encoding="utf-8")
    for literal in ("最初定义", "更新定义", "静态系统提示", "token=password 游戏原文"):
        assert text.count(literal) == 1
    assert list(read_requests(events.parent)) == expected
    assert list(read_events(events.parent))[0]["messages"] == expected[0][1]["messages"][:1]
    assert all(event["task"] == "review" for event in read_events(events.parent))


def test_secrets_and_unsafe_transport_fields_are_not_persisted(logs):
    with diagnostic_credentials("opaque-private-value"):
        group = start_group("paratranz", "上传", name="opaque-private-value")
        group.event(
            "sync",
            original="password=dragon token is a key",
            path=r"C:\Users\player\data\A.esp",
            url="https://host/path?token=unsafe-query",
            cookie="unsafe-cookie",
            authorization="opaque-private-value",
            private_message="unsafe-mail",
            custom_secret=SecretValue("unsafe-tool"),
            response="echo opaque-private-value",
        )
        group.close("ok")
    shutdown_logs()
    (events,) = logs.rglob("events.jsonl")
    text = events.read_text(encoding="utf-8")
    assert "opaque-private-value" not in text + str(events)
    assert "unsafe-" not in text
    assert "password=dragon token is a key" in text
    assert next(read_events(events.parent))["path"] == r"C:\Users\player\data\A.esp"


@pytest.mark.parametrize(
    ("name", "operation", "run_id", "budget", "expected"),
    [
        ("<>", "?*", "123456789", 16, "12345678"),
        ("Mod", "导出", "123456789", 0, "12345678"),
        ("Mod", "导出", "123456789", 4, "Mod_12345678"),
        ("", "123456789012345_导出", "123456789", 20, "123456789012345_12345678"),
        ("Mod__A", "导出", "123456789", 20, "Mod__A_导出_12345678"),
        ("", "导出", "1234567_suffix", 20, "导出_1234567"),
    ],
)
def test_group_directory_separators_after_truncation(tmp_path, name, operation, run_id, budget, expected):
    timestamp = "2026-12-25_143025"
    parent_length = 208 - len(timestamp) - 8 - budget
    root = tmp_path / ("r" * (parent_length - len(str(tmp_path / "export")) - 1))
    with patch("transbridge.application.local_logs.paths.datetime") as clock:
        clock.now.return_value = datetime(2026, 12, 25, 14, 30, 25)
        first = create_directory(root, "export", "", "", name, operation, run_id)
        second = create_directory(root, "export", "", "", name, operation, run_id)
    assert first.name == f"{timestamp}_{expected}"
    assert second.name == f"{first.name}_1"


def test_identical_names_and_different_owners_are_isolated(logs):
    assert assistant_directory(logs, "A", "A") != assistant_directory(logs, "a", "a")
    for i in range(3):
        group = start_group("export", "导出", name="../CON:invalid?*" * 100, run_id="duplicate")
        group.event("entry", index=i)
        group.close("complete")
        group.event("late")
    shutdown_logs()
    paths = list(logs.rglob("summary.log"))
    assert len(paths) == 3
    assert all(p.parent.parent == logs / "export" for p in paths)
    assert all(json.loads(p.read_text(encoding="utf-8"))["complete"] for p in paths)
    assert sorted(e["index"] for p in paths for e in read_events(p.parent)) == list(range(3))


def test_failed_writes_do_not_break_results_or_claim_complete(logs):
    group = start_group("project", "打开")
    group.event("bad", unsupported=object())
    group.event("result", succeeded=True)
    group.close("done")
    shutdown_logs()
    assert logging_incomplete()
    (summary,) = logs.rglob("summary.log")
    assert not json.loads(summary.read_text(encoding="utf-8"))["complete"]
    assert any(e.get("succeeded") for e in read_events(summary.parent))


def test_file_in_place_of_category_is_preserved(logs: Path):
    (logs / "export").write_text("mine")
    group = start_group("export", "导出")
    group.event("entry", name="first")
    group.close("finished")
    shutdown_logs()
    assert logging_incomplete()
    assert (logs / "export").read_text() == "mine"


def test_credential_echo_is_protected_after_worker_context_ends(logs):
    group = start_group("translation", "校对")
    group.protect_credentials("first-account", "second-account")
    group.event("answer", text="echo first-account and second-account")
    group.close("first-account")
    shutdown_logs()
    for path in logs.rglob("*"):
        if path.is_file():
            assert b"-account" not in path.read_bytes()
