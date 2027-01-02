# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Distinguish service failures from application validation and callback errors."""


class CodexError(RuntimeError):
    """Codex could not provide an isolated text response for this request."""
