# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One palette-based button treatment for ordinary, task and terminology surfaces."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model import ThemeDefinition
    from .theme_service import ThemeSnapshot


_BUTTONS = (
    'QPushButton[tbComponentKind="button"]',
    'QToolButton[tbComponentKind="button"]',
    'QPushButton[tbTerminologyPrimary="true"]',
)
# Existing task/terminology hooks remain public styling contracts. Compile their
# appearance together so enabling, disabling and focus cannot diverge by surface.
_PRIMARY = (
    'QPushButton[tbSemanticState="primary"]',
    'QToolButton[tbSemanticState="primary"]',
    'QPushButton[tbComponentKind="button"][tbTaskPrimary="true"]',
    'QPushButton[tbTerminologyPrimary="true"]',
)
_DESTRUCTIVE = ('QPushButton[tbSemanticState="error"]', 'QToolButton[tbSemanticState="error"]')


def _selectors(buttons: tuple[str, ...], state: str = "") -> str:
    return ",\n".join(f"{button}{state}" for button in dict.fromkeys(buttons))


def compile_control_visual_styles(snapshot: ThemeSnapshot | ThemeDefinition) -> str:
    primitive = snapshot.tokens.primitives
    radius = round(primitive.radii.md)
    radius_large = round(primitive.radii.lg)
    height = round(primitive.sizes.control_height) - 2
    return f"""
QFrame#shellModeSelector {{
    background: palette(midlight);
    border: 1px solid palette(mid);
    border-radius: {round(primitive.radii.lg)}px;
}}
QFrame#shellModeSelector QPushButton {{
    font-family: "Microsoft YaHei UI";
    min-height: {height}px;
    padding: 0 12px;
    color: palette(shadow);
    background: transparent;
    border: 1px solid transparent;
    border-radius: {radius}px;
}}
QFrame#shellModeSelector QPushButton:hover {{ background: palette(light); }}
QFrame#shellModeSelector QPushButton:checked {{
    color: palette(link);
    background: palette(base);
    border-color: palette(mid);
    font-weight: 600;
}}
QFrame#shellModeSelector QPushButton:focus {{ border-color: palette(link); }}
QMenuBar#tbProgressiveMenuBar[tbComponentKind="menu"]::item {{
    padding: {round(height / 2)}px 9px;
}}
{_selectors(_BUTTONS)} {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius}px;
    min-height: {height}px;
    padding: 0 12px;
}}
QPushButton[tbComponentKind="button"][tbDensity="compact"],
QToolButton[tbComponentKind="button"][tbDensity="compact"] {{
    min-height: {max(22, height - 4)}px;
    padding: 0 8px;
}}
{_selectors(_BUTTONS, ":enabled:hover")} {{
    color: palette(link);
    background: palette(light);
    border-color: palette(link);
}}
{_selectors(_BUTTONS, ":enabled:checked")} {{
    color: palette(link);
    background: palette(light);
    border-color: palette(link);
}}
{_selectors(_BUTTONS, ":enabled:pressed")} {{
    color: palette(text);
    background: palette(highlight);
}}
{_selectors(_PRIMARY, ":enabled")},
{_selectors(_PRIMARY, ":enabled:checked")} {{
    color: palette(base);
    background: palette(link);
    border-color: palette(link);
    font-weight: 600;
}}
{_selectors(_PRIMARY, ":enabled:hover")} {{
    color: palette(base);
    background: palette(link);
    border-color: palette(text);
}}
{_selectors(_PRIMARY, ":enabled:pressed")} {{
    color: palette(base);
    background: palette(text);
    border-color: palette(text);
}}
{_selectors(_DESTRUCTIVE, ":enabled")},
{_selectors(_DESTRUCTIVE, ":enabled:hover")} {{
    color: palette(bright-text);
    border-color: palette(bright-text);
}}
QPushButton[tbComponentKind="button"][tbSemanticState="warning"]:enabled {{
    color: palette(dark);
    background: palette(midlight);
    border-color: palette(dark);
    font-weight: 600;
}}
QPushButton[tbComponentKind="button"][tbSemanticState="warning"]:enabled:hover {{
    color: palette(dark);
    background: palette(light);
    border-color: palette(dark);
}}
QPushButton[tbComponentKind="button"][tbSemanticState="success"][tbStageAction="true"]:enabled,
QToolButton[tbComponentKind="button"][tbSemanticState="success"][tbStageAction="true"]:enabled {{
    color: palette(base);
    background: palette(link-visited);
    border-color: palette(link-visited);
    font-weight: 600;
}}
QPushButton[tbComponentKind="button"][tbSemanticState="success"][tbStageAction="true"]:enabled:hover,
QToolButton[tbComponentKind="button"][tbSemanticState="success"][tbStageAction="true"]:enabled:hover {{
    color: palette(base);
    background: palette(link-visited);
    border-color: palette(text);
}}
QPushButton[tbComponentKind="button"][tbSemanticState="success"][tbStageAction="true"]:enabled:pressed,
QToolButton[tbComponentKind="button"][tbSemanticState="success"][tbStageAction="true"]:enabled:pressed {{
    color: palette(base);
    background: palette(text);
    border-color: palette(text);
}}
QToolButton[tbSplitTrigger="true"] {{
    min-width: 24px;
    max-width: 28px;
    padding: 0 4px;
}}
QToolButton[tbSplitTrigger="true"]::menu-indicator {{
    image: none;
    width: 0;
}}
QPushButton[tbInlineAction="true"] {{
    min-height: 22px;
    padding: 1px 8px;
    font-size: 9pt;
}}
QPushButton[tbHeaderSelector="true"] {{
    color: palette(text);
    background: transparent;
    border: 1px solid transparent;
    border-radius: {radius}px;
    min-height: {height}px;
    padding: 0 8px;
}}
QPushButton[tbHeaderSelector="true"]:enabled:hover {{
    background: palette(light);
    border-color: palette(mid);
}}
QPushButton[tbHeaderSelector="true"]:enabled:pressed {{
    background: palette(highlight);
    border-color: palette(link);
}}
QPushButton[tbHeaderSelector="true"]:enabled:focus {{
    border-color: palette(link);
}}
{_selectors(_BUTTONS + _PRIMARY + _DESTRUCTIVE, ":enabled:focus")} {{
    border-color: palette(text);
}}
{_selectors(_BUTTONS + _PRIMARY + _DESTRUCTIVE, ":disabled")} {{
    color: palette(shadow);
    background: palette(button);
    border-color: palette(mid);
    font-weight: 400;
}}
QToolButton#tbCheckUpdateButton {{
    font-family: "Microsoft YaHei UI";
    font-weight: 400;
}}
QFrame#tbDialogHeaderBar {{
    background: palette(base);
    border: 0;
    border-bottom: 1px solid palette(mid);
}}
QFrame#tbDialogFooterBar {{
    background: palette(base);
    border: 0;
    border-top: 1px solid palette(mid);
}}
QFrame[tbSectionDivider="true"] {{
    background: palette(mid);
    border: 0;
    min-height: 1px;
    max-height: 1px;
}}
QLabel[tbSectionHeading="true"] {{
    color: palette(text);
    font-weight: 600;
}}
QFrame[tbEmptySurface="true"] {{
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius_large}px;
}}
""".strip()
