# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
ParaTranzWidget: ParaTranz 管理模式整体布局。
左侧项目列表 + 右侧按概览、翻译、协作与记录分组的页面。
"""

from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.adapters import ThemeSubscription, ThemeView
from transbridge.ui.foundation.theme_service import ThemeSnapshot

from ._ui_primitives import safe_bound_project_id
from .contribution_tab import ContributionTab
from .export_tab import ExportTab
from .files_tab import FilesTab
from .history_tab import HistoryTab
from .issues_tab import IssuesTab
from .members_tab import MembersTab
from .navigation import ParaTranzNavigation
from .overview_tab import OverviewTab
from .project_panel import ProjectListPanel
from .strings_tab import StringsTab
from .terms_tab import TermsTab


class _EmptyCardLayout(QVBoxLayout):
    """Clamp heightForWidth to the card's fixed width so outer layouts never compute height for a wider strip."""

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        parent = self.parentWidget()
        bounded = min(width, parent.maximumWidth()) if parent is not None else width
        return super().heightForWidth(bounded)


class _WrappedMessageLabel(QLabel):
    """Report wrapped height as sizeHint/minimumSizeHint so centered cards never clip multi-line text."""

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = self.width() if self.width() > 0 else self.minimumWidth()
        if width > 0 and self.hasHeightForWidth():
            return QSize(width, self.heightForWidth(width))
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.updateGeometry()
            if (parent := self.parentWidget()) is not None:
                parent.updateGeometry()


class ParaTranzWidget(QWidget):
    def __init__(self, ctx, parent=None, *, theme_view: ThemeView | None = None):
        super().__init__(parent)
        self._ctx = ctx
        self._theme_view = theme_view
        self._domain_brushes = None if theme_view is None else theme_view.domain_brushes()
        self._theme_subscription: ThemeSubscription | None = None
        configure_accessible_widget(self, name="ParaTranz 管理", description="管理云端项目、词条和协作内容")
        self._init_ui()
        ctx.project_selected.connect(self._sync_project)
        ctx.config_changed.connect(lambda _config: self._sync_project(self._ctx.current_project))
        for signal_name in ("paratranz_binding_changed", "project_installed"):
            if (signal := getattr(ctx, signal_name, None)) is not None:
                signal.connect(self._refresh_sync_target_state)
        self._sync_project(ctx.current_project)
        if theme_view is not None:
            self._theme_subscription = theme_view.subscribe(self, self._apply_theme)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setProperty("tbParaTranzSplitter", True)
        splitter.setHandleWidth(5)
        splitter.setChildrenCollapsible(False)

        # 左侧：项目列表面板
        self._project_panel = ProjectListPanel(self._ctx)
        splitter.addWidget(self._project_panel)

        # Preserve the original page objects and indices behind grouped navigation.
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(10, 4, 4, 4)
        right_layout.setSpacing(8)
        self._navigation = ParaTranzNavigation(right)
        right_layout.addWidget(self._navigation)
        self._tabs = QTabWidget()
        self._tabs.setAccessibleName("ParaTranz 功能分类")
        self._tabs.setProperty("tbParaTranzContentHost", True)

        self._overview = OverviewTab(self._ctx)
        self._files = FilesTab(self._ctx)
        self._strings = StringsTab(
            self._ctx,
            theme_view=self._theme_view,
            domain_brushes=self._domain_brushes,
        )
        self._terms = TermsTab(self._ctx)
        self._members = MembersTab(self._ctx)
        self._history = HistoryTab(self._ctx)
        self._contribution = ContributionTab(self._ctx)
        self._export = ExportTab(self._ctx)
        self._issues = IssuesTab(self._ctx)

        self._tabs.addTab(self._overview, "概览")
        self._tabs.addTab(self._files, "文件管理")
        self._tabs.addTab(self._strings, "词条管理")
        self._tabs.addTab(self._terms, "术语管理")
        self._tabs.addTab(self._members, "成员管理")
        self._tabs.addTab(self._history, "历史记录")
        self._tabs.addTab(self._contribution, "贡献统计")
        self._tabs.addTab(self._export, "导出管理")
        self._tabs.addTab(self._issues, "讨论")
        self._tabs.tabBar().hide()
        self._navigation.page_requested.connect(self._tabs.setCurrentIndex)
        self._tabs.currentChanged.connect(self._navigation.select_page)
        self._files.file_activated.connect(self._open_file_strings)

        self._content = QStackedWidget(right)
        self._empty = QWidget(self._content)
        empty_layout = QVBoxLayout(self._empty)
        empty_layout.addStretch()
        self._empty_card = QFrame(self._empty)
        self._empty_card.setProperty("tbParaTranzCard", True)
        self._empty_card.setFixedWidth(420)
        self._empty_card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        card_layout = _EmptyCardLayout(self._empty_card)
        card_layout.setContentsMargins(28, 28, 28, 24)
        card_layout.setSpacing(12)
        self._empty_title = QLabel(self._empty_card)
        self._empty_title.setProperty("tbParaTranzHeading", True)
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self._empty_title)
        self._empty_message = _WrappedMessageLabel(self._empty_card)
        self._empty_message.setProperty("tbParaTranzMuted", True)
        self._empty_message.setWordWrap(True)
        self._empty_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_message.setMinimumWidth(360)
        self._empty_message.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        card_layout.addWidget(self._empty_message)
        center_row = QHBoxLayout()
        center_row.addStretch(1)
        center_row.addWidget(self._empty_card)
        center_row.addStretch(1)
        empty_layout.addLayout(center_row)
        empty_layout.addStretch()
        self._content.addWidget(self._empty)
        self._content.addWidget(self._tabs)
        right_layout.addWidget(self._content, 1)

        splitter.addWidget(right)
        splitter.setSizes([240, 960])

        layout.addWidget(splitter)

    def _sync_project(self, project) -> None:
        connected = bool(self._ctx.config.token)
        selected = project if connected else None
        bound_id = safe_bound_project_id(self._ctx)
        is_sync_target = bool(selected is not None and bound_id is not None and selected.get("id") == bound_id)
        self._navigation.set_project(selected, is_sync_target=is_sync_target)
        self._navigation.setVisible(bool(selected))
        self._content.setCurrentWidget(self._tabs if selected else self._empty)
        self._empty_title.setText("选择云端项目" if connected else "尚未连接 ParaTranz")
        self._empty_message.setText(
            "从左侧选择云端项目，开始查看文件、编辑词条或管理协作。\n浏览项目不会改变本地工程的同步目标。"
            if connected
            else "尚未连接 ParaTranz。\n请先在通用设置 → ParaTranz 中配置并验证 Token，再刷新项目列表。"
        )
        self._empty_message.updateGeometry()
        self._empty_card.updateGeometry()

    def _refresh_sync_target_state(self, *_args) -> None:
        connected = bool(self._ctx.config.token)
        selected = self._ctx.current_project if connected else None
        bound_id = safe_bound_project_id(self._ctx)
        is_sync_target = bool(selected is not None and bound_id is not None and selected.get("id") == bound_id)
        self._navigation.set_project(selected, is_sync_target=is_sync_target)
        if hasattr(self._project_panel, "refresh_binding_state"):
            self._project_panel.refresh_binding_state()

    def _apply_theme(self, snapshot: ThemeSnapshot) -> None:
        assert self._theme_view is not None
        self._domain_brushes = self._theme_view.domain_brushes(snapshot)
        self._strings.apply_domain_brushes(self._domain_brushes)
        self._tabs.update()

    def closeEvent(self, event) -> None:
        if self._theme_subscription is not None:
            self._theme_subscription.close()
            self._theme_subscription = None
        super().closeEvent(event)

    def refresh_projects(self):
        self._project_panel.load_projects()

    def has_relogin_action(self) -> bool:
        return self._strings.has_relogin_action()

    def set_project_recovery_pending(self, pending: bool) -> None:
        self._project_panel.set_project_recovery_pending(pending)

    def switch_to_mine(self):
        """切换项目列表到「我参与的」视图。"""
        self._project_panel.switch_to_mine()

    def _open_file_strings(self, file_id: int) -> None:
        self._tabs.setCurrentWidget(self._strings)
        self._strings.filter_by_file(file_id, self._files.file_name(file_id))
