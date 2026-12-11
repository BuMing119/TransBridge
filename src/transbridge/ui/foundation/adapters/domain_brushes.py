# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtGui import QBrush, QPen

from ..model import StateStyle
from ..qt_palette import qcolor
from ..theme_service import ThemeSnapshot
from .colors import required_color


@dataclass(frozen=True, slots=True)
class DomainBrush:
    foreground: QBrush
    background: QBrush
    border: QBrush
    border_pen: QPen
    label_key: str
    icon_id: str | None


class DomainBrushes:
    """Compile domain colours once so paint/delegate lookups stay O(1)."""

    _CATEGORIES = ("stages", "labels", "diff", "translation", "task", "report")

    def __init__(self, snapshot: ThemeSnapshot) -> None:
        self.fingerprint = snapshot.fingerprint
        self._diagnostics: set[str] = set()
        self._values: dict[tuple[str, str], DomainBrush] = {}
        for category in self._CATEGORIES:
            for style in getattr(snapshot.tokens.domain, category):
                self._values[(category, style.key)] = self._compile(style)
        self._neutral = self._values.get(("labels", "neutral"))
        if self._neutral is None:
            semantic = snapshot.tokens.semantic
            self._neutral = self._compile(
                StateStyle(
                    key="neutral",
                    foreground=semantic.text_primary,
                    background=semantic.surface_alt,
                    border=semantic.border,
                    label_key="state.neutral",
                )
            )

    @property
    def diagnostics(self) -> tuple[str, ...]:
        return tuple(sorted(self._diagnostics))

    def stage(self, key: str | int) -> DomainBrush:
        return self._get("stages", key)

    def label(self, key: str) -> DomainBrush:
        return self._get("labels", key)

    def diff(self, key: str) -> DomainBrush:
        return self._get("diff", key)

    def translation(self, key: str) -> DomainBrush:
        return self._get("translation", key)

    def task(self, key: str) -> DomainBrush:
        return self._get("task", key)

    def report(self, severity: str) -> DomainBrush:
        return self._get("report", severity)

    def _get(self, category: str, key: str | int) -> DomainBrush:
        normalized = str(key)
        value = self._values.get((category, normalized))
        if value is not None:
            return value
        self._diagnostics.add(f"theme_domain_state_unknown:{category}.{normalized}")
        return self._neutral

    @staticmethod
    def _compile(style: StateStyle) -> DomainBrush:
        foreground = required_color(style.foreground)
        background = required_color(style.background)
        border = required_color(style.border)
        return DomainBrush(
            foreground=QBrush(qcolor(foreground)),
            background=QBrush(qcolor(background)),
            border=QBrush(qcolor(border)),
            border_pen=QPen(qcolor(border)),
            label_key=style.label_key,
            icon_id=style.icon_id,
        )
