# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLayout, QMenu, QPushButton, QSizePolicy, QWidget

from transbridge.ui.foundation.tabler_icons import tabler_icon

from .theme_support import CHIP_STRUCTURE_STYLE, SmartAssistantTheme


class QuickActionsChips(QWidget):
    """Quick actions whose colour comes from the owning panel's snapshot."""

    action_clicked = pyqtSignal(str)
    skill_triggered = pyqtSignal(str)

    _ACTIONS = [
        ("翻译选中", "请翻译当前选中的词条", "language"),
        ("质量检查", "请检查当前集合的翻译质量", "shield-check"),
        ("术语查询", "请查询以下术语：", "book"),
        ("导出", "请导出当前集合为 JSON", "list-details"),
    ]

    def __init__(self, parent=None, *, theme: SmartAssistantTheme | None = None):
        super().__init__(parent)
        self._theme = theme or SmartAssistantTheme()
        self._buttons: list[QPushButton] = []
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("快捷操作")
        layout = QHBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        for label, prompt, icon_name in self._ACTIONS:
            button = QPushButton(label)
            button.setProperty("tbIconName", icon_name)
            button.setAccessibleName(f"快捷操作：{label}")
            button.setToolTip(prompt)
            button.setStyleSheet(CHIP_STRUCTURE_STYLE)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked, value=prompt: self.action_clicked.emit(value))
            self._buttons.append(button)
            layout.addWidget(button)
        self._skill_btn = QPushButton("技能")
        self._skill_btn.setProperty("tbIconName", "sparkles")
        self._skill_btn.setAccessibleName("选择技能")
        self._skill_btn.setToolTip("查看技能说明并编辑要求，确认后启动")
        self._skill_btn.setStyleSheet(CHIP_STRUCTURE_STYLE)
        self._skill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._skill_btn.clicked.connect(self._show_skill_menu)
        self._buttons.append(self._skill_btn)
        layout.addWidget(self._skill_btn)
        self._overflow = QPushButton("更多")
        self._overflow.setAccessibleName("更多快捷操作")
        self._overflow.setStyleSheet(CHIP_STRUCTURE_STYLE)
        self._overflow.clicked.connect(self._show_overflow)
        layout.addWidget(self._overflow)
        self._overflow.hide()
        self._overflow_menu = QMenu(self)
        self._skill_menu = QMenu(self)
        layout.addStretch()
        self.apply_theme(self._theme)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_buttons(event.size().width())

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and hasattr(self, "_overflow"):
            self._fit_buttons(self.width())
        return result

    def _fit_buttons(self, width):
        spacing = self.layout().spacing()
        widths = [button.sizeHint().width() for button in self._buttons]
        visible_count = len(widths)
        if sum(widths) + spacing * (len(widths) - 1) > width:
            remaining = width - self._overflow.sizeHint().width()
            visible_count = 0
            for button_width in widths:
                remaining -= button_width + spacing
                if remaining < 0:
                    break
                visible_count += 1
        for index, button in enumerate(self._buttons):
            if button.hasFocus() and index >= visible_count:
                self._overflow.show()
                self._overflow.setFocus(Qt.FocusReason.OtherFocusReason)
            button.setVisible(index < visible_count)
        self._overflow.setVisible(visible_count < len(self._buttons))

    def _show_overflow(self) -> None:
        menu = self._overflow_menu
        menu.clear()
        for index, button in enumerate(self._buttons):
            if button.isHidden():
                action = menu.addAction(button.text())
                action.setData(index)
                action.setEnabled(button.isEnabled())
                action.setToolTip(button.toolTip())
        chosen = menu.exec(self._overflow.mapToGlobal(self._overflow.rect().bottomLeft()))
        if chosen is not None:
            self._buttons[chosen.data()].click()

    def apply_theme(self, theme: SmartAssistantTheme) -> None:
        self._theme = theme
        theme.apply_surface(self._overflow)
        for button in self._buttons:
            theme.apply_surface(button)
            button.setIcon(tabler_icon(button, str(button.property("tbIconName")), 14))

    def _show_skill_menu(self) -> None:
        from transbridge.smart_assistant.skills import SkillRegistry

        skills = SkillRegistry.list_all()
        menu = self._skill_menu
        menu.clear()
        if not skills:
            menu.addAction("暂无可用技能").setEnabled(False)
        else:
            for spec in skills:
                action = menu.addAction(spec.display_name)
                action.setToolTip(spec.description)
                action.setData(spec.name)
        anchor = self._overflow if self._skill_btn.isHidden() else self._skill_btn
        chosen = menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        if chosen is not None:
            self.skill_triggered.emit(chosen.data())

    def set_context(self, *, project_available: bool, selected_count: int) -> None:
        for index, (_label, prompt, _icon) in enumerate(self._ACTIONS):
            requires_project = index in {0, 1, 3}
            available = not requires_project or project_available
            hint = "" if available else "请先打开项目。"
            if index == 0 and project_available and not selected_count:
                available, hint = False, "请先在工作台选择词条。"
            self._buttons[index].setEnabled(available)
            self._buttons[index].setCursor(
                Qt.CursorShape.PointingHandCursor if available else Qt.CursorShape.ArrowCursor
            )
            self._buttons[index].setToolTip(hint or prompt)


__all__ = ["QuickActionsChips"]
