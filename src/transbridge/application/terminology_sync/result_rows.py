# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable, Qt-free synchronization display indexes with bounded row formatting."""

from collections import Counter
from dataclasses import dataclass
from types import MappingProxyType

from .display_text import (
    ACTION_LABELS,
    EFFECT_LABELS,
    STATUS_LABELS,
    content_text,
    import_diagnostic,
    label,
    outcome_reason,
)


@dataclass(frozen=True, slots=True)
class SyncDetailRow:
    item_id: str
    cells: tuple[str, ...]


class OutcomeProjection:
    def __init__(self, result, items=()):
        self.source, self.items = result, items
        self.total = len(result.outcomes)
        self._names = MappingProxyType({
            item.item_id: content.original for item in items if (content := item.local or item.remote) is not None
        })
        counts = Counter(str(item.status) for item in result.outcomes)
        self.counts = MappingProxyType(dict(counts))
        self.detail = "、".join(f"{label(name, STATUS_LABELS)} {count} 项" for name, count in counts.items())
        self.partial = bool(set(counts) & {"failed", "unknown", "cancelled"})

    def page(self, offset, limit):
        return tuple(self._row(item) for item in self.source.outcomes[offset : offset + limit])

    def _row(self, item):
        name = self._names.get(item.item_id, "未提供术语名称")
        if item.remote_id is not None:
            name += f" · 远端编号 {item.remote_id}"
        return SyncDetailRow(
            item.item_id,
            (
                name,
                label(item.action, ACTION_LABELS),
                label(item.status, STATUS_LABELS),
                outcome_reason(item),
            ),
        )


def proposal_row(item):
    return SyncDetailRow(
        item.item_id,
        (
            label(item.effect, EFFECT_LABELS),
            content_text(item.before),
            content_text(item.after),
            import_diagnostic(item.diagnostic) or "可以提交到草稿；发布后生效",
        ),
    )


def proposal_rows(proposal):
    """Compatibility helper for consumers explicitly requesting all rows."""
    return tuple(proposal_row(item) for item in getattr(proposal, "mutations", ()))


def outcome_rows(result, items=()):
    projection = OutcomeProjection(result, items)
    return projection.page(0, projection.total)
