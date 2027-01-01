# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Captured drafts and revision-checked commits through existing mutation ports."""

from __future__ import annotations

from dataclasses import dataclass

from transbridge.application.io.mutation import EntrySnapshot
from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_QUESTIONABLE,
    STAGE_REVIEWED,
    STAGE_TRANSLATED,
    STAGE_UNTRANSLATED,
    TranslationEntry,
)
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
from transbridge.ui.project_feedback import project_failure


def default_confirm_stage(stage: int) -> int:
    """Resolve the next workflow stage for a one-click confirmation."""
    if stage in (STAGE_UNTRANSLATED, STAGE_QUESTIONABLE):
        return STAGE_TRANSLATED
    if stage in (STAGE_TRANSLATED, STAGE_CHECKED):
        return STAGE_REVIEWED
    return stage


def content_scope(context) -> tuple:
    return context.active_version_identity, context.active_key


@dataclass
class EntryDraft:
    scope: tuple
    before: EntrySnapshot
    text: str

    @classmethod
    def capture(cls, context, entry: TranslationEntry) -> EntryDraft:
        return cls(content_scope(context), entry.snapshot(), entry.translation)

    @property
    def changed(self) -> bool:
        return self.text != self.before.translation

    def commit(self, context, *, projection=None, target_stage: int | None = None) -> str | None:
        """Return an actionable failure, retaining this draft on every failed commit."""
        return commit_drafts(context, (self,), projection=projection, target_stage=target_stage)


def commit_drafts(context, drafts, *, projection=None, target_stage: int | None = None) -> str | None:
    """Commit captured entries together, validating every snapshot before any mutation."""
    if getattr(context, "project_opening", False):
        return "工程仍在加载，草稿已保留。请等待工作台恢复后再应用。"
    if getattr(context, "project_view_failed", False):
        return "工作台尚未恢复，草稿已保留。请重新打开工程后再应用。"
    drafts = tuple(drafts)
    if not drafts:
        return None
    collection = context.collection
    for draft in drafts:
        if content_scope(context) != draft.scope:
            return "工程、版本或翻译内容已切换。请返回原内容再应用此草稿。"
        current = None if collection is None else collection.get(draft.before.entry_key)
        if current is None or current.snapshot() != draft.before:
            return "此词条已被其他操作修改或移除。草稿已保留；请复制草稿并重新载入词条后核对。"
    if target_stage is None:
        dirty = tuple(draft for draft in drafts if draft.changed)
    else:
        dirty = tuple(draft for draft in drafts if draft.changed or target_stage != draft.before.stage)
    if not dirty:
        return None
    states_to_write = {
        draft.before.entry_key: (
            draft.text,
            (
                target_stage
                if target_stage is not None
                else (
                    STAGE_TRANSLATED
                    if draft.text.strip() and draft.before.stage == STAGE_UNTRANSLATED
                    else draft.before.stage
                )
            ),
        )
        for draft in dirty
    }
    version = context.active_version_identity
    if context.project_commands is None or context.runtime_context is None or version is None or projection is None:
        return "暂时无法将修改应用到工程，草稿已保留。"
    snapshot = projection.snapshot()
    if snapshot is None:
        return "无法核对当前工程的译文，草稿已保留。请重新打开工程后再试。"
    authoritative = context.entry_projection((draft.before.entry_key for draft in drafts), snapshot=snapshot)
    if any(not authoritative.matches(draft.before, collection.get(draft.before.entry_key)) for draft in drafts):
        return "工程中的词条已变化，草稿未覆盖新内容。请重新载入词条后核对。"
    result = context.project_commands.replace_entry_states(
        states_to_write,
        context.runtime_context,
        expected_project_revision=context.project_revision,
        expected_variant_revision=context.variant_revision,
        expected_variant_ref=VariantRef(VariantId(version[1]), ProjectId(version[0])),
    )
    if not result.is_success:
        reason = project_failure(result, "未能应用本次修改。")
        return f"{reason}草稿已保留。"
    return None
