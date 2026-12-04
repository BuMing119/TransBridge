# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The simple-mode single-file workspace."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QPalette, QResizeEvent
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import ComponentStyle, ElidedLabel, SemanticState, WrappingLabel
from transbridge.ui.foundation.components.status_feedback import StatusFeedback
from transbridge.ui.foundation.components.translation_progress_legend import TranslationProgressLegend
from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap

from .file_desk_details import FileDeskWorkflowSection, make_desk_button, make_value_label
from .file_desk_widgets import (
    FileDeskRecentList,
    FileDeskSourceCard,
    FileDeskSourceChoice,
    populate_recent_menu,
    populate_source_switcher,
)
from .start_translation_progress import TranslationProgressBar

if TYPE_CHECKING:
    from .start_center import RecentProjectViewState


def _recent_project_sort_key(project: RecentProjectViewState) -> tuple[bool, datetime | None]:
    try:
        updated_at = datetime.fromisoformat(project.updated_at)
    except ValueError:
        return False, None
    return True, updated_at if updated_at.tzinfo is not None else updated_at.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class FileDeskState:
    source_name: str = ""
    source_summary: str = ""
    source_path: str = ""
    active_source_id: str = ""
    project_title: str = ""
    project_sources: tuple[FileDeskSourceChoice, ...] = ()
    total_count: int = 0
    translated_count: int | None = None
    proofread_count: int = 0
    questionable_count: int = 0
    dirty: bool = False
    reference_name: str = ""
    project_name: str = ""
    ai_model: str = ""
    connected: bool = False
    busy: bool = False
    status: str = ""
    notice: str = ""
    disabled_actions: frozenset[str] = frozenset()
    recent_projects: tuple[RecentProjectViewState, ...] = ()
    theme_switch_available: bool = False
    progress_error: str = ""


class FileDeskView(QWidget):
    """Render the single-file simple workspace over FileDeskState."""

    requested = pyqtSignal(str)
    recent_project_requested = pyqtSignal(str)
    source_slot_requested = pyqtSignal(str)
    recent_source_requested = pyqtSignal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileDesk")
        self.setAccessibleName("文件翻译")
        self._buttons: dict[str, QPushButton] = {}
        self._has_source = False

        outer = QVBoxLayout(self)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._scroll = QScrollArea(self)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll, 1)

        content = QWidget()
        self._surround = QHBoxLayout(content)
        self._surround.setSpacing(0)
        body = QWidget(content)
        body.setMaximumWidth(860)
        self._surround.addStretch(1)
        self._surround.addWidget(body, 1000)
        self._surround.addStretch(1)

        page = QVBoxLayout(body)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(18)
        page.addLayout(self._build_header(body))
        page.addWidget(self._build_source_card(body))
        self._recent_list = FileDeskRecentList(body)
        self._recent_list.project_selected.connect(self.recent_project_requested)
        page.addWidget(self._recent_list)
        self._details = FileDeskWorkflowSection(body, self._buttons, self.requested.emit)
        self._ai_card = self._details.ai_card
        self._import_card = self._details.import_card
        self._project = self._details.project_label
        self._cloud_hint = self._details.cloud_hint
        page.addWidget(self._details)
        page.addWidget(self._build_feedback(body))
        page.addStretch(1)

        self._scroll.setWidget(content)
        self._scroll.viewport().installEventFilter(self)
        self._reflow(self._scroll.viewport().width() or self.width())
        self.set_state(FileDeskState())
        self._refresh_icons(QApplication.palette())

    def _build_header(self, parent: QWidget) -> QBoxLayout:
        self._header_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._header_row.setSpacing(12)

        brand = QHBoxLayout()
        brand.setSpacing(12)
        self._brand_tile = QLabel(parent)
        self._brand_tile.setObjectName("fileDeskBrandTile")
        self._brand_tile.setFixedSize(40, 40)
        self._brand_tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(self._brand_tile)

        title = QLabel("文件翻译", parent)
        title.setObjectName("fileDeskTitle")
        brand.addWidget(title, 1, Qt.AlignmentFlag.AlignVCenter)
        self._header_row.addLayout(brand, 1)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self._recent_menu_button = make_desk_button(
            "recent_menu", "最近文件", parent, self._buttons, self.requested.emit, utility=True
        )
        self._recent_menu = QMenu(self._recent_menu_button)
        self._recent_menu_button.setMenu(self._recent_menu)
        tools.addWidget(self._recent_menu_button)

        settings_btn = make_desk_button(
            "open_settings", "设置", parent, self._buttons, self.requested.emit, utility=True
        )
        settings_btn.setObjectName("fileDesk_settings")
        settings_btn.setToolTip("打开 AI 服务与通用设置")
        tools.addWidget(settings_btn)

        theme_btn = make_desk_button("toggle_theme", "", parent, self._buttons, self.requested.emit, utility=True)
        theme_btn.setObjectName("fileDesk_theme")
        theme_btn.setFixedWidth(36)
        tools.addWidget(theme_btn)
        self._header_row.addLayout(tools)
        return self._header_row

    def _build_source_card(self, parent: QWidget) -> FileDeskSourceCard:
        self._source_card = FileDeskSourceCard(parent)
        self._source_card.empty_clicked.connect(lambda: self.requested.emit("source"))
        self._source_card_layout = QVBoxLayout(self._source_card)
        self._source_card_layout.setContentsMargins(24, 22, 24, 22)
        self._source_card_layout.setSpacing(16)

        self._empty_panel = QWidget(self._source_card)
        empty_layout = QVBoxLayout(self._empty_panel)
        empty_layout.setContentsMargins(8, 14, 8, 14)
        empty_layout.setSpacing(10)

        self._drop_icon = QLabel(self._empty_panel)
        self._drop_icon.setObjectName("fileDeskDropIcon")
        self._drop_icon.setFixedSize(52, 52)
        self._drop_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._drop_icon, alignment=Qt.AlignmentFlag.AlignHCenter)

        drop_title = WrappingLabel("拖放源文件到此处，或点击选择", self._empty_panel)
        drop_title.setObjectName("fileDeskDropTitle")
        drop_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(drop_title)

        empty_hint = WrappingLabel("ESP、ESM、ESL、EET、SST、XML、JSON、Strings", self._empty_panel)
        empty_hint.setProperty("tbSecondary", True)
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_hint)

        self._empty_button_host = QHBoxLayout()
        self._empty_button_host.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_button_host.setContentsMargins(0, 4, 0, 0)
        source_btn = make_desk_button("source", "选择源文件…", self._empty_panel, self._buttons, self.requested.emit)
        self._empty_button_host.addWidget(source_btn)
        empty_layout.addLayout(self._empty_button_host)
        self._source_card_layout.addWidget(self._empty_panel)

        self._loaded_panel = QWidget(self._source_card)
        loaded_layout = QVBoxLayout(self._loaded_panel)
        loaded_layout.setContentsMargins(0, 0, 0, 0)
        loaded_layout.setSpacing(16)

        self._loaded_top = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._loaded_top.setSpacing(14)

        identity = QHBoxLayout()
        identity.setSpacing(14)
        self._ext_badge = QLabel("FILE", self._loaded_panel)
        self._ext_badge.setObjectName("fileDeskExtBadge")
        self._ext_badge.setFixedSize(48, 48)
        self._ext_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        identity.addWidget(self._ext_badge, alignment=Qt.AlignmentFlag.AlignTop)

        names = QVBoxLayout()
        names.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self._source = make_value_label("当前文件", self._loaded_panel)
        self._source.setObjectName("fileDeskName")
        title_row.addWidget(self._source, 1)
        self._source_switcher = QPushButton(self._loaded_panel)
        self._source_switcher.setObjectName("fileDesk_source_switcher")
        self._source_switcher.setAccessibleName("切换同工程文件")
        self._source_switcher.setAutoDefault(False)
        self._source_switcher.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._source_switcher.setCursor(Qt.CursorShape.PointingHandCursor)
        self._source_menu = QMenu(self._source_switcher)
        self._source_switcher.setMenu(self._source_menu)
        self._buttons["source_switcher"] = self._source_switcher
        title_row.addWidget(self._source_switcher)
        self._dirty_badge = QLabel("● 未保存", self._loaded_panel)
        self._dirty_badge.setObjectName("fileDeskDirtyBadge")
        title_row.addWidget(self._dirty_badge)
        title_row.addStretch(1)
        names.addLayout(title_row)

        self._meta_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._meta_row.setSpacing(8)
        self._summary = WrappingLabel(parent=self._loaded_panel)
        self._summary.setProperty("tbSecondary", True)
        self._meta_row.addWidget(self._summary, 1)
        self._path_chip = ElidedLabel(parent=self._loaded_panel)
        self._path_chip.setObjectName("fileDeskPathChip")
        self._meta_row.addWidget(self._path_chip, 1)
        names.addLayout(self._meta_row)

        identity.addLayout(names, 1)
        self._loaded_top.addLayout(identity, 1)

        self._loaded_actions = QHBoxLayout()
        self._loaded_actions.setSpacing(8)
        open_dir = make_desk_button(
            "open_directory", "打开目录", self._loaded_panel, self._buttons, self.requested.emit, utility=True
        )
        self._loaded_actions.addWidget(open_dir)
        self._loaded_top.addLayout(self._loaded_actions)
        loaded_layout.addLayout(self._loaded_top)

        self._progress_box = QWidget(self._loaded_panel)
        progress_layout = QVBoxLayout(self._progress_box)
        progress_layout.setContentsMargins(0, 0, 0, 0)
        progress_layout.setSpacing(6)

        progress_header = QHBoxLayout()
        progress_header.setSpacing(8)
        progress_header.addWidget(QLabel("翻译进度", self._progress_box))
        self._progress_numbers = ElidedLabel(parent=self._progress_box)
        self._progress_numbers.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._progress_numbers.setProperty("tbSecondary", True)
        progress_header.addWidget(self._progress_numbers, 1)
        progress_layout.addLayout(progress_header)

        self._progress_bar = TranslationProgressBar()
        self._progress_bar.setObjectName("fileDeskProgress")
        self._progress_bar.setAccessibleName("翻译进度")
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(8)
        policy = self._progress_bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._progress_bar.setSizePolicy(policy)
        progress_layout.addWidget(self._progress_bar)

        self._progress_footer = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._progress_footer.setSpacing(8)
        self._progress_state = QStackedWidget(self._progress_box)
        self._progress_state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._legend = TranslationProgressLegend(self._progress_box)
        self._legend.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._progress_state.addWidget(self._legend)
        self._progress_failure = StatusFeedback("翻译进度错误", self._progress_box)
        self._progress_error = self._progress_failure.label
        self._progress_state.addWidget(self._progress_failure)
        retry_progress = make_desk_button(
            "retry_progress", "重新统计", self._progress_box, self._buttons, self.requested.emit, link=True
        )
        self._progress_failure.layout().addWidget(retry_progress)
        self._progress_footer.addWidget(self._progress_state, 1)
        workbench_btn = make_desk_button(
            "open_workbench", "在工作台查看译文 →", self._progress_box, self._buttons, self.requested.emit, link=True
        )
        self._progress_footer.addWidget(workbench_btn)
        progress_layout.addLayout(self._progress_footer)
        loaded_layout.addWidget(self._progress_box)

        self._source_card_layout.addWidget(self._loaded_panel)
        return self._source_card

    def _build_feedback(self, parent: QWidget) -> QFrame:
        self._feedback = QFrame(parent)
        self._feedback.setObjectName("fileDeskFeedback")
        row = QHBoxLayout(self._feedback)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(10)
        self._feedback_icon = QLabel(self._feedback)
        self._feedback_icon.setFixedSize(16, 16)
        row.addWidget(self._feedback_icon, alignment=Qt.AlignmentFlag.AlignTop)
        self._status = WrappingLabel(parent=self._feedback)
        self._status.setAccessibleName("操作状态")
        row.addWidget(self._status, 1)
        return self._feedback

    def _place_source_button(self, has_source: bool) -> None:
        source_btn = self._buttons["source"]
        target_layout = self._loaded_actions if has_source else self._empty_button_host
        if target_layout.indexOf(source_btn) == -1:
            source_btn.setParent(self._loaded_panel if has_source else self._empty_panel)
            target_layout.addWidget(source_btn)
            source_btn.show()

    def _refresh_icons(self, palette: QPalette | None = None) -> None:
        palette = self.palette() if palette is None else palette
        dpr = self.devicePixelRatioF()
        self._brand_tile.setPixmap(tabler_pixmap("language", 22, palette.base().color(), dpr=dpr))
        self._drop_icon.setPixmap(
            tabler_icon(self, "cloud-upload", 24, semantic="accent", palette=palette).pixmap(24, 24)
        )
        self._feedback_icon.setPixmap(
            tabler_icon(self, "info-circle", 16, semantic="accent", palette=palette).pixmap(16, 16)
        )
        self._buttons["open_settings"].setIcon(tabler_icon(self, "settings", 15, palette=palette))
        self._buttons["open_directory"].setIcon(tabler_icon(self, "folder", 15, palette=palette))

        dark = palette.color(QPalette.ColorRole.Window).lightness() < 128
        theme_label = "切换到浅色主题" if dark else "切换到深色主题"
        theme_btn = self._buttons["toggle_theme"]
        theme_btn.setAccessibleName(theme_label)
        theme_btn.setToolTip(theme_label)
        theme_btn.setIcon(tabler_icon(theme_btn, "sun" if dark else "moon", 16, palette=palette))

        self._legend.refresh_palette(palette)
        self._details.refresh_icons(palette, dpr)
        self._recent_list.refresh_icons(palette)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and "download" in getattr(self, "_buttons", {}):
            self._refresh_icons(self.palette())

    def eventFilter(self, watched, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if watched is self._scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._reflow(event.size().width())
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._reflow(self._scroll.viewport().width() or event.size().width())

    def _reflow(self, width: int) -> None:
        narrow = width < 520
        horizontal, vertical = QBoxLayout.Direction.LeftToRight, QBoxLayout.Direction.TopToBottom
        margin = 14 if narrow else 28
        card_h, card_v = (16, 16) if narrow else (24, 22)
        self._surround.setContentsMargins(margin, 16 if narrow else 26, margin, 24)
        self._source_card_layout.setContentsMargins(card_h, card_v, card_h, card_v)
        self._header_row.setDirection(vertical if narrow else horizontal)
        self._loaded_top.setDirection(vertical if narrow else horizontal)
        self._meta_row.setDirection(vertical if narrow else horizontal)
        self._progress_footer.setDirection(vertical if narrow else horizontal)
        self._details.reflow(width)

    def focus_default(self) -> None:
        if not self._has_source and self._buttons["source"].isEnabled():
            self._buttons["source"].setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_state(self, state: FileDeskState) -> None:
        has_source = bool(state.source_name)
        self._has_source = has_source

        for label, value in (
            (self._source, state.source_name or "打开源文件"),
            (self._project, state.project_name or "未选择"),
        ):
            label.set_full_text(value)
            label.setToolTip(value)
        self._source.setMaximumWidth(self._source.fontMetrics().horizontalAdvance(self._source.full_text) + 12)

        ext = Path(state.source_name).suffix[1:].upper()[:6] if has_source else "FILE"
        self._ext_badge.setText(ext or "FILE")
        self._summary.setText(state.source_summary if has_source else "ESP、ESM、ESL、EET、SST、XML、JSON、Strings")
        self._summary.setVisible(not has_source or bool(state.source_summary))

        parent_dir = str(Path(state.source_path).parent) if state.source_path else ""
        self._path_chip.set_full_text(parent_dir)
        self._path_chip.setToolTip(state.source_path or parent_dir)
        self._path_chip.setVisible(has_source and bool(parent_dir))
        self._dirty_badge.setVisible(has_source and state.dirty)

        self._place_source_button(has_source)
        self._source_card.set_empty(not has_source, enabled=not state.busy)
        self._empty_panel.setVisible(not has_source)
        self._loaded_panel.setVisible(has_source)
        self._details.setVisible(has_source)

        source_button = self._buttons["source"]
        source_button.setText("更换文件…" if has_source else "选择源文件…")
        source_emphasis = SemanticState.DEFAULT if has_source else SemanticState.PRIMARY
        if source_button.property("tbSemanticState") != source_emphasis.value:
            ComponentStyle.apply_state(source_button, source_emphasis)
        configure_accessible_widget(source_button, name=source_button.text())

        self._buttons["open_directory"].setVisible(has_source and bool(state.source_path))
        self._buttons["toggle_theme"].setVisible(state.theme_switch_available)
        populate_source_switcher(
            self._source_switcher,
            self._source_menu,
            state.project_sources if has_source else (),
            state.project_title,
            self.source_slot_requested.emit,
        )
        self._update_recent_controls(has_source, state.recent_projects, state.active_source_id)
        self._update_progress(state, has_source)
        self._details.update_state(state, has_source, self.palette())

        blocked = set(state.disabled_actions)
        if not has_source:
            blocked.update((
                "project",
                "clear_project",
                "ai",
                "import",
                "export",
                "upload",
                "download",
                "open_directory",
                "open_workbench",
                "source_switcher",
            ))
        if not state.connected or not state.project_name:
            blocked.update(("upload", "download", "clear_project"))

        for action, button in self._buttons.items():
            button.setEnabled(action not in blocked and not state.busy)

        feedback = state.status or state.notice
        self._status.setText(feedback)
        self._feedback.setVisible(bool(feedback))
        self._refresh_icons(self.palette())

    def _update_recent_controls(
        self, has_source: bool, recent: tuple[RecentProjectViewState, ...], active_source_id: str
    ) -> None:
        available = (item for item in recent if item.available)
        latest = tuple(sorted(available, key=_recent_project_sort_key, reverse=True)[:5])
        self._recent_list.set_projects(latest, self.palette())
        self._recent_list.setVisible(not has_source and bool(latest))
        populate_recent_menu(
            self._recent_menu,
            latest,
            active_source_id,
            self.recent_project_requested.emit,
            self.recent_source_requested.emit,
        )
        self._recent_menu_button.setVisible(has_source and bool(latest))

    def _update_progress(self, state: FileDeskState, has_source: bool) -> None:
        total = max(0, state.total_count)
        translated = state.translated_count
        unavailable = has_source and bool(state.progress_error)
        self._progress_box.setVisible(has_source)
        retry_focused = self._buttons["retry_progress"].hasFocus()
        self._progress_error.setText(state.progress_error)
        self._progress_state.setCurrentWidget(self._progress_failure if unavailable else self._legend)
        self._progress_bar.setVisible(not unavailable)
        if retry_focused and not unavailable:
            self._buttons["open_workbench"].setFocus()
        if unavailable:
            self._progress_numbers.set_full_text("翻译进度暂不可用")
        elif total and translated is not None:
            percentage = 100 if translated >= total else min(99, round(translated * 100 / total))
            self._progress_numbers.set_full_text(f"{translated:,} / {total:,} 条已翻译 · {percentage}%")
            self._progress_bar.set_counts(total, translated, state.proofread_count, state.questionable_count)
        else:
            self._progress_numbers.set_full_text("正在统计翻译进度…" if translated is None else "0 / 0 条")
            self._progress_bar.set_counts(total, 0, 0, 0)
        if not unavailable:
            self._legend.setToolTip(self._progress_bar.toolTip())


__all__ = ["FileDeskSourceChoice", "FileDeskState", "FileDeskView"]
