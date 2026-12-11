# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared surfaces and action hierarchy for previews shown before a write."""

from html import escape

from PyQt6.QtCore import QModelIndex, QSize, Qt
from PyQt6.QtWidgets import (
    QDialogButtonBox,
    QFrame,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QTextEdit,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from .component_style import ComponentKind, ComponentStyle, SemanticState


def literal_tooltip(text: str) -> str:
    """Keep tags from user content visible in Qt's auto-formatting tooltips."""
    # Resolving a QtCore enum before QtGui loads can omit both text helpers.
    if hasattr(Qt, "mightBeRichText") and hasattr(Qt, "convertFromPlainText"):
        return Qt.convertFromPlainText(text) if Qt.mightBeRichText(text) else text
    if "<" not in text and "&lt;" not in text:
        return text
    return f'<p style="white-space: pre-wrap">{escape(text)}</p>'


def wrap_review_table(table: QTableView | QTreeView, parent: QWidget | None = None) -> QFrame:
    """Keep the caller's model, delegate, selection and column sizing."""
    ComponentStyle.apply_static(table, ComponentKind.TABLE)
    table.setAlternatingRowColors(False)
    if isinstance(table, QTableView):
        table.setShowGrid(False)
        table.verticalHeader().hide()
    return wrap_table_surface(table, parent)


def wrap_table_surface(table: QTableView | QTreeView, parent: QWidget | None = None) -> QFrame:
    surface = QFrame(parent)
    surface.setObjectName("tbTableSurface")
    layout = QVBoxLayout(surface)
    layout.setContentsMargins(1, 1, 1, 1)
    layout.setSpacing(0)
    layout.addWidget(table, 1)
    return surface


def style_readonly_field(field: QLineEdit | QPlainTextEdit | QTextEdit) -> None:
    refresh = not field.property("tbReadOnlyField") and field.testAttribute(Qt.WidgetAttribute.WA_WState_Polished)
    field.setProperty("tbReadOnlyField", True)
    field.setReadOnly(True)
    ComponentStyle.apply_static(field, ComponentKind.INPUT)
    if refresh:
        # An already styled input changes its read-only selector without changing its component kind.
        field.style().unpolish(field)
        field.style().polish(field)
        field.update()


def style_dialog_buttons(box: QDialogButtonBox | QMessageBox, *, primary=None, danger=None) -> None:
    """Style existing actions without changing button roles, default or Escape."""
    for button in box.buttons():
        ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        standard = box.standardButton(button)
        if standard == primary:
            ComponentStyle.apply_state(button, SemanticState.PRIMARY)
        elif standard == danger:
            ComponentStyle.apply_state(button, SemanticState.ERROR)


class _ElidedListDelegate(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802 - Qt override
        size = super().sizeHint(option, index)
        # A long label would otherwise widen its own row beyond the viewport and hide the suffix.
        size.setWidth(0)
        return size


def configure_elided_list(view: QListWidget) -> None:
    view.setItemDelegate(_ElidedListDelegate(view))
    view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)


def style_review_list(view: QListWidget) -> None:
    view.setProperty("tbTaskList", True)
    configure_elided_list(view)
