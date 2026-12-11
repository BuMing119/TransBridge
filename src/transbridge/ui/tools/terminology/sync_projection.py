# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Desktop paging for synchronization plans and inbound review."""

from types import MappingProxyType

from transbridge.application.terminology_sync.result_rows import (
    OutcomeProjection as OutcomeProjection,
    SyncDetailRow as SyncDetailRow,
    outcome_rows as outcome_rows,
    proposal_row as _proposal_row,
    proposal_rows as proposal_rows,
)

from .sync_copy import ACTION_LABELS, EFFECT_LABELS, REASON_LABELS, import_diagnostic, label, plan_comparison


class ProposalProjection:
    def __init__(self, proposal):
        self.source = proposal
        self.total = len(getattr(proposal, "mutations", ()))
        selection = getattr(proposal, "selection", None)
        self.choices = MappingProxyType({item.item_id: item for item in getattr(selection, "choices", ())})
        self.committable = proposal.committable
        self.first_blocked = next(
            (item.item_id for item in getattr(proposal, "mutations", ()) if str(item.effect) == "conflict"), None
        )
        self.diagnostics = "\n".join(
            import_diagnostic(item.split(":", 1)[-1]) for item in getattr(proposal, "diagnostics", ())
        )
        self.counts = "、".join(
            f"{label(name, EFFECT_LABELS)} {count} 项" for name, count in getattr(proposal, "counts", ())
        )

    def page(self, offset, limit):
        return tuple(_proposal_row(item) for item in getattr(self.source, "mutations", ())[offset : offset + limit])


def plan_rows(items):
    return tuple(
        SyncDetailRow(
            item.item_id, (label(item.action, ACTION_LABELS), *plan_comparison(item), label(item.reason, REASON_LABELS))
        )
        for item in items
    )
