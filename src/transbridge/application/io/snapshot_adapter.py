# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Write preconditions and failure results for snapshot-backed format adapters."""

from __future__ import annotations

import hashlib

from transbridge.application.contracts import (
    Diagnostic,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)

from .contracts import (
    CapabilityLevel,
    FormatCapability,
    FormatId,
    ParseRequest,
    ParseResult,
    ParseStats,
    WriteRequest,
    cancellation_requested,
)


class SnapshotFormatAdapter:
    """Common write preconditions and parse diagnostics for snapshot-backed formats."""

    format_id: FormatId
    adapter_id: str
    adapter_version = "2.0"

    def validate_write(self, request: WriteRequest) -> OperationResult[None]:
        if cancellation_requested(request.cancellation):
            return OperationResult.cancelled(
                Diagnostic("WRITE_CANCELLED", "The format write was cancelled."),
                run_id=request.context.run_id,
            )
        diagnostic = self._write_precondition(request)
        if diagnostic is not None:
            return OperationResult.failed_diagnostics(diagnostic, run_id=request.context.run_id)
        return OperationResult.completed(
            counts=OperationCounts(succeeded=len(request.entries)),
            run_id=request.context.run_id,
        )

    def capabilities(self) -> FormatCapability:
        supported = CapabilityLevel.SUPPORTED
        unavailable = CapabilityLevel.UNAVAILABLE
        return FormatCapability(
            read=supported,
            write=supported,
            round_trip=supported,
            localized=unavailable,
            streaming=unavailable,
            cancel=supported,
            fidelity=supported,
            gui=supported,
            agent=supported,
            mcp=unavailable,
            publish=unavailable,
        )

    def _write_precondition(self, request: WriteRequest) -> Diagnostic | None:
        if request.format_id is not self.format_id:
            return Diagnostic("FORMAT_MISMATCH", f"{self.adapter_id} cannot write {request.format_id.value}.")
        snapshot = request.source_snapshot
        if snapshot is None or snapshot.format_id is not self.format_id:
            return Diagnostic("SOURCE_SNAPSHOT_REQUIRED", "This format requires its original source snapshot.")
        # A hydrated in-memory snapshot is the immutable source authority.  UI
        # project provisioning deliberately does not retain a mutable parser or
        # plugin, and writing must not parse/reopen the legacy source merely to
        # reconstruct one.  Path-backed snapshots still require lease recheck.
        hydration_authority = dict(request.options).get("source_authority") == "hydration-v2"
        if snapshot.content is not None and hydration_authority:
            if hashlib.sha256(snapshot.content).hexdigest() != snapshot.sha256:
                return Diagnostic("SOURCE_FINGERPRINT_CONFLICT", "The hydrated source snapshot is invalid.")
            return None
        try:
            current = snapshot.source.local_path().read_bytes()
        except (OSError, ValueError) as exc:
            return Diagnostic(
                "SOURCE_SNAPSHOT_UNAVAILABLE",
                f"The source snapshot cannot be reopened ({type(exc).__name__}).",
            )
        if hashlib.sha256(current).hexdigest() != snapshot.sha256:
            return Diagnostic(
                "SOURCE_FINGERPRINT_CONFLICT",
                "The source changed after parsing; reparse before writing.",
                details=(("expected_sha256", snapshot.sha256), ("actual_sha256", hashlib.sha256(current).hexdigest())),
            )
        return None

    def _cancelled_parse(self, request: ParseRequest) -> ParseResult:
        return ParseResult(
            OperationOutcome.CANCELLED,
            self.format_id,
            request.source,
            diagnostics=(Diagnostic("PARSE_CANCELLED", "The format parse was cancelled."),),
            stats=ParseStats(cancelled=1),
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            capability=self.capabilities(),
        )

    def _failed_parse(self, request: ParseRequest, diagnostic: Diagnostic, failed: int = 1) -> ParseResult:
        return ParseResult(
            OperationOutcome.FAILED,
            self.format_id,
            request.source,
            diagnostics=(diagnostic,),
            stats=ParseStats(failed=failed),
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            capability=self.capabilities(),
        )
