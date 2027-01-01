from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication
import pytest

from tests.entry_mutations import update_entry
from tests.ui.fixtures.current_editing import CurrentEditingProject
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.translation_table_columns import COL_TRANSLATION

_APP = QApplication.instance() or QApplication([])


@pytest.fixture
def editing(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    entries = [TranslationEntry("1", "key", "Original", "Old", 1, "NPC_:FULL")]
    project = CurrentEditingProject(entries, key="demo", esp_path="Demo.esp")
    context = project.context
    widget = Step2PreviewWidget(context)
    widget.refresh(context.collection)
    widget._editing_project = project
    response = SimpleNamespace(is_success=False, diagnostics=[SimpleNamespace(message="sqlite3: read-only file")])
    update = context.update_projected_entry
    monkeypatch.setattr(
        context,
        "update_projected_entry",
        lambda *args, **kwargs: update(*args, **kwargs) if response.is_success else response,
    )
    yield widget, context, entries[0], response
    widget.close()
    project.close()


def test_failed_edit_retains_complete_input_then_retries(editing, caplog):
    widget, context, entry, response = editing
    text = "  " + "完整译文" * 40 + "\n第二行  "
    widget._table.model().setData(widget._table.model().index(0, COL_TRANSLATION), text, Qt.ItemDataRole.EditRole)
    view = widget._inline_edits.view
    assert entry.translation == "Old"
    assert widget._table.model().index(0, COL_TRANSLATION).data(Qt.ItemDataRole.DisplayRole) == "Old"
    assert not view.isHidden()
    assert "未能提交译文，请核对后重试。" in view.message.text()
    assert "sqlite3: read-only file" not in view.message.text()
    assert "sqlite3: read-only file" in caplog.text and "AttributeError" not in caplog.text
    assert view.text.toPlainText() == text
    assert view.committed.isReadOnly() and view.text.isReadOnly()
    assert view.committed.toPlainText() == "Old"
    assert view.retry_button.property("tbSemanticState") == "primary"
    assert view.discard_button.property("tbSemanticState") == "error"
    view.copy_button.click()
    assert QApplication.clipboard().text() == text
    response.is_success = True
    view.retry_button.click()
    current = context.collection.get(entry.identity)
    assert current.translation == text.strip()
    assert entry.translation == "Old" and current.revision == entry.revision.next()
    assert current is widget._table.entry_at_row(0)
    assert widget._editing_project.aggregate.snapshot().entries[0].translation == current.translation
    assert view.isHidden()


def test_changed_entry_blocks_retry_without_losing_draft(editing):
    widget, context, entry, response = editing
    widget._table.model().setData(widget._table.model().index(0, COL_TRANSLATION), "Draft", Qt.ItemDataRole.EditRole)
    entry = update_entry(context.collection, entry, translation="New committed value")
    response.is_success = True
    widget._inline_edits.retry()
    assert entry.translation == "New committed value"
    view = widget._inline_edits.view
    assert "词条已变化" in view.message.text()
    assert view.committed.toPlainText() == "New committed value"
    assert not view.retry_button.isEnabled()
    assert view.text.toPlainText() == "Draft"


def test_collection_switch_blocks_old_draft_and_explicit_discard_clears_it(editing):
    widget, context, entry, response = editing
    widget._table.model().setData(widget._table.model().index(0, COL_TRANSLATION), "Draft", Qt.ItemDataRole.EditRole)
    other = TranslationEntry("1", "key", "Other", "Other translation", 1, "NPC_:FULL")
    context.add_slot(
        "other",
        context_module.CollectionSlot(
            label="Other", collection=TranslationEntryCollection([other]), esp_path="Other.esp"
        ),
    )
    response.is_success = True
    widget._inline_edits.retry()
    assert entry.translation == "Old"
    assert other.translation == "Other translation"
    view = widget._inline_edits.view
    assert "已切换" in view.message.text()
    assert view.committed.toPlainText() == "Old"
    assert view.committed_label.text() == "编辑时的译文"
    assert view.text.toPlainText() == "Draft"
    view.discard_button.click()
    assert view.isHidden()


def test_commit_exception_keeps_input_and_diagnostic(editing, monkeypatch, caplog):
    widget, context, entry, _response = editing

    def fail(*_args, **_kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr(context, "update_projected_entry", fail)
    widget._table.model().setData(widget._table.model().index(0, COL_TRANSLATION), "Draft", Qt.ItemDataRole.EditRole)
    assert entry.translation == "Old"
    assert widget._inline_edits.view.text.toPlainText() == "Draft"
    assert "disk unavailable" not in widget._inline_edits.view.message.text()
    assert "Inline translation commit failed" in caplog.text and "disk unavailable" in caplog.text


def test_unreadable_entry_still_keeps_a_copyable_draft(editing, monkeypatch, caplog):
    widget, context, entry, _response = editing

    def fail(*_args):
        raise OSError("page read failed")

    with monkeypatch.context() as patch:
        patch.setattr(type(context.collection), "get", fail)
        widget._inline_edits.edit_requested(entry, "Draft", 0)
        view = widget._inline_edits.view
        assert view.text.toPlainText() == "Draft" and entry.translation == "Old"
        assert not view.retry_button.isEnabled() and view.copy_button.isEnabled()
        assert "无法核对" in view.message.text() and "page read failed" not in view.message.text()
        assert "page read failed" in caplog.text
    context.project_changed.emit()
    assert view.retry_button.isEnabled()


def test_failed_edit_cannot_retry_during_recovery_and_stays_copyable(editing):
    widget, context, entry, response = editing
    widget._inline_edits.edit_requested(entry, "Draft", 0)
    response.is_success = True
    view = widget._inline_edits.view
    token = context.begin_project_open()
    try:
        assert not view.retry_button.isEnabled() and view.copy_button.isEnabled()
        widget._inline_edits.retry()
        assert view.text.toPlainText() == "Draft" and entry.translation == "Old"
        context.project_view_failed = True
    finally:
        context.finish_project_open(token)
    assert not view.retry_button.isEnabled()
    context.project_view_failed = False
    assert view.retry_button.isEnabled()
    view.retry_button.click()
    assert context.collection.get(entry.identity).translation == "Draft"


def test_multiple_original_qualified_entries_keep_independent_drafts(editing):
    widget, context, _entry, response = editing
    entries = [
        TranslationEntry(
            "1",
            "key",
            original,
            "Old",
            1,
            "NPC_:FULL",
            entry_key=EntryKey(SourceNamespace.legacy(), "key", original),
        )
        for original in ("前缀" * 100 + "First", "前缀" * 100 + "Second")
    ]
    widget._editing_project.install(entries)
    widget._table.model().setData(
        widget._table.model().index(0, COL_TRANSLATION), "Draft first", Qt.ItemDataRole.EditRole
    )
    widget._table.model().setData(
        widget._table.model().index(1, COL_TRANSLATION), "Draft second", Qt.ItemDataRole.EditRole
    )
    view = widget._inline_edits.view
    assert view.drafts.count() == 2
    assert view.drafts.itemData(0, Qt.ItemDataRole.ToolTipRole).endswith(entries[0].original)
    assert view.drafts.itemData(1, Qt.ItemDataRole.ToolTipRole).endswith(entries[1].original)
    view.drafts.setCurrentIndex(0)
    assert view.text.toPlainText() == "Draft first"
    response.is_success = True
    view.retry_button.click()
    assert context.collection.get(entries[0].identity).translation == "Draft first"
    assert context.collection.get(entries[1].identity).translation == "Old"
    assert view.drafts.count() == 1
    assert view.text.toPlainText() == "Draft second"


@pytest.mark.parametrize("target", [("other-project", "v1"), ("project", "v2")])
def test_project_and_variant_switch_require_returning_to_original_scope(editing, monkeypatch, target):
    widget, context, entry, response = editing
    active = [("project", "variant")]
    monkeypatch.setattr(type(context), "active_version_identity", property(lambda _: active[0]))
    widget._table.model().setData(widget._table.model().index(0, COL_TRANSLATION), "Draft", Qt.ItemDataRole.EditRole)
    active[0] = target
    context.project_changed.emit()
    response.is_success = True
    widget._inline_edits.retry()
    assert entry.translation == "Old"
    assert not widget._inline_edits.view.retry_button.isEnabled()
    active[0] = ("project", "variant")
    context.project_changed.emit()
    assert widget._inline_edits.view.retry_button.isEnabled()
    widget._inline_edits.view.retry_button.click()
    assert context.collection.get(entry.identity).translation == "Draft"
