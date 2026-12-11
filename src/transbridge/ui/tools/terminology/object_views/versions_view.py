# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Publication, history and synchronization for terminology versions."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState

from ..build_view import TechnicalDetailsBox
from ..history_view import HistoryView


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
