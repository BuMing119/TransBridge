"""Workbench edits retain draft input when the current project cannot accept changes."""

from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox
import pytest

from tests.ui.fixtures.current_editing import current_project_factory
from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui.context import AppContext, CollectionSlot
from transbridge.ui.dialogue.editing import EntryDraft
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.translation_reset import TranslationResetAction
from transbridge.ui.workbench.translation_stage_action import TranslationStageAction

__all__ = ["current_project_factory"]


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_standalone_display_rejects_all_project_edits_and_retains_drafts(qapp, monkeypatch):
    monkeypatch.setattr("transbridge.ui.context.ParatranzConfig.create_or_load", lambda: SimpleNamespace(token=""))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    entry = TranslationEntry("one", "one", "Original", "Saved", 1, "NPC_:FULL")
    context = AppContext()
    context.add_slot("fixture", CollectionSlot("Fixture", TranslationEntryCollection((entry,))))
    view = Step2PreviewWidget(context)
    view.refresh(context.collection)
    try:
        draft = EntryDraft.capture(context, entry)
        draft.text = "Draft"
        assert draft.commit(context) == "暂时无法将修改应用到工程，草稿已保留。"
        assert draft.text == "Draft"
        assert not TranslationResetAction(context, entry, entries=(entry,), selected_ids=(), parent=view).run()
        assert not TranslationStageAction(context, entry, 5, entries=(entry,), selected_ids=(), parent=view).run()
        monkeypatch.setattr(QInputDialog, "getText", lambda *_args: ("New", True))
        menu = view._build_context_menu(0)
        labels = next(action.menu() for action in menu.actions() if action.text() == "标签")
        next(action for action in labels.actions() if action.text() == "+ 新建标签…").trigger()
        assert view.collect_labels() == ({}, {})
        view._inline_edits.edit_requested(entry, "Inline draft", 0)
        assert view._inline_edits.view.text.toPlainText() == "Inline draft"
        assert (entry.translation, entry.stage) == ("Saved", 1)
        assert context.entry_labels == {} and not context.dirty
        assert len(warnings) == 3
    finally:
        view.close()
        context.close_projection()


@pytest.mark.parametrize("reset", [True, False])
@pytest.mark.parametrize(
    ("failure", "hint"),
    [
        ("VARIANT_CONTEXT_MISMATCH", "确认当前工程"),
        ("PERMISSION_DENIED", "文件夹权限"),
        ("ACTIVE_VARIANT_CHANGE_FAILED", "保留未提交的译文"),
        ("exception", "无法确认修改结果"),
    ],
)
def test_entry_actions_keep_selection_and_draft_without_retry(
    current_project_factory, monkeypatch, caplog, reset, failure, hint
):
    entry = TranslationEntry("one", "one", "Original", "Saved", 1, "NPC_:FULL")
    project = current_project_factory([entry])
    context = project.context
    view = Step2PreviewWidget(context)
    view.refresh(context.collection)
    calls = []
    warnings = []

    def reject(states, *_args, **_kwargs):
        calls.append(states)
        if failure == "exception":
            raise OSError("private detail")
        category = ErrorCategory.INTERNAL if failure == "ACTIVE_VARIANT_CHANGE_FAILED" else ErrorCategory.PERMISSION
        return OperationResult.failed(DomainError(category, failure, "private detail"))

    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    monkeypatch.setattr(project.commands, "replace_entry_states", reject)
    monkeypatch.setattr(context, "update_projected_entry", lambda *_a, **_kw: OperationResult.from_exception(OSError()))
    try:
        view._inline_edits.edit_requested(entry, "Inline draft", 0)
        view._table.selectAll()
        generation = view._table.render_session.generation
        selection = view._table.selectionModel().selectedIndexes()
        assert selection
        if reset:
            action = TranslationResetAction(context, entry, entries=(entry,), selected_ids=(), parent=view)
        else:
            action = TranslationStageAction(context, entry, 5, entries=(entry,), selected_ids=(), parent=view)
        assert not action.run()
        assert len(calls) == len(warnings) == 1
        assert hint in warnings[0] and "刷新" not in warnings[0]
        assert failure not in warnings[0] and "private detail" not in warnings[0] and "private detail" in caplog.text
        assert (entry.translation, entry.stage) == ("Saved", 1)
        assert view._table.render_session.generation == generation
        assert view._table.selectionModel().selectedIndexes() == selection
        assert view._inline_edits.view.text.toPlainText() == "Inline draft"
        assert view._inline_edits.view.copy_button.isEnabled()
    finally:
        view.close()
