"""Use real scoped task storage, including a failed entry with no saved candidate."""

from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from tests.conftest import make_entry
from transbridge.application.contracts import RequestContext
from transbridge.application.io import EntryKey, SourceNamespace
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.sync.download_task_results import DownloadTaskResults
from transbridge.application.tasks.history_service import load_candidate_report
from transbridge.application.tasks.result_application import ResultApplication
from transbridge.application.translation.result_merge import ResultEntryChange, ResultEntryState, merge_result_entries
from transbridge.application.translation.task_merge_evidence import TaskMergeEvidenceStore
from transbridge.config.llm import LLMConfig
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.desktop_actions.execution.translation_task_results import DesktopTaskResults
from transbridge.desktop_actions.reports import execute
from transbridge.persistence.task_store import TaskStore

_SESSION = "launch-201"
_KEYS = [EntryKey(SourceNamespace("demo"), "same", original) for original in ("One", "Two", "Three", "Four")]


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "task-store")


def _record(store, result_id, **overrides):
    inputs = [
        {
            "entry_key": key.to_dict(),
            "original": key.original,
            "translation": "token=词条文本",
            "revision": 0,
            "stage": 1,
            "context": "",
        }
        for key in _KEYS
    ]
    source = {
        "key": "file1",
        "label": "File.esp",
        "translate_keys": [],
        "polish_keys": [key.to_dict() for key in _KEYS],
        "inputs": inputs,
    }
    recovery = store.recovery()
    recovery.create({
        "task_id": result_id,
        "owner_id": "workbench",
        "session_id": _SESSION,
        "project_id": "project",
        "variant_id": "variant",
        "origin": "workbench",
        "mode": "polish",
        "config_digest": "test",
        "state": "partial",
        "created_at": "2027-01-02T01:00:00+00:00",
        "sources": [source],
        "results_only": True,
        "error": f"token=secret-value ({_SESSION})",
        "entry_statuses": [{"entry_key": key.to_dict(), "status": "succeeded", "attempt": 1} for key in _KEYS[:-1]]
        + [{"entry_key": _KEYS[-1].to_dict(), "status": "failed", "reason": "Timeout", "attempt": 1}],
        **overrides,
    })
    recovery.save_results(
        result_id,
        [
            {
                "entry_key": key.to_dict(),
                "source": "file1",
                "action": "polish",
                "before": inputs[index],
                "status": "succeeded",
                "text": "新译文",
                "stage": 2 if index == 1 else 1,
                "reason": "",
                "decision": "rejected" if index == 2 else "accepted",
                "merge_status": "kept_current" if index == 2 else "applied",
                "applied": index != 2,
                "attempt": 1,
                "report_details": {
                    "review_status": ("retained", "needs_review", "revised")[index],
                    "review_reason": "备注",
                    "detected_issues": [{"issue_type": "term_mismatch"}],
                },
            }
            for index, key in enumerate(_KEYS[:-1])
        ],
    )


def _read(store, action, *, session=_SESSION, project="project", variant="variant", **params):
    request = RequestContext("workbench", project_id=project, variant_id=variant, session_id=session)
    run = SimpleNamespace(
        project_id=request.project_id,
        variant_id=request.variant_id,
        execution=lambda: SimpleNamespace(request_context=request),
        ui=lambda callback: callback(SimpleNamespace(task_store=store)),
        check=lambda: None,
    )
    return execute(run, "translation." + action, params).data


def test_saved_outcomes_match_exact_entry_identity_without_a_live_job(store):
    _record(store, "mine")
    before = store.recovery().load("mine")
    first = _read(store, "results", result_id="mine", limit=2)
    last = _read(store, "results", result_id="mine", offset=first["next_offset"])
    assert first["execution_counts"] == {"succeeded": 3, "failed": 1}
    assert first["total"] == 4 and last["next_offset"] is None
    rows = first["rows"] + last["rows"]
    assert [row["identity"] for row in rows] == [key.serialize() for key in _KEYS]
    assert [row["needs_attention"] for row in rows] == [False, True, True, True]
    assert rows[0]["before"] == "token=词条文本"
    assert rows[2]["merge_status"] == "kept_current" and not rows[2]["applied"]
    assert rows[3]["text"] is None and rows[3]["original"] == "Four" and rows[3]["reason"] == "Timeout"
    assert store.recovery().load("mine") == before
    assert _SESSION not in json.dumps(first) and "secret-value" not in json.dumps(first)


@pytest.mark.parametrize("historical", [True, False])
def test_latest_ended_quality_report_paginates_review_conflict_and_failure(store, historical):
    assert _read(store, "quality")["result_id"] is None
    _record(store, "mine")
    if historical:
        report = load_candidate_report(store.recovery(), "mine")
        report["sources"][0]["snapshot"]["issues"] = 2
        store.history(owner_id="workbench", session_id=_SESSION).save(report)
    _record(store, "newer", state="running", created_at="2027-01-02T02:00:00+00:00")
    assert _read(store, "history", limit=1)["rows"][0]["result_id"] == "newer"
    assert _read(store, "history", ended_only=True)["total"] == 1
    first = _read(store, "quality", limit=1)
    assert first["result_id"] == "mine" and first["total"] == 3
    assert first["reports"][0]["input"] == 4 and first["reports"][0]["failures"] == 1
    assert first["reports"][0]["issues"] == (2 if historical else 0)
    assert first["rows"][0]["report_details"]["review_status"] == "needs_review"
    last = _read(store, "quality", result_id="mine", offset=first["next_offset"])
    filtered = _read(store, "results", result_id="mine", issues_only=True)
    assert first["rows"] + last["rows"] == filtered["rows"]
    assert [row["identity"] for row in filtered["rows"]] == [key.serialize() for key in _KEYS[1:]]
    with pytest.raises(TaskError) as error:
        _read(store, "quality", result_id="newer")
    assert error.value.code == "TASK_RESULT_BUSY"


def test_quality_waits_for_the_requested_result_and_does_not_follow_another_job(store, monkeypatch):
    _record(store, "publishing", state="running")
    _record(store, "other")
    _record(store, "foreign", state="running", variant_id="another")
    recovery = store.recovery()

    def finish(_interval):
        recovery.update_metadata("publishing", state="partial")

    monkeypatch.setattr("transbridge.desktop_actions.reports.sleep", finish)
    with pytest.raises(TaskError) as error:
        _read(store, "quality", result_id="foreign")
    assert error.value.code == "TASK_RESULT_UNAVAILABLE"
    assert recovery.load("publishing")["state"] == "running"
    data = _read(store, "quality", result_id="publishing")
    assert data["result_id"] == "publishing" and data["total"] == 3


def test_history_and_explicit_queries_reject_other_projects_sessions_and_non_translation_runs(store):
    _record(store, "mine")
    _record(store, "legacy", owner_id="codex", origin="codex", entrypoint="codex")
    with pytest.raises(TaskError) as error:
        _read(store, "results", result_id="legacy")
    assert error.value.code == "TASK_RESULT_UNAVAILABLE"
    for name in ("owner_id", "session_id", "project_id", "variant_id", "origin", "mode"):
        _record(store, name, **{name: "other"})
        for action in ("results", "quality", "merge_history"):
            with pytest.raises(TaskError) as error:
                _read(store, action, result_id=name)
            assert error.value.code == "TASK_RESULT_UNAVAILABLE"
    assert [row["result_id"] for row in _read(store, "history")["rows"]] == ["mine"]
    with pytest.raises(TaskError):
        _read(store, "results", result_id="mine", session="other-launch")


def test_download_results_preserve_ambiguous_alternatives_and_do_not_replace_quality_history(store):
    _record(store, "proofread")
    request = RequestContext("workbench", project_id="project", variant_id="variant", session_id=_SESSION)
    commands = SimpleNamespace(result_receipt=lambda *_: None, project_exists=lambda _: True)
    download = DownloadTaskResults(store, request, commands, "remote")
    base = ResultEntryState(_KEYS[0], "One", "译文", 1)
    change = ResultEntryChange(base, replace(base, translation="一"))
    other = ResultEntryState(_KEYS[1], "Two", "乙", 1)
    choices = tuple(SimpleNamespace(entry=replace(other, translation=text)) for text in ("二", "两"))
    review = SimpleNamespace(local=other, resolved=False, candidates=choices)
    try:
        download.retain((change,), (review,), state="completed")
    finally:
        download.close()
    assert _read(store, "history")["total"] == 2
    assert _read(store, "history", ended_only=True)["total"] == 1
    assert _read(store, "quality")["result_id"] == "proofread"
    rows = _read(store, "results", result_id="remote")["rows"]
    assert [(row["status"], row["text"]) for row in rows] == [
        ("candidate", "一"),
        ("unmapped", "二"),
        ("unmapped", "两"),
    ]
    assert [row["identity"] for row in rows[1:]] == [_KEYS[1].serialize()] * 2


def test_exported_reports_do_not_need_a_task_store_or_return_directory_errors(tmp_path, monkeypatch):
    from transbridge.ai_translator import report_history

    monkeypatch.setattr(report_history, "get_data_dir", lambda: str(tmp_path))
    assert _read(None, "exported_reports") == {"files": [], "total": 0, "next_offset": None}
    assert not (tmp_path / "ai_translator").exists()

    def denied():
        raise PermissionError(f"token=private {tmp_path}")

    monkeypatch.setattr(report_history, "list_exported_reports", denied)
    with pytest.raises(TaskError) as error:
        _read(None, "exported_reports")
    assert error.value.code == "REPORT_HISTORY_UNAVAILABLE"
    assert str(tmp_path) not in error.value.message and "private" not in error.value.message


@pytest.mark.parametrize("failure", ["create", "save_results", "update_metadata"])
def test_unsaved_snapshot_is_scoped_and_never_retries_persistence(store, monkeypatch, failure):
    entries = [make_entry(f"task-{i}", original=f"Entry {i}") for i in range(2)]
    collection = TranslationEntryCollection(entries)
    app = SimpleNamespace(
        runtime_context=RequestContext("workbench", session_id=_SESSION, project_id="project", variant_id="variant"),
        active_version_identity=("project", "variant"),
        task_store=store,
        project_commands=object(),
        slots={},
        active_key="sample",
    )
    task = DesktopTaskResults(app, collection, entries, LLMConfig(api_key="private-unit-key"), None, mode="translate")
    result_id = task.result_id
    with monkeypatch.context() as patch:

        def fail(*args, **kwargs):
            raise OSError(rf"disk full D:\private\path {_SESSION} token=secret-value")

        patch.setattr(task.store, failure, fail)
        with pytest.raises(OSError, match="disk full"):
            task.prepare(acquire=False)
            for index, (key, row) in enumerate(task.ledger.entries.items()):
                task.ledger.entries[key] = (
                    replace(row, status="succeeded", text="译文", stage=1)
                    if not index
                    else replace(row, status="failed", reason="token=secret-value")
                )
            task.persist(state="partial")
        patch.setattr(task, "retry_save", lambda: pytest.fail("read attempted to save a result"))
        history = _read(store, "history")
        assert history["total"] == 1
        summary = history["rows"][0]
        assert summary["result_id"] == result_id and summary["state"] == "persistence_failed"
        assert not summary["durable"] and "disk full" in summary["error"]
        assert not _read(store, "history", ended_only=True)["rows"]
        first = _read(store, "results", result_id=result_id, limit=1)
        last = _read(store, "results", result_id=result_id, offset=first["next_offset"])
        assert first["total"] == 2 and not first["durable"] and last["next_offset"] is None
        assert first["rows"][0]["identity"] == entries[0].identity.serialize()
        if failure == "create":
            assert first["execution_counts"] == {"not_started": 2}
        else:
            assert first["execution_counts"] == {"succeeded": 1, "failed": 1}
            assert first["rows"][0]["text"] == "译文"
            assert last["rows"][0]["original"] == "Entry 1"
        assert not _read(store, "merge_history", result_id=result_id)["rows"]
        payload = json.dumps([first, last, history])
        assert all(value not in payload for value in ("secret-value", "private", _SESSION))
        for scope in ({"session": "other"}, {"project": "other"}, {"variant": "other"}):
            assert _read(store, "history", **scope)["total"] == 0
            with pytest.raises(TaskError):
                _read(store, "results", result_id=result_id, **scope)
    task.retry_save()
    assert _read(store, "results", result_id=result_id)["durable"]
    assert _read(store, "history")["total"] == 1


def test_merge_application_and_receipt_pages_are_scoped_read_only_projections(store):
    _record(store, "mine")
    recovery = store.recovery()
    service = ResultApplication(recovery.decisions, lambda *_: None, lambda _: True)
    candidates = recovery.load_results("mine")["rows"]
    for operation in ("first", "second"):
        service.prepare("mine", "project", "variant", candidates, "keep_current", operation_id=operation)
    recovery.decisions.acknowledge(
        "first",
        {
            "project_revision": 5,
            "variant_revision": 2,
            "entries": [{"entry_key": _KEYS[0].to_dict(), "translation": "新译文", "stage": 1}],
            "dispositions": [
                {"entry_key": _KEYS[0].to_dict(), "state": "applied"},
                {"entry_key": _KEYS[1].to_dict(), "state": "conflicted"},
            ],
            "private": _SESSION,
        },
    )
    before = recovery.decisions.list("mine")
    first = _read(store, "merge_history", result_id="mine", limit=1)
    assert first["kind"] == "applications" and first["total"] == 2
    assert first["rows"][0]["state"] == "committed" and first["rows"][0]["confirmed_count"] == 1
    assert first["rows"][0]["variant_revision"] == 2 and first["rows"][0]["candidate_count"] == 3
    last = _read(store, "merge_history", result_id="mine", offset=first["next_offset"])
    assert last["rows"][0]["state"] == "prepared" and not last["rows"][0]["has_receipt"]
    receipts = _read(store, "merge_history", result_id="mine", kind="receipts", limit=1)
    assert receipts["rows"][0]["operation_id"] == "first"
    assert receipts["rows"][0]["translation"] == "新译文" and receipts["rows"][0]["confirmed"]
    other = _read(store, "merge_history", result_id="mine", kind="receipts", offset=receipts["next_offset"])
    assert other["rows"][0]["disposition"] == "conflicted" and not other["rows"][0]["confirmed"]
    assert _SESSION not in json.dumps([first, last, receipts, other])
    assert recovery.decisions.list("mine") == before


def test_merge_history_exposes_three_way_conflicts_and_actual_receipts_without_internal_paths(store):
    _record(store, "mine")
    base = {
        key: ResultEntryState(key, key.original, "旧译", 1, context="private", source_locator="private")
        for key in _KEYS[:3]
    }
    incoming = {key: replace(row, translation="新译文") for key, row in base.items()}
    current = {_KEYS[0]: replace(base[_KEYS[0]], translation="人工改动"), _KEYS[2]: base[_KEYS[2]]}
    plan = merge_result_entries(base, current, incoming)
    candidates = tuple(ResultEntryChange(row, incoming[key]) for key, row in base.items())
    evidence = TaskMergeEvidenceStore(store.run_directory("mine"), "mine")
    assert evidence.acknowledge(candidates, plan, "keep_current")
    first = _read(store, "merge_history", result_id="mine", kind="conflicts", limit=1)
    assert first["total"] == 2 and first["rows"][0]["identity"] == _KEYS[0].serialize()
    row = first["rows"][0]
    assert row["decision"] == "keep_current" and row["reason"] == "translation_stage_conflict"
    assert [row[name]["translation"] for name in ("base", "current", "incoming")] == ["旧译", "人工改动", "新译文"]
    last = _read(store, "merge_history", result_id="mine", kind="conflicts", offset=first["next_offset"])
    assert last["rows"][0]["current"] is None and last["rows"][0]["decision"] == "defer"
    all_changes = _read(store, "merge_history", result_id="mine", kind="evidence")
    assert [item["applied"] for item in all_changes["rows"]] == [False, False, True]
    assert "private" not in json.dumps([first, last, all_changes])
    with pytest.raises(TaskError):
        _read(store, "merge_history", result_id="mine", kind="conflicts", session="other-launch")
