# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Restore historical content through the current Variant's mutation boundary."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
import logging
from typing import Protocol

from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult, RequestContext
from transbridge.application.entry_log import record_entries
from transbridge.application.io.identity import EntryRevision
from transbridge.application.local_logs import start_group
from transbridge.persistence.v2.ids import VariantRef
from transbridge.persistence.v2.variant import VariantChangeSet, VariantSnapshot

from .lifecycle import ProjectLifecycleService
from .operation_log import receipt


class SnapshotAdvice(StrEnum):
    """Only these fixed validation messages may cross the snapshot command boundary."""

    SAVE_SOURCES = "请先保存工程中的来源变更，再恢复快照。"
    MATCH_SOURCES = "快照的源文件与当前版本不同。请先恢复匹配的源文件。"
    MATCH_ENTRIES = "快照条目与当前版本不同。请选择与当前版本条目匹配的快照。"
    OPEN_VARIANT = "请先打开一个翻译版本。"
    PROJECT_CHANGED = "当前工程已改变。请打开目标工程，重新选择快照。"
    VARIANT_CHANGED = "当前翻译版本已改变。请切换到目标版本，重新选择快照。"
    MISMATCHED_RELATIONS = "快照中的来源登记与配对关系不一致，请选择其他快照。"
    INCOMPLETE_REGISTRY = "快照中的来源登记不完整或与来源修订不一致，请选择其他快照。"
    SAVE_CHANGES = "请先保存当前修改，再恢复包含旧来源修订的快照。"
    INCOMPLETE_STATES = "快照中的来源条目状态不完整，请选择其他快照。"
    INCOMPLETE_REFERENCES = "快照中的来源引用不完整，请选择其他快照。"


class SnapshotPrerequisite(ValueError):
    def __init__(self, advice: SnapshotAdvice):
        super().__init__(advice.value)
        self.advice = advice


def _failure(exc: Exception, code: str, fallback: str, context: RequestContext) -> OperationResult:
    details = {}
    if isinstance(exc, SnapshotPrerequisite):
        message = exc.advice.value
        details["reason"] = exc.advice.name
    else:
        logging.getLogger(__name__).error("Snapshot operation failed (%s)", code, exc_info=exc)
        message = fallback
    error = DomainError(ErrorCategory.PREREQUISITE, code, message, details=details, cause=exc)
    return OperationResult.failed(error, run_id=context.run_id)


@dataclass(frozen=True, slots=True)
class ProjectSnapshotInfo:
    identity: str
    name: str
    revision: int


class ProjectSnapshotPort(Protocol):
    def list(self, ref: VariantRef) -> tuple[ProjectSnapshotInfo, ...]: ...

    def load(self, identity: str, ref: VariantRef) -> VariantSnapshot: ...

    def delete(self, identity: str, ref: VariantRef) -> None: ...


class ProjectSnapshotCommands:
    def __init__(
        self, lifecycle: ProjectLifecycleService, repository: ProjectSnapshotPort, *, source_restore=None
    ) -> None:
        self._lifecycle = lifecycle
        self._repository = repository
        self._source_restore = source_restore

    def list(self, context: RequestContext) -> tuple[ProjectSnapshotInfo, ...]:
        active = self._active(context)
        return self._repository.list(active.formal_variant_ref)

    def restore(self, identity: str, context: RequestContext, *, backup_name: str | None = None) -> OperationResult:
        """Restore content in the formal Variant, preserving a requested preimage."""
        group = start_group("project", "恢复快照", name=context.project_id or "", run_id=context.run_id or "")
        result = self._restore(identity, context, backup_name, group)
        group.event("restore", snapshot_id=identity, **receipt(result))
        group.close(result.outcome.value)
        return result

    def _restore(self, identity, context, backup_name, group):
        try:
            active = self._active(context)
            group.event("target", **active.summary())
            if active.project_dirty:
                raise SnapshotPrerequisite(SnapshotAdvice.SAVE_SOURCES)
            current = active.variant.snapshot()
            project_revision = active.project.envelope.revision
            snapshot = self._repository.load(identity, current.ref)
            group.event("snapshot", revision=snapshot.revision, snapshot_id=identity)
            if snapshot.source_fingerprints != current.source_fingerprints or (
                self._source_restore is not None and self._source_restore.required(identity, current.ref)
            ):
                if self._source_restore is not None:
                    return self._source_restore.restore(identity, active, snapshot, context)
                raise SnapshotPrerequisite(SnapshotAdvice.MATCH_SOURCES)
            current_entries = {entry.entry_key: entry for entry in current.entries}
            if set(current_entries) != {entry.entry_key for entry in snapshot.entries}:
                raise SnapshotPrerequisite(SnapshotAdvice.MATCH_ENTRIES)
            record_entries(
                group, (row for row in snapshot.entries if row != current_entries[row.entry_key]), kind="changes"
            )
            entries = tuple(
                replace(
                    entry,
                    revision=EntryRevision(
                        max(entry.revision.value, current_entries[entry.entry_key].revision.value) + 1
                    ),
                )
                for entry in snapshot.entries
            )
            change_set = VariantChangeSet(
                current.ref,
                current.revision,
                snapshot.source_fingerprints,
                entries,
                snapshot.label_library,
                context.run_id or "",
            )
            if backup_name is not None:
                backup = self._lifecycle.save_snapshot(backup_name, context)
                group.event("preimage", name=backup_name, **receipt(backup))
                if not backup.is_success:
                    return backup
            return self._lifecycle.commit_active_variant(
                change_set, context, expected_project_revision=project_revision
            )
        except Exception as exc:
            return _failure(
                exc,
                "SNAPSHOT_RESTORE_FAILED",
                "无法确认快照是否已恢复。请核对当前翻译版本的内容和所选历史还原点。",
                context,
            )

    def delete(self, identity: str, context: RequestContext) -> OperationResult[dict[str, str]]:
        try:
            active = self._active(context)
            self._repository.delete(identity, active.formal_variant_ref)
            return OperationResult.completed(
                {
                    "identity": identity,
                    "project_id": active.project_ref.identity.value,
                    "variant_id": active.formal_variant_ref.identity.value,
                },
                run_id=context.run_id,
            )
        except Exception as exc:
            return _failure(
                exc,
                "SNAPSHOT_DELETE_FAILED",
                "无法确认快照是否已删除。请重新打开历史还原点列表，核对所选快照。",
                context,
            )

    def _active(self, context: RequestContext):
        active = self._lifecycle.active
        if active is None or active.variant is None or active.formal_variant_ref is None:
            raise SnapshotPrerequisite(SnapshotAdvice.OPEN_VARIANT)
        if context.project_id not in (None, active.project_ref.identity.value):
            raise SnapshotPrerequisite(SnapshotAdvice.PROJECT_CHANGED)
        if context.variant_id not in (None, active.formal_variant_ref.identity.value):
            raise SnapshotPrerequisite(SnapshotAdvice.VARIANT_CHANGED)
        return active
