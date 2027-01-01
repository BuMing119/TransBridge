"""Exercise real Variant commands and projection refresh, including optimistic conflicts."""

from dataclasses import replace
import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget
import pytest

from tests.dialogue_support import dialogue_entries
from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult, RequestContext
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.projections import ProjectionSnapshot, ProjectionStore
from transbridge.application.projects.gui_facade import GuiProjectCommandFacade
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.persistence.v2 import (
    ProjectDto,
    ProjectRef,
    SchemaEnvelope,
    SourceFingerprint,
    VariantAggregate,
    VariantEntryState,
    VariantSnapshot,
)
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
from transbridge.ui import context as context_module
from transbridge.ui.dialogue.controller import DialogueEditorController
from transbridge.ui.dialogue.editing import EntryDraft
from transbridge.ui.shell.navigation_rail import WorkspaceShell
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.translation_table_columns import COL_TRANSLATION

_APP = QApplication.instance() or QApplication([])


@pytest.fixture
def authority(monkeypatch):
    monkeypatch.setattr("transbridge.ui.dialogue.sync_dialog.SyncTranslationDialog.exec", lambda self: 0)
    entries = dialogue_entries()
    target = entries[2]
    project_id = ProjectId("project")
    project_ref = ProjectRef(project_id)
    variant_ref = VariantRef(VariantId("variant"), project_id)
    other_key = EntryKey(SourceNamespace("other-plugin"), target.key)
    aggregate = VariantAggregate(
        VariantSnapshot(
            variant_ref,
            (SourceFingerprint(target.identity.namespace, "a" * 64), SourceFingerprint(other_key.namespace, "b" * 64)),
            tuple(VariantEntryState(e.identity, labels=("keep",)) for e in entries)
            + (VariantEntryState(other_key, translation="其他来源", stage=1),),
        )
    )

    def snapshot():
        variant = aggregate.snapshot()
        return ProjectionSnapshot(
            "project:project",
            variant.revision,
            0,
            {
                "project_id": "project",
                "variant_id": "variant",
                "project_revision": 0,
                "variant_revision": variant.revision,
                "entries": [e.to_dict() for e in variant.entries],
            },
        )

    store = ProjectionStore(snapshot())

    class Lifecycle:
        active = SimpleNamespace(
            project=ProjectDto(SchemaEnvelope(2, project_ref.kind, "project", 0, {})),
            variant=aggregate,
            formal_variant_ref=variant_ref,
        )
        before_publish = None

        def commit_active_variant(self, changes, runtime, *, expected_project_revision):
            assert expected_project_revision == 0
            revision = aggregate.commit(changes, runtime)
            if self.before_publish:
                self.before_publish()
            store.rebuild(snapshot())
            return OperationResult.completed({"revision": revision})

    lifecycle = Lifecycle()
    commands = GuiProjectCommandFacade(lifecycle, lambda: None)
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    context = context_module.AppContext(
        project_projection=store,
        project_commands=commands,
        runtime_context=RequestContext("ui", run_id="dialogue-test"),
    )
    context.add_slot(
        "fixture.esp",
        context_module.CollectionSlot(
            "Plugin",
            TranslationEntryCollection(entries),
            esp_path="fixture.esp",
            format_id="plugin.sse",
        ),
    )
    yield context, store, aggregate, lifecycle, target, other_key
    context.close_projection()


def test_commit_updates_real_variant_then_projection_preserving_identity_metadata_and_labels(authority):
    context, store, aggregate, lifecycle, target, other_key = authority
    before = context.collection.get(target.identity)
    draft = EntryDraft.capture(context, before)
    draft.text = "  新译文\n<Alias=Player>  "
    observations = []
    published = []
    context.collection_changed.connect(published.append)
    lifecycle.before_publish = lambda: observations.append(context.collection.get(target.identity).translation)
    assert draft.commit(context, projection=store) is None
    assert observations == [""]  # No UI mutation before the authority commits.
    assert len(published) == 1 and published[0] is context.collection
    states = {e.entry_key: e for e in aggregate.snapshot().entries}
    assert states[target.identity].translation == draft.text
    assert states[target.identity].stage.value == 1
    assert states[target.identity].labels == ("keep",)
    assert states[other_key].translation == "其他来源"
    visible = context.collection.get(target.identity)
    assert visible.translation == draft.text
    assert visible.revision == states[target.identity].revision
    assert visible.metadata == before.metadata
    assert visible.original == before.original
    assert context.dirty
    persisted = aggregate.snapshot().to_dto().envelope.data
    assert any(e["translation"] == draft.text for e in persisted["entries"])


def test_stale_project_revision_fails_without_projection_mutation(authority, monkeypatch):
    context, store, aggregate, _, target, _ = authority
    draft = EntryDraft.capture(context, context.collection.get(target.identity))
    draft.text = "未提交"
    monkeypatch.setattr(type(context), "project_revision", property(lambda _context: -1))
    assert draft.commit(context, projection=store)
    assert draft.text == "未提交"
    assert context.collection.get(target.identity).translation == ""
    assert aggregate.snapshot().revision == 0


def test_new_authoritative_translation_cannot_be_overwritten_through_stale_ui(authority):
    context, store, _, _, target, _ = authority
    stale_collection = context.collection
    draft = EntryDraft.capture(context, context.collection.get(target.identity))
    draft.text = "旧草稿"
    assert context.project_commands.replace_entry_states(
        {target.identity: ("其他操作的新译文", 1)},
        context.runtime_context,
    ).is_success
    assert context.collection.get(target.identity).translation == "其他操作的新译文"
    # Explicitly restore an old view to exercise the authority check independently
    # of the normal immediate projection refresh.
    context.active_slot.collection = stale_collection
    assert context.collection.get(target.identity).translation == ""
    assert "工程中的词条已变化" in draft.commit(context, projection=store)
    assert draft.text == "旧草稿"


@pytest.mark.parametrize("removed", ["absent", "tombstone"])
def test_displayed_draft_requires_a_live_authoritative_row(authority, removed):
    context, store, aggregate, _, target, _ = authority
    draft = EntryDraft.capture(context, context.collection.get(target.identity))
    draft.text = "草稿"
    snapshot = store.snapshot()
    rows = []
    for row in snapshot.values["entries"]:
        if EntryKey.from_dict(row["entry_key"]) != target.identity:
            rows.append(row)
        elif removed == "tombstone":
            rows.append({**row, "tombstone": True})
    stale_view = replace(snapshot, values={**snapshot.values, "entries": rows})
    assert "工程中的词条已变化" in draft.commit(context, projection=SimpleNamespace(snapshot=lambda: stale_view))
    assert aggregate.snapshot().revision == 0


def test_version_change_rejects_draft_even_with_same_entry_keys(authority, monkeypatch):
    context, store, aggregate, _, target, _ = authority
    draft = EntryDraft.capture(context, context.collection.get(target.identity))
    draft.text = "wrong variant"
    monkeypatch.setattr(type(context), "active_version_identity", property(lambda _context: ("project", "different")))
    assert "切换" in draft.commit(context, projection=store)
    assert aggregate.snapshot().revision == 0


def test_missing_service_does_not_fall_back_to_legacy_mutation(authority, monkeypatch):
    context, store, aggregate, _, target, _ = authority
    draft = EntryDraft.capture(context, context.collection.get(target.identity))
    draft.text = "no service"
    monkeypatch.setattr(context, "_project_commands", None)
    assert draft.commit(context, projection=store) == "暂时无法将修改应用到工程，草稿已保留。"
    assert aggregate.snapshot().revision == 0


@pytest.mark.parametrize(
    ("code", "action"), [("UNKNOWN_WRITE_ERROR", "未能应用"), ("PERMISSION_DENIED", "检查文件夹权限")]
)
def test_failed_dialogue_commit_keeps_draft_and_logs_diagnostic(authority, monkeypatch, caplog, code, action):
    context, store, aggregate, _, target, _ = authority
    draft = EntryDraft.capture(context, context.collection.get(target.identity))
    draft.text = "保留这段草稿"
    result = OperationResult.failed(DomainError(ErrorCategory.CONFLICT, code, "private write detail"))
    monkeypatch.setattr(context.project_commands, "replace_entry_states", lambda *_args, **_kwargs: result)

    message = draft.commit(context, projection=store)
    assert action in message and "草稿已保留" in message
    assert "private write detail" not in message and "private write detail" in caplog.text
    assert draft.text == "保留这段草稿" and context.collection.get(target.identity).translation == ""
    assert aggregate.snapshot().revision == 0


@pytest.mark.parametrize("source_mode", ["dialogue", "ordinary", "eet"])
def test_main_table_and_dialogue_editor_share_the_authoritative_projection(authority, source_mode):
    context, store, aggregate, _, target, _ = authority
    if source_mode == "eet":
        context.active_slot.format_id = "xml.eet"
    elif source_mode == "ordinary":
        context.collection = TranslationEntryCollection(replace(e, context="MGEF:FULL") for e in context.collection)
    shell = WorkspaceShell()
    preview = Step2PreviewWidget(context)
    preview.refresh(context.collection)
    shell.addTab(preview, "工作台")
    shell.addTab(QWidget(), "ParaTranz")
    shell.addTab(QWidget(), "开始")
    editor = DialogueEditorController(context, shell, preview, [], projection=store)

    def drain():
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            _APP.processEvents()
            if not editor._workers:
                return
            QTest.qWait(1)
        pytest.fail("index worker did not finish")

    try:
        drain()
        item = preview._table.model().index(2, COL_TRANSLATION)
        assert item.data(Qt.ItemDataRole.UserRole) is context.collection.get(target.identity)
        preview._table.model().setData(item, "主表输入", Qt.ItemDataRole.EditRole)
        assert context.collection.get(target.identity).translation == "主表输入"
        editor.open_entry(target.identity)
        drain()
        assert editor.dialog.isVisible() and editor.dialog.isWindow()
        assert editor.view.context_panel.isEnabled() == (source_mode == "dialogue")
        assert editor.view.translation.toPlainText() == "主表输入"
        editor.view.translation.setPlainText("关联编辑输入")
        editor.apply()
        drain()
        stored = next(e for e in aggregate.snapshot().entries if e.entry_key == target.identity)
        assert stored.translation == "关联编辑输入"
        assert preview._table.model().index(2, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "关联编辑输入"
        assert context.collection.get(target.identity).revision == stored.revision
        editor.dialog.close()
        editor.open_entry(target.identity)
        assert editor.view.translation.toPlainText() == "关联编辑输入"
    finally:
        drain()
        editor.close()
        preview.close()
        shell.close()
        shell.deleteLater()
        _APP.processEvents()


def test_opening_editor_after_stage_change_preserves_filter_for_same_content(authority):
    context, store, _, _, target, _ = authority
    shell = WorkspaceShell()
    preview = Step2PreviewWidget(context)
    preview.refresh(context.collection)
    shell.addTab(preview, "工作台")
    editor = DialogueEditorController(context, shell, preview, [], projection=store)

    try:
        preview.apply_filter_state({"stage": [0]})
        changed_entry = context.collection.get(target.identity)
        preview._on_stage_change(changed_entry, 1, preferred_row=2)
        assert target.identity not in {entry.identity for entry in preview.filtered_entries()}
        assert preview.get_filter_state()["stage"] == [0]

        other = next(entry for entry in context.collection if entry.identity != target.identity)
        editor.open_entry(other.identity)

        assert context.collection.get(target.identity).stage == 1
        assert preview.get_filter_state()["stage"] == [0]
        assert all(entry.stage == 0 for entry in preview.filtered_entries())
    finally:
        editor.close()
        preview.close()
        shell.close()
        shell.deleteLater()
        _APP.processEvents()
