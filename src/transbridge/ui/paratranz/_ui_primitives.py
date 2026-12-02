# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared styling, formatting, and compact layout helpers for ParaTranz views."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import logging

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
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


def style_paratranz_input(widget: QWidget) -> QWidget:
    """Apply the standard input styling for line edits, combos, spin boxes, and text areas."""

    return ComponentStyle.apply_static(widget, ComponentKind.INPUT)


def style_paratranz_card_group(box: QGroupBox) -> QGroupBox:
    """Style a QGroupBox as a rounded modern card without altering its class contract."""

    box.setProperty("tbParaTranzCard", True)
    return box


def style_paratranz_table(
    table: QTableWidget,
    *,
    fixed_widths: Mapping[int, int],
    stretch_columns: Sequence[int] = (),
    row_height: int = 30,
) -> QTableWidget:
    """Apply unified table chrome, hide row numbers, and preserve stable column geometry."""

    ComponentStyle.apply_static(table, ComponentKind.TABLE)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    vertical_header = table.verticalHeader()
    if vertical_header is not None:
        vertical_header.setVisible(False)
        vertical_header.setDefaultSectionSize(row_height)
    configure_stable_table_columns(table, fixed_widths=fixed_widths, stretch_columns=stretch_columns)
    return table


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

    def __init__(
        self,
        parent: QWidget,
        *,
        on_prev,
        on_next,
    ) -> None:
        super().__init__(parent)
        layout = FilterFlowLayout()
        layout.setSpacing(8)
        self.setLayout(layout)

        self.prev_btn = QPushButton("上一页", self)
        style_paratranz_button(self.prev_btn)
        self.prev_btn.setEnabled(False)
        self.prev_btn.clicked.connect(on_prev)
        layout.addWidget(self.prev_btn)

        self.page_spin = QSpinBox(self)
        self.page_spin.setRange(1, 9999)
        self.page_spin.setMinimumWidth(64)
        style_paratranz_input(self.page_spin)
        layout.addWidget(make_inline_filter_group("页码", self.page_spin, self))

        self.next_btn = QPushButton("下一页", self)
        style_paratranz_button(self.next_btn)
        self.next_btn.setEnabled(False)
        self.next_btn.clicked.connect(on_next)
        layout.addWidget(self.next_btn)

        self.page_size_combo = QComboBox(self)
        for sz in (50, 100, 200, 500):
            self.page_size_combo.addItem(str(sz), sz)
        style_paratranz_input(self.page_size_combo)
        layout.addWidget(make_inline_filter_group("每页", self.page_size_combo, self))

    def update_state(self, *, has_project: bool, page: int, page_size: int, row_count: int | None) -> None:
        self.prev_btn.setEnabled(has_project and page > 1)
        self.next_btn.setEnabled(has_project and row_count is not None and row_count >= page_size)


__all__ = [
    "SegmentedOverviewProgressBar",
    "StringsPagerBar",
    "format_export_duration",
    "format_paratranz_timestamp",
    "make_inline_filter_group",
    "right_align_item",
    "safe_bound_project_id",
    "style_paratranz_button",
    "style_paratranz_card_group",
    "style_paratranz_input",
    "style_paratranz_table",
]
