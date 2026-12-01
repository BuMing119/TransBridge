# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme-specific surfaces for the desktop start center."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtGui import QColor

from .start_creation_style import START_CREATION_STYLE

if TYPE_CHECKING:
    from .theme_service import ThemeSnapshot


def compile_start_center_style(snapshot: ThemeSnapshot) -> str:
    tokens = snapshot.tokens
    color = tokens.semantic.focus
    accent = QColor(color.red, color.green, color.blue)
    hue, saturation, lightness, _ = accent.getHsl()
    end = QColor.fromHsl((hue + 16) % 360, saturation, lightness).name()
    base = snapshot.palette.base().color().name()
    tint = snapshot.palette.light().color().name()
    size = tokens.primitives.typography.body_size
    gradient = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {accent.name()}, stop:1 {end})"
    return f"""
QWidget#startCenterLanding QLabel, QWidget#startCenterLanding QPushButton, QListWidget#startCenterProjectList {{
    font-family: "Microsoft YaHei UI";
}}
QLabel#startCenterTitle, QLabel#startCenterProjectTitle {{
    color: palette(text); font-size: {size + 8:g}pt; font-weight: bold;
}}
QLabel[tbStartPanelHeading="true"] {{ color: palette(text); font-size: {size + 2:g}pt; font-weight: bold; }}
QLabel#startBrandTile {{ background: {gradient}; border-radius: 12px; }}
QLabel#startVersionTag, QLabel#startProjectCount {{
    background: palette(midlight); color: palette(shadow); padding: 2px 7px; border-radius: 8px;
    font-size: {size - 1:g}pt;
}}
QFrame#startCenterCurrent {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {base}, stop:0.4 {base}, stop:1 {tint});
    border: 1px solid palette(mid); border-radius: 16px;
}}
QLabel#startCurrentBadge, QLabel#startFolderTile {{
    background: palette(light); color: palette(link); border: 1px solid palette(mid); border-radius: 10px;
}}
QLabel#startCurrentBadge {{ padding: 2px 8px; font-size: {size - 1:g}pt; }}
QLabel#startSourceChip {{
    background: palette(midlight); color: palette(text); border-radius: 4px; padding: 2px 6px;
    font-family: Consolas, monospace; font-size: {size - 1:g}pt;
}}
QPushButton#startCenterContinue:enabled {{
    background: {gradient}; color: palette(base); padding: 4px 14px; border-radius: 8px;
    border: 1px solid palette(link); font-weight: bold;
}}
QPushButton#startCenterContinue:focus {{ border: 2px solid palette(text); }}
QPushButton#startCenterContinue:enabled:hover {{ background: palette(link); }}
QPushButton[tbStartUtility="true"], QPushButton[tbStartBrowse="true"] {{
    color: palette(shadow); background: transparent; border: 1px solid transparent; padding: 3px 4px;
}}
QPushButton[tbStartBrowse="true"] {{ color: palette(link); }}
QPushButton[tbStartUtility="true"]:enabled:hover, QPushButton[tbStartBrowse="true"]:enabled:hover {{
    background: palette(light); border-color: palette(mid);
}}
QPushButton[tbStartUtility="true"]:enabled:focus, QPushButton[tbStartBrowse="true"]:enabled:focus {{
    border-color: palette(link);
}}
QListWidget#startCenterProjectList {{
    background: palette(base); border: 1px solid palette(mid); border-radius: 14px; padding: 2px;
}}
QListWidget#startCenterProjectList::item:hover, QListWidget#startCenterProjectList::item:selected {{
    background: palette(light); color: palette(text);
}}
{START_CREATION_STYLE}
"""
