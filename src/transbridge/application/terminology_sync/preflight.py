# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stable prerequisite and association decisions for terminology synchronization."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .models import TerminologySyncLineState, TerminologySyncMode, TerminologySyncTarget


class MappingStatus(StrEnum):
    READY = "ready"
    UNMAPPED = "unmapped"
    REPLACE = "variant_mapping_conflict"
    CHANGE_MODE = "mode_change"
    NO_PROJECT = "no_project"
    NO_VARIANT = "no_variant"
    NO_TARGET = "no_target"
    NO_CREDENTIALS = "no_credentials"
    ACCOUNT_CHANGED = "account_changed"
    NO_VERSION = "no_version"
    STORAGE_UNAVAILABLE = "sync_storage_unavailable"


def mapping_status(state: TerminologySyncLineState, mode: TerminologySyncMode) -> MappingStatus:
    if state.line is not None and state.profile is None:
        return MappingStatus.STORAGE_UNAVAILABLE
    if not state.writable:
        if state.line is not None and state.diagnostic == MappingStatus.REPLACE:
            return MappingStatus.REPLACE
        return MappingStatus.STORAGE_UNAVAILABLE
    if state.line is None:
        return MappingStatus.UNMAPPED
    if state.profile.mode is not mode:
        return MappingStatus.CHANGE_MODE
    return MappingStatus.READY


@dataclass(frozen=True, slots=True)
class TerminologySyncPreflight:
    """Bounded prerequisite projection shared by UI, Agent and MCP."""

    mode: TerminologySyncMode
    available: bool
    project_id: str | None = None
    variant_id: str | None = None
    local_version_id: str | None = None
    local_content_digest: str | None = None
    target: TerminologySyncTarget | None = None
    profile_id: str | None = None
    mapping_status: str = "unavailable"
    last_outcome: str | None = None
    # Localized explanations are never evidence of what the user approved.
    diagnostics: tuple[str, ...] = field(default=(), compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode", TerminologySyncMode(self.mode))
        object.__setattr__(self, "diagnostics", tuple(self.diagnostics))
        if self.available and (self.project_id is None or self.variant_id is None or self.target is None):
            raise ValueError("available terminology sync preflight requires Project, Variant and target")

    @property
    def can_activate(self) -> bool:
        return (
            not self.available
            and self.project_id is not None
            and self.variant_id is not None
            and self.target is not None
            and self.target.verified
            and self.mapping_status in (MappingStatus.UNMAPPED, MappingStatus.REPLACE, MappingStatus.CHANGE_MODE)
        )

    @property
    def requires_replacement(self) -> bool:
        return self.can_activate and self.mapping_status == MappingStatus.REPLACE
