# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Publication plans and source-keyed receipts shared by the two desktop clients."""

from dataclasses import dataclass

from transbridge.application.contracts import OperationOutcome

from .operation_write import HydratedWriteWorkload
from .operation_write_batch import HydratedWriteBatchWorkload, WriteBatchFailure


@dataclass(frozen=True, slots=True)
class PreparedWriteBack:
    source_keys: tuple[str, ...]
    preflights: tuple
    capture_paths: tuple[str, ...]

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(
            item.target_path if isinstance(item, WriteBatchFailure) else item.draft.target_path
            for item in self.preflights
        )

    @property
    def is_batch(self) -> bool:
        return len(self.preflights) > 1

    def blocked(self):
        return [
            (key, check.code, check.message)
            for key, checked in zip(self.source_keys, self.preflights, strict=True)
            for check in ((checked,) if isinstance(checked, WriteBatchFailure) else checked.checks)
            if isinstance(check, WriteBatchFailure) or not check.passed and not check.warning
        ]

    def workload(self):
        if self.is_batch:
            return HydratedWriteBatchWorkload(self.preflights)
        return HydratedWriteWorkload(self.preflights[0])

    def receipt(self, result):
        data = publication_receipt(result, self.source_keys, self.paths)
        if result.outcome is OperationOutcome.COMPLETED:
            data["written_count"] = sum(len(item.draft.entries) for item in self.preflights)
        return data


def publication_receipt(result, source_keys, paths):
    """Keep per-file outcomes even if publication, durability or undo capture failed."""
    data = {
        **dict(result.value or {}),
        "outcome": result.outcome.value,
        "artifacts": list(result.artifact_refs),
        "diagnostics": [item.to_dict() for item in result.diagnostics],
        "counts": result.counts.to_dict(),
    }
    if len(paths) == 1:
        data["path"] = paths[0]
        return data
    outcomes = data.get("outcomes") or next(
        (dict(item.details).get("outcomes", ()) for item in result.diagnostics if item.code == "WRITE_BATCH_RESULTS"),
        (),
    )
    data["outcomes"] = [{**item, "source_key": key} for item, key in zip(outcomes, source_keys, strict=True)]
    data.update(paths=list(paths), source_keys=list(source_keys))
    return data
