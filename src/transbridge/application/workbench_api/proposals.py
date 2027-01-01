# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Build external review items strictly from the rows disclosed for editing."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from transbridge.application.io.identity import EntryKey
from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.workbench_edits import EntryEdit, stage_edit, translation_edit
from transbridge.sdk.protocol import WorkbenchError, validate_changes


@dataclass(frozen=True, slots=True)
class Proposal:
    ref: str
    edit: EntryEdit
    reason: str = ""

    @property
    def key(self) -> EntryKey:
        return self.before.entry_key

    @property
    def before(self) -> EntrySnapshot:
        return self.edit.before

    @property
    def after(self) -> EntrySnapshot:
        return self.edit.after


@dataclass(frozen=True, slots=True)
class ReviewItem:
    proposal: Proposal
    current: EntrySnapshot | None
    conflict: str = ""


def build_proposals(before: Mapping[str, EntrySnapshot], changes: Sequence[dict]) -> tuple[Proposal, ...]:
    """Resolve the whole batch before discarding no-ops, including duplicate aliases."""
    validate_changes(list(changes))
    proposals = []
    seen = set()
    for change in changes:
        ref = change["ref"]
        row = before.get(ref)
        if row is None:
            raise WorkbenchError("SCOPE_DENIED", "请在获准送审的选区内先读取所有目标。")
        if row.entry_key in seen:
            raise WorkbenchError("DUPLICATE_TARGET", "同一词条只能提交一条修改建议。")
        seen.add(row.entry_key)
        try:
            edit = (
                translation_edit(row, change["translation"], change.get("stage"))
                if "translation" in change
                else stage_edit(row, change["stage"])
            )
        except ValueError as exc:
            raise WorkbenchError("INVALID_STAGE", "建议中的译文阶段无效。") from exc
        if edit.changed:
            proposals.append(Proposal(ref, edit, change.get("reason", "")))
    return tuple(proposals)


def review_proposals(
    proposals: Sequence[Proposal],
    current: Mapping[EntryKey, EntrySnapshot],
    *,
    editing: Collection[EntryKey] = (),
    conflicts: Collection[EntryKey] = (),
) -> tuple[ReviewItem, ...]:
    """Never rebase a proposed edit onto a later manual change."""
    items = []
    for proposal in proposals:
        row = current.get(proposal.key)
        if proposal.key in editing:
            conflict = "词条正在编辑或有待恢复的草稿"
        elif row is None:
            conflict = "词条已移除或无法读取"
        elif row != proposal.before:
            conflict = "读取后词条已变化"
        elif proposal.key in conflicts:
            conflict = "工作台与工程记录不一致"
        else:
            conflict = ""
        items.append(ReviewItem(proposal, row, conflict))
    return tuple(items)
