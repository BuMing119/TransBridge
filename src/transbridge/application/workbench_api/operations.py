# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Durable outcomes for an external edit or its inverse."""

from __future__ import annotations

from dataclasses import dataclass, replace

from transbridge.application.io.mutation import EntrySnapshot
from transbridge.sdk.protocol import WorkbenchError

from .proposals import Proposal

_RECEIPTS = {"staged", "save_failed", "saved", "superseded"}
_TRANSITIONS = {
    "committing": {"cancelled", "rejected", "unknown", *_RECEIPTS},
    "staged": {"unknown", *_RECEIPTS},
    "save_failed": {"unknown", *_RECEIPTS},
    "unknown": _RECEIPTS,
}


@dataclass(frozen=True, slots=True)
class OperationRecord:
    grant_id: str
    operation_id: str
    project_id: str
    variant_id: str
    source: str
    project_operation_id: str
    status: str
    proposals: tuple[Proposal, ...]
    created_at: float
    undo_of: str = ""
    approved: tuple[Proposal, ...] = ()
    after: tuple[EntrySnapshot, ...] = ()
    conflicts: tuple[str, ...] = ()
    revision: int = 0

    def public(self) -> dict:
        """Only report the outcome of this grant's request, never its local evidence."""
        count = len(self.approved) if self.status in _RECEIPTS else 0
        return {
            "id": self.operation_id,
            "status": self.status,
            "count": None if self.status == "unknown" else count,
            "proposed_count": len(self.proposals),
            "conflict_count": len(self.conflicts),
        }

    def advance(
        self,
        status: str,
        *,
        after: tuple[EntrySnapshot, ...] | None,
        conflicts: tuple[str, ...] | None,
    ) -> OperationRecord:
        if status not in _TRANSITIONS.get(self.status, ()):
            raise WorkbenchError("OPERATION_CONFLICT", "操作状态已变化，请重新查询结果。")
        evidence = self.after
        if status in _RECEIPTS:
            expected = {item.key: item.after for item in self.approved}
            evidence = tuple(expected.values()) if after is None else tuple(after)
            if (
                len({row.entry_key for row in evidence}) != len(evidence)
                or (status != "superseded" and len(evidence) != len(expected))
                or any(expected.get(row.entry_key) != row for row in evidence)
            ):
                raise WorkbenchError("ENTRY_CONFLICT", "回执与提交内容不一致，请核对工程。")
        elif after is not None:
            raise WorkbenchError("OPERATION_CONFLICT", "当前状态不能登记提交结果。")
        return replace(
            self,
            status=status,
            revision=self.revision + 1,
            after=evidence,
            conflicts=self.conflicts if conflicts is None else tuple(conflicts),
        )
