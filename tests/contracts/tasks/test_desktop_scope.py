from dataclasses import replace

import pytest

from transbridge.application.contracts import RequestContext
from transbridge.application.io import EntryKey, SourceNamespace
from transbridge.application.tasks.desktop_scope import require_task_owner, task_origin
from transbridge.application.translation.result_merge import ResultEntryChange, ResultEntryState, merge_result_entries
from transbridge.application.translation.task_merge_evidence import TaskMergeEvidenceStore, load_task_merge_evidence


@pytest.mark.parametrize(("owner", "origin"), [("desktop", "gui"), ("workbench", "workbench"), ("codex", "codex")])
def test_new_tasks_do_not_inherit_results_from_retired_callers(owner, origin):
    context = RequestContext(owner, session_id="session", project_id="p", variant_id="v")
    record = {"owner_id": owner, "session_id": "session", "project_id": "p", "variant_id": "v", "origin": origin}
    assert task_origin(context) == origin
    require_task_owner(record, context)
    with pytest.raises(ValueError, match="会话"):
        require_task_owner({**record, "origin": "smart-assistant"}, context)
    with pytest.raises(ValueError, match="会话"):
        require_task_owner(record, replace(context, session_id="other"))


@pytest.mark.parametrize(("owner", "other"), [("workbench", "codex"), ("codex", "workbench")])
def test_legacy_and_current_sessions_cannot_claim_each_others_results(owner, other):
    context = RequestContext(owner, session_id="session", project_id="p", variant_id="v")
    record = {"origin": owner, "owner_id": owner, "session_id": "session", "project_id": "p", "variant_id": "v"}
    with pytest.raises(ValueError, match="会话"):
        require_task_owner(record, replace(context, owner_id=other))
    for field in ("entrypoint", "origin", "owner_id"):
        with pytest.raises(ValueError, match="会话"):
            require_task_owner({**record, field: other}, context)


@pytest.mark.parametrize("owner", ["workbench", "codex"])
@pytest.mark.parametrize("field", ["project_id", "variant_id"])
def test_external_results_stay_bound_to_the_workbench_project_version(owner, field):
    context = RequestContext(owner, session_id="session", project_id="p", variant_id="v")
    record = {"origin": owner, "owner_id": owner, "session_id": "session", "project_id": "p", "variant_id": "v"}
    with pytest.raises(ValueError, match="工程和翻译版本"):
        require_task_owner(record, replace(context, **{field: "other"}))


@pytest.mark.parametrize("owner", ["workbench", "codex"])
@pytest.mark.parametrize("field", ["session_id", "project_id", "variant_id"])
def test_external_results_require_complete_scope_even_if_record_matches(owner, field):
    scope = {"session_id": "session", "project_id": "p", "variant_id": "v"}
    scope[field] = None
    with pytest.raises(ValueError, match="工程和翻译版本"):
        require_task_owner({"origin": owner, "owner_id": owner, **scope}, RequestContext(owner, **scope))


@pytest.mark.parametrize("origin", ["gui", "workbench", "codex", "smart-assistant"])
def test_result_history_reads_direct_and_desktop_merge_receipts_for_the_same_run(tmp_path, origin):
    key = EntryKey(SourceNamespace("source"), "row")
    base = ResultEntryState(key, "Greeting", "", 0, "context")
    incoming = replace(base, translation="问候", stage=1)
    changes = (ResultEntryChange(base, incoming),)
    plan = merge_result_entries({key: base}, {key: base}, {key: incoming})
    for path in (tmp_path, tmp_path / "ai-task-recovery"):
        assert TaskMergeEvidenceStore(path, "run").acknowledge(changes, plan, "keep_current")

    events = load_task_merge_evidence(tmp_path, {"task_id": "run", "origin": origin})
    assert [event["applied_keys"] for event in events] == [[key.to_dict()], [key.to_dict()]]
