# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Small shared helpers for settings-center pages."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtWidgets import QFormLayout, QFrame, QLabel, QLineEdit, QSpinBox, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import style_readonly_field


class SettingsPage(QWidget):
    """Minimal page contract consumed by the settings composition root."""

    def apply_to_draft(self) -> None:
        raise NotImplementedError


def unavailable_page(message: str, parent: QWidget | None = None) -> QWidget:
    page = QWidget(parent)
    layout = QFormLayout(page)
    note = QLabel(message, page)
    note.setWordWrap(True)
    note.setProperty("tbSecondary", True)
    layout.addRow(note)
    return page


def password_editor(
    configured: bool,
    *,
    read_only: bool = False,
    parent: QWidget | None = None,
) -> QLineEdit:
    editor = QLineEdit(parent)
    editor.setEchoMode(QLineEdit.EchoMode.Password)
    if read_only:
        style_readonly_field(editor)
        editor.setEnabled(False)
        editor.setProperty("environmentCredential", True)
        editor.setPlaceholderText("由环境变量提供（只读）")
    else:
        ComponentStyle.apply_static(editor, ComponentKind.INPUT)
        editor.setPlaceholderText("已配置；留空保持不变" if configured else "未配置")
    return editor


def apply_if_present(target: object, attr: str, value: object) -> None:
    if hasattr(target, attr):
        setattr(target, attr, value)


def signal_dirty(widget: QWidget, callback: Callable[[], None] | None) -> None:
    if callback is None:
        return
    for signal_name in ("textChanged", "valueChanged", "currentIndexChanged", "toggled"):
        signal = getattr(widget, signal_name, None)
        if signal is not None:
            signal.connect(callback)
            return


def section_heading(text: str, parent: QWidget | None = None) -> QLabel:
    label = QLabel(text, parent)
    label.setProperty("tbSectionHeading", True)
    return label


def section_divider(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setProperty("tbSectionDivider", True)
    return line


def readonly_info_field(parent: QWidget | None = None) -> QLineEdit:
    field = QLineEdit(parent)
    style_readonly_field(field)
    return field


def spin_box(minimum: int, maximum: int, value: int, parent) -> QSpinBox:
    widget = QSpinBox(parent)
    ComponentStyle.apply_static(widget, ComponentKind.INPUT)
    widget.setRange(minimum, maximum)
    widget.setValue(max(minimum, min(maximum, value)))
    return widget


__all__ = [
    "SettingsPage",
    "apply_if_present",
    "password_editor",
    "readonly_info_field",
    "section_divider",
    "section_heading",
    "signal_dirty",
    "spin_box",
    "unavailable_page",
]
