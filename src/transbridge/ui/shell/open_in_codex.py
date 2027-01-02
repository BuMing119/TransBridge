# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The same window action appears on the start page and the file toolbar."""

from collections.abc import Callable

from PyQt6.QtWidgets import QPushButton

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle


def open_in_codex_button(open_codex: Callable[[], None], locale_service, *, name: str) -> QPushButton:
    def text(source: str, english: str) -> str:
        if locale_service is None:
            return source
        translated = locale_service.gettext(source)
        language = locale_service.snapshot.active_locale.partition("-")[0].casefold()
        return english if translated == source and language == "en" else translated

    label = text("在 Codex 中打开", "Open in Codex")
    description = text(
        "在 Codex 中新建对话。连接后可读取工程词条、修改译文并运行工作台任务。",
        "Start a new chat in Codex. Once connected, Codex can read project entries, edit translations and run tasks.",
    )
    button = QPushButton(label)
    button.setObjectName(name)
    button.setToolTip(description)
    button.setAccessibleName(label)
    button.setAccessibleDescription(description)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    button.clicked.connect(open_codex)
    return button
