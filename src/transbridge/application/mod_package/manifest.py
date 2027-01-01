# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit, immutable input to offline translation packaging."""

from dataclasses import dataclass, field
from pathlib import Path

from transbridge.application.io.publish import FileFingerprint

from .validation import PackageError as PackageError, validate_members


@dataclass(frozen=True, slots=True)
class PackageMember:
    path: Path
    relative_path: str
    source_id: str = ""
    variant_id: str = ""
    scheme_id: str = ""
    kind: str = "plugin"
    project_id: str = field(default="", kw_only=True)
    artifact_sha256: str = field(default="", kw_only=True, repr=False)
    scheme_revision: str = field(default="", kw_only=True)
    variant_revision: int | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        # Preserve links for validation. Resolving here would hide a symlink.
        object.__setattr__(self, "path", Path(self.path).absolute())


@dataclass(frozen=True, slots=True)
class PackageManifest:
    members: tuple[PackageMember, ...]
    fingerprints: tuple[FileFingerprint, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "members", tuple(self.members))
        # Use the same evidence as plugin publication. A second export may
        # replace a path with different bytes of exactly the same size.
        object.__setattr__(self, "fingerprints", validate_members(self.members))
