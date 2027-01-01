# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Session command completion and compare-and-save policy."""

from dataclasses import replace

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, DomainError
from transbridge.application.local_logs.session_deletion import delete_session_logs


def retire_deleted_session_logs(result, ref, context):
    """Keep the original commit even if the log directory is unavailable."""
    if delete_session_logs(context.owner_id, ref.identity.value):
        return result
    warning = Diagnostic(
        "SESSION_LOG_DELETE_PENDING",
        "会话已删除，专属日志尚未清理。请检查日志文件夹的写入权限和可用空间。",
        DiagnosticSeverity.WARNING,
    )
    return replace(result, diagnostics=(*result.diagnostics, warning))


def save_command(repository, snapshot, expected_revision, context, update, *, retry_conflict):
    for attempt in range(2):
        updated = update(snapshot)
        if updated.ref != snapshot.ref or updated.owner != snapshot.owner:
            raise ValueError("Session command cannot change its identity or owner")
        if updated == snapshot and snapshot.revision == expected_revision:
            return snapshot
        updated = replace(updated, revision=snapshot.revision + 1)
        try:
            return repository.save(updated, expected_revision=expected_revision, context=context)
        except DomainError as exc:
            if attempt or not retry_conflict or exc.code != "SESSION_REVISION_CONFLICT":
                raise
            latest = repository.load(snapshot.ref, context)
            if latest.owner != snapshot.owner:
                raise ValueError("Session ownership changed during command retry") from exc
            snapshot = latest
            expected_revision = latest.revision
    raise AssertionError("Session command retry exhausted")
