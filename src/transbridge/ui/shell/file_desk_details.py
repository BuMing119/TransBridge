# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workflow action cards (AI, migration, export, ParaTranz) for the simple-mode file desk."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPalette
from PyQt6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    SemanticState,
    WrappingLabel,
)
from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap

from .file_desk_widgets import FileDeskActionCard

if TYPE_CHECKING:
    from .file_desk_view import FileDeskState


def make_desk_button(
    action: str,
    text: str,
    parent: QWidget,
    buttons: dict[str, QPushButton],
    on_click: Callable[[str], None],
    *,
    utility: bool = False,
    link: bool = False,
) -> QPushButton:
    button = QPushButton(text, parent)
    button.setObjectName(f"fileDesk_{action}")
    button.setAutoDefault(False)
    button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if utility:
        button.setProperty("fileDeskUtility", True)
    if link:
        button.setProperty("fileDeskLink", True)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    if action != "recent_menu":
        button.clicked.connect(lambda: on_click(action))
    buttons[action] = button
    return button


def make_value_label(name: str, parent: QWidget) -> ElidedLabel:
    label = ElidedLabel(parent=parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setAccessibleName(name)
    ComponentStyle.apply_static(label, ComponentKind.LABEL)
    return label


class FileDeskWorkflowSection(QWidget):
    """Render the 3-step translation, export, and ParaTranz workflow cards."""

    def __init__(
        self,
        parent: QWidget,
        buttons: dict[str, QPushButton],
        on_action: Callable[[str], None],
    ) -> None:
        super().__init__(parent)
        self._buttons = buttons
        details = QVBoxLayout(self)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(16)

        step1_heading = QLabel("第一步 · 获取译文", self)
        step1_heading.setProperty("fileDeskSectionHeading", True)
        details.addWidget(step1_heading)

        self._step1_columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._step1_columns.setSpacing(14)

        self.ai_card = FileDeskActionCard("AI 翻译", "自动翻译未译原文", "sparkles", self)
        self.ai_card.setObjectName("fileDesk_ai")
        self.ai_card.clicked.connect(lambda: on_action("ai"))
        buttons["ai"] = self.ai_card
        self._step1_columns.addWidget(self.ai_card, 1)

        self.import_card = FileDeskActionCard(
            "沿用已有译文",
            "从旧版插件、EET / SST / XML / JSON / Strings 导入译文",
            "book",
            self,
        )
        self.import_card.setObjectName("fileDesk_import")
        self.import_card.clicked.connect(lambda: on_action("import"))
        buttons["import"] = self.import_card
        self._step1_columns.addWidget(self.import_card, 1)
        details.addLayout(self._step1_columns)

        step2_heading = QLabel("第二步 · 导出成品", self)
        step2_heading.setProperty("fileDeskSectionHeading", True)
        details.addWidget(step2_heading)

        export_card = QFrame(self)
        export_card.setObjectName("fileDeskExportCard")
        self._export_row = QBoxLayout(QBoxLayout.Direction.LeftToRight, export_card)
        self._export_row.setContentsMargins(18, 14, 18, 14)
        self._export_row.setSpacing(14)

        export_info = QHBoxLayout()
        export_info.setSpacing(12)
        self._export_tile = QLabel(export_card)
        self._export_tile.setProperty("fileDeskCardIcon", True)
        self._export_tile.setFixedSize(40, 40)
        self._export_tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        export_info.addWidget(self._export_tile, alignment=Qt.AlignmentFlag.AlignTop)

        export_texts = QVBoxLayout()
        export_texts.setSpacing(2)
        export_title = QLabel("导出翻译文件", export_card)
        export_title.setProperty("fileDeskCardTitle", True)
        export_texts.addWidget(export_title)
        self._export_detail = WrappingLabel("可将译文写回插件或导出为 XT / EET / ParaTranz", export_card)
        self._export_detail.setProperty("fileDeskCardDetail", True)
        export_texts.addWidget(self._export_detail)
        export_info.addLayout(export_texts, 1)
        self._export_row.addLayout(export_info, 1)
        export_btn = make_desk_button("export", "转换 / 导出", export_card, buttons, on_action)
        self._export_row.addWidget(export_btn, alignment=Qt.AlignmentFlag.AlignVCenter)
        details.addWidget(export_card)

        collab_heading = QLabel("ParaTranz 协作（可选）", self)
        collab_heading.setProperty("fileDeskSectionHeading", True)
        details.addWidget(collab_heading)

        collab_card = QFrame(self)
        collab_card.setObjectName("fileDeskCollabCard")
        self._collab_layout = QVBoxLayout(collab_card)
        self._collab_layout.setContentsMargins(18, 14, 18, 14)
        self._collab_layout.setSpacing(8)

        self._collab_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._collab_row.setSpacing(12)
        self._collab_info = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._collab_info.setSpacing(8)
        collab_identity = QHBoxLayout()
        collab_identity.setSpacing(8)
        self._collab_icon = QLabel(collab_card)
        self._collab_icon.setFixedSize(20, 20)
        collab_identity.addWidget(self._collab_icon)
        collab_label = QLabel("ParaTranz 项目", collab_card)
        collab_label.setProperty("tbSecondary", True)
        collab_identity.addWidget(collab_label)
        self.project_label = make_value_label("ParaTranz 项目", collab_card)
        collab_identity.addWidget(self.project_label, 1)
        self._collab_info.addLayout(collab_identity, 1)

        collab_pickers_box = QWidget(collab_card)
        collab_pickers_box.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        collab_pickers = QHBoxLayout(collab_pickers_box)
        collab_pickers.setContentsMargins(0, 0, 0, 0)
        collab_pickers.setSpacing(6)
        project_btn = make_desk_button("project", "选择…", collab_pickers_box, buttons, on_action)
        project_btn.setAccessibleName("选择 ParaTranz 项目")
        collab_pickers.addWidget(project_btn)
        clear_proj = make_desk_button("clear_project", "解绑", collab_pickers_box, buttons, on_action, utility=True)
        clear_proj.setAccessibleName("解绑 ParaTranz 项目")
        collab_pickers.addWidget(clear_proj)
        self._collab_info.addWidget(collab_pickers_box)
        self._collab_row.addLayout(self._collab_info, 1)

        collab_actions = QHBoxLayout()
        collab_actions.setSpacing(8)
        collab_actions.addWidget(make_desk_button("upload", "上传文件", collab_card, buttons, on_action))
        collab_actions.addWidget(make_desk_button("download", "取回译文", collab_card, buttons, on_action))
        self._collab_row.addLayout(collab_actions)
        self._collab_layout.addLayout(self._collab_row)

        self.cloud_hint = WrappingLabel(parent=collab_card)
        self.cloud_hint.setProperty("tbSecondary", True)
        self._collab_layout.addWidget(self.cloud_hint)
        details.addWidget(collab_card)

    def reflow(self, width: int) -> None:
        narrow = width < 520
        horizontal, vertical = QBoxLayout.Direction.LeftToRight, QBoxLayout.Direction.TopToBottom
        panel_h, panel_v = (14, 12) if narrow else (18, 14)
        self._export_row.setContentsMargins(panel_h, panel_v, panel_h, panel_v)
        self._collab_layout.setContentsMargins(panel_h, panel_v, panel_h, panel_v)
        self._step1_columns.setDirection(vertical if width < 700 else horizontal)
        self._export_row.setDirection(vertical if width < 560 else horizontal)
        self._collab_row.setDirection(vertical if width < 680 else horizontal)
        self._collab_info.setDirection(vertical if narrow else horizontal)

    def refresh_icons(self, palette: QPalette, dpr: float) -> None:
        self._export_tile.setPixmap(tabler_icon(self, "package", 20, semantic="accent", palette=palette).pixmap(20, 20))
        self._collab_icon.setPixmap(
            tabler_icon(self, "language", 18, semantic="accent", palette=palette).pixmap(18, 18)
        )
        self._buttons["upload"].setIcon(tabler_icon(self, "send", 15, palette=palette))
        self._buttons["download"].setIcon(tabler_icon(self, "download", 15, palette=palette))
        export_btn = self._buttons["export"]
        if export_btn.property("tbSemanticState") == SemanticState.PRIMARY.value and export_btn.isEnabled():
            export_btn.setIcon(QIcon(tabler_pixmap("download", 15, palette.base().color(), dpr=dpr)))
        else:
            export_btn.setIcon(tabler_icon(export_btn, "download", 15, palette=palette))
        self.ai_card.refresh_icons(palette)
        self.import_card.refresh_icons(palette)

    def update_state(self, state: FileDeskState, has_source: bool, palette: QPalette) -> None:
        total = max(0, state.total_count)
        translated = state.translated_count
        remaining = max(0, total - (translated or 0))
        model_note = f"当前模型：{state.ai_model}" if state.ai_model else "可在右上角设置配置 AI 模型"
        if translated is not None and total > 0 and remaining == 0:
            ai_detail = f"所有词条已翻译，可继续润色或复查 · {model_note}"
        elif total > 0 and translated is not None:
            ai_detail = f"待翻译 {remaining:,} 条 · {model_note}"
        else:
            ai_detail = f"自动翻译当前文件的未译原文 · {model_note}"
        self.ai_card.set_content("AI 翻译", ai_detail)

        if translated and total > 0:
            self._export_detail.setText(
                f"已有 {translated:,} / {total:,} 条译文，可写回插件或导出为 XT / EET / ParaTranz"
            )
        else:
            self._export_detail.setText("当前尚无译文；点击导出将先引导导入已有译文")

        has_translations = bool(translated and translated > 0)
        self.ai_card.set_emphasized(has_source and not has_translations, palette)
        export_btn = self._buttons["export"]
        export_state = SemanticState.PRIMARY if (has_source and has_translations) else SemanticState.DEFAULT
        if export_btn.property("tbSemanticState") != export_state.value:
            ComponentStyle.apply_state(export_btn, export_state)
        configure_accessible_widget(export_btn, name=export_btn.text())

        if state.reference_name:
            self.import_card.set_content("沿用已有译文", f"上次使用：{state.reference_name} · 点击导入或更换译文文件")
            self.import_card.setToolTip(state.reference_name)
        else:
            self.import_card.set_content("沿用已有译文", "从旧版插件、EET / SST / XML / JSON / Strings 导入译文")
            self.import_card.setToolTip("")

        self._buttons["project"].setText("更换…" if state.project_name else "选择…")
        self._buttons["clear_project"].setVisible(has_source and state.connected and bool(state.project_name))

        cloud_hint = ""
        if not state.connected:
            cloud_hint = "连接 ParaTranz 账号并选择项目后可用。"
        elif not state.project_name:
            cloud_hint = "选择 ParaTranz 项目后可用。"
        self.cloud_hint.setText(cloud_hint)
        self.cloud_hint.setVisible(bool(cloud_hint))
        for action in ("upload", "download"):
            self._buttons[action].setToolTip(cloud_hint)
            self._buttons[action].setAccessibleDescription(cloud_hint)


__all__ = ["FileDeskWorkflowSection", "make_desk_button", "make_value_label"]
