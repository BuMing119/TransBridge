# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme-aware flat row tints, left accent bars, and field badge colors for the Workbench table."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from PyQt6.QtGui import QColor

from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_HIDDEN,
    STAGE_LOCKED,
    STAGE_QUESTIONABLE,
    STAGE_REVIEWED,
    STAGE_TRANSLATED,
    STAGE_UNTRANSLATED,
)
from transbridge.ui.foundation.model import ThemeScheme


@dataclass(frozen=True, slots=True)
class StageRowStyle:
    """Visual styling applied across a single row for one translation stage."""

    row_background: QColor | None
    accent_bar: QColor | None
    muted_text: QColor | None = None


@dataclass(frozen=True, slots=True)
class FieldBadgeStyle:
    """Translucent neutral pill styling for the record/subrecord field column."""

    background: QColor
    border: QColor
    foreground: QColor


@dataclass(frozen=True, slots=True)
class TableStagePalette:
    """Complete light or dark palette for Workbench table stage rows and legend dots."""

    is_dark: bool
    stages: Mapping[int, StageRowStyle]
    field_badge: FieldBadgeStyle
    row_separator: QColor
    untranslated_dot: QColor


def _stage_style(row_hex: str | None, accent_hex: str | None, muted_hex: str | None = None) -> StageRowStyle:
    return StageRowStyle(
        row_background=QColor(row_hex) if row_hex is not None else None,
        accent_bar=QColor(accent_hex) if accent_hex is not None else None,
        muted_text=QColor(muted_hex) if muted_hex is not None else None,
    )


_LIGHT_PALETTE = TableStagePalette(
    is_dark=False,
    stages={
        STAGE_UNTRANSLATED: _stage_style(None, None),
        STAGE_TRANSLATED: _stage_style("#EFF6FF", "#3B82F6"),
        STAGE_QUESTIONABLE: _stage_style("#FFF7E0", "#D97706"),
        STAGE_CHECKED: _stage_style("#ECFAFB", "#0891B2"),
        STAGE_REVIEWED: _stage_style("#EDFBF2", "#16A34A"),
        STAGE_LOCKED: _stage_style("#FEF0F0", "#DC2626"),
        STAGE_HIDDEN: _stage_style("#F3F5F8", "#94A3B8", "#64748B"),
    },
    field_badge=FieldBadgeStyle(
        background=QColor(15, 23, 42, 14),
        border=QColor(15, 23, 42, 26),
        foreground=QColor("#475569"),
    ),
    row_separator=QColor("#E9EEF5"),
    untranslated_dot=QColor("#94A3B8"),
)

_DARK_PALETTE = TableStagePalette(
    is_dark=True,
    stages={
        STAGE_UNTRANSLATED: _stage_style(None, None),
        STAGE_TRANSLATED: _stage_style("#1B2838", "#60A5FA"),
        STAGE_QUESTIONABLE: _stage_style("#31281B", "#FBBF24"),
        STAGE_CHECKED: _stage_style("#182D32", "#22D3EE"),
        STAGE_REVIEWED: _stage_style("#1A2E25", "#4ADE80"),
        STAGE_LOCKED: _stage_style("#331F22", "#F87171"),
        STAGE_HIDDEN: _stage_style("#252931", "#64748B", "#8591A0"),
    },
    field_badge=FieldBadgeStyle(
        background=QColor(255, 255, 255, 18),
        border=QColor(255, 255, 255, 31),
        foreground=QColor("#CBD5E1"),
    ),
    row_separator=QColor("#2C323C"),
    untranslated_dot=QColor("#64748B"),
)


def stage_palette_for_scheme(is_dark: bool) -> TableStagePalette:
    """Return the immutable stage palette matching light or dark mode."""

    return _DARK_PALETTE if is_dark else _LIGHT_PALETTE


def is_dark_theme_snapshot(snapshot: object | None) -> bool:
    """Determine whether a ThemeSnapshot uses the dark scheme."""

    return getattr(snapshot, "effective_scheme", None) is ThemeScheme.DARK


__all__ = [
    "FieldBadgeStyle",
    "StageRowStyle",
    "TableStagePalette",
    "is_dark_theme_snapshot",
    "stage_palette_for_scheme",
]
