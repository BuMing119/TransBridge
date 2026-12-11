# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Classify sync plan actions that require local review."""

from enum import StrEnum

from .plan_models import TerminologySyncAction


class InboundChangeKind(StrEnum):
    REMOTE_ADD = "remote_add"
    REMOTE_UPDATE = "remote_update"
    REMOTE_DELETE = "remote_delete"
    REMOTE_CONFLICT = "remote_conflict"


class InboundProposedEffect(StrEnum):
    ADD = "add"
    UPDATE = "update"
    SUPPRESS = "suppress"
    CONFLICT = "conflict"


_INBOUND_ACTIONS = {
    TerminologySyncAction.PROPOSE_LOCAL_ADD: (InboundChangeKind.REMOTE_ADD, InboundProposedEffect.ADD),
    TerminologySyncAction.PROPOSE_LOCAL_UPDATE: (InboundChangeKind.REMOTE_UPDATE, InboundProposedEffect.UPDATE),
    TerminologySyncAction.PROPOSE_LOCAL_SUPPRESSION: (
        InboundChangeKind.REMOTE_DELETE,
        InboundProposedEffect.SUPPRESS,
    ),
    TerminologySyncAction.CONFLICT: (InboundChangeKind.REMOTE_CONFLICT, InboundProposedEffect.CONFLICT),
}


def inbound_effect(action: TerminologySyncAction) -> tuple[InboundChangeKind, InboundProposedEffect] | None:
    return _INBOUND_ACTIONS.get(action)
