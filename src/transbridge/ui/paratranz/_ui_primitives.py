# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared styling, formatting, and compact layout helpers for ParaTranz views."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import logging

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QWidget,
)

from transbridge.ui.foundation.components import (
    ComponentDensity,
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    SemanticState,
)
from transbridge.ui.foundation.components.review import configure_elided_list, wrap_table_surface
from transbridge.ui.foundation.components.selection_footer import SelectionFooter, SelectionFooterBar
from transbridge.ui.shell.start_translation_progress import paint_stage_track, stage_description
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from ._layout_stability import configure_stable_table_columns
from .target_context import bound_paratranz_project

_LOGGER = logging.getLogger(__name__)


def safe_bound_project_id(ctx) -> int | None:
    """Return the bound ParaTranz project ID for display badges without failing on incomplete test bindings."""

    try:
        bound = bound_paratranz_project(ctx)
    except (TypeError, ValueError) as exc:
        _LOGGER.debug("Skipping sync-target badge for incomplete ParaTranz binding: %s", exc)
        return None
    project_id = bound.get("id") if isinstance(bound, dict) else None
    return project_id if isinstance(project_id, int) and not isinstance(project_id, bool) else None


def style_paratranz_button(
    button: QWidget,
    state: SemanticState = SemanticState.DEFAULT,
) -> QWidget:
    """Apply the standard button styling and semantic state."""

    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    if state is not SemanticState.DEFAULT:
        ComponentStyle.apply_state(button, state)
    return button


def make_paratranz_button(
    text: str,
    on_click,
    *,
    state: SemanticState = SemanticState.DEFAULT,
    enabled: bool = True,
    accessible_name: str | None = None,
) -> QPushButton:
    """Create and wire a styled ParaTranz QPushButton with optional initial state."""

    btn = QPushButton(text)
    style_paratranz_button(btn, state)
    if accessible_name:
        btn.setAccessibleName(accessible_name)
    btn.setEnabled(enabled)
    btn.clicked.connect(on_click)
    return btn


def style_paratranz_input(widget: QWidget) -> QWidget:
    """Apply the standard input styling for line edits, combos, spin boxes, and text areas."""

    return ComponentStyle.apply_static(widget, ComponentKind.INPUT)


def add_paratranz_text_field(form: QFormLayout, title: str, text: str = "") -> QTextEdit:
    """Give multiline plain-text fields both form columns and the available vertical space."""
    field = QTextEdit()
    field.setAcceptRichText(False)
    field.setPlainText(text)
    field.setAccessibleName(title)
    style_paratranz_input(field)
    label = QLabel(title)
    label.setBuddy(field)
    form.addRow(label)
    form.addRow(field)
    return field


def style_paratranz_card_group(box: QGroupBox) -> QGroupBox:
    """Style a QGroupBox as a rounded modern card without altering its class contract."""

    box.setProperty("tbParaTranzCard", True)
    return box


def style_paratranz_list(view: QListWidget) -> None:
    view.setProperty("tbParaTranzList", True)
    configure_elided_list(view)


def style_paratranz_table(
    table: QTableWidget,
    *,
    fixed_widths: Mapping[int, int],
    stretch_columns: Sequence[int] = (),
    row_height: int = 30,
) -> QTableWidget:
    """Apply unified table chrome, hide row numbers, and preserve stable column geometry."""

    ComponentStyle.apply_static(table, ComponentKind.TABLE)
    table.setAlternatingRowColors(False)
    table.setShowGrid(False)
    vertical_header = table.verticalHeader()
    if vertical_header is not None:
        vertical_header.setVisible(False)
        vertical_header.setDefaultSectionSize(row_height)
    configure_stable_table_columns(table, fixed_widths=fixed_widths, stretch_columns=stretch_columns)
    return table


def wrap_paratranz_table_surface(table: QTableWidget, parent: QWidget | None = None) -> QFrame:
    """Wrap a ParaTranz table in the Workbench surface card frame."""

    return wrap_table_surface(table, parent)


def make_inline_filter_group(
    label_text: str,
    widget: QWidget,
    parent: QWidget | None = None,
) -> QWidget:
    """Pair a compact label and control in a single non-splitting wrapper for FilterFlowLayout."""

    group = QWidget(parent)
    row = QHBoxLayout(group)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    label = QLabel(label_text, group)
    label.setProperty("tbParaTranzMuted", True)
    row.addWidget(label)
    row.addWidget(widget)
    return group


def right_align_item(text: str) -> QTableWidgetItem:
    """Create a table item right-aligned vertically centered for numeric columns."""

    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


def format_paratranz_timestamp(raw: object) -> str:
    """Normalize ISO-8601 timestamps such as '2026-12-02T14:00:59Z' for display."""

    text = str(raw or "").strip()
    if not text:
        return "—"
    return text[:19].replace("T", " ")


def format_export_duration(duration_ms: object) -> str:
    """Format export compression duration from milliseconds into a human-friendly label."""

    if isinstance(duration_ms, bool) or duration_ms is None:
        return "—"
    try:
        ms = float(duration_ms)
    except (TypeError, ValueError):
        return "—"
    if ms <= 0:
        return "—"
    if ms >= 1000:
        return f"{ms / 1000:.1f} 秒"
    return f"{int(round(ms))} ms"


class SegmentedOverviewProgressBar(QProgressBar):
    """Multi-stage progress bar sharing Workbench palette track colors and QProgressBar format API."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._counts = (0, 0, 0, 0)
        self.setFixedHeight(10)
        self.setTextVisible(False)

    def set_counts(self, total: int, translated: int, checked: int, disputed: int) -> None:
        self._counts = (max(0, total), max(0, translated), max(0, checked), max(0, disputed))
        self.setRange(0, max(1, total) if total > 0 else 100)
        self.setValue(max(0, translated) if total > 0 else 0)
        if total > 0:
            description = stage_description(translated, checked, disputed)
            self.setToolTip(description)
            self.setAccessibleDescription(description)
        else:
            self.setToolTip("")
            self.setAccessibleDescription("")
        self.update()

    def clear_counts(self) -> None:
        self._counts = (0, 0, 0, 0)
        self.setRange(0, 100)
        self.setValue(0)
        self.setToolTip("")
        self.setAccessibleDescription("")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        paint_stage_track(painter, self.rect(), self.palette(), *self._counts)


class StringsPagerBar(QWidget):
    """Unified bottom pagination bar shared by StringsTab."""

    _UNKNOWN_PAGE_LIMIT = 9999

    def __init__(
        self,
        parent: QWidget,
        *,
        on_prev,
        on_next,
        on_jump=None,
    ) -> None:
        super().__init__(parent)
        self._on_jump = on_jump
        layout = FilterFlowLayout()
        layout.setSpacing(8)
        self.setLayout(layout)

        self.prev_btn = QPushButton("上一页", self)
        style_paratranz_button(self.prev_btn)
        self.prev_btn.setEnabled(False)
        self.prev_btn.clicked.connect(on_prev)
        layout.addWidget(self.prev_btn)

        self.page_spin = QSpinBox(self)
        self.page_spin.setRange(1, self._UNKNOWN_PAGE_LIMIT)
        self.page_spin.setMinimumWidth(64)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.setEnabled(False)
        style_paratranz_input(self.page_spin)
        if (line_edit := self.page_spin.lineEdit()) is not None:
            line_edit.returnPressed.connect(self._trigger_jump)
        layout.addWidget(make_inline_filter_group("页码", self.page_spin, self))

        self.jump_btn = QPushButton("跳转", self)
        style_paratranz_button(self.jump_btn)
        self.jump_btn.setEnabled(False)
        self.jump_btn.clicked.connect(self._trigger_jump)
        layout.addWidget(self.jump_btn)

        self.next_btn = QPushButton("下一页", self)
        style_paratranz_button(self.next_btn)
        self.next_btn.setEnabled(False)
        self.next_btn.clicked.connect(on_next)
        layout.addWidget(self.next_btn)

    def _trigger_jump(self) -> None:
        self.page_spin.interpretText()
        if self._on_jump is not None:
            self._on_jump()

    def reset_page(self) -> None:
        self.page_spin.setMaximum(self._UNKNOWN_PAGE_LIMIT)
        self.page_spin.setValue(1)
        self.prev_btn.setEnabled(False)
        self.next_btn.setEnabled(False)

    def update_state(
        self,
        *,
        has_project: bool,
        page: int,
        page_size: int,
        row_count: int | None,
        total_pages: int | None = None,
    ) -> None:
        has_total = isinstance(total_pages, int) and not isinstance(total_pages, bool) and total_pages > 0
        self.page_spin.setMaximum(total_pages if has_total else max(self._UNKNOWN_PAGE_LIMIT, page))
        self.page_spin.setEnabled(has_project)
        self.jump_btn.setEnabled(has_project)
        self.prev_btn.setEnabled(has_project and page > 1)
        has_next = (page < total_pages) if has_total else (row_count is not None and row_count >= page_size)
        self.next_btn.setEnabled(has_project and has_next)


class ParaTranzFooterBar(SelectionFooterBar):
    """Selection actions in the stable footer used by files, strings, and terms."""

    def __init__(self, table: QTableWidget, actions: Sequence[QPushButton], accessible_name: str):
        self.clear_btn = QPushButton("取消选择")
        super().__init__(actions, self.clear_btn, accessible_name, table)
        for button in (*actions, self.clear_btn):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON, ComponentDensity.COMPACT)

        def clear() -> None:
            table.clearSelection()
            table.setFocus()

        self.clear_btn.clicked.connect(clear)

    def footer(self, parent: QWidget) -> SelectionFooter:
        idle = ElidedLabel("未选择", parent)
        idle.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        idle.setProperty("tbSecondary", "true")
        return SelectionFooter(idle, self, parent)

    def update_selection(self, count: int, *, label: str) -> None:
        self.set_selection(count, label)


class ParaTranzSelectionBar(QFrame):
    """Workbench-style contextual selection action bar shown only when rows are selected."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        actions: Sequence[QPushButton] = (),
        on_clear=None,
        accessible_name: str = "已选项批量操作",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("tbSelectionActionsBar")
        self.setAccessibleName(accessible_name)

        layout = FilterFlowLayout()
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)
        self.setLayout(layout)

        self.count_label = QLabel("", self)
        count_font = self.count_label.font()
        count_font.setBold(True)
        self.count_label.setFont(count_font)
        self.count_label.setAccessibleName("当前已选数量")
        layout.addWidget(self.count_label)

        for action in actions:
            action.setParent(self)
            layout.addWidget(action)

        self.clear_btn = QPushButton("取消选择", self)
        style_paratranz_button(self.clear_btn)
        if on_clear is not None:
            self.clear_btn.clicked.connect(on_clear)
        layout.addWidget(self.clear_btn)

        self.hide()

    def update_selection(self, count: int, *, label: str | None = None) -> None:
        """Show the bar when items are selected and refresh its count text."""

        safe_count = max(0, count)
        self.count_label.setText(label or f"已选 {safe_count} 项")
        self.setVisible(safe_count > 0)


__all__ = [
    "ParaTranzFooterBar",
    "ParaTranzSelectionBar",
    "SegmentedOverviewProgressBar",
    "StringsPagerBar",
    "add_paratranz_text_field",
    "format_export_duration",
    "format_paratranz_timestamp",
    "make_inline_filter_group",
    "make_paratranz_button",
    "right_align_item",
    "safe_bound_project_id",
    "style_paratranz_button",
    "style_paratranz_card_group",
    "style_paratranz_input",
    "style_paratranz_list",
    "style_paratranz_table",
    "wrap_paratranz_table_surface",
]
