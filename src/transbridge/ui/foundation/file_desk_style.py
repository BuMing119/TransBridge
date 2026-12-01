# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme-aware surfaces and cards for the simple-mode file workspace."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtGui import QColor

if TYPE_CHECKING:
    from .theme_service import ThemeSnapshot


def compile_file_desk_style(snapshot: ThemeSnapshot) -> str:
    """Compile styles for the simple-mode workspace aligned with the start-center design language."""

    tokens = snapshot.tokens
    color = tokens.semantic.focus
    accent = QColor(color.red, color.green, color.blue)
    hue, saturation, lightness, _ = accent.getHsl()
    end = QColor.fromHsl((hue + 16) % 360, saturation, lightness).name()
    base = snapshot.palette.base().color().name()
    tint = snapshot.palette.light().color().name()
    body_size = tokens.primitives.typography.body_size
    small_size = tokens.primitives.typography.small_size
    radius = round(tokens.primitives.radii.md)
    gradient = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {accent.name()}, stop:1 {end})"
    return f"""
QWidget#fileDesk QLabel, QWidget#fileDesk QPushButton, QListWidget#fileDeskRecentList {{
    font-family: "Microsoft YaHei UI";
}}
QLabel#fileDeskBrandTile {{
    background: {gradient};
    border-radius: 12px;
}}
QLabel#fileDeskTitle {{
    color: palette(text);
    font-size: {body_size + 8:g}pt;
    font-weight: bold;
}}
QLabel[fileDeskSectionHeading="true"] {{
    color: palette(shadow);
    font-size: {small_size:g}pt;
    font-weight: 600;
}}
QFrame#fileDeskSourceCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {base}, stop:0.45 {base}, stop:1 {tint});
    border: 1px solid palette(mid);
    border-radius: 16px;
}}
QFrame#fileDeskSourceCard[fileDeskEmpty="true"] {{
    background: palette(base);
    border: 2px dashed palette(mid);
    border-radius: 16px;
}}
QFrame#fileDeskSourceCard[fileDeskEmpty="true"]:hover {{
    background: palette(light);
    border-color: palette(link);
}}
QLabel#fileDeskExtBadge {{
    background: palette(light);
    color: palette(link);
    border: 1px solid palette(mid);
    border-radius: 12px;
    font-size: {body_size + 1:g}pt;
    font-weight: 700;
}}
QLabel#fileDeskDropIcon {{
    background: palette(light);
    border: 1px solid palette(mid);
    border-radius: 14px;
}}
QLabel#fileDeskName {{
    color: palette(text);
    font-size: {body_size + 6:g}pt;
    font-weight: bold;
}}
QLabel#fileDeskDropTitle {{
    color: palette(text);
    font-size: {body_size + 3:g}pt;
    font-weight: 600;
}}
QLabel#fileDeskDirtyBadge {{
    background: palette(midlight);
    color: palette(dark);
    border-radius: 8px;
    padding: 2px 8px;
    font-size: {small_size:g}pt;
    font-weight: 600;
}}
QLabel#fileDeskPathChip {{
    background: palette(midlight);
    color: palette(shadow);
    border-radius: 6px;
    padding: 2px 7px;
    font-family: Consolas, monospace;
    font-size: {small_size:g}pt;
}}
QFrame#fileDeskExportCard,
QFrame#fileDeskCollabCard,
QFrame#fileDeskFeedback {{
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: 14px;
}}
QPushButton[fileDeskActionCard="true"] {{
    color: palette(text);
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: 14px;
    padding: 0;
    text-align: left;
}}
QPushButton[fileDeskActionCard="true"][fileDeskEmphasized="true"]:enabled {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {base}, stop:1 {tint});
    border: 2px solid palette(link);
}}
QPushButton[fileDeskActionCard="true"]:enabled:hover,
QPushButton[fileDeskActionCard="true"][fileDeskEmphasized="true"]:enabled:hover {{
    background: palette(light);
    border-color: palette(link);
}}
QPushButton[fileDeskActionCard="true"]:enabled:focus,
QPushButton[fileDeskActionCard="true"][fileDeskEmphasized="true"]:enabled:focus {{
    border: 2px solid palette(link);
}}
QPushButton[fileDeskActionCard="true"]:pressed {{
    background: palette(highlight);
}}
QPushButton[fileDeskActionCard="true"]:disabled {{
    background: palette(window);
    border-color: palette(mid);
}}
QLabel[fileDeskCardIcon="true"] {{
    background: palette(light);
    border-radius: 10px;
}}
QLabel[fileDeskCardIcon="true"][fileDeskEmphasized="true"] {{
    background: {gradient};
}}
QLabel[fileDeskCardTitle="true"] {{
    color: palette(text);
    font-size: {body_size + 1:g}pt;
    font-weight: 600;
}}
QLabel[fileDeskCardDetail="true"] {{
    color: palette(shadow);
    font-size: {small_size:g}pt;
    padding-bottom: 2px;
}}
QPushButton[fileDeskUtility="true"],
QPushButton[fileDeskLink="true"] {{
    color: palette(shadow);
    background: transparent;
    border: 1px solid transparent;
    border-radius: {radius}px;
    padding: 4px 8px;
}}
QPushButton[fileDeskLink="true"] {{
    color: palette(link);
    font-weight: 600;
}}
QPushButton[fileDeskUtility="true"]:enabled:hover,
QPushButton[fileDeskLink="true"]:enabled:hover {{
    color: palette(link);
    background: palette(light);
    border-color: palette(mid);
}}
QPushButton[fileDeskUtility="true"]:enabled:focus,
QPushButton[fileDeskLink="true"]:enabled:focus {{
    border-color: palette(link);
}}
QPushButton#fileDesk_recent_menu {{
    padding-right: 22px;
}}
QPushButton#fileDesk_recent_menu::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 6px;
}}
QPushButton#fileDesk_source_switcher {{
    color: palette(text);
    background: palette(midlight);
    border: 1px solid palette(mid);
    border-radius: 9px;
    padding: 2px 20px 2px 10px;
    font-size: {small_size:g}pt;
    font-weight: 600;
}}
QPushButton#fileDesk_source_switcher:enabled:hover {{
    color: palette(link);
    background: palette(light);
    border-color: palette(link);
}}
QPushButton#fileDesk_source_switcher:enabled:focus {{
    border-color: palette(link);
}}
QPushButton#fileDesk_source_switcher::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 6px;
}}
QPushButton#fileDesk_source[tbSemanticState="primary"]:enabled,
QPushButton#fileDesk_export[tbSemanticState="primary"]:enabled {{
    background: {gradient};
    color: palette(base);
    border: 1px solid palette(link);
    border-radius: {radius}px;
    padding: 5px 16px;
    font-weight: bold;
}}
QPushButton#fileDesk_source[tbSemanticState="primary"]:enabled:hover,
QPushButton#fileDesk_export[tbSemanticState="primary"]:enabled:hover {{
    background: palette(link);
    border-color: palette(text);
}}
QPushButton#fileDesk_source[tbSemanticState="primary"]:enabled:focus,
QPushButton#fileDesk_export[tbSemanticState="primary"]:enabled:focus {{
    border: 2px solid palette(text);
}}
QListWidget#fileDeskRecentList {{
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: 14px;
    padding: 2px;
    outline: 0;
}}
QListWidget#fileDeskRecentList::item:hover,
QListWidget#fileDeskRecentList::item:selected {{
    background: palette(light);
    color: palette(text);
}}
""".strip()


__all__ = ["compile_file_desk_style"]
