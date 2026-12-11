# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workspace for browsing and reviewing project terminology."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState

from ..build_view import BuildView
from ..conflicts_view import ConflictsView
from ..draft_view import DraftView
from ..empty_onboarding import TerminologyBuildProgressCard
from ..extract_dialog import TerminologyExtractDialog
from ..source_browser import SourceBrowser
from ..workflow_bar import TerminologyWorkflowBar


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
