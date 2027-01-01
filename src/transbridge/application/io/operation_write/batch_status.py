# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Derive retry eligibility from publication receipts and original output evidence."""

from transbridge.application.contracts import OperationOutcome

from ..publish import OsPublishFilesystem


def batch_status(result, fingerprints, *, can_rebuild=True):
    if result.outcome is OperationOutcome.COMPLETED:
        return "succeeded", False
    if result.outcome is OperationOutcome.CANCELLED:
        return "cancelled", False
    codes = {item.code for item in result.diagnostics}
    if (
        result.outcome is OperationOutcome.PARTIAL
        or result.artifact_refs
        or codes.intersection({
            "BUNDLE_ROLLBACK_FAILED",
            "DIRECTORY_FSYNC_FAILED",
            "DURABILITY_FAILED",
            "PUBLISH_RESULT_UNKNOWN",
        })
    ):
        return "unknown", False
    if not codes or not can_rebuild or not fingerprints:
        return "failed", False
    if codes == {"TARGET_FINGERPRINT_CONFLICT"}:
        # The publisher refused the replace. Recheck and ask about the new file.
        return "failed", True
    if not all(
        item.retryable
        or item.code
        in {
            "PERMISSION_DENIED",
            "DISK_FULL",
            "PUBLISH_IO_FAILED",
            "BUNDLE_COMMIT_FAILED",
            "OUTPUT_WRITABLE",
            "ATOMIC_REPLACE_AVAILABLE",
            "WRITE_SOURCE_FAILED",
        }
        for item in result.diagnostics
    ):
        return "failed", False
    # A filesystem exception alone does not establish that replace never ran.
    fs = OsPublishFilesystem()
    try:
        unchanged = all(fs.fingerprint(path) == before for path, before in fingerprints)
    except (OSError, ValueError):
        return "unknown", False
    return ("failed", True) if unchanged else ("unknown", False)
