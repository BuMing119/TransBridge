# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Nexus desktop surfaces, using the start center's palette and scale."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .theme_service import ThemeSnapshot


def compile_nexus_style(snapshot: ThemeSnapshot) -> str:
    size = snapshot.tokens.primitives.typography.body_size
    return f"""
QWidget[tbNexusPage="true"] QLabel, QWidget[tbNexusPage="true"] QPushButton,
QTabBar#nexusNavigation::tab {{
    font-family: "Microsoft YaHei UI";
}}
QTabWidget#nexusWorkspace::pane {{
    background: palette(window); border: 0;
}}
QTabBar#nexusNavigation::tab {{
    background: transparent; color: palette(shadow); padding: 9px 14px;
    margin-right: 4px; border-bottom: 2px solid transparent;
}}
QTabBar#nexusNavigation::tab:hover {{ background: palette(light); color: palette(text); }}
QTabBar#nexusNavigation::tab:selected {{
    color: palette(link); font-weight: bold; border-bottom-color: palette(link);
}}
QTabBar#nexusNavigation::tab:focus {{ background: palette(light); }}
QTabBar#nexusNavigation[tbNexusCompact="true"]::tab {{ padding: 8px; margin-right: 1px; }}
QLabel[tbNexusTitle="true"] {{
    color: palette(text); font-size: {size + 8:g}pt; font-weight: bold;
}}
QFrame[tbNexusPanel="section"], QFrame[tbNexusPanel="hero"] {{
    background: palette(base); border: 1px solid palette(mid); border-radius: 14px;
}}
QFrame[tbNexusPanel="hero"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 palette(base), stop:0.4 palette(base),
                                stop:1 palette(light));
    border-radius: 16px;
}}
QLabel[tbNexusTile="true"] {{
    background: palette(light); border-radius: 10px;
}}
QLabel[tbNexusBadge="true"] {{
    background: palette(midlight); padding: 3px 9px 3px 19px;
    border-radius: 10px; font-size: {size - 1:g}pt; font-weight: 600;
}}
QLabel[tbNexusBadge="true"][tbSemanticState="default"] {{ color: palette(shadow); }}
QLabel[tbNexusBadge="true"][tbSemanticState="info"] {{ background: palette(light); }}
"""
