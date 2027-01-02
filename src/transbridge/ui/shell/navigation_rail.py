# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Modern desktop navigation rail without owning application state."""

from __future__ import annotations

from pathlib import Path
import sys

from PyQt6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFontMetrics, QIcon, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPalette, QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.tabler_icons import tabler_pixmap
from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.shell.navigation_button import (
    NAV_ICON_SIZE,
    NAV_PRIMARY_SPACING,
    NAV_RAIL_MARGIN_X,
    NAV_RAIL_MARGIN_Y,
    NAV_RAIL_WIDTH,
    NAV_UTILITY_SPACING,
    NavigationButton,
    NavigationDivider,
)
from transbridge.ui.shell.update_button import UpdateButton

_AVATAR_SIZE = 32
_NAV_ICON_SIZE = NAV_ICON_SIZE
_RASTER_RENDER_SCALE = 4


def _ui_asset_path(name: str) -> Path | None:
    """Resolve a UI asset in source and PyInstaller layouts."""

    bundle_root = getattr(sys, "_MEIPASS", None)
    candidate = (
        Path(bundle_root) / "transbridge" / "ui" / "assets" / name
        if bundle_root is not None
        else Path(__file__).resolve().parents[1] / "assets" / name
    )
    return candidate if candidate.is_file() else None


def _outlined_asset_icon(widget: QWidget, asset_path: Path, size: int = _NAV_ICON_SIZE) -> QIcon:
    """Outline the asset's alpha contour and preserve its original artwork."""

    source = QPixmap(str(asset_path))
    if source.isNull():
        return QIcon()
    render_scale = _RASTER_RENDER_SCALE
    render_size = size * render_scale
    source = source.scaled(
        render_size,
        render_size,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    outlined = QPixmap(render_size, render_size)
    outlined.fill(Qt.GlobalColor.transparent)
    painter = QPainter(outlined)
    radius = render_scale
    for y_offset in range(-radius, radius + 1):
        for x_offset in range(-radius, radius + 1):
            if x_offset * x_offset + y_offset * y_offset <= radius * radius:
                painter.drawPixmap(x_offset, y_offset, source)
    border_color = widget.palette().color(QPalette.ColorRole.WindowText)
    border_color.setAlpha(110)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(outlined.rect(), border_color)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.drawPixmap(0, 0, source)
    painter.end()
    # Retain the supersampled artwork so Qt can choose physical pixels for
    # each screen without enlarging an already-downsampled 18 px bitmap.
    outlined.setDevicePixelRatio(render_scale)
    return QIcon(outlined)


class _AccountEntryButton(QPushButton):
    """Remember whether the account menu was opened with the pointer."""

    invoked_by_mouse = False

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        hint = super().sizeHint()
        return hint if self.layout() is None else hint.expandedTo(self.layout().sizeHint())

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self.invoked_by_mouse = True
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() in {Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Space}:
            self.invoked_by_mouse = False
        super().keyPressEvent(event)


class NavigationRail(QFrame):
    """Emit page and intent requests while retaining no business state."""

    page_requested = pyqtSignal(int)
    intent_requested = pyqtSignal(str)
    account_connection_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None, *, theme_view=None) -> None:
        super().__init__(parent)
        self.setObjectName("tbNavigationRail")
        self.setAccessibleName("主导航")
        self.setFixedWidth(NAV_RAIL_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(NAV_RAIL_MARGIN_X, NAV_RAIL_MARGIN_Y, NAV_RAIL_MARGIN_X, NAV_RAIL_MARGIN_Y)
        layout.setSpacing(0)

        primary_layout = QVBoxLayout()
        primary_layout.setContentsMargins(0, 0, 0, 0)
        primary_layout.setSpacing(NAV_PRIMARY_SPACING)

        self._page_group = QButtonGroup(self)
        self._page_group.setExclusive(True)
        self._page_buttons: list[QToolButton] = []
        self._add_page(primary_layout, "开始", "home", 2)
        self._add_page(primary_layout, "工作台", "layout-dashboard", 0)
        self._paratranz_button = self._add_page(primary_layout, "ParaTranz", "paratranz", 1)
        self._add_page(primary_layout, "Nexus Mods", "nexus-mods", 3)
        layout.addLayout(primary_layout)
        layout.addStretch(1)

        self._divider = NavigationDivider(self)
        layout.addWidget(self._divider)

        utility_layout = QVBoxLayout()
        utility_layout.setContentsMargins(0, 0, 0, 0)
        utility_layout.setSpacing(NAV_UTILITY_SPACING)

        self._update_button = UpdateButton(self)
        self._update_button.clicked.connect(lambda: self.intent_requested.emit(IntentId.HELP_CHECK_UPDATE.value))
        utility_layout.addWidget(self._update_button)
        self.set_update_available(False)
        self._add_intent(utility_layout, "设置", "settings", IntentId.SETTINGS_APPEARANCE)
        self._add_intent(utility_layout, "帮助", "help-circle", IntentId.HELP_CONTEXT)
        self._add_intent(utility_layout, "关于", "info-circle", IntentId.HELP_ABOUT)
        layout.addLayout(utility_layout)

        self._user_panel = _AccountEntryButton(self)
        self._in_header = False
        self._user_panel.setObjectName("tbNavigationUser")
        self._user_panel.setProperty("tbAccountEntry", True)
        self._user_panel.setFlat(True)
        self._user_panel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._user_panel.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._user_panel.setAccessibleName("账户与服务")
        self._user_panel.setAccessibleDescription("打开账户信息、服务连接和通用设置")
        self._user_panel.setToolTip("账户与服务")
        self._user_panel.setMinimumHeight(_AVATAR_SIZE + 16)
        user_layout = QHBoxLayout(self._user_panel)
        user_layout.setContentsMargins(4, 8, 4, 8)
        user_layout.setSpacing(8)
        self._avatar = QLabel("本", self._user_panel)
        self._avatar.setProperty("tbAvatar", True)
        self._avatar.setAccessibleName("当前用户头像")
        self._avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._avatar.setFixedSize(_AVATAR_SIZE, _AVATAR_SIZE)
        user_layout.addWidget(self._avatar)
        identity = QVBoxLayout()
        identity.setSpacing(0)
        self._user_name = QLabel("本地用户", self._user_panel)
        self._user_name.setTextFormat(Qt.TextFormat.PlainText)
        self._user_name.setAccessibleName("当前用户")
        self._user_name.setMaximumWidth(82)
        presence = QHBoxLayout()
        presence.setSpacing(4)
        self._presence_dot = QLabel("●", self._user_panel)
        self._presence_dot.setProperty("tbConnectionState", "local")
        self._user_state = QLabel("本地模式", self._user_panel)
        self._user_state.setProperty("tbSecondary", True)
        self._user_state.setAccessibleName("用户连接状态")
        self._user_state.setAccessibleDescription("当前未连接 ParaTranz")
        presence.addWidget(self._presence_dot)
        presence.addWidget(self._user_state)
        presence.addStretch(1)
        identity.addWidget(self._user_name)
        identity.addLayout(presence)
        user_layout.addLayout(identity, 1)
        self._account_hint = QLabel(self._user_panel)
        self._account_hint_tint = None
        self._account_hint.setProperty("tbSecondary", True)
        self._account_hint.setToolTip("打开账户与服务")
        user_layout.addWidget(self._account_hint)
        for label in (self._avatar, self._user_name, self._presence_dot, self._user_state, self._account_hint):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self._user_panel)

        self._account_menu = QMenu(self._user_panel)
        self._account_menu.setObjectName("tbAccountMenu")
        self._account_menu.setAccessibleName("账户与服务菜单")
        self._account_menu.setToolTipsVisible(True)
        self._provider_action = self._account_menu.addAction("ParaTranz · 未连接")
        self._provider_action.setProperty("tbAccountProvider", "paratranz")
        self._provider_action.setToolTip("配置 ParaTranz 连接")
        self._provider_action.triggered.connect(self._open_paratranz_account)
        self._nexus_action = self._account_menu.addAction("Nexus Mods · 未连接")
        self._nexus_action.setProperty("tbAccountProvider", "nexus")
        self._nexus_action.setToolTip("连接 Nexus Mods 账号，设置下载和打包目录")
        self._nexus_action.triggered.connect(lambda: self.intent_requested.emit(IntentId.SETTINGS_NEXUS.value))
        self._account_menu.addSeparator()
        self._manage_services_action = self._account_menu.addAction("服务与 API 配置…")
        self._manage_services_action.setToolTip("配置当前可用的服务连接")
        self._manage_services_action.triggered.connect(
            lambda: self.intent_requested.emit(IntentId.SETTINGS_SERVICES.value)
        )
        self._appearance_action = self._account_menu.addAction("外观与通用设置…")
        self._appearance_action.triggered.connect(
            lambda: self.intent_requested.emit(IntentId.SETTINGS_APPEARANCE.value)
        )
        self._account_menu.aboutToHide.connect(self._release_mouse_account_focus)
        self._paratranz_connected = False
        self._user_panel.clicked.connect(self._show_account_menu)
        # The account entry may move to the header and inherit its palette.
        self._account_hint.installEventFilter(self)
        self._refresh_icons()
        self.set_current_page(0)

    def _add_page(self, layout: QVBoxLayout, text: str, icon_id: str, index: int) -> QToolButton:
        button = self._button(text, icon_id, utility=False)
        button.setCheckable(True)
        button.clicked.connect(lambda _checked=False, value=index: self.page_requested.emit(value))
        self._page_group.addButton(button, index)
        self._page_buttons.append(button)
        layout.addWidget(button)
        return button

    def _add_intent(self, layout: QVBoxLayout, text: str, icon_id: str, intent: IntentId) -> QToolButton:
        button = self._button(text, icon_id, utility=True)
        button.clicked.connect(lambda _checked=False, value=intent: self.intent_requested.emit(value.value))
        layout.addWidget(button)
        return button

    def _button(self, text: str, icon_id: str, *, utility: bool = False) -> NavigationButton:
        button = NavigationButton(self, utility=utility)
        button.setText(text)
        button.setAccessibleName(text.strip())
        button.set_icon_id(icon_id)
        return button

    def eventFilter(self, source: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if source is self._account_hint and event.type() == QEvent.Type.PaletteChange:
            self._refresh_icons()
        return super().eventFilter(source, event)

    def _refresh_icons(self) -> None:
        color = self._account_hint.palette().color(QPalette.ColorRole.Text)
        if color != self._account_hint_tint:
            self._account_hint.setPixmap(tabler_pixmap("chevron-down", 14, color, dpr=_RASTER_RENDER_SCALE))
            self._account_hint_tint = color

    def set_current_page(self, index: int) -> None:
        button = self._page_group.button(index)
        if button is not None:
            button.setChecked(True)

    def set_update_available(self, available: bool, version: str | None = None) -> None:
        self._update_button.set_available(available, version)

    def set_update_checking(self, checking: bool) -> None:
        self._update_button.set_checking(checking)

    def set_user(self, user: dict | None, *, nexus_name: str = "") -> None:
        nexus_label = QFontMetrics(self._account_menu.font()).elidedText(
            nexus_name or "未连接", Qt.TextElideMode.ElideRight, 190
        )
        self._nexus_action.setText(f"Nexus Mods · {nexus_label.replace('&', '&&')}")
        if not user:
            label = nexus_name or ("账户与服务" if self._in_header else "本地用户")
            self._user_name.setText(
                QFontMetrics(self._user_name.font()).elidedText(label, Qt.TextElideMode.ElideRight, 82)
            )
            self._user_name.setToolTip(label)
            self._user_state.setText("Nexus Mods" if nexus_name else "本地模式")
            self._presence_dot.setProperty("tbConnectionState", "online" if nexus_name else "local")
            self._user_state.setAccessibleDescription("Nexus Mods 已配置" if nexus_name else "当前未连接服务")
            self._provider_action.setText("ParaTranz · 未连接")
            self._provider_action.setToolTip("配置 ParaTranz 连接")
            self._paratranz_connected = False
            if self._in_header:
                self._user_panel.setAccessibleName(f"Nexus Mods 账号 · {nexus_name}" if nexus_name else "账户与服务")
                self._account_hint.setVisible(not self._avatar.isHidden())
            self._set_avatar_fallback(nexus_name or "本地用户")
            self._refresh_dynamic_style(self._presence_dot)
            return
        name = user.get("nickname") or user.get("username") or "已登录"
        display_name = str(name)
        self._user_name.setText(
            QFontMetrics(self._user_name.font()).elidedText(display_name, Qt.TextElideMode.ElideRight, 82)
        )
        self._user_name.setToolTip(display_name)
        self._user_state.setText("在线")
        self._presence_dot.setProperty("tbConnectionState", "online")
        self._user_state.setAccessibleDescription("ParaTranz 已连接，当前在线")
        menu_name = QFontMetrics(self._account_menu.font()).elidedText(
            display_name,
            Qt.TextElideMode.ElideRight,
            190,
        )
        self._provider_action.setText(f"ParaTranz · {menu_name}")
        self._provider_action.setToolTip("查看 ParaTranz 账户信息")
        self._paratranz_connected = True
        if self._in_header:
            self._user_panel.setAccessibleName(f"ParaTranz 账号 · {display_name}")
            self._account_hint.setVisible(not self._avatar.isHidden())
        self._set_avatar_fallback(display_name)
        self._refresh_dynamic_style(self._presence_dot)
        payload = user.get("_avatar_bytes")
        if isinstance(payload, (bytes, bytearray, memoryview)):
            self._apply_avatar_payload(bytes(payload))

    def _show_account_menu(self) -> None:
        menu_size = self._account_menu.sizeHint()
        offset = (
            QPoint(self._user_panel.width() - menu_size.width(), self._user_panel.height())
            if self._in_header
            else QPoint(0, -menu_size.height() - 4)
        )
        anchor = self._user_panel.mapToGlobal(offset)
        self._account_menu.popup(anchor)

    def take_header_account(self) -> QPushButton:
        self._in_header = True
        self.layout().removeWidget(self._user_panel)
        self._user_panel.setObjectName("shellParaTranzAccount")
        self._user_panel.layout().setContentsMargins(6, 7, 10, 7)
        self._user_panel.setMinimumHeight(36)
        self._user_name.setMaximumWidth(110)
        self._presence_dot.hide()
        self._user_state.hide()
        return self._user_panel

    def set_compact_account(self, compact: bool) -> None:
        self._avatar.setVisible(not compact)
        self._account_hint.setVisible(not compact)
        self._user_panel.updateGeometry()

    def _release_mouse_account_focus(self) -> None:
        if not self._user_panel.invoked_by_mouse:
            return
        self._user_panel.invoked_by_mouse = False
        # QMenu restores its previous focus target after aboutToHide.  Clear
        # the mouse-only focus on the following event-loop turn so the entry
        # does not retain the keyboard-focus visual after the popup is gone.
        QTimer.singleShot(0, self._clear_closed_account_focus)

    def _clear_closed_account_focus(self) -> None:
        if self._account_menu.isVisible():
            return
        self._user_panel.clearFocus()
        self._refresh_dynamic_style(self._user_panel)

    def _open_paratranz_account(self) -> None:
        if self._in_header and not self._paratranz_connected:
            self.account_connection_requested.emit()
            return
        intent = IntentId.SETTINGS_ACCOUNT if self._paratranz_connected else IntentId.SETTINGS_SERVICES
        self.intent_requested.emit(intent.value)

    def _apply_avatar_payload(self, payload: bytes) -> None:
        source = QPixmap()
        if payload and source.loadFromData(payload):
            self._avatar.setText("")
            self._avatar.setPixmap(self._circular_avatar(source))

    def _set_avatar_fallback(self, name: str) -> None:
        self._avatar.clear()
        self._avatar.setText(next((char for char in name.strip() if not char.isspace()), "本"))

    @staticmethod
    def _circular_avatar(source: QPixmap) -> QPixmap:
        render_size = _AVATAR_SIZE * _RASTER_RENDER_SCALE
        scaled = source.scaled(
            render_size,
            render_size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(1)
        left = max(0, (scaled.width() - render_size) // 2)
        top = max(0, (scaled.height() - render_size) // 2)
        cropped = scaled.copy(left, top, render_size, render_size)
        result = QPixmap(render_size, render_size)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addEllipse(0, 0, render_size, render_size)
        painter.setClipPath(clip)
        painter.drawPixmap(0, 0, cropped)
        painter.end()
        result.setDevicePixelRatio(_RASTER_RENDER_SCALE)
        return result

    @staticmethod
    def _refresh_dynamic_style(widget: QWidget) -> None:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()


class WorkspaceShell(QWidget):
    """Compatibility page container with a modern persistent navigation rail."""

    intent_requested = pyqtSignal(str)
    start_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None, *, theme_view=None) -> None:
        super().__init__(parent)
        self.setObjectName("tbWorkspaceShell")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.navigation = NavigationRail(self, theme_view=theme_view)
        self.pages = QStackedWidget(self)
        self._standard_page: QWidget | None = None
        self.pages.setAccessibleName("主工作区")
        layout.addWidget(self.navigation)
        layout.addWidget(self.pages, 1)
        self.navigation.page_requested.connect(self._on_page_requested)
        self.navigation.intent_requested.connect(self.intent_requested.emit)
        self.pages.currentChanged.connect(self.navigation.set_current_page)

    def _on_page_requested(self, page_id: int) -> None:
        if page_id == 2:
            self.start_requested.emit()
            return
        self.setCurrentIndex(page_id)

    def addTab(self, widget: QWidget, _label: str) -> int:  # noqa: N802 - QTabWidget compatibility
        return self.pages.addWidget(widget)

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 - QTabWidget compatibility
        if (page := self.pages.widget(index)) is not None:
            self.setCurrentWidget(page)

    def setCurrentWidget(self, widget: QWidget) -> None:  # noqa: N802 - QStackedWidget compatibility
        if self._standard_page is None:
            self.pages.setCurrentWidget(widget)
        else:
            # A standard-mode background open can finish while the user is in simple mode.
            self._standard_page = widget

    def show_simple_page(self, page: QWidget) -> None:
        if self._standard_page is None:
            self._standard_page = self.pages.currentWidget()
            if self.pages.indexOf(page) == -1:
                self.pages.addWidget(page)
            self.pages.setCurrentWidget(page)

    def restore_standard_page(self) -> None:
        if self._standard_page is not None:
            page, self._standard_page = self._standard_page, None
            self.pages.setCurrentWidget(page)

    def currentIndex(self) -> int:  # noqa: N802 - QTabWidget compatibility
        return self.pages.currentIndex()

    def widget(self, index: int) -> QWidget | None:
        return self.pages.widget(index)


__all__ = ["NavigationButton", "NavigationRail", "WorkspaceShell"]
