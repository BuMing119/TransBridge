# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Fixed-height, single-row operation feedback shared by every workbench page."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from transbridge.ui.foundation.components import ComponentDensity, ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.status_feedback import StatusLabel, open_text_details

from .build_view import TechnicalDetailsBox


class _NoticeLabel(StatusLabel):
    """Paint single-line elided text while returning the full text via ``text()``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        self._raw_text = ""
        super().__init__("", parent)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def text(self) -> str:  # noqa: N802 - Qt override
        return self._raw_text

    def set_summary(self, summary: str, *, diagnostic: str = "") -> None:
        self._raw_text = str(summary)
        super().set_summary(summary, diagnostic=diagnostic)


class OperationNotice(QFrame):
    """Reserve one single-line status row in every state so messages never shift layout."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("terminologyOperationNotice")
        self.setAccessibleName("术语操作反馈")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(38)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 4, 20, 4)
        layout.setSpacing(10)

        self.message = _NoticeLabel(self)
        self.message.setAccessibleName("术语操作状态")
        layout.addWidget(self.message, 1)

        self.details_button = QPushButton("详情…", self)
        self.details_button.setAccessibleName("查看完整操作反馈详情")
        self.details_button.setAutoDefault(False)
        ComponentStyle.apply_static(self.details_button, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(self._open_details)
        layout.addWidget(self.details_button)

        # Retained off-layout for legacy callers/tests that inspect TechnicalDetailsBox directly.
        self.details = TechnicalDetailsBox(self)
        self.details.hide()

    def show_message(self, message: str, *, details=()) -> None:
        text = str(message or "")
        self.details.set_details(details)
        self.details.hide()
        diagnostic = "\n".join(f"{item.label}: {item.value}" for item in details) if details else ""
        self.message.set_summary(text, diagnostic=diagnostic)
        has_details = bool(diagnostic or "\n" in text or len(text) > 72)
        self.details_button.setEnabled(bool(text) and has_details)

    def show_error(self, notice) -> None:
        self.show_message(
            f"{notice.title}：{notice.message}\n{notice.impact} {notice.recovery}".strip(),
            details=notice.technical_details,
        )

    def clear(self) -> None:
        self.show_message("")

    def _open_details(self) -> None:
        content = self.message.message or self.message.text()
        if content:
            open_text_details(self, "术语操作反馈详情", content)


__all__ = ["OperationNotice"]
