# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Content-first terminology workspace and version management pages."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState

from .build_view import BuildView, TechnicalDetailsBox
from .conflicts_view import ConflictsView
from .draft_view import DraftView
from .empty_onboarding import TerminologyBuildProgressCard
from .extract_dialog import TerminologyExtractDialog
from .history_view import HistoryView
from .source_browser import SourceBrowser
from .workflow_bar import TerminologyWorkflowBar


class TermsView(QWidget):
    """Host effective terms, draft edits, and conflict review directly in the main workspace."""

    def __init__(
        self,
        draft: DraftView,
        conflicts: ConflictsView,
        build: BuildView,
        parent: QWidget | None = None,
        *,
        effective: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._draft = draft
        self._conflicts = conflicts
        self._build = build
        self._workflow_state = None
        self._leave_guard = None
        self._build_running = False
        self._last_content_index = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(10)

        self.extract_dialog = TerminologyExtractDialog(build, self)

        toolbar = QWidget(self)
        toolbar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(0, 0, 0, 0)
        toolbar_layout.setSpacing(8)

        selector = QFrame(toolbar)
        selector.setObjectName("shellModeSelector")
        selector_layout = QHBoxLayout(selector)
        selector_layout.setContentsMargins(3, 3, 3, 3)
        selector_layout.setSpacing(2)

        self._choice_group = QButtonGroup(self)
        self._choice_group.setExclusive(True)
        self.effective_button = QPushButton("生效术语", selector)
        self.all_terms_button = QPushButton("草稿编辑", selector)
        self.conflicts_tab_button = QPushButton("冲突审核", selector)
        self.source_button = QPushButton("方案映射", selector)
        for index, button in (
            (0, self.effective_button),
            (2, self.conflicts_tab_button),
            (1, self.all_terms_button),
            (3, self.source_button),
        ):
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, value=index: self._set_page(value))
            self._choice_group.addButton(button, index)
            selector_layout.addWidget(button)
        self.source_button.hide()
        toolbar_layout.addWidget(selector)
        toolbar_layout.addStretch(1)

        self.discard_button = QPushButton("丢弃草稿…", toolbar)
        self.discard_button.setEnabled(False)
        ComponentStyle.apply_static(self.discard_button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.discard_button, SemanticState.ERROR)
        toolbar_layout.addWidget(self.discard_button)

        self.extract_button = QPushButton("提取术语…", toolbar)
        ComponentStyle.apply_static(self.extract_button, ComponentKind.BUTTON)
        self.extract_button.setProperty("tbTerminologyPrimary", True)
        self.extract_button.clicked.connect(self.open_build)
        toolbar_layout.addWidget(self.extract_button)

        self.review_button = QPushButton("复核术语", toolbar)
        ComponentStyle.apply_static(self.review_button, ComponentKind.BUTTON)
        self.review_button.clicked.connect(lambda: self._show_review(draft))
        self.review_button.hide()
        toolbar_layout.addWidget(self.review_button)

        self.attention_button = QPushButton("继续处理冲突", toolbar)
        ComponentStyle.apply_static(self.attention_button, ComponentKind.BUTTON)
        self.attention_button.clicked.connect(self.show_attention)
        self.attention_button.hide()
        toolbar_layout.addWidget(self.attention_button)

        layout.addWidget(toolbar)

        self.workflow = TerminologyWorkflowBar(self)
        layout.addWidget(self.workflow)

        self.judgment_history_button = QPushButton("查看全部冲突判断…", conflicts)
        ComponentStyle.apply_static(self.judgment_history_button, ComponentKind.BUTTON)
        self.judgment_history_button.clicked.connect(conflicts.show_equivalent_results)
        self.judgment_history_button.clicked.connect(self.show_attention)
        if hasattr(conflicts, "toolbar"):
            conflicts.toolbar.insertWidget(conflicts.toolbar.count() - 1, self.judgment_history_button)
        else:
            self.judgment_history_button.hide()

        card = QFrame(self)
        card.setObjectName("terminologyWorkspaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(8)

        self.content_title = QLabel("当前可用术语", card)
        self.content_title.setProperty("tbTerminologySectionTitle", True)
        self.content_title.hide()
        self.content_context = QLabel(card)
        self.content_context.setWordWrap(True)
        self.content_context.setProperty("tbSecondary", True)
        self.content_context.hide()

        self.pages = QStackedWidget(card)
        self.pages.setAccessibleName("术语内容")
        self.source_browser = SourceBrowser(self, defer_hidden=True)
        self.source_browser.draft_requested.connect(lambda: self._set_page(1))
        self.progress_card = TerminologyBuildProgressCard(self)
        self.pages.addWidget(effective or QWidget(self))
        self.pages.addWidget(draft)
        self.pages.addWidget(conflicts)
        self.pages.addWidget(self.source_browser)
        self.pages.addWidget(self.progress_card)
        card_layout.addWidget(self.pages, 1)
        layout.addWidget(card, 1)

        self.pages.setCurrentIndex(0)
        self.effective_button.setChecked(True)
        self._update_content_context()

    def set_leave_conflicts_guard(self, guard) -> None:
        self._leave_guard = guard

    def show_effective(self) -> None:
        self._set_page(0)

    def show_attention(self) -> None:
        self._set_page(2)

    def show_draft(self) -> None:
        self._set_page(1)

    def show_source(self) -> None:
        self.source_button.show()
        self._set_page(3)

    def open_build(self) -> None:
        self.extract_dialog.open_extract()

    def set_build_progress(
        self,
        status: str,
        detail: str,
        *,
        completed: int,
        total: int,
        terminal: bool,
        cancel_enabled: bool | None = None,
    ) -> None:
        self.progress_card.set_progress(status, detail, completed=completed, total=total, terminal=terminal)
        if cancel_enabled is not None:
            self.progress_card.cancel_button.setEnabled(cancel_enabled)
        if not terminal:
            self._build_running = True
            self.pages.setCurrentIndex(4)
        elif self._build_running:
            self._build_running = False
            self.pages.setCurrentIndex(self._last_content_index)

    def render_workflow(self, state) -> None:
        self._workflow_state = state
        self.workflow.render(state)
        self._draft.add_button.setVisible(state.has_draft and self.pages.currentIndex() == 1)
        self._build.build_button.setText("重新提取术语" if state.has_draft or state.has_version else "提取术语")
        self._build.build_button.setToolTip("从项目词条提取术语；应用前不改变当前使用的术语。")
        self.extract_button.setText("重新提取术语…" if state.has_draft or state.has_version else "提取术语…")
        for action, button in (
            ("build", self._build.build_button),
            ("build", self.extract_button),
            ("review", self.review_button),
            ("conflicts", self.attention_button),
        ):
            button.setProperty("tbTerminologyPrimary", state.next_action == action)
            button.style().unpolish(button)
            button.style().polish(button)
        self.review_button.setText(f"复核术语（{state.review_count}）")
        self.attention_button.setText(f"继续处理冲突（{state.conflict_count}）")
        self.review_button.setVisible(state.has_draft and state.review_count > 0)
        self.attention_button.setVisible(state.has_draft and state.conflict_count > 0)
        self.conflicts_tab_button.setText(
            f"冲突审核（{state.conflict_count}）" if state.has_draft and state.conflict_count > 0 else "冲突审核"
        )
        self.conflicts_tab_button.setEnabled(state.has_draft)
        self.judgment_history_button.setVisible(state.has_draft or state.has_version)
        self.all_terms_button.setText("草稿编辑" if state.has_draft else "开始编辑")
        self._update_content_context()

    def _set_page(self, index: int) -> None:
        if self.pages.currentIndex() == 2 and index != 2 and self._leave_guard is not None and not self._leave_guard():
            with QSignalBlocker(self._choice_group):
                self.conflicts_tab_button.setChecked(True)
            return
        self._build_running = False
        self._last_content_index = index
        self.pages.setCurrentIndex(index)
        button = self._choice_group.button(index)
        if button is not None:
            with QSignalBlocker(self._choice_group):
                button.setChecked(True)
        self._update_content_context()

    def _update_content_context(self) -> None:
        has_draft = self._workflow_state is not None and self._workflow_state.has_draft
        index = self.pages.currentIndex()
        self.workflow.show()
        self.workflow.set_editing(False)
        self.effective_button.setVisible(True)
        self.all_terms_button.setVisible(True)
        self._draft.add_button.setVisible(has_draft and index == 1)
        self.content_context.hide()

    def render_source(self, state) -> None:
        """Show profile state without misrepresenting it as the effective set."""
        self.source_browser.render(state)

    def _show_review(self, draft) -> None:
        self._set_page(1)
        draft.filters.show_review_required()


class VersionsView(QWidget):
    """Keep the effective version, publication, and history in one page."""

    publish_requested = pyqtSignal()
    discard_requested = pyqtSignal()
    workflow_requested = pyqtSignal()

    def __init__(self, history: HistoryView, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("terminologyVersionsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(self.scroll)

        content = QWidget(self.scroll)
        self.scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(26, 26, 26, 30)
        layout.setSpacing(18)
        title = QLabel("版本", self)
        title.setAccessibleName("版本")
        title.setProperty("tbTerminologyPageTitle", True)
        layout.addWidget(title)

        current = QFrame(self)
        current.setProperty("tbTerminologySoftCard", True)
        current_layout = QVBoxLayout(current)
        current_layout.setContentsMargins(22, 20, 22, 20)
        current_layout.setSpacing(7)
        current_label = QLabel("当前使用", current)
        current_label.setProperty("tbSecondary", True)
        self.current_version = QLabel("尚无已发布版本", current)
        self.current_version.setProperty("tbTerminologyMetric", True)
        self.current_version.setToolTip("已发布版本用于后续翻译；保存草稿不会使其生效。")
        self.draft_status = QLabel("正在读取草稿状态…", current)
        self.draft_status.setWordWrap(True)
        controls = QHBoxLayout()
        self.continue_button = QPushButton(current)
        ComponentStyle.apply_static(self.continue_button, ComponentKind.BUTTON)
        self.continue_button.setProperty("tbTerminologyPrimary", True)
        self.continue_button.clicked.connect(self.workflow_requested)
        self.continue_button.hide()
        controls.addWidget(self.continue_button)
        publish = self.publish_button = QPushButton("检查影响并发布新版…", current)
        ComponentStyle.apply_static(publish, ComponentKind.BUTTON)
        publish.setProperty("tbTerminologyPrimary", True)
        publish.clicked.connect(self.publish_requested)
        controls.addWidget(publish)
        self.discard_button = QPushButton("放弃当前草稿…", current)
        ComponentStyle.apply_static(self.discard_button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.discard_button, SemanticState.ERROR)
        self.discard_button.clicked.connect(self.discard_requested)
        controls.addWidget(self.discard_button)
        controls.addStretch(1)
        self.publish_status = QLabel("", current)
        self.publish_status.setWordWrap(True)
        self.publish_details = TechnicalDetailsBox(current)
        current_layout.addWidget(current_label)
        current_layout.addWidget(self.current_version)
        current_layout.addWidget(self.draft_status)
        current_layout.addLayout(controls)
        current_layout.addWidget(self.publish_status)
        current_layout.addWidget(self.publish_details)
        layout.addWidget(current)
        self._layout = layout
        self._sync_panel: QWidget | None = None

        self._history_card = history_card = QFrame(self)
        history_layout = QVBoxLayout(history_card)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_title = QLabel("历史版本", history_card)
        history_title.setProperty("tbTerminologySectionTitle", True)
        history_layout.addWidget(history_title)
        history_layout.addWidget(history, 1)
        layout.addWidget(history_card, 1)

    def set_sync_panel(self, panel: QWidget) -> None:
        if self._sync_panel is not None:
            self._layout.removeWidget(self._sync_panel)
        self._sync_panel = panel
        self._layout.insertWidget(self._layout.indexOf(self._history_card), panel)

    def set_context(self, version: str) -> None:
        self.current_version.setText("尚无已发布版本" if not version or version == "尚无" else f"版本 {version}")

    def render_workflow(self, state, pending=0) -> None:
        title, detail = state.display_copy(pending)
        self.draft_status.setText(f"{title}：{detail}" if detail else title)
        self.continue_button.setText(
            {
                "build": "前往整理来源",
                "conflicts": "前往处理异译",
                "review": "前往复核术语",
                "edit": "继续编辑草稿",
                "publish": "",
            }[state.next_action]
        )
        self.continue_button.setVisible(state.next_action != "publish" and not pending)
        self.publish_button.setProperty("tbTerminologyPrimary", state.can_publish)
        self.publish_button.style().unpolish(self.publish_button)
        self.publish_button.style().polish(self.publish_button)


__all__ = ["TermsView", "VersionsView"]
