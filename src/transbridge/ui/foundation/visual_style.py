# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compile one application-wide Qt stylesheet from a validated theme snapshot."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .control_visual_style import compile_control_visual_styles
from .file_desk_style import compile_file_desk_style
from .start_center_style import compile_start_center_style
from .task_visual_style import compile_task_visual_styles

if TYPE_CHECKING:
    from .theme_service import ThemeSnapshot


class _CssColor:
    def __init__(self, role: str) -> None:
        self.canonical = f"palette({role})"


def compile_application_stylesheet(snapshot: ThemeSnapshot) -> str:
    """Build the single visual skin owned and reapplied by ``ThemeService``."""

    primitive = snapshot.tokens.primitives
    window = _CssColor("window")
    surface = _CssColor("base")
    text = _CssColor("text")
    muted = _CssColor("shadow")
    border = _CssColor("mid")
    focus = _CssColor("link")
    selection = _CssColor("highlight")
    selection_text = _CssColor("highlighted-text")
    disabled_text = _CssColor("text")
    success = _CssColor("link-visited")
    info = _CssColor("link")
    warning = _CssColor("dark")
    error = _CssColor("bright-text")
    subtle_border = _CssColor("mid")
    control_hover = _CssColor("light")
    nav_selected = _CssColor("light")
    row_alternate = _CssColor("alternate-base")
    header_surface = _CssColor("midlight")
    selected_row = _CssColor("highlight")
    selected_row_text = _CssColor("highlighted-text")
    progress_track = _CssColor("midlight")
    radius = round(primitive.radii.md)
    radius_large = round(primitive.radii.lg)
    control_height = round(primitive.sizes.control_height)
    body_size = primitive.typography.body_size
    small_size = primitive.typography.small_size
    family = primitive.typography.families[0]

    return f"""
QWidget {{
    color: {text.canonical};
    font-family: "{family}";
    font-size: {body_size:g}pt;
}}
QMainWindow, QDialog, QWidget#tbWorkspaceShell, QWidget#tbWorkbench {{
    background: {window.canonical};
}}
QToolTip {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius}px;
    padding: 6px 8px;
}}

QFrame#tbNavigationRail {{
    background: {surface.canonical};
    border: 0;
    border-right: 1px solid {subtle_border.canonical};
}}
QToolButton[tbNavItem="true"] {{
    color: {text.canonical};
    background: transparent;
    border: 0;
    border-left: 3px solid transparent;
    border-radius: {radius}px;
    min-height: 48px;
    padding: 4px 12px;
    text-align: left;
}}
QToolButton[tbNavItem="true"]:hover {{
    color: {focus.canonical};
    background: {control_hover.canonical};
}}
QToolButton[tbNavItem="true"]:checked {{
    color: {focus.canonical};
    background: {nav_selected.canonical};
    border-left: 3px solid {focus.canonical};
    font-weight: 600;
}}
QToolButton[tbNavIntent="true"]:hover {{
    color: {focus.canonical};
    background: {header_surface.canonical};
    border-left: 3px solid {subtle_border.canonical};
}}
QToolButton[tbNavIntent="true"]:pressed {{
    background: {nav_selected.canonical};
    border-left-color: {focus.canonical};
}}

QFrame#terminologyWorkbenchSurface {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 0;
    border-radius: 0;
}}
QFrame#terminologyHeader {{
    background: {surface.canonical};
    border: 0;
    border-bottom: 1px solid {subtle_border.canonical};
}}
QLabel[tbTerminologyBrandTitle="true"] {{
    color: {text.canonical};
    font-size: 15pt;
    font-weight: 650;
}}
QLabel[tbTerminologyProjectTitle="true"] {{
    color: {text.canonical};
    font-size: 12pt;
    font-weight: 600;
}}
QFrame#terminologyTopNavigation {{
    background: transparent;
    border: 0;
}}
QToolButton[tbTerminologyCompactNav="true"] {{
    color: {text.canonical};
    background: transparent;
    border: 0;
    border-radius: {radius}px;
    min-height: 32px;
    padding: 0 12px;
    font-size: 10pt;
}}
QToolButton[tbTerminologyCompactNav="true"]:hover {{
    color: {focus.canonical};
    background: {control_hover.canonical};
}}
QToolButton[tbTerminologyCompactNav="true"]:checked {{
    color: {focus.canonical};
    background: {nav_selected.canonical};
    font-weight: 600;
}}
QStackedWidget#terminologyObjectPages {{
    background: {surface.canonical};
    border: 0;
}}
QLabel[tbTerminologyPageTitle="true"] {{
    color: {text.canonical};
    font-size: 22pt;
    font-weight: 650;
}}
QLabel[tbTerminologySectionTitle="true"] {{
    color: {text.canonical};
    font-size: 14pt;
    font-weight: 600;
}}
QLabel[tbTerminologyMetric="true"] {{
    color: {text.canonical};
    font-size: 20pt;
    font-weight: 650;
}}
QFrame[tbTerminologyCard="true"] {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius_large}px;
}}
QFrame[tbTerminologySoftCard="true"] {{
    color: {text.canonical};
    background: {row_alternate.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius_large}px;
}}
QFrame[tbTerminologyAlert="true"] {{
    color: {warning.canonical};
    background: {header_surface.canonical};
    border: 1px solid {warning.canonical};
    border-radius: {radius_large}px;
}}
QFrame[tbTerminologyListRow="true"] {{
    background: transparent;
    border: 0;
    border-bottom: 1px solid {header_surface.canonical};
}}
QPushButton[tbTerminologyFilter="true"] {{
    color: {muted.canonical};
    background: transparent;
    border: 0;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    min-height: {control_height}px;
    padding: 0 12px;
}}
QPushButton[tbTerminologyFilter="true"]:checked {{
    color: {focus.canonical};
    border-bottom-color: {focus.canonical};
    font-weight: 600;
}}
QPushButton#tbNavigationUser {{
    color: {text.canonical};
    background: transparent;
    border: 0;
    border-top: 1px solid {subtle_border.canonical};
    border-radius: {radius}px;
    padding: 0;
    text-align: left;
}}
QPushButton#tbNavigationUser:hover, QPushButton#tbNavigationUser:focus {{
    background: {control_hover.canonical};
    border-top-color: {focus.canonical};
}}
QPushButton#tbNavigationUser:pressed {{
    background: {nav_selected.canonical};
}}
QLabel[tbSecondary="true"] {{ color: {muted.canonical}; }}
QLabel[tbAvatar="true"] {{
    color: {focus.canonical};
    background: {header_surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: 16px;
    font-weight: 600;
}}
QLabel[tbConnectionState="online"] {{ color: {success.canonical}; }}
QLabel[tbConnectionState="local"] {{ color: {muted.canonical}; }}
QLabel[tbConnectionState="offline"] {{ color: {error.canonical}; }}

QMenuBar[tbComponentKind="menu"] {{
    color: {text.canonical};
    background: {header_surface.canonical};
    border: 0;
    border-bottom: 1px solid {subtle_border.canonical};
    padding: 2px 6px;
    spacing: 2px;
}}
QMenuBar[tbComponentKind="menu"]::item {{
    color: {text.canonical};
    background: transparent;
    border-radius: {radius}px;
    padding: 5px 9px;
}}
QMenuBar[tbComponentKind="menu"]::item:selected {{
    color: {focus.canonical};
    background: {control_hover.canonical};
}}
QMenuBar[tbComponentKind="menu"]::item:pressed {{
    color: {focus.canonical};
    background: {nav_selected.canonical};
}}

*[tbComponentKind="card"], *[tbComponentKind="notification"], QFrame#tbTableSurface {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius_large}px;
}}
*[tbComponentKind="notification"] {{
    background: {header_surface.canonical};
}}

{compile_task_visual_styles(snapshot)}

{compile_control_visual_styles(snapshot)}

{compile_start_center_style(snapshot)}

{compile_file_desk_style(snapshot)}
QPushButton[tbProjectOpenMode="true"] {{
    min-height: 88px;
    max-height: 88px;
    padding: 0;
    text-align: left;
}}
QPushButton[tbProjectOpenMode="true"] QLabel[tbProjectOpenModeTitle="true"] {{
    font-size: 12pt;
    font-weight: 600;
}}
QPushButton[tbProjectOpenMode="true"] QLabel[tbProjectOpenModeDescription="true"] {{
    font-size: 9.5pt;
}}

/* Menu-style popups ignore maxVisibleItems; use bounded, scrollable lists. */
QComboBox {{
    combobox-popup: 0;
    qproperty-maxVisibleItems: 12;
}}
QLineEdit[tbComponentKind="input"], QComboBox[tbComponentKind="input"],
QSpinBox[tbComponentKind="input"], QDoubleSpinBox[tbComponentKind="input"] {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius}px;
    min-height: {control_height - 2}px;
    padding: 0 10px;
    selection-background-color: {selection.canonical};
    selection-color: {selection_text.canonical};
}}
QLineEdit[tbComponentKind="input"]:focus, QComboBox[tbComponentKind="input"]:focus,
QSpinBox[tbComponentKind="input"]:focus, QDoubleSpinBox[tbComponentKind="input"]:focus {{
    border: 1px solid {focus.canonical};
}}
QPlainTextEdit[tbComponentKind="input"] {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius}px;
    padding: 4px 6px;
    selection-background-color: {selection.canonical};
    selection-color: {selection_text.canonical};
}}
QPlainTextEdit[tbComponentKind="input"]:focus {{
    border: 1px solid {focus.canonical};
}}
QPlainTextEdit[tbComponentKind="input"][tbReadOnlyField="true"] {{
    color: {text.canonical};
    background: {header_surface.canonical};
}}
QLabel[tbStageBadge="true"] {{
    color: {muted.canonical};
    background: {header_surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: 10px;
    padding: 1px 8px;
    font-size: {small_size:g}pt;
    font-weight: 600;
}}
QLabel[tbStageBadge="true"][tbSemanticState="success"] {{
    color: {success.canonical};
    border-color: {success.canonical};
}}
QLabel[tbStageBadge="true"][tbSemanticState="info"] {{
    color: {info.canonical};
    border-color: {info.canonical};
}}
QLabel[tbStageBadge="true"][tbSemanticState="warning"] {{
    color: {warning.canonical};
    border-color: {warning.canonical};
}}
QComboBox[tbComponentKind="input"]::drop-down {{
    border: 0;
    width: 24px;
}}
QComboBox[tbComponentKind="input"]::down-arrow {{
    image: none;
    width: 0;
    height: 0;
}}
QComboBox QAbstractItemView {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 1px solid {subtle_border.canonical};
    selection-background-color: {selected_row.canonical};
    selection-color: {selected_row_text.canonical};
    outline: 0;
}}

QPushButton[tbSummaryItem="true"] {{
    color: {muted.canonical};
    background: transparent;
    border: 1px solid transparent;
    border-radius: 12px;
    min-height: 24px;
    padding: 2px 12px;
}}
QPushButton[tbSummaryItem="true"]:hover {{ background: {control_hover.canonical}; }}
QPushButton[tbSummaryItem="true"]:checked {{
    color: {focus.canonical};
    background: {nav_selected.canonical};
    border-color: {subtle_border.canonical};
    font-weight: 600;
}}
QPushButton[tbSummaryItem="true"]:focus {{ border-color: {focus.canonical}; }}
QPushButton[tbSummaryItem="true"]:disabled {{ color: {disabled_text.canonical}; }}

QPushButton[tbRemoteTargetPill="true"] {{
    color: {muted.canonical};
    background: transparent;
    border: 1px solid transparent;
    border-radius: {radius}px;
    min-height: {control_height - 2}px;
    padding: 0;
}}
QPushButton[tbRemoteTargetPill="true"]:enabled:hover {{
    background: {control_hover.canonical};
    border-color: {subtle_border.canonical};
}}
QPushButton[tbRemoteTargetPill="true"]:enabled:pressed {{
    background: {selection.canonical};
    border-color: {subtle_border.canonical};
}}
QPushButton[tbRemoteTargetPill="true"][tbKeyboardFocus="true"]:enabled:focus {{
    border-color: {focus.canonical};
}}
QPushButton[tbRemoteTargetPill="true"][tbSemanticState="error"] {{
    border-color: {error.canonical};
}}
QPushButton[tbRemoteTargetPill="true"][tbSemanticState="error"]:enabled:hover {{
    border-color: {error.canonical};
}}
QFrame[tbRemoteTargetDot="true"] {{
    background: {muted.canonical};
    border: 0;
    border-radius: 3px;
}}
QFrame[tbRemoteTargetDot="true"][tbSemanticState="success"] {{ background: {success.canonical}; }}
QFrame[tbRemoteTargetDot="true"][tbSemanticState="warning"] {{ background: {warning.canonical}; }}
QFrame[tbRemoteTargetDot="true"][tbSemanticState="error"] {{ background: {error.canonical}; }}
QFrame[tbRemoteTargetDot="true"][tbSemanticState="info"] {{ background: {info.canonical}; }}
QLabel[tbRemoteTargetLabel="true"] {{
    color: {muted.canonical};
    background: transparent;
    font-size: {small_size:g}pt;
}}
QLabel[tbRemoteTargetLabel="true"][tbTargetBound="true"] {{
    color: {text.canonical};
}}
QLabel[tbRemoteTargetLabel="true"][tbSemanticState="error"] {{
    color: {error.canonical};
}}
QLabel[tbRemoteTargetStatus="true"] {{
    color: {muted.canonical};
    background: transparent;
    font-size: {small_size:g}pt;
}}
QLabel[tbRemoteTargetStatus="true"][tbSemanticState="warning"] {{ color: {warning.canonical}; }}
QLabel[tbRemoteTargetStatus="true"][tbSemanticState="error"] {{ color: {error.canonical}; }}
QLabel[tbRemoteTargetStatus="true"][tbSemanticState="info"] {{ color: {info.canonical}; }}

QLabel[tbCountBadge="true"] {{
    color: {muted.canonical};
    background: {header_surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: 9px;
    padding: 1px 6px;
    font-size: {small_size:g}pt;
}}

QFrame#tbSelectionActionsBar {{
    background: {nav_selected.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius}px;
}}

QProgressBar[tbTableProgress="true"] {{
    min-height: 3px;
    max-height: 3px;
    border: 0;
    border-radius: 0;
    background: transparent;
}}
QProgressBar[tbTableProgress="true"]::chunk {{
    background: {focus.canonical};
    border-radius: 0;
}}

QPushButton[tbComponentKind="badge"] {{
    color: {muted.canonical};
    background: {header_surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: 10px;
    min-height: 20px;
    padding: 1px 9px;
}}
QPushButton[tbComponentKind="badge"]:checked {{
    color: {focus.canonical};
    background: {nav_selected.canonical};
    border-color: {focus.canonical};
}}

QTableView[tbComponentKind="table"] {{
    color: {text.canonical};
    background: {surface.canonical};
    alternate-background-color: {row_alternate.canonical};
    border: 0;
    border-radius: 0;
    gridline-color: {subtle_border.canonical};
    selection-background-color: {selected_row.canonical};
    selection-color: {selected_row_text.canonical};
    outline: 0;
}}
QTableView[tbComponentKind="table"]::item {{
    border: 0;
    border-bottom: 1px solid {header_surface.canonical};
    padding: 3px 8px;
}}
QTableView[tbComponentKind="table"]::item:selected {{
    color: {selected_row_text.canonical};
    background: {selected_row.canonical};
}}
QTableView[tbComponentKind="table"] QHeaderView::section {{
    color: {muted.canonical};
    background: {header_surface.canonical};
    border: 0;
    border-right: 1px solid {subtle_border.canonical};
    border-bottom: 1px solid {subtle_border.canonical};
    padding: 7px 8px;
    font-size: {small_size:g}pt;
    font-weight: 600;
}}

QMenu {{
    color: {text.canonical};
    background: {surface.canonical};
    border: 1px solid {subtle_border.canonical};
    border-radius: {radius}px;
    padding: 6px;
}}
QMenu::item {{ padding: 7px 28px 7px 10px; border-radius: {radius}px; }}
QMenu::item:selected:enabled {{ color: {focus.canonical}; background: {selected_row.canonical}; }}
QMenu::item:selected:disabled {{ color: {disabled_text.canonical}; background: {selected_row.canonical}; }}
QMenu::separator {{ height: 1px; background: {subtle_border.canonical}; margin: 5px 8px; }}

QProgressBar[tbComponentKind="progress"] {{
    color: {text.canonical};
    background: {progress_track.canonical};
    border: 0;
    border-radius: 4px;
    min-height: 7px;
}}
QProgressBar[tbComponentKind="progress"]::chunk {{
    background: {focus.canonical};
    border-radius: 4px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 12px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {border.canonical};
    min-height: 30px;
    border-radius: 4px;
    margin: 2px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

QLabel[tbSemanticState="success"] {{ color: {success.canonical}; }}
QLabel[tbSemanticState="warning"] {{ color: {warning.canonical}; }}
QLabel[tbSemanticState="error"] {{ color: {error.canonical}; }}
QLabel[tbSemanticState="info"] {{ color: {info.canonical}; }}
""".strip()


__all__ = ["compile_application_stylesheet"]
