# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..archive_policy import ArchiveManifest, ArchiveMember


class CancellationSignal(Protocol):
    @property
    def is_cancelled(self) -> bool: ...


class ArchiveInspector(Protocol):
    """Read-only archive boundary. Implementations must not extract members."""

    def list_members(self, archive_path: str) -> tuple[str, tuple[ArchiveMember, ...]]: ...


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    dest_dir: str
    extracted_count: int
    manifest: ArchiveManifest
    expanded_bytes: int


class ArchiveCapabilityError(RuntimeError, ValueError):
    """The selected archive backend cannot provide the required safe capability."""


class ArchiveExtractionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class ArchiveCancelledError(ArchiveExtractionError):
    def __init__(self) -> None:
        super().__init__("ARCHIVE_CANCELLED", "archive operation was cancelled")


def is_cancelled(signal: object | None) -> bool:
    if signal is None:
        return False
    state = getattr(signal, "is_cancelled", None)
    if state is not None:
        return bool(state() if callable(state) else state)
    is_set = getattr(signal, "is_set", None)
    return bool(is_set()) if callable(is_set) else False
