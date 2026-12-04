# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme-aware surface, card and badge styles for the Smart Assistant panel."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .theme_service import ThemeSnapshot


def compile_smart_assistant_style(snapshot: ThemeSnapshot) -> str:
    """Compile Smart Assistant visual rules aligned with the TransBridge skin."""

    primitive = snapshot.tokens.primitives
    radius = round(primitive.radii.md)
    radius_large = round(primitive.radii.lg)
    body_size = primitive.typography.body_size
    small_size = primitive.typography.small_size
    return f"""
QFrame#smartAssistantHeader {{
    background: palette(base);
    border: 0;
    border-bottom: 1px solid palette(mid);
}}
QLabel#smartAssistantHeaderIcon {{
    background: palette(light);
    border: 1px solid palette(mid);
    border-radius: 7px;
}}
QFrame#smartAssistantModelBadge {{
    background: palette(midlight);
    border: 1px solid palette(mid);
    border-radius: 11px;
}}
QFrame#smartAssistantModelBadge[tbClickable="true"]:hover {{
    background: palette(light);
    border-color: palette(link);
}}
QWidget#smartAssistantSessions {{
    background: palette(base);
    border: 0;
    border-right: 1px solid palette(mid);
}}
QFrame#smartAssistantSidebarFooter {{
    background: transparent;
    border: 0;
    border-top: 1px solid palette(mid);
}}
QFrame#smartAssistantContext {{
    background: palette(window);
    border: 0;
    border-bottom: 1px solid palette(mid);
}}
QFrame#smartAssistantOnboardingCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 palette(base), stop:0.55 palette(base),
                                stop:1 palette(light));
    border: 1px solid palette(mid);
    border-radius: {radius_large + 4}px;
}}
QLabel#smartAssistantBrandTile {{
    background: palette(light);
    border: 1px solid palette(mid);
    border-radius: {radius_large}px;
}}
QLabel[tbAssistantOnboardingTitle="true"] {{
    color: palette(text);
    font-size: {body_size + 4:g}pt;
    font-weight: 600;
    background: transparent;
    border: none;
}}
QLabel[tbAssistantMeta="true"] {{
    font-size: {small_size:g}pt;
}}
*[tbSurface="card"] {{
    border: 1px solid palette(mid);
    border-radius: {radius_large + 2}px;
    padding: 8px;
    background-color: palette(base);
}}
*[tbSurface="card"][tbFocused="true"] {{
    border: 1px solid palette(link);
}}
QFrame#smartAssistantProgress {{
    border: 1px solid palette(mid);
    border-radius: {radius}px;
    background-color: palette(alternate-base);
}}
""".strip()


__all__ = ["compile_smart_assistant_style"]
