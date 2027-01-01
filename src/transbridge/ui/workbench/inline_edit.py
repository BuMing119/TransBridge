# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Inline translation commits and recoverable drafts, independent of table rendering."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from transbridge.application.io.identity import EntryKey
from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.workbench_edits import translation_edit
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.persistence.v2 import ProjectId, VariantId, VariantRef
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import style_readonly_field
from transbridge.ui.project_feedback import project_failure
from transbridge.ui.projection_types import active_source_name


def _scope(context) -> tuple:
    return context.active_version_identity, context.active_key


@dataclass
class _FailedEdit:
    scope: tuple
    before: EntrySnapshot
    text: str
    label: str
    error: str = ""

    @property
    def key(self) -> tuple:
        return self.scope, self.before.entry_key


class InlineEditRecoveryView(QFrame):
    """Retain failed inputs visibly until applied or explicitly discarded."""

    def __init__(self, parent, *, retry, discard):
        super().__init__(parent)
        self.setAccessibleName("未提交的译文草稿")
        ComponentStyle.apply_static(self, ComponentKind.NOTIFICATION)
        ComponentStyle.apply_state(self, SemanticState.WARNING)
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        header.addWidget(QLabel("未提交的译文草稿", self))
        self.drafts = ElidedComboBox(self)
        ComponentStyle.apply_static(self.drafts, ComponentKind.INPUT)
        self.drafts.setAccessibleName("选择需要恢复的译文草稿")
        self.drafts.setMinimumContentsLength(12)
        self.drafts.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        header.addWidget(self.drafts, 1)
        layout.addLayout(header)
        self.retry_button = QPushButton("重试提交", self)
        self.retry_button.clicked.connect(retry)
        self.copy_button = QPushButton("复制草稿", self)
        self.copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        self.discard_button = QPushButton("放弃此草稿", self)
        self.discard_button.clicked.connect(discard)
        self.message = QLabel(self)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.message)
        comparison = QHBoxLayout()
        self.committed = QPlainTextEdit(self)
        self.text = QPlainTextEdit(self)
        self.committed_label = QLabel("当前已提交的译文", self)
        for field, label in ((self.committed, self.committed_label), (self.text, QLabel("未提交的草稿", self))):
            column = QVBoxLayout()
            label.setBuddy(field)
            column.addWidget(label)
            style_readonly_field(field)
            field.setAccessibleName(label.text())
            field.setMaximumHeight(90)
            column.addWidget(field)
            comparison.addLayout(column, 1)
        self.text.setAccessibleName("提交失败时保留的完整译文")
        layout.addLayout(comparison)
        actions = QHBoxLayout()
        for button in (self.retry_button, self.copy_button, self.discard_button):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            actions.addWidget(button)
        ComponentStyle.apply_state(self.retry_button, SemanticState.PRIMARY)
        ComponentStyle.apply_state(self.discard_button, SemanticState.ERROR)
        actions.addStretch()
        layout.addLayout(actions)
        self.hide()


class InlineEditController(QObject):
    """Own the commit boundary without retaining view indices or mutable editor widgets."""

    def __init__(self, context, table, *, parent):
        super().__init__(parent)
        self.context = context
        self.table = table
        self._failed: dict[tuple, _FailedEdit] = {}
        self.view = InlineEditRecoveryView(parent, retry=self.retry, discard=self.discard)
        self.view.drafts.currentIndexChanged.connect(self._show_selected)
        context.collection_changed.connect(self._show_selected)
        context.variant_changed.connect(self._show_selected)
        context.project_changed.connect(self._show_selected)
        context.project_editability_changed.connect(self._show_selected)

    def editing_keys(self) -> frozenset[EntryKey]:
        """Report occupied rows without touching editor text, IME state or focus."""
        active = _scope(self.context)
        keys = {key for scope, key in self._failed if scope == active}
        if self.table.state() == QAbstractItemView.State.EditingState:
            entry = self.table.entry_at_row(self.table.currentIndex().row())
            if entry is not None:
                keys.add(entry.identity)
        return frozenset(keys)

    def edit_requested(self, entry: TranslationEntry, text: str, row: int) -> None:
        if self.table.terminology_profile_active:
            return
        if not isinstance(entry, TranslationEntry) or not entry.id:
            return
        # Capture before committing: projection notifications can replace the model session.
        slot = self.context.active_slot
        source = slot.reference_path if slot and slot.reference_path else active_source_name(self.context)
        scope_label = " · ".join(
            filter(None, (self.context.project_name, self.context.active_variant, source, entry.key))
        )
        draft = _FailedEdit(
            _scope(self.context),
            entry.snapshot(),
            text,
            scope_label,
        )
        self._commit(draft, row)

    def _commit(self, draft: _FailedEdit, row: int = -1) -> None:
        if reason := self._retry_reason(draft, self._current_entry(draft)):
            self._retain(draft, reason)
            return
        edit = translation_edit(draft.before, draft.text)
        try:
            project_id, variant_id = draft.scope[0]
            result = self.context.update_projected_entry(
                edit.before.entry_key,
                translation=edit.translation,
                stage=edit.stage,
                expected_project_revision=self.context.project_revision,
                expected_variant_revision=self.context.variant_revision,
                expected_variant_ref=VariantRef(VariantId(variant_id), ProjectId(project_id)),
            )
            if not result.is_success:
                self._retain(draft, project_failure(result, "未能提交译文，请核对后重试。"))
                return
        except Exception:
            logging.getLogger(__name__).exception("Inline translation commit failed")
            self._retain(draft, "未能提交译文，请核对后重试。")
            return
        # A paged model pins the active editor's row during synchronous publication.
        # Release it to the new projection, never to the entry captured before commit.
        current = self._current_entry(draft)
        if current is not None and (row < 0 or self.table.entry_at_row(row) is not current):
            self.table.update_rendered_entry(current, preferred_row=row)
        self._failed.pop(draft.key, None)
        self._refresh_feedback()

    def _retain(self, draft: _FailedEdit, error: str) -> None:
        draft.error = error
        self._failed[draft.key] = draft
        self._refresh_feedback(selected=draft.key)

    def _selected(self) -> _FailedEdit | None:
        return self._failed.get(self.view.drafts.currentData())

    def _current_entry(self, draft: _FailedEdit) -> TranslationEntry | None:
        if self.context.project_opening or self.context.project_view_failed or _scope(self.context) != draft.scope:
            return None
        if self.context.collection is None:
            return None
        try:
            return self.context.collection.get(draft.before.entry_key)
        except Exception:
            logging.getLogger(__name__).exception("Cannot verify entry for inline draft")
            return None

    def _retry_reason(self, draft: _FailedEdit, current: TranslationEntry | None) -> str | None:
        if self.context.project_opening:
            return "正在加载工程，完成后可重试。"
        if self.context.project_view_failed:
            return "无法显示当前工程，请先复制草稿，再重新打开工程。"
        if not draft.scope[0] or _scope(self.context) != draft.scope:
            return "工程、版本或翻译内容已切换；请返回原内容再重试，或复制草稿。"
        if self.table.terminology_profile_active:
            return "请先切回当前翻译版本的译名方案，再重试提交草稿。"
        if current is None:
            return "无法核对原词条，请复制草稿，重新打开词条核对。"
        if current.snapshot() != draft.before:
            return "词条已变化或移除，不能覆盖新内容。请复制草稿，重新打开词条核对。"
        return None

    def retry(self) -> None:
        draft = self._selected()
        if draft is None:
            return
        current = self._current_entry(draft)
        reason = self._retry_reason(draft, current)
        if reason:
            self._show_selected()
            return
        self._commit(draft)

    def discard(self) -> None:
        draft = self._selected()
        if draft is not None:
            self._failed.pop(draft.key)
            self._refresh_feedback()

    def confirm_close(self) -> bool:
        """Require an explicit decision before destroying in-memory failed inputs."""
        drafts = tuple(self._failed.values())
        if not drafts:
            return True
        answer = QMessageBox.question(
            self.table.window(),
            "译文草稿尚未提交",
            f"仍有 {len(drafts)} 条译文草稿提交失败，保存工程不会保存这些草稿。\n"
            "取消关闭后可重试提交或复制草稿；选择放弃将丢失这些未提交的译文。",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Discard:
            return False
        # A modal dialog runs an event loop. A newer draft must never inherit
        # the discard permission granted for the inputs shown before it opened.
        for draft in drafts:
            if self._failed.get(draft.key) is draft:
                self._failed.pop(draft.key)
        self._refresh_feedback()
        return not self._failed

    def _refresh_feedback(self, *, selected=None) -> None:
        restore_row = selected is not None
        selected = self.view.drafts.currentData() if selected is None else selected
        self.view.drafts.blockSignals(True)
        self.view.drafts.clear()
        for draft in self._failed.values():
            label = f"{draft.label} · {draft.before.original}"
            self.view.drafts.addItem(" ".join(label.splitlines()), draft.key)
            self.view.drafts.setItemData(self.view.drafts.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        index = self.view.drafts.findData(selected)
        self.view.drafts.setCurrentIndex(max(0, index))
        self.view.drafts.blockSignals(False)
        self._show_selected(restore_row=restore_row)

    def _show_selected(self, *_args, restore_row=False) -> None:
        draft = self._selected()
        self.view.setVisible(draft is not None)
        if draft is None:
            return
        current = self._current_entry(draft)
        reason = self._retry_reason(draft, current)
        if restore_row and current is not None:
            self.table.update_rendered_entry(current)
        self.view.drafts.setToolTip(self.view.drafts.currentData(Qt.ItemDataRole.ToolTipRole))
        committed_label = "当前已提交的译文" if current is not None else "编辑时的译文"
        self.view.committed_label.setText(committed_label)
        self.view.committed.setAccessibleName(committed_label)
        self.view.committed.setPlainText(current.translation if current is not None else draft.before.translation)
        self.view.message.setText(f"{reason or draft.error}\n保存工程不会保存这条草稿。")
        self.view.text.setPlainText(draft.text)
        self.view.retry_button.setEnabled(reason is None)
        self.view.retry_button.setToolTip(reason or "重新提交这条保留的译文")
