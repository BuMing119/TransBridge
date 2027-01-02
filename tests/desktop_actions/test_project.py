"""Check project actions against the same Variant projection as workbench editing."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.conftest import make_test_collection
from tests.ui.fixtures.current_editing import current_project_factory as project_fixture
from transbridge.application.mod_tasks.types import TaskError
from transbridge.desktop_actions.execution.types import ExecutionContext
from transbridge.desktop_actions.project import execute

current_project_factory = project_fixture


def _run(ctx, *, keys=None):
    return SimpleNamespace(
        project_id=ctx.active_project_id,
        keys=keys,
        ui=lambda callback: callback(ctx),
        check=lambda: None,
        execution=lambda: ExecutionContext(ctx),
        require_editable=lambda changes: None,
    )


def test_empty_project_can_inspect_and_define_labels_without_a_file(current_project_factory):
    ctx = current_project_factory([]).context
    ctx.remove_slot(ctx.active_key)
    run = _run(ctx)
    state = execute(run, "project.state", {}).data
    assert state["project_id"] == ctx.active_project_id and state["variant_id"] == ctx.active_variant_id
    assert not state["has_active_collection"] and state["file"] is None
    assert state["paratranz_configured"] and "test-token" not in str(state)
    assert execute(run, "project.files", {}).data == {"files": [], "total": 0, "next_offset": None}
    assert execute(run, "project.statistics", {}).data["total"] == 0
    created = execute(run, "labels.create", {"name": "  Review  "}).data
    assert created["name"] == "Review"
    assert execute(run, "labels.list", {}).data["labels"] == [
        {"name": "Review", "color": "#409EFF", "id": created["label_id"], "count": 0}
    ]
    with pytest.raises(TaskError, match="来源"):
        execute(run, "labels.assign", {"name": "Review", "scope": "source"})


def test_labels_require_explicit_targets_and_unique_names(current_project_factory):
    ctx = current_project_factory(
        make_test_collection(3), label_library={"r": {"name": "Review"}, "other": {"name": "Review"}}
    ).context
    run = _run(ctx)
    before = ctx.variant_revision
    with pytest.raises(TaskError, match="scope"):
        execute(run, "labels.assign", {"label_id": "r"})
    with pytest.raises(TaskError, match="范围"):
        execute(run, "labels.assign", {"label_id": "r", "scope": "selection"})
    with pytest.raises(TaskError, match="多个"):
        execute(run, "labels.assign", {"name": "Review", "scope": "source"})
    with pytest.raises(TaskError, match="已存在"):
        execute(run, "labels.create", {"name": "Review"})
    with pytest.raises(TaskError, match="不存在"):
        execute(run, "labels.remove", {"label_id": "missing", "scope": "source"})
    run.keys = ()
    assert execute(run, "labels.assign", {"label_id": "r", "scope": "selection"}).data["assigned_count"] == 0
    assert ctx.variant_revision == before
    first, *_ = ctx.collection
    run.keys = (first.identity, replace(first.identity, local_key="missing"))
    with pytest.raises(TaskError, match="部分词条"):
        execute(run, "labels.assign", {"label_id": "r", "scope": "selection"})
    assert ctx.variant_revision == before
    run.keys = (first.identity,)
    assert execute(run, "labels.assign", {"label_id": "r", "scope": "selection"}).data["assigned_count"] == 1
    assert ctx.entry_labels[first.id] == {"r"}


def test_label_command_keeps_later_manual_changes(current_project_factory):
    ctx = current_project_factory(
        make_test_collection(3), label_library={"r": {"name": "Review"}, "m": {"name": "Manual"}}
    ).context
    run = _run(ctx)
    first, *_ = ctx.collection

    def manual_edit(_changes):
        assert ctx.replace_projected_labels({first.id: {"m"}}, ctx.label_library).is_success

    run.require_editable = manual_edit
    with pytest.raises(TaskError, match="已变化") as error:
        execute(run, "labels.assign", {"label_id": "r", "scope": "source"})
    assert error.value.code == "READ_STALE" and "未提交" in error.value.message
    assert ctx.entry_labels[first.id] == {"m"}
    assert execute(run, "project.statistics", {}).data["label_distribution"] == {"m": 1}


@pytest.mark.parametrize("action", ["project.statistics", "labels.list"])
def test_summary_recounts_the_same_selection_after_a_concurrent_label_edit(current_project_factory, action):
    ctx = current_project_factory(make_test_collection(3), label_library={"r": {"name": "Review"}}).context
    first, second, _ = ctx.collection
    run = _run(ctx, keys=(first.identity,))
    read = ctx.workbench_statistics

    def edit_after_count(collection, *, keys):
        counts = read(collection, keys=keys)
        if not counts.labels:
            assert ctx.replace_projected_labels({first.id: {"r"}, second.id: {"r"}}, ctx.label_library).is_success
        return counts

    ctx.workbench_statistics = edit_after_count
    data = execute(run, action, {"scope": "selection"}).data
    if action == "labels.list":
        assert data["labels"][0]["count"] == 1
    else:
        assert data["label_distribution"] == {"r": 1} and data["total"] == 1


def test_recount_stops_when_the_source_is_closed(current_project_factory):
    ctx = current_project_factory(make_test_collection(2)).context
    read = ctx.workbench_statistics

    def close_after_count(collection, *, keys):
        counts = read(collection, keys=keys)
        ctx.remove_slot(ctx.active_key)
        return counts

    ctx.workbench_statistics = close_after_count
    with pytest.raises(TaskError) as error:
        execute(_run(ctx), "project.statistics", {})
    assert error.value.code == "SOURCE_CHANGED"


def test_label_command_refuses_ambiguous_display_keys(current_project_factory):
    entries = [replace(entry, id="duplicate") for entry in make_test_collection(2)]
    ctx = current_project_factory(entries, label_library={"r": {"name": "Review"}}).context
    run = _run(ctx, keys=(entries[0].identity,))
    before = ctx.variant_revision
    with pytest.raises(TaskError, match="重复"):
        execute(run, "labels.assign", {"label_id": "r", "scope": "selection"})
    assert ctx.variant_revision == before


def test_materialized_source_preserves_unrelated_labels_without_a_full_ui_projection(
    current_project_factory, monkeypatch
):
    entries = tuple(make_test_collection(310))
    ctx = current_project_factory(
        entries,
        labels={entries[0].identity: {"a"}, entries[-1].identity: {"a"}},
        label_library={"a": {"name": "Existing"}, "b": {"name": "New"}},
    ).context

    def forbid_full_label_copy(_ctx):
        raise AssertionError("A label patch must not materialize the full label map on the UI thread")

    monkeypatch.setattr(type(ctx), "entry_labels", property(forbid_full_label_copy))
    run = _run(ctx, keys=(entries[-1].identity,))
    changed = execute(run, "labels.assign", {"label_id": "b", "scope": "selection"}).data
    assert changed["assigned_count"] == 1
    assert ctx.workbench_statistics(ctx.collection).labels == {"a": 2, "b": 1}
    assert execute(run, "project.statistics", {"scope": "selection"}).data["label_distribution"] == {"a": 1, "b": 1}
