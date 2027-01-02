# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Thin Workbench views for summary filters and contextual workflow intents."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton, QWidget

from transbridge.converter.translation_entry import STAGE_QUESTIONABLE, STAGE_TRANSLATED
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    SemanticState,
    reserve_text_width,
)
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.shell.open_in_codex import open_in_codex_button
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout
from transbridge.ui.workbench.stage_row_palette import is_dark_theme_snapshot, stage_palette_for_scheme
from transbridge.ui.workbench.workflow_presenter import (
    ContextActionViewState,
    StatisticsSummary,
    WorkbenchWorkflowPresenter,
)


def _legend_dot_icon(color, *, outlined: bool = False) -> QIcon:
    size = 8
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(scale)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if outlined:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color, 1.5))
        painter.drawEllipse(QRectF(1.75, 1.75, 4.5, 4.5))
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(1.0, 1.0, 6.0, 6.0))
    painter.end()
    return QIcon(pixmap)


class StatisticsSummaryView(QWidget):
    filter_requested = pyqtSignal(str)
    summary_changed = pyqtSignal(object)

    def __init__(self, parent=None, *, theme_view=None) -> None:
        super().__init__(parent)
        self.setAccessibleName("词条状态筛选")
        layout = FilterFlowLayout(self)
        layout.setSpacing(8)
        self._buttons: dict[str, QPushButton] = {}
        self._is_dark = False
        summary = StatisticsSummary(0, 0, 0, 0)
        for metric in summary.metrics():
            key = metric.key
            button = QPushButton(self)
            button.setCheckable(True)
            button.setIconSize(QSize(8, 8))
            button.setProperty("tbSummaryItem", True)
            button.setProperty("summaryKey", key)
            button.clicked.connect(lambda checked=False, value=key: self.filter_requested.emit(value))
            layout.addWidget(button)
            self._buttons[key] = button
        if theme_view is not None:
            self._is_dark = is_dark_theme_snapshot(theme_view.snapshot())
            theme_view.subscribe(self, self._apply_theme)
        self._sync_legend_icons()
        self.set_summary(summary)
        self.set_stage_filter(frozenset())

    def _apply_theme(self, snapshot) -> None:
        is_dark = is_dark_theme_snapshot(snapshot)
        if is_dark == self._is_dark:
            return
        self._is_dark = is_dark
        self._sync_legend_icons()
        self._sync_button_widths()

    def _sync_legend_icons(self) -> None:
        palette = stage_palette_for_scheme(self._is_dark)
        icons = {
            "untranslated": _legend_dot_icon(palette.untranslated_dot, outlined=True),
            "review": _legend_dot_icon(palette.stages[STAGE_QUESTIONABLE].accent_bar),
            "completed": _legend_dot_icon(palette.stages[STAGE_TRANSLATED].accent_bar),
        }
        for key, button in self._buttons.items():
            button.setIcon(icons.get(key, QIcon()))

    def set_summary(self, summary: StatisticsSummary) -> None:
        for metric in summary.metrics():
            button = self._buttons[metric.key]
            button.setText(f"{metric.label} {metric.value}")
            description = f"{metric.description}，共 {metric.value} 条；点击筛选"
            button.setToolTip(description)
            button.setAccessibleDescription(description)
            button.setEnabled(summary.total > 0)
        self._sync_button_widths()
        self.summary_changed.emit(summary)

    def set_stage_filter(self, stages: frozenset[int]) -> None:
        active = StatisticsSummary.active_filter(stages)
        for key, button in self._buttons.items():
            button.setChecked(key == active)
        self._sync_button_widths()

    def _sync_button_widths(self) -> None:
        for button in self._buttons.values():
            bold_font = QFont(button.font())
            bold_font.setBold(True)
            text_width = QFontMetrics(bold_font).horizontalAdvance(button.text())
            icon_width = (button.iconSize().width() + 6) if not button.icon().isNull() else 0
            # Account for horizontal pill padding (12px * 2) + 1px border each side + safety slack + optional dot
            button.setMinimumWidth(text_width + 28 + icon_width)
            button.updateGeometry()
        if (layout := self.layout()) is not None:
            layout.invalidate()
        self.updateGeometry()


class WorkflowActionsView(QWidget):
    """Emits stable intent IDs; no business request is constructed here."""

    intent_requested = pyqtSignal(str)

    def __init__(
        self,
        parent=None,
        *,
        separate_status: bool = False,
        open_codex: Callable[[], None] | None = None,
        locale_service=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("tbWorkflowActions")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.status_view = QWidget(self)
        self.status_view.setAccessibleName("词条列表状态")
        status_layout = QHBoxLayout(self.status_view)
        status_layout.setContentsMargins(0, 0, 0, 0)
        status_layout.setSpacing(8)
        self._selection_label = QLabel("已选择 0 条")
        self._selection_label.setAccessibleName("已选词条与筛选结果数量")
        status_layout.addWidget(self._selection_label)
        self._action_reason = ElidedLabel()
        self._action_reason.setAccessibleName("操作可用性说明")
        status_layout.addWidget(self._action_reason, 1)
        if not separate_status:
            layout.addWidget(self.status_view, 1)
        else:
            self._selection_label.hide()
        self._buttons: dict[IntentId, QPushButton] = {}
        self._ai_button = QPushButton(self)
        self._ai_button.setText("AI 翻译")
        self._ai_button.setAccessibleName("AI 翻译")
        ComponentStyle.apply_static(self._ai_button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self._ai_button, SemanticState.PRIMARY)
        reserve_text_width(self._ai_button, ("AI 翻译",))
        self._ai_button.clicked.connect(lambda: self.intent_requested.emit(IntentId.TRANSLATION_AI.value))
        layout.addWidget(self._ai_button)
        self._buttons[IntentId.TRANSLATION_AI] = self._ai_button
        if open_codex is not None:
            layout.addWidget(open_in_codex_button(open_codex, locale_service, name="openInCodex"))
        export_button = QPushButton("导出文件")
        ComponentStyle.apply_static(export_button, ComponentKind.BUTTON)
        export_button.clicked.connect(lambda: self.intent_requested.emit(IntentId.PUBLISH_WRITE.value))
        layout.addWidget(export_button)
        self._buttons[IntentId.PUBLISH_WRITE] = export_button

        self._more_button = QToolButton()
        self._more_button.setText("更多")
        self._more_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._more_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._more_button.setAccessibleName("更多翻译内容管理操作")
        ComponentStyle.apply_static(self._more_button, ComponentKind.BUTTON)
        layout.addWidget(self._more_button)
        self._more_button.clicked.connect(self._request_management)

    def set_management_menu(self, menu: QMenu) -> None:
        self._more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._more_button.setMenu(menu)
        self._more_button.setEnabled(True)

    def open_management_menu(self) -> None:
        self._more_button.showMenu()

    def set_scope_count(self, count: int, *, filtered_count: int | None = None) -> None:
        text = f"已选 {max(0, count)} 条"
        if filtered_count is not None:
            text += f" / 筛选结果 {max(0, filtered_count)} 条"
        self._selection_label.setText(text)

    def set_actions(self, actions: tuple[ContextActionViewState, ...]) -> None:
        disabled_reasons: list[str] = []
        for action in actions:
            if action.intent_id is IntentId.WORKBENCH_MANAGE:
                if self._more_button.menu() is None:
                    self._more_button.setEnabled(action.enabled)
                description = "打开、导入和管理翻译内容"
                self._more_button.setToolTip(description)
                self._more_button.setAccessibleDescription(description)
                continue
            button = self._buttons.get(action.intent_id)
            if button is None:
                continue
            button.setText(action.label)
            button.setEnabled(action.enabled)
            description = action.reason or (
                "导出当前文件的全部词条，不受表格选择或筛选限制；打开独立窗口选择格式和保存位置。"
                if action.intent_id is IntentId.PUBLISH_WRITE
                else action.label
            )
            button.setToolTip(description)
            button.setAccessibleName(action.label)
            button.setAccessibleDescription(description)
            if not action.enabled and action.reason:
                disabled_reasons.append(action.reason)
        reason = "；".join(dict.fromkeys(disabled_reasons))
        self._action_reason.set_full_text(reason)
        self._action_reason.setToolTip(reason)

    def _request_management(self) -> None:
        if self._more_button.menu() is None:
            self.intent_requested.emit(IntentId.WORKBENCH_MANAGE.value)


class WorkflowActionBinding:
    """Keep the Workbench workflow bar and selection bar on the same action state."""

    def __init__(self, context, actions_view, selection_bar, table):
        self._context = context
        self._actions_view = actions_view
        self._selection_bar = selection_bar
        self._table = table

    def update(self, *, has_entries: bool, visible_entries: int, needs_review: int, selected_count: int) -> None:
        states = WorkbenchWorkflowPresenter.preview_actions(
            self._context, has_entries=has_entries, visible_entries=visible_entries, needs_review=needs_review
        )
        self._actions_view.set_scope_count(selected_count, filtered_count=visible_entries)
        self._actions_view.set_actions(states)
        ai_enabled = any(item.intent_id is IntentId.TRANSLATION_AI and item.enabled for item in states)
        if not selected_count and self._selection_bar.isAncestorOf(QApplication.focusWidget()):
            self._table.setFocus(Qt.FocusReason.OtherFocusReason)
        self._selection_bar.update_selection(
            selected_count, ai_enabled=ai_enabled, edit_enabled=not self._table.terminology_profile_active
        )


__all__ = ["StatisticsSummaryView", "WorkflowActionBinding", "WorkflowActionsView"]
