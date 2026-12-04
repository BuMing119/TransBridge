# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Readiness-specific empty state using real navigation callbacks supplied by the shell."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from transbridge.ui.foundation.tabler_icons import tabler_icon

from .quick_actions import QuickActionsChips
from .theme_support import BUTTON_STRUCTURE_STYLE, TRANSPARENT_STRUCTURE_STYLE, SmartAssistantTheme


class OnboardingView(QWidget):
    def __init__(self, parent=None, *, theme=None):
        super().__init__(parent)
        self._theme = theme or SmartAssistantTheme()
        self._open_settings = self._open_project = None
        self._state = (False, "", 0, "")
        self._outer_layout = QVBoxLayout(self)
        self._outer_layout.setContentsMargins(0, 20, 0, 12)
        self._outer_layout.setSpacing(0)

        self._card = QFrame(self)
        self._card.setObjectName("smartAssistantOnboardingCard")
        self._card.setStyleSheet(
            "QFrame#smartAssistantOnboardingCard { "
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 palette(base), "
            "stop:0.55 palette(base), stop:1 palette(light)); "
            "border: 1px solid palette(mid); border-radius: 14px; }"
        )
        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(14)

        header_row = QHBoxLayout()
        header_row.setSpacing(12)
        self._brand_tile = QLabel(self._card)
        self._brand_tile.setObjectName("smartAssistantBrandTile")
        self._brand_tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._brand_tile.setFixedSize(36, 36)
        self._brand_tile.setStyleSheet(
            "QLabel#smartAssistantBrandTile { background: palette(light); "
            "border: 1px solid palette(mid); border-radius: 10px; }"
        )
        header_row.addWidget(self._brand_tile, alignment=Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)
        self.title = QLabel(self._card)
        self.title.setProperty("tbAssistantOnboardingTitle", True)
        self.title.setStyleSheet(TRANSPARENT_STRUCTURE_STYLE + " font-size: 14pt; font-weight: 600;")
        self.description = QLabel(self._card)
        self.description.setProperty("tbSecondary", True)
        self.description.setStyleSheet(TRANSPARENT_STRUCTURE_STYLE)
        for label in (self.title, self.description):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            text_col.addWidget(label)
        header_row.addLayout(text_col, 1)
        card_layout.addLayout(header_row)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        self.configure_button = QPushButton("配置 AI 服务", self._card)
        self.open_project_button = QPushButton("打开项目", self._card)
        for button in (self.configure_button, self.open_project_button):
            button.setStyleSheet(BUTTON_STRUCTURE_STYLE)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            actions_row.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        actions_row.addStretch(1)
        card_layout.addLayout(actions_row)

        self.configure_button.clicked.connect(self._configure)
        self.open_project_button.clicked.connect(self._open)
        self.quick = QuickActionsChips(self._card, theme=self._theme)
        card_layout.addWidget(self.quick)
        self._outer_layout.addWidget(self._card)

        self.apply_theme(self._theme)
        self.set_state(model_configured=False, project_name="", selected_count=0)

    def set_vertical_offset(self, top: int) -> None:
        self._outer_layout.setContentsMargins(0, max(8, top), 0, 12)

    def configure_navigation(self, *, open_settings=None, open_project=None):
        self._open_settings, self._open_project = open_settings, open_project
        self.set_state(
            model_configured=self._state[0],
            project_name=self._state[1],
            selected_count=self._state[2],
            service_message=self._state[3],
        )

    def set_state(self, *, model_configured: bool, project_name: str, selected_count: int, service_message: str = ""):
        self._state = (model_configured, project_name, selected_count, service_message)
        if not model_configured:
            title = "先配置 AI 服务"
            description = service_message or "配置模型、服务地址和 API Key 后，可以提问或处理项目中的词条。"
            if self._open_settings is None:
                description += "请从主窗口的设置 → AI 服务完成配置。"
        elif not project_name:
            title = "从提问开始，或打开一个项目"
            description = "可以先进行一般问答或参考文件解读；翻译、质量检查和导出需要打开项目。"
            if self._open_project is None:
                description += "请从主窗口打开项目。"
        elif not selected_count:
            title = f"已打开 {project_name}"
            description = "可以提问或检查项目。若要翻译选中的内容，请先在工作台选择词条。"
        else:
            title = f"准备处理选中的 {selected_count} 条词条"
            description = "发送时会保存本次范围；之后改变工作台选区，不会改写已提交任务的范围。"
        self.title.setText(title)
        self.description.setText(description)
        self.configure_button.setVisible(not model_configured and self._open_settings is not None)
        self.open_project_button.setVisible(not project_name and self._open_project is not None)
        self.quick.setEnabled(model_configured)
        self.quick.set_context(project_available=bool(project_name), selected_count=selected_count)

    def _configure(self):
        if self._open_settings is not None:
            self._open_settings()

    def _open(self):
        if self._open_project is not None:
            self._open_project()

    def apply_theme(self, theme):
        self._theme = theme
        theme.apply_canvas(self)
        self.setAutoFillBackground(False)
        theme.apply_surface(self._card)
        theme.apply_semantic(self._brand_tile, "primary")
        self._brand_tile.setPixmap(tabler_icon(self._brand_tile, "sparkles", 20, semantic="accent").pixmap(20, 20))
        theme.apply_semantic(self.title, "default")
        theme.apply_semantic(self.description, "muted")
        theme.apply_accent(self.configure_button)
        theme.apply_surface(self.open_project_button)
        self.quick.apply_theme(theme)
