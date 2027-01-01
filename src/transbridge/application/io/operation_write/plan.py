# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from transbridge.application.contracts import RequestContext
from transbridge.converter.translation_entry import TranslationEntry

from ..contracts import FormatId, SourceSnapshot
from ..mutation import EntrySnapshot
from ..publish import BackupPolicy, ConflictPolicy, FileFingerprint
from ..write_formats import source_output_compatible


@dataclass(frozen=True, slots=True)
class HydratedWriteDraft:
    """The S04 hydration needed to write without a mutable parser/plugin."""

    source_snapshot: SourceSnapshot
    format_id: FormatId
    entries: tuple[EntrySnapshot | TranslationEntry, ...]
    target_path: str
    variant_revision: int
    context: RequestContext
    conflict_policy: ConflictPolicy = ConflictPolicy.FAIL
    backup_policy: BackupPolicy = BackupPolicy.IF_EXISTS
    options: tuple[tuple[str, object], ...] = ()
    entry_projection: FrozenWriteEntryProjection | None = None
    # A retained project reference is provenance only. It never authorizes a file read or overwrite.
    reference_path: str = field(default="", compare=False, repr=False, kw_only=True)

    def __post_init__(self) -> None:
        if not source_output_compatible(self.source_snapshot.format_id, self.format_id):
            raise ValueError("hydrated write format must match its source snapshot")
        if not self.entries:
            raise ValueError("hydrated write requires immutable entry input")
        if self.variant_revision < 0:
            raise ValueError("hydrated write target/revision is invalid")
        if any(not isinstance(item, (EntrySnapshot, TranslationEntry)) for item in self.entries):
            raise TypeError("hydrated write entries must be EntrySnapshot or TranslationEntry values")
        if self.source_snapshot.format_id is FormatId.PLUGIN_SSE:
            # Older projects can retain rows for blank fields. Leave those physical fields intact.
            entries = tuple(item for item in self.entries if item.original.strip())
            if not entries:
                raise ValueError("所选插件词条的原文均为空，没有可写出的词条。")
            object.__setattr__(self, "entries", entries)
        if len({item[0] for item in self.options}) != len(self.options):
            raise ValueError("hydrated write option keys must be unique")


@dataclass(frozen=True, slots=True)
class WritePreflightCheck:
    code: str
    passed: bool
    message: str
    warning: bool = False


class FrozenWriteEntryProjection(Protocol):
    @property
    def identity(self) -> str: ...

    @property
    def metadata(self) -> tuple[tuple[str, str], ...]: ...

    def project_entries(
        self,
        entries: tuple[TranslationEntry, ...],
    ) -> tuple[tuple[TranslationEntry, ...], tuple[object, ...]]: ...


class WriteEntryProjectionSource(Protocol):
    def freeze(self, project_id: str, variant_id: str) -> FrozenWriteEntryProjection: ...


@dataclass(frozen=True, slots=True)
class HydratedWritePreflight:
    draft: HydratedWriteDraft
    request_digest: str
    target_fingerprint: FileFingerprint
    checks: tuple[WritePreflightCheck, ...]
    blocked_entry_keys: tuple[str, ...] = ()
    artifact_fingerprints: tuple[tuple[str, FileFingerprint], ...] = ()
    projected_entries: tuple[TranslationEntry, ...] = ()
    projection_identity: str | None = None
    projection_metadata: tuple[tuple[str, str], ...] = ()

    @property
    def ready(self) -> bool:
        return not any(not item.passed and not item.warning for item in self.checks)
