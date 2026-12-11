# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import hashlib
from pathlib import Path

from ..postprocess_snapshot import ReportSnapshot
from .contract import ReportRenderResult


def report_artifact(
    snapshot: ReportSnapshot, content: bytes, *, renderer: str, suffix: str, base_dir: Path | None
) -> ReportRenderResult:
    """Keep the saved filename and the returned fingerprint tied to the same rendered bytes."""
    digest = hashlib.sha256(content).hexdigest()
    path = None
    if base_dir is not None:
        base_dir.mkdir(parents=True, exist_ok=True)
        target = base_dir / f"{report_stem(snapshot)}-{digest[:16]}.{suffix}"
        target.write_bytes(content)
        path = str(target)
    return ReportRenderResult(renderer, len(content), digest, artifact_path=path, content=content)


def report_stem(snapshot: ReportSnapshot) -> str:
    return {
        "transbridge.polish-report.v1": "polish-report",
        "transbridge.mixed-report.v1": "mixed-report",
    }.get(snapshot.schema, "postprocess-report")
