# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme selection, change detection and fallback in the settings draft."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from ..foundation.model import ThemeDefinition
from ..foundation.theme_service import ThemePreference, ThemeSnapshot


@dataclass(frozen=True, slots=True)
class ThemeOption:
    theme_id: str
    provider_id: str
    display_name: str
    version: str


@dataclass(frozen=True, slots=True)
class UiSettingsDraft:
    persisted_preference: ThemePreference
    active_preference: ThemePreference
    draft_preference: ThemePreference
    preview_snapshot: ThemeSnapshot | None = None

    @property
    def dirty(self) -> bool:
        return self.draft_preference != self.persisted_preference

    @classmethod
    def initial(
        cls, persisted: ThemePreference, active: ThemePreference, options: tuple[ThemeOption, ...]
    ) -> UiSettingsDraft:
        available = any(option.theme_id == persisted.theme_id for option in options)
        return cls(persisted, active, persisted if available else active)

    @property
    def needs_apply(self) -> bool:
        return self.dirty or self.draft_preference != self.active_preference

    def select(self, preference: ThemePreference) -> UiSettingsDraft:
        if not isinstance(preference, ThemePreference):
            raise TypeError("preference must be a ThemePreference")
        return replace(self, draft_preference=preference)

    def matches_preview(self, snapshot: ThemeSnapshot | None) -> bool:
        return snapshot is not None and snapshot.theme_id == self.draft_preference.theme_id


def theme_options(
    definitions: Iterable[ThemeDefinition], fallback: Callable[[], ThemeSnapshot]
) -> tuple[ThemeOption, ...]:
    unique: dict[str, ThemeOption] = {}
    for definition in definitions:
        manifest = definition.manifest
        if manifest.compatibility.fallback_only:
            continue
        unique.setdefault(
            manifest.theme_id,
            ThemeOption(manifest.theme_id, manifest.provider_id, manifest.display_name, manifest.version),
        )
    if not unique:
        snapshot = fallback()
        unique[snapshot.theme_id] = ThemeOption(
            snapshot.theme_id,
            snapshot.provider_id,
            snapshot.theme_id,
            "unknown",
        )
    return tuple(unique[key] for key in sorted(unique))
