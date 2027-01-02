# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose an external agent without preparing a workspace until the user launches it."""

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt
from PyQt6.QtGui import QIcon, QPainter, QPalette, QPixmap
from PyQt6.QtWidgets import QApplication, QDialog, QGridLayout, QLayout, QSizePolicy, QToolButton

from transbridge.ui.foundation.tabler_icons import tabler_pixmap

_AGENTS = (
    ("Codex", "codex"),
    ("Claude Code", "claude-code"),
    ("Antigravity", "antigravity"),
    ("DeepSeek Harness", "deepseek-harness"),
    ("OpenCode", "opencode"),
)
_COLUMNS = 4
_ICON_SIZE = QSize(84, 64)


def _agent_icon(dialog: QDialog, logo: str, *, locked: bool) -> QIcon:
    dpr = dialog.devicePixelRatioF()
    palette = dialog.palette()
    color = (
        QApplication.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
        if locked
        else palette.color(QPalette.ColorRole.Link)
    )
    background = palette.color(QPalette.ColorRole.Window)
    tile = QPixmap(_ICON_SIZE * dpr)
    tile.setDevicePixelRatio(dpr)
    tile.fill(Qt.GlobalColor.transparent)
    with QPainter(tile) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(21, 6, tabler_pixmap(logo, 42, color, dpr=dpr))
        if locked:
            ink = palette.color(QPalette.ColorRole.Shadow)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            painter.drawEllipse(QRectF(63, 38, 18, 18))
            painter.drawPixmap(65, 40, tabler_pixmap("lock", 14, background, dpr=dpr))
    icon = QIcon(tile)
    icon.addPixmap(tile, QIcon.Mode.Disabled)
    return icon


class AgentConnectionDialog(QDialog):
    def __init__(self, parent, locale=None):
        super().__init__(parent)
        text = locale.gettext if locale is not None else str
        self.setWindowTitle(text("选择外部 Agent"))
        self.setObjectName("agentConnectionDialog")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        grid = QGridLayout(self)
        grid.setContentsMargins(18, 18, 18, 18)
        grid.setSpacing(8)
        grid.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self._buttons = []
        for index, (name, logo) in enumerate(_AGENTS):
            button = QToolButton(self)
            button.setProperty("tbAgentTile", True)
            button.setText(name)
            button.setAccessibleName(name)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setIconSize(_ICON_SIZE)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            if name == "Codex":
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                button.clicked.connect(self.accept)
                hint = text("在 Codex 中打开当前工作台")
            else:
                button.setEnabled(False)
                hint = text("暂未支持")
            button.setAccessibleDescription(hint)
            button.setToolTip(hint)
            button.setIcon(_agent_icon(self, logo, locked=not button.isEnabled()))
            self._buttons.append((button, logo))
            grid.addWidget(button, *divmod(index, _COLUMNS))
        for column in range(_COLUMNS):
            grid.setColumnStretch(column, 1)
        self._size_columns()

    def _size_columns(self):
        width = max(button.sizeHint().width() for button, _ in self._buttons)
        for column in range(_COLUMNS):
            self.layout().setColumnMinimumWidth(column, width)

    def event(self, event):
        handled = super().event(event)
        if not getattr(self, "_buttons", None):
            return handled
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.DevicePixelRatioChange):
            for button, logo in self._buttons:
                button.setIcon(_agent_icon(self, logo, locked=not button.isEnabled()))
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._size_columns()
        return handled

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(self.focusWidget(), QToolButton):
            self.focusWidget().click()
            return
        super().keyPressEvent(event)
