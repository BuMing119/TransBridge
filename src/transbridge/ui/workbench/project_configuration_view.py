# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Progressive disclosure for Workbench project settings."""

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QMenu, QPushButton, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import (
    ComponentDensity,
    ComponentKind,
    ComponentStyle,
    SemanticState,
)
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.components.status_feedback import ReservedTextButton, open_text_details
from transbridge.ui.workbench.remote_target_presenter import RemoteTargetViewState
from transbridge.ui.workbench.remote_target_view import RemoteTargetView
from transbridge.ui.workbench.terminology_profile_bar import TerminologyProfileBar


class ProjectConfigurationView(QWidget):
    def __init__(
        self,
        remote_target: RemoteTargetView,
        profile_bar: TerminologyProfileBar | None,
        parent=None,
        *,
        embed_remote_target: bool = True,
    ) -> None:
        super().__init__(parent)
        self._profile_bar = profile_bar
        self._embed_remote_target = embed_remote_target
        self._remote_state = remote_target.state
        self.action = QAction("项目配置…", self)
        self.action.triggered.connect(self.expand)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.badge = ReservedTextButton("译名", ("译名", "已应用", "预览", "读取中", "错误"), self)
        self.badge.setAccessibleName("项目配置与译名方案状态")
        ComponentStyle.apply_static(self.badge, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        menu = QMenu(self.badge)
        menu.addAction(self.action)
        menu.addAction("查看完整状态…", self._show_details)
        self.badge.setMenu(menu)
        self.badge.refresh_width()
        if embed_remote_target:
            remote_row = QHBoxLayout()
            remote_row.addWidget(remote_target, 1)
            if profile_bar is not None:
                remote_row.addWidget(self.badge)
            layout.addLayout(remote_row)
        self.panel = QFrame()
        ComponentStyle.apply_static(self.panel, ComponentKind.CARD)
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(8, 4, 8, 4)
        panel_layout.setSpacing(6)
        panel_header = QHBoxLayout()
        panel_header.addStretch()
        self._collapse = QPushButton("收起项目配置")
        ComponentStyle.apply_static(self._collapse, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self._collapse.clicked.connect(self._close_panel)
        panel_header.addWidget(self._collapse)
        panel_layout.addLayout(panel_header)
        if profile_bar is not None:
            panel_layout.addWidget(profile_bar)
            profile_bar.status_changed.connect(self._render)
        remote_target.state_changed.connect(self._render_target)
        layout.addWidget(self.panel)
        self._close_panel()

    def expand(self) -> None:
        self.panel.show()
        self._render()
        self._collapse.setFocus()

    def _close_panel(self) -> None:
        self.panel.hide()
        self._render()

    def _render(self) -> None:
        collapsed = self.panel.isHidden()
        target = self._remote_state
        target_summary = target.summary or target.title
        target_detail = f"{target_summary}\n{target.detail}" if target.detail else target_summary

        summary, profile_notice, profile_detail, semantic = self._profile_presentation()
        self._details = "\n".join(dict.fromkeys(filter(None, (summary, profile_notice, profile_detail, target_detail))))
        self.action.setToolTip(literal_tooltip(self._details))
        self.badge.setToolTip(literal_tooltip(self._details))
        self.badge.setAccessibleDescription(self._details)
        state = self._profile_bar.state if self._profile_bar is not None else None
        label = "错误" if semantic is SemanticState.ERROR else "译名"
        if state is not None and semantic is not SemanticState.ERROR:
            if state.loading:
                label = "读取中"
            elif state.is_preview:
                label = "预览"
            elif state.enabled:
                label = "已应用"
        self.badge.setText(label)
        ComponentStyle.apply_state(self.badge, semantic)
        if self._embed_remote_target:
            self.show()
        else:
            self.setVisible(not collapsed)

    def _show_details(self) -> None:
        open_text_details(self.badge, "项目配置状态", self._details)

    def _profile_presentation(self) -> tuple[str, str, str, SemanticState]:
        bar = self._profile_bar
        if bar is None:
            return "", "", "", SemanticState.DEFAULT
        state = bar.state
        selected = state.selected_revision.name if state.selected_revision is not None else "项目默认"
        applied = state.applied_revision.name if state.applied_revision is not None else "项目默认"
        summary = f"译名 · {applied}"
        if state.load_error or state.selection_error:
            return summary, state.detail, bar.detail.full_text, SemanticState.ERROR
        if state.loading:
            return summary, state.detail, bar.detail.full_text, SemanticState.INFO
        if state.is_preview:
            notice = f"译名预览未应用 · {selected}（当前版本使用 {applied}）"
            if bar.alignment_detail:
                notice = f"{notice} · {bar.alignment_detail}"
            return summary, notice, notice, SemanticState.INFO
        return summary, bar.alignment_detail, bar.detail.full_text, SemanticState.DEFAULT

    def _render_target(self, state: RemoteTargetViewState) -> None:
        self._remote_state = state
        self._render()
