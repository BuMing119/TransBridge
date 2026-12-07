# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""In-window empty onboarding and live build-progress views for the terminology workbench."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel, SemanticState


class TerminologyEmptyState(QFrame):
    """Calm onboarding view shown when a project/variant has no terminology yet."""

    extract_requested = pyqtSignal()
    import_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("terminologyEmptyState")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(12)
        root.addStretch(1)

        title = QLabel("还没有项目术语", self)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setProperty("tbTerminologySectionTitle", True)
        root.addWidget(title)

        subtitle = QLabel(
            "建立项目术语后，AI 翻译会自动保持专有名词译名一致。可直接从当前项目提取，或导入已有词库。",
            self,
        )
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        subtitle.setMaximumWidth(520)
        subtitle.setProperty("tbSecondary", True)
        root.addWidget(subtitle, 0, Qt.AlignmentFlag.AlignHCenter)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addStretch(1)
        self.extract_button = QPushButton("从项目提取术语…", self)
        ComponentStyle.apply_static(self.extract_button, ComponentKind.BUTTON)
        self.extract_button.setAutoDefault(False)
        self.extract_button.clicked.connect(self.extract_requested)
        actions.addWidget(self.extract_button)

        self.import_button = QPushButton("导入已有术语表…", self)
        ComponentStyle.apply_static(self.import_button, ComponentKind.BUTTON)
        self.import_button.setAutoDefault(False)
        self.import_button.clicked.connect(self.import_requested)
        actions.addWidget(self.import_button)
        actions.addStretch(1)
        root.addLayout(actions)

        steps = QHBoxLayout()
        steps.setSpacing(10)
        steps.addStretch(1)
        for index, heading, detail in (
            ("1", "提取或导入", "自动扫描项目来源或读取外部词库"),
            ("2", "确认差异译名", "只处理有冲突或变化的项目词条"),
            ("3", "应用到翻译", "确认发布后用于后续翻译提示词"),
        ):
            card = QFrame(self)
            card.setProperty("tbTerminologySoftCard", True)
            card.setMinimumWidth(160)
            card.setMaximumWidth(220)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(3)
            head = QLabel(f"{index}. {heading}", card)
            head.setProperty("tbSectionHeading", True)
            desc = QLabel(detail, card)
            desc.setWordWrap(True)
            desc.setProperty("tbSecondary", True)
            card_layout.addWidget(head)
            card_layout.addWidget(desc)
            steps.addWidget(card)
        steps.addStretch(1)
        root.addSpacing(8)
        root.addLayout(steps)
        root.addStretch(1)


class TerminologyBuildProgressCard(QFrame):
    """In-window progress surface displayed while a terminology extraction build runs."""

    cancel_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("terminologyBuildProgressCard")
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 24, 32, 24)
        root.setSpacing(14)
        root.addStretch(1)

        box = QFrame(self)
        box.setProperty("tbTerminologySoftCard", True)
        box.setMaximumWidth(560)
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(20, 18, 20, 18)
        box_layout.setSpacing(10)

        self.title = QLabel("正在整理与抽取术语…", box)
        self.title.setProperty("tbTerminologySectionTitle", True)
        box_layout.addWidget(self.title)

        self.status_label = ElidedLabel("正在准备构建任务…", box)
        self.status_label.setProperty("tbSecondary", True)
        box_layout.addWidget(self.status_label)

        self.progress = QProgressBar(box)
        ComponentStyle.apply_static(self.progress, ComponentKind.PROGRESS)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setRange(0, 0)
        box_layout.addWidget(self.progress)

        self.detail_label = QLabel("完成前不会影响当前已生效术语，可随时安全停止。", box)
        self.detail_label.setWordWrap(True)
        self.detail_label.setProperty("tbSecondary", True)
        box_layout.addWidget(self.detail_label)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.cancel_button = QPushButton("停止", box)
        self.cancel_button.setEnabled(False)
        ComponentStyle.apply_static(self.cancel_button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.cancel_button, SemanticState.ERROR)
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.cancel_requested)
        actions.addWidget(self.cancel_button)
        box_layout.addLayout(actions)

        root.addWidget(box, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addStretch(1)

    def set_progress(self, status: str, detail: str, *, completed: int, total: int, terminal: bool) -> None:
        self.status_label.set_full_text(status or "正在处理…")
        self.detail_label.setText(detail or "完成前不会影响当前已生效术语。")
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(min(completed, total))
        else:
            self.progress.setRange(0, 1 if terminal else 0)
            if terminal:
                self.progress.setValue(1)
        self.cancel_button.setEnabled(not terminal)


__all__ = ["TerminologyBuildProgressCard", "TerminologyEmptyState"]
