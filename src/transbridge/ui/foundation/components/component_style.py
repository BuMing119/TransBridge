# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from enum import StrEnum

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget


class ComponentKind(StrEnum):
    BUTTON = "button"
    INPUT = "input"
    CARD = "card"
    DIALOG = "dialog"
    TABLE = "table"
    LABEL = "label"
    BADGE = "badge"
    TOOLTIP = "tooltip"
    EMPTY_STATE = "empty-state"
    PROGRESS = "progress"
    NOTIFICATION = "notification"
    FOCUS = "focus"
    MENU = "menu"
    TABS = "tabs"


class ComponentDensity(StrEnum):
    DEFAULT = "default"
    COMPACT = "compact"


class SemanticState(StrEnum):
    DEFAULT = "default"
    PRIMARY = "primary"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"
    INFO = "info"
    DISABLED = "disabled"
    HOVERED = "hovered"
    CHECKED = "checked"
    FOCUSED = "focused"


# Static layout/shape only. Theme colours belong to QPalette or adapters.
STATIC_STRUCTURE_STYLES: dict[ComponentKind, str] = {
    ComponentKind.BUTTON: '*[tbComponentKind="button"] { padding: 5px 12px; border-radius: 7px; min-height: 22px; }',
    ComponentKind.INPUT: '*[tbComponentKind="input"] { padding: 4px 8px; border-radius: 7px; min-height: 22px; }',
    ComponentKind.CARD: (
        '*[tbComponentKind="card"] { border-width: 1px; border-style: solid; border-radius: 10px; padding: 12px; }'
    ),
    ComponentKind.DIALOG: "",
    ComponentKind.TABLE: (
        'QTableView[tbComponentKind="table"] { border-radius: 8px; }'
        ' QTableView[tbComponentKind="table"]::item { padding: 4px 8px; }'
        ' QTableView[tbComponentKind="table"] QHeaderView::section { padding: 7px 8px; }'
    ),
    ComponentKind.LABEL: "",
    ComponentKind.BADGE: '*[tbComponentKind="badge"] { border-radius: 10px; padding: 3px 9px; }',
    ComponentKind.TOOLTIP: '*[tbComponentKind="tooltip"] { padding: 6px 8px; }',
    ComponentKind.EMPTY_STATE: '*[tbComponentKind="empty-state"] { padding: 20px; }',
    ComponentKind.PROGRESS: '*[tbComponentKind="progress"] { border-radius: 4px; min-height: 8px; }',
    ComponentKind.NOTIFICATION: (
        '*[tbComponentKind="notification"] {'
        " border-width: 1px; border-style: solid; border-radius: 10px; padding: 2px; }"
    ),
    ComponentKind.FOCUS: '*[tbComponentKind="focus"] { border-width: 2px; border-style: solid; }',
    ComponentKind.MENU: (
        'QMenuBar[tbComponentKind="menu"] { padding: 3px 6px; spacing: 2px; }'
        ' QMenuBar[tbComponentKind="menu"]::item { padding: 6px 9px; border-radius: 5px; }'
        " QMenu { padding: 6px; }"
        " QMenu::item { padding: 6px 28px 6px 10px; border-radius: 5px; }"
    ),
    ComponentKind.TABS: (
        '*[tbComponentKind="tabs"] QTabBar::tab {'
        " min-height: 24px; padding: 5px 14px; margin-right: 2px;"
        " border-top-left-radius: 7px; border-top-right-radius: 7px; }"
    ),
}


class ComponentStyle:
    """Apply stable component properties without owning theme colours."""

    @staticmethod
    def apply_static(
        widget: QWidget,
        component_kind: ComponentKind | str,
        density: ComponentDensity | str = ComponentDensity.DEFAULT,
    ) -> QWidget:
        kind = ComponentKind(component_kind)
        normalized_density = ComponentDensity(density)
        changed = (
            widget.property("tbComponentKind") != kind.value or widget.property("tbDensity") != normalized_density.value
        )
        widget.setProperty("tbComponentKind", kind.value)
        widget.setProperty("tbDensity", normalized_density.value)
        if changed and widget.testAttribute(Qt.WidgetAttribute.WA_WState_Polished):
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)
            widget.updateGeometry()
            widget.update()
        return widget

    @staticmethod
    def apply_state(widget: QWidget, semantic_state: SemanticState | str) -> QWidget:
        state = SemanticState(semantic_state)
        widget.setProperty("tbSemanticState", state.value)
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()
        return widget
