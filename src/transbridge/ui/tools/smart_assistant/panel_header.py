# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compact session header for the floating Smart Assistant workspace."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

from transbridge.smart_assistant.service_readiness import ServiceAvailability
from transbridge.ui.foundation.components import ElidedLabel
from transbridge.ui.foundation.tabler_icons import tabler_icon

from .theme_support import HEADER_STRUCTURE_STYLE, QUIET_BUTTON_STYLE, TRANSPARENT_STRUCTURE_STYLE, SmartAssistantTheme


class _HeaderSummary(QFrame):
    """Compact state pill; emits clicked only when settings navigation is wired."""

    clicked = pyqtSignal()

    def __init__(self, caption: str, value: str, *, theme: SmartAssistantTheme) -> None:
        super().__init__()
        self._theme = theme
        self._ready = False
        self._clickable = False
        self.setObjectName("smartAssistantModelBadge")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)
        self._dot = QFrame(self)
        self._dot.setFixedSize(6, 6)
        self._dot.setProperty("tbRemoteTargetDot", True)
        self._caption = QLabel(caption)
        self._caption.setProperty("tbAssistantMeta", True)
        self._caption.setStyleSheet(TRANSPARENT_STRUCTURE_STYLE)
        self._caption.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self._value = ElidedLabel(value)
        self._value.setStyleSheet(TRANSPARENT_STRUCTURE_STYLE + " font-weight: 600;")
        layout.addWidget(self._dot)
        layout.addWidget(self._caption)
        layout.addWidget(self._value, 1)
        self.apply_theme(theme)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        margins = self.layout().contentsMargins()
        spacing = self.layout().spacing()
        value_width = self._value.fontMetrics().horizontalAdvance(self._value.full_text)
        width = (
            margins.left()
            + margins.right()
            + self._dot.width()
            + self._caption.sizeHint().width()
            + value_width
            + spacing * 2
            + 4
        )
        return QSize(min(self.maximumWidth(), width), hint.height())

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        margins = self.layout().contentsMargins()
        spacing = self.layout().spacing()
        width = (
            margins.left() + margins.right() + self._dot.width() + self._caption.sizeHint().width() + spacing * 2 + 24
        )
        return QSize(min(self.maximumWidth(), width), hint.height())

    def set_value(self, value: str, *, ready: bool = False) -> None:
        self._ready = ready
        self._value.set_full_text(value)
        self._value.setToolTip(value)
        self._apply_dot_state()
        self.updateGeometry()

    def set_status_tooltips(self, summary: str, value: str) -> None:
        self.setToolTip(summary)
        self._value.setToolTip(value)

    def set_clickable(self, clickable: bool) -> None:
        self._clickable = clickable
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus if clickable else Qt.FocusPolicy.NoFocus)
        self.setProperty("tbClickable", clickable)
        self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if self._clickable and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if not event.isAutoRepeat():
                self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _apply_dot_state(self) -> None:
        state = "success" if self._ready else "warning"
        self._dot.setProperty("tbSemanticState", state)
        self._theme.apply_semantic(self._dot, state, background=True)
        color_role = "link-visited" if self._ready else "dark"
        self._dot.setStyleSheet(f"QFrame {{ background: palette({color_role}); border: none; border-radius: 3px; }}")

    def apply_theme(self, theme: SmartAssistantTheme) -> None:
        self._theme = theme
        theme.apply_surface(self, alternate=True)
        self.setAutoFillBackground(False)
        self.setStyleSheet(
            "QFrame#smartAssistantModelBadge { background: palette(midlight); "
            "border: 1px solid palette(mid); border-radius: 11px; }"
            'QFrame#smartAssistantModelBadge[tbClickable="true"]:hover, '
            'QFrame#smartAssistantModelBadge[tbClickable="true"]:focus { '
            "background: palette(light); border-color: palette(link); }"
        )
        self._apply_dot_state()
        theme.apply_semantic(self._caption, "muted")
        theme.apply_semantic(self._value, "default")


class AssistantPanelHeader(QFrame):
    """Session and model summary inside the native window's client area."""

    settings_requested = pyqtSignal()

    def __init__(self, *, theme: SmartAssistantTheme | None = None, open_codex=None) -> None:
        super().__init__()
        self._theme = theme or SmartAssistantTheme()
        self._model_configured = False
        self._service_availability = ServiceAvailability("", False)
        self._settings_clickable = False
        self.setObjectName("smartAssistantHeader")
        self.setStyleSheet(HEADER_STRUCTURE_STYLE)
        self.setAccessibleName("会话与模型信息")
        self.setFixedHeight(44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 6, 14, 6)
        layout.setSpacing(8)
        self._identity = QLabel()
        self._identity.setObjectName("smartAssistantHeaderIcon")
        self._identity.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._identity.setFixedSize(26, 26)
        self._identity.setAccessibleName("智能助手")
        self._identity.setToolTip("智能助手")
        layout.addWidget(self._identity)
        self._title = ElidedLabel("新对话")
        self._title.setAccessibleName("当前会话")
        self._title.setStyleSheet(TRANSPARENT_STRUCTURE_STYLE + " font-weight: 600;")
        layout.addWidget(self._title, 1)

        if open_codex is not None:
            codex = QPushButton("在 Codex 中打开")
            codex.setStyleSheet(QUIET_BUTTON_STYLE)
            codex.setToolTip("Codex 可读取当前文件的全部词条、操作工作台并修改译文。")
            codex.setAutoDefault(False)
            codex.clicked.connect(open_codex)
            layout.addWidget(codex)

        self._model = _HeaderSummary("模型", "模型未配置", theme=self._theme)
        self._model.setMinimumWidth(0)
        self._model.setMaximumWidth(260)
        self._model.clicked.connect(self.settings_requested.emit)
        layout.addWidget(self._model, 0)

        self.apply_theme(self._theme)

    def set_settings_clickable(self, enabled: bool) -> None:
        self._settings_clickable = enabled
        self._model.set_clickable(enabled)
        self._refresh_model_tooltip()

    def _refresh_model_tooltip(self) -> None:
        status = self._service_availability
        name = status.model_name or "模型未配置"
        hint = "点击打开 AI 服务设置" if self._settings_clickable else ""
        detail = "\n".join(filter(None, (status.message, hint)))
        value_tip = "\n".join(filter(None, (name, status.message, hint)))
        self._model.set_status_tooltips(detail, value_tip)

    def set_model_name(self, model_name: str) -> None:
        """Change the identifier only; a name alone cannot prove service readiness."""
        value = model_name.strip()
        self._model_configured = False
        self._service_availability = ServiceAvailability(value, False, ("configuration",), "请检查 AI 服务配置。")
        self._model.set_value(value or "模型未配置", ready=False)
        self._refresh_model_tooltip()
        self.setAccessibleDescription(self._service_availability.message)
        self.apply_theme(self._theme)

    def set_service_availability(self, status: ServiceAvailability) -> None:
        self._service_availability = status
        self._model_configured = status.ready
        name = status.model_name or "模型未配置"
        self._model.set_value(name if status.ready or not status.model_name else f"{name} · 待配置", ready=status.ready)
        self._refresh_model_tooltip()
        self.setAccessibleDescription(status.message)
        self.apply_theme(self._theme)

    @property
    def service_availability(self) -> ServiceAvailability:
        return self._service_availability

    @property
    def model_configured(self) -> bool:
        return self._model_configured

    def set_session_name(self, name: str) -> None:
        title = name.strip() or "新对话"
        if title == "New conversation":
            title = "新对话"
        self._title.set_full_text(title)
        self._title.setToolTip(title)
        self._title.setAccessibleDescription(title)

    def apply_theme(self, theme: SmartAssistantTheme) -> None:
        self._theme = theme
        theme.apply_surface(self, alternate=False)
        theme.apply_semantic(self._title, "default")
        theme.apply_semantic(self._identity, "primary")
        self._identity.setStyleSheet(
            "QLabel#smartAssistantHeaderIcon { background: palette(light); "
            "border: 1px solid palette(mid); border-radius: 7px; }"
        )
        self._identity.setPixmap(tabler_icon(self._identity, "sparkles", 16, semantic="accent").pixmap(16, 16))
        self._model.apply_theme(theme)


__all__ = ["AssistantPanelHeader"]
