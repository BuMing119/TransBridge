# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Preview inbound term decisions and apply the accepted mutation to a draft decision set."""

from __future__ import annotations

from dataclasses import replace

from transbridge.application.terminology.drafts import (
    DraftLineState,
)
from transbridge.application.terminology.identity import normalize_original, term_id
from transbridge.application.terminology.models import (
    DecisionStatus,
    ManualActionType,
    ScopeKind,
    TermDecision,
    TermScope,
)

from .draft_import_models import (
    DraftImportChoice,
    DraftImportEffect,
    DraftImportMutation,
)
from .inbound import (
    InboundChangeKind,
    InboundReviewDecision,
    InboundReviewStatus,
    InboundTerminologyChange,
)
from .mapping import local_content


def preview_choice(
    change: InboundTerminologyChange,
    choice: DraftImportChoice,
    decisions: tuple[TermDecision, ...],
    line: DraftLineState,
) -> tuple[tuple[TermDecision, ...], DraftImportMutation]:
    current_by_id = {item.term_id: item for item in decisions}
    before = current_by_id.get(change.local_term_id) if change.local_term_id else None
    if choice.decision is InboundReviewDecision.REJECT:
        return decisions, DraftImportMutation(
            change.item_id,
            DraftImportEffect.REJECT,
            InboundReviewStatus.REJECTED,
            before,
            before,
            None,
        )
    if choice.decision is InboundReviewDecision.ACCEPT and change.kind is InboundChangeKind.REMOTE_CONFLICT:
        return decisions, _conflict(change, before, "remote conflict requires edit or rejection")
    summary = choice.edited if choice.decision is InboundReviewDecision.EDIT else change.remote
    review_status = (
        InboundReviewStatus.EDITED if choice.decision is InboundReviewDecision.EDIT else InboundReviewStatus.ACCEPTED
    )
    if change.kind is InboundChangeKind.REMOTE_DELETE and choice.decision is InboundReviewDecision.ACCEPT:
        if before is None:
            return decisions, _conflict(change, before, "local term for remote deletion no longer exists")
        if not _matches_planned_local(before, change):
            return decisions, _conflict(change, before, "local term changed after remote deletion was planned")
        if before.suppressed:
            return decisions, DraftImportMutation(
                change.item_id,
                DraftImportEffect.NO_CHANGE,
                review_status,
                before,
                before,
                None,
            )
        after = replace(before, suppressed=True, status=DecisionStatus.MANUAL_CONFIRMED)
        return _upsert(decisions, after), DraftImportMutation(
            change.item_id,
            DraftImportEffect.SUPPRESS,
            review_status,
            before,
            after,
            ManualActionType.SUPPRESS,
        )
    if summary is None:
        return decisions, _conflict(change, before, "inbound item has no committable terminology content")
    if summary.case_sensitive or summary.part_of_speech:
        return decisions, _conflict(change, before, "remote attributes are not representable in local decisions")
    if (
        before is not None
        and choice.decision is InboundReviewDecision.ACCEPT
        and not _matches_planned_local(before, change)
    ):
        return decisions, _conflict(change, before, "local term changed after inbound update was planned")
    scope = _scope(summary.scope)
    identity = term_id(
        project_id=line.project_id,
        variant_id=line.variant_id,
        scope=scope,
        original=summary.original,
    )
    duplicate = next(
        (
            item
            for item in decisions
            if item.normalized_original == summary.normalized_original
            and item.term_id not in {identity, None if before is None else before.term_id}
        ),
        None,
    )
    if duplicate is not None:
        return decisions, _conflict(change, before, "normalized original conflicts with an existing draft term")
    status = (
        DecisionStatus.REVIEW_REQUIRED
        if before is None and choice.decision is InboundReviewDecision.ACCEPT
        else DecisionStatus.MANUAL_CONFIRMED
    )
    after = TermDecision(
        term_id=identity,
        project_id=line.project_id,
        variant_id=line.variant_id,
        original=summary.original,
        normalized_original=normalize_original(summary.original),
        translation=summary.translation,
        scope=scope,
        status=status,
        suppressed=summary.suppressed,
        variants=summary.variants,
        notes=summary.note,
        replacement_of=(before.term_id if before is not None and before.term_id != identity else None),
    )
    if before is None:
        effect, action_type = DraftImportEffect.ADD, ManualActionType.ADD
        updated = _insert(decisions, after)
    elif before.term_id != after.term_id:
        effect, action_type = DraftImportEffect.UPDATE, ManualActionType.REPLACE_ORIGINAL
        updated = _insert(_upsert(decisions, replace(before, suppressed=True)), after)
    else:
        effect = DraftImportEffect.UPDATE
        action_type = (
            ManualActionType.CHANGE_TRANSLATION
            if before.translation != after.translation
            else ManualActionType.CHANGE_ATTRIBUTES
        )
        updated = _upsert(decisions, after)
    return updated, DraftImportMutation(
        change.item_id,
        effect,
        review_status,
        before,
        after,
        action_type,
    )


def _matches_planned_local(current: TermDecision, change: InboundTerminologyChange) -> bool:
    return change.local is not None and local_content(current).digest == change.local.digest


def _scope(value: str) -> TermScope:
    if value == ScopeKind.PROJECT.value:
        return TermScope.project()
    prefix = f"{ScopeKind.PLUGIN.value}:"
    if value.startswith(prefix) and value[len(prefix) :].strip():
        return TermScope.plugin(value[len(prefix) :])
    raise ValueError(f"unsupported inbound terminology scope: {value}")


def _conflict(
    change: InboundTerminologyChange,
    before: TermDecision | None,
    diagnostic: str,
) -> DraftImportMutation:
    return DraftImportMutation(
        change.item_id,
        DraftImportEffect.CONFLICT,
        InboundReviewStatus.CONFLICT,
        before,
        before,
        None,
        diagnostic,
    )


def _insert(decisions: tuple[TermDecision, ...], added: TermDecision) -> tuple[TermDecision, ...]:
    if any(item.term_id == added.term_id for item in decisions):
        raise ValueError("draft already contains the inbound term identity")
    return tuple(sorted((*decisions, added), key=lambda item: item.term_id))


def _upsert(decisions: tuple[TermDecision, ...], updated: TermDecision) -> tuple[TermDecision, ...]:
    return tuple(
        sorted(
            (updated if item.term_id == updated.term_id else item for item in decisions), key=lambda item: item.term_id
        )
    )


def apply_draft_mutation(
    decisions: tuple[TermDecision, ...],
    mutation: DraftImportMutation,
) -> tuple[TermDecision, ...]:
    if mutation.after is None:
        return decisions
    if mutation.before is None:
        return _insert(decisions, mutation.after)
    if mutation.before.term_id == mutation.after.term_id:
        return _upsert(decisions, mutation.after)
    return _insert(_upsert(decisions, replace(mutation.before, suppressed=True)), mutation.after)
