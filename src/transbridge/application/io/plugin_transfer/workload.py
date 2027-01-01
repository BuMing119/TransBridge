# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from dataclasses import replace

from transbridge.application.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    DomainError,
    ErrorCategory,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)

from ..export_log import run_export
from ..operation_write import HydratedWriteWorkload
from ..plugin_transfer_snapshot import TransferCommitGuard, verify_leases
from .preflight import PluginTransferPreflight


class PluginTransferWorkload:
    supports_cancel = True

    def __init__(self, checked: PluginTransferPreflight) -> None:
        if not checked.ready:
            raise ValueError("cannot execute a blocked plugin transfer")
        self._checked = checked

    def __call__(self, run_context):
        return run_export(run_context, (self._checked,), self._execute)

    def _execute(self, run_context):
        token = run_context.cancellation
        if token is not None and token.is_cancelled:
            return OperationResult.cancelled(run_id=run_context.ref.run_id)
        try:
            verify_leases(self._checked.leases)
        except (OSError, ValueError) as exc:
            return _failed(str(exc), run_context.ref.run_id)
        guard = TransferCommitGuard(run_context.publish_commit_guard(), self._checked.leases)
        result = HydratedWriteWorkload(self._checked.write_preflight)(_TransferRunContext(run_context, guard))
        if guard.conflict:
            return _failed(guard.conflict, run_context.ref.run_id)
        if result.outcome not in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
            return result
        value = dict(result.value or {})
        value["transfer_report"] = self._checked.report.to_dict()
        if plugin := value.get("plugin"):
            # The output uses a different template and may preserve unmatched records.
            # Only the published bytes and naming scheme describe the whole artifact.
            value["plugin"] = {key: plugin[key] for key in ("artifact_sha256", "scheme_id", "scheme_revision")}
        if result.outcome is OperationOutcome.COMPLETED:
            diagnostics = result.diagnostics
            if self._checked.report.issues:
                diagnostics += (
                    Diagnostic("TRANSFER_PRESERVED", self._checked.report.summary, severity=DiagnosticSeverity.WARNING),
                )
            return replace(
                result,
                value=value,
                counts=OperationCounts(
                    succeeded=self._checked.report.writable_count, skipped=self._checked.report.preserved_count
                ),
                diagnostics=diagnostics,
            )
        return replace(result, value=value)


class _TransferRunContext:
    def __init__(self, delegate, guard) -> None:
        self._delegate = delegate
        self._guard = guard

    def __getattr__(self, name):
        return getattr(self._delegate, name)

    def publish_commit_guard(self):
        return self._guard


def _failed(message, run_id):
    return OperationResult.failed(DomainError(ErrorCategory.CONFLICT, "TRANSFER_FILES_CHANGED", message), run_id=run_id)
