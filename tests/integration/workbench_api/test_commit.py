"""Use the authoritative GUI command, working copy, projection and project receipt."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import get_ident
from types import SimpleNamespace

import pytest

from tests.integration.gui.test_project_paged_workbench import (
    _CONTEXT,
    _application,
    _begin_open,
    _create_batch_project,
    _services,
    _wait_until,
    _workbench,
)
from tests.ui.fixtures.current_editing import current_project_factory
from transbridge.application.workbench_edits import EntryEdit, translation_edit
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.persistence.project_store import reads
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch
from transbridge.ui.project_view_binding import ProjectViewBinding
from transbridge.ui.workbench.external_control.commit import WorkbenchCommit
from transbridge.ui.workbench.external_control.state_reader import StateReader

__all__ = ["current_project_factory"]

pytestmark = pytest.mark.integration


def _edit_batch(project, *, editing=()):
    context = project.context
    reader = SimpleNamespace(
        binding=lambda: (context.active_version_identity, context.project_open_generation, context.active_key),
        revision=lambda: (context.project_revision, context.variant_revision, context.collection.collection_revision),
        editing=lambda: frozenset(editing),
        editable=lambda: True,
    )
    command = WorkbenchCommit(context, reader, on_ui=lambda callback: callback())
    return command, tuple(translation_edit(row.snapshot(), f"建议 {row.id}") for row in context.collection)


def _rows(count):
    return tuple(TranslationEntry(str(i), str(i), "同原文", "", 0, "NPC_:FULL") for i in range(count))


def test_approval_is_atomic_and_ignores_prior_unrelated_changes(current_project_factory):
    project = current_project_factory(_rows(31))
    command, edits = _edit_batch(project)
    ctx = project.context
    keys = [edit.before.entry_key for edit in edits]
    for key in keys[:2]:
        assert ctx.update_projected_entry(key, translation="用户修改", stage=3).is_success
    current = command.inspect(keys)
    assert [key for key, edit in zip(keys, edits, strict=True) if current.current[key] != edit.before] == keys[:2]
    approved = edits[2:30]
    assert ctx.update_projected_entry(keys[3], translation="批准后修改", stage=5).is_success
    revision = ctx.variant_revision
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        command.apply(approved, operation_id="rejected", check=lambda: None)
    assert ctx.variant_revision == revision and not project.commands.result_is_staged("rejected")
    assert ctx.collection.get(keys[3]).translation == "批准后修改"
    assert all(ctx.collection.get(key).translation == "" for key in keys[4:30])

    approved = tuple(edit for edit in approved if edit.before.entry_key != keys[3])
    assert ctx.update_projected_entry(keys[30], translation="无关词条", stage=1).is_success
    result = command.apply(approved, operation_id="approved", check=lambda: None)
    assert (result.count, result.revision, result.projection_failed) == (27, revision + 2, False)
    assert all(ctx.collection.snapshot(edit.before.entry_key) == edit.after for edit in approved)
    assert ctx.collection.get(keys[3]).translation == "批准后修改"
    assert ctx.collection.get(keys[30]).translation == "无关词条"
    assert project.commands.result_is_staged("approved")


def test_revoke_at_publication_denies_entire_batch(current_project_factory):
    project = current_project_factory(_rows(28))
    command, edits = _edit_batch(project)
    authorized = iter((True, False))

    def check():
        if not next(authorized):
            raise WorkbenchError("BINDING_EXPIRED")

    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        command.apply(edits, operation_id="expired", check=check)
    assert project.aggregate.pending_applications() == ()
    assert all(row.translation == "" for row in project.context.collection)


def test_unsubmitted_projection_drafts_and_project_open_prevent_writes(current_project_factory):
    project = current_project_factory(_rows(3))
    ctx = project.context
    editing = set()
    command, edits = _edit_batch(project, editing=editing)
    first, second, third = (edit.before.entry_key for edit in edits)
    editing.add(first)
    with pytest.raises(WorkbenchError, match="ENTRY_EDITING"):
        command.apply(edits, operation_id="draft", check=lambda: None)
    editing.clear()
    with pytest.warns(DeprecationWarning):
        ctx.collection.get(second).translation = "未提交"
    inspection = command.inspect((first, second, third))
    assert inspection.conflicts == {second}
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        command.apply(edits, operation_id="diverged", check=lambda: None)
    token = ctx.begin_project_open()
    try:
        with pytest.raises(WorkbenchError, match="WORKBENCH_NOT_EDITABLE"):
            command.apply(edits[:1], operation_id="switched", check=lambda: None)
    finally:
        ctx.finish_project_open(token)
    assert project.aggregate.pending_applications() == ()
    assert ctx.collection.get(second).translation == "未提交"


def test_lost_reply_after_publication_retains_committed_fact(current_project_factory, monkeypatch):
    project = current_project_factory(_rows(1))
    command, edits = _edit_batch(project)
    original = project.commands.replace_entry_states

    def lose_reply(*args, **kwargs):
        assert original(*args, **kwargs).is_success
        raise ConnectionError("lost reply")

    monkeypatch.setattr(project.commands, "replace_entry_states", lose_reply)
    result = command.apply(edits, operation_id="once", check=lambda: None)
    assert result.count == 1 and project.commands.result_is_staged("once")
    assert not result.projection_failed
    revision = project.context.variant_revision
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        command.apply(edits, operation_id="once", check=lambda: None)
    assert project.context.variant_revision == revision


def test_projection_failure_is_not_a_rollback(current_project_factory, monkeypatch):
    project = current_project_factory(_rows(1))
    command, edits = _edit_batch(project)

    def fail_projection(*args, **kwargs):
        raise ValueError("synthetic delivery error")

    monkeypatch.setattr(ProjectViewBinding, "apply", fail_projection)
    result = command.apply(edits, operation_id="committed", check=lambda: None)
    assert result.projection_failed and project.commands.result_is_staged("committed")
    assert result.revision == project.aggregate.revision
    assert project.aggregate.snapshot().entries[0].translation == edits[0].translation
    assert project.context.variant_revision != result.revision


def test_draft_opened_after_preparation_denies_publication(current_project_factory, monkeypatch):
    project = current_project_factory(_rows(2))
    editing = set()
    command, edits = _edit_batch(project, editing=editing)
    original = project.commands.replace_entry_states

    def open_editor(*args, **kwargs):
        editing.add(edits[1].before.entry_key)
        return original(*args, **kwargs)

    monkeypatch.setattr(project.commands, "replace_entry_states", open_editor)
    with pytest.raises(WorkbenchError, match="ENTRY_EDITING"):
        command.apply(edits, operation_id="late-draft", check=lambda: None)
    assert project.aggregate.pending_applications() == ()
    assert all(not row.translation for row in project.context.collection)


def test_paged_worker_reads_only_approved_keys_and_records_exact_saved_outcomes(tmp_path, monkeypatch):
    app = _application(monkeypatch)
    root = tmp_path / "data"
    database, _ = _create_batch_project(root, tmp_path)
    with _workbench(root, app) as (host, coordinator, services):
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        ctx = host.context
        reader = StateReader(ctx, host.workbench.preview)
        _wait_until(app, reader.ready)
        project_id = ctx.active_project_id
        keys = reader.filtered()[-28:]
        decoded = []
        decode = reads.decode_entry
        ui_thread = get_ident()
        dispatch = GuiDispatch(ctx)

        def watch(row):
            record = decode(row)
            decoded.append((get_ident(), record.state.entry_key))
            return record

        def apply():
            command = WorkbenchCommit(ctx, reader, on_ui=lambda callback: dispatch.call(callback, lambda: None))
            current = command.inspect(keys).current
            edits = tuple(translation_edit(current[key], "译文 token") for key in keys)
            result = command.apply(edits, operation_id="external", check=lambda: None)
            return result, edits

        with monkeypatch.context() as patch:
            patch.setattr(reads, "decode_entry", watch)
            with ThreadPoolExecutor(max_workers=1) as pool:
                task = pool.submit(apply)
                _wait_until(app, task.done)
                result, edits = task.result()
        assert result.count == 28 and not result.projection_failed
        assert all(thread != ui_thread for thread, _ in decoded)
        assert {key for _, key in decoded} == set(keys)
        assert ctx.dirty and ctx.project_commands.result_is_staged("external")
        assert ctx.project_commands.result_receipt(project_id, "external") is None
        assert set(services.project_lifecycle.active.variant.alignment_epochs.changed_keys()) == set(keys)
        assert ctx.update_projected_entry(keys[0], translation="保存前手工修改").is_success
        assert ctx.project_commands.save(_CONTEXT).is_success
        assert not ctx.project_commands.result_is_staged("external")
        assert ctx.collection.snapshot(keys[1]) == edits[1].after

    with closing(_services(root)) as restarted:
        receipt = restarted.gui_project_commands.result_receipt(project_id, "external")
        assert set(receipt.application_outcomes) == {(keys[0], "discarded-or-superseded", "译文 token", 1)} | {
            (key, "applied", "译文 token", 1) for key in keys[1:]
        }


def test_inverse_rechecks_confirmed_subset_and_only_changes_those_targets(current_project_factory):
    project = current_project_factory(_rows(28))
    command, edits = _edit_batch(project)
    command.apply(edits, operation_id="operation", check=lambda: None)
    ctx = project.context
    first = edits[0].before.entry_key
    assert ctx.update_projected_entry(first, translation="人工保留").is_success
    inverse = tuple(EntryEdit(edit.after, edit.before.translation, edit.before.stage) for edit in edits[1:])
    assert ctx.update_projected_entry(inverse[-1].before.entry_key, translation="晚到修改").is_success
    with pytest.raises(WorkbenchError, match="ENTRY_CONFLICT"):
        command.apply(inverse, operation_id="undo", check=lambda: None)
    assert not project.commands.result_is_staged("undo")
    assert all(ctx.collection.snapshot(edit.before.entry_key) == edit.before for edit in inverse[:-1])
    result = command.apply(inverse[:-1], operation_id="confirmed-undo", check=lambda: None)
    assert result.count == 26 and ctx.collection.get(first).translation == "人工保留"
    assert ctx.collection.get(inverse[-1].before.entry_key).translation == "晚到修改"
    assert all(ctx.collection.snapshot(edit.before.entry_key) == edit.after for edit in inverse[:-1])
