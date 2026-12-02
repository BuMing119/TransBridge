# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Palette-driven surface, navigation, card and input styles for the ParaTranz panel."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .theme_service import ThemeSnapshot


def compile_paratranz_panel_style(snapshot: ThemeSnapshot) -> str:
    """Compile ParaTranz-specific QSS rules without overriding widget font sizes."""

    primitive = snapshot.tokens.primitives
    radius = round(primitive.radii.md)
    radius_large = round(primitive.radii.lg)
    control_height = round(primitive.sizes.control_height)
    return f"""
QGroupBox[tbParaTranzCard="true"],
QFrame[tbParaTranzCard="true"] {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius_large}px;
}}
QGroupBox[tbParaTranzCard="true"] {{
    margin-top: 10px;
    padding: 14px 12px 10px 12px;
    font-weight: 600;
}}
QGroupBox[tbParaTranzCard="true"]::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    background: palette(base);
    color: palette(text);
}}
QFrame[tbParaTranzKpiTile="true"] {{
    color: palette(text);
    background: palette(alternate-base);
    border: 1px solid palette(mid);
    border-radius: {radius}px;
}}
QLabel[tbParaTranzChip="true"] {{
    color: palette(text);
    background: palette(midlight);
    border: 1px solid palette(mid);
    border-radius: 9px;
    padding: 2px 8px;
}}
QLabel[tbParaTranzChip="true"][tbSemanticState="info"] {{
    color: palette(link);
    background: palette(light);
    border-color: palette(link);
    font-weight: 600;
}}
QLabel[tbParaTranzHeading="true"] {{
    color: palette(text);
    font-weight: 650;
}}
QLabel[tbParaTranzKpiValue="true"] {{
    color: palette(text);
    font-weight: 700;
}}
QLabel[tbParaTranzMuted="true"] {{
    color: palette(shadow);
}}

QTabBar[tbParaTranzNav="primary"]::tab {{
    color: palette(shadow);
    background: transparent;
    border: 0;
    border-bottom: 2px solid transparent;
    padding: 6px 12px;
    margin-right: 4px;
}}
QTabBar[tbParaTranzNav="primary"]::tab:hover {{
    color: palette(text);
}}
QTabBar[tbParaTranzNav="primary"]::tab:selected {{
    color: palette(link);
    border-bottom-color: palette(link);
    font-weight: 600;
}}
QTabBar[tbParaTranzNav="primary"]::tab:disabled {{
    color: palette(shadow);
}}

QTabBar[tbParaTranzNav="secondary"],
QTabBar[tbParaTranzSegmented="true"] {{
    background: palette(midlight);
    border: 1px solid palette(mid);
    border-radius: {radius}px;
}}
QTabBar[tbParaTranzNav="secondary"]::tab,
QTabBar[tbParaTranzSegmented="true"]::tab {{
    color: palette(shadow);
    background: transparent;
    border: 1px solid transparent;
    border-radius: {max(4, radius - 2)}px;
    padding: 4px 8px;
    margin: 2px;
}}
QTabBar[tbParaTranzNav="secondary"]::tab:hover,
QTabBar[tbParaTranzSegmented="true"]::tab:hover {{
    color: palette(text);
    background: palette(light);
}}
QTabBar[tbParaTranzNav="secondary"]::tab:selected,
QTabBar[tbParaTranzSegmented="true"]::tab:selected {{
    color: palette(link);
    background: palette(base);
    border-color: palette(mid);
    font-weight: 600;
}}

QTabWidget[tbParaTranzSubTabs="true"]::pane {{
    border: 0;
    background: transparent;
}}
QTabWidget[tbParaTranzSubTabs="true"] > QTabBar::tab {{
    color: palette(shadow);
    background: transparent;
    border: 0;
    border-bottom: 2px solid transparent;
    padding: 5px 12px;
    margin-right: 4px;
}}
QTabWidget[tbParaTranzSubTabs="true"] > QTabBar::tab:hover {{
    color: palette(text);
}}
QTabWidget[tbParaTranzSubTabs="true"] > QTabBar::tab:selected {{
    color: palette(link);
    border-bottom-color: palette(link);
    font-weight: 600;
}}

QListWidget[tbParaTranzList="true"] {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius_large}px;
    padding: 4px;
    outline: 0;
}}
QListWidget[tbParaTranzList="true"]::item {{
    border-radius: {radius}px;
    padding: 4px 6px;
}}
QListWidget[tbParaTranzList="true"]::item:hover {{
    background: palette(light);
}}
QListWidget[tbParaTranzList="true"]::item:selected {{
    color: palette(text);
    background: palette(light);
}}

QTextEdit[tbComponentKind="input"],
QDateEdit[tbComponentKind="input"] {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: {radius}px;
    padding: 4px 8px;
    selection-background-color: palette(highlight);
    selection-color: palette(highlighted-text);
}}
QDateEdit[tbComponentKind="input"] {{
    min-height: {control_height - 2}px;
    padding: 0 8px;
}}
QTextEdit[tbComponentKind="input"]:focus,
QDateEdit[tbComponentKind="input"]:focus {{
    border: 1px solid palette(link);
}}
QTextEdit[tbComponentKind="input"][readOnly="true"] {{
    background: palette(alternate-base);
}}
""".strip()


__all__ = ["compile_paratranz_panel_style"]
