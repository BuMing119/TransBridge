# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stable run and cache identities for a single task source."""

from hashlib import sha256


def source_run_id(run_id: str, source_key: str) -> str:
    """Distinct sources must not share candidate or postprocess checkpoints."""
    digest = sha256(source_key.encode()).hexdigest()[:20]
    return f"{run_id}-{digest}"


def source_terminology_path(path: str | None, source_key: str | None) -> str:
    """Give non-plugin sources a stable, filesystem-safe local cache identity."""
    return path or f"project-source-{sha256(str(source_key).encode()).hexdigest()[:20]}.esp"
