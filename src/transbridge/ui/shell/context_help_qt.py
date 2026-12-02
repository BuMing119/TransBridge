# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Embeddable Qt panel for contextual help."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QFont, QKeyEvent
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget, update_accessible_state
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.shell.context_help import ContextHelpController, ContextHelpTopic, ContextHelpViewState

_TOPIC_ID_ROLE = Qt.ItemDataRole.UserRole


class ContextHelpPanel(QWidget):
    """Explains topics inline with search, grouped navigation, and related links."""

    close_requested = pyqtSignal()

    def __init__(self, controller: ContextHelpController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._current_context_identity = "workbench:current"
        self._syncing_list = False
        configure_accessible_widget(self, name="功能与术语帮助", description="当前任务上下文中的功能说明")
        self.setProperty("tbTaskDialog", True)
        ComponentStyle.apply_static(self, ComponentKind.CARD)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(12)
        header_text = QVBoxLayout()
        header_text.setSpacing(2)
        heading = QLabel("功能与术语帮助", self)
        heading.setProperty("tbTaskSectionTitle", True)
        subtitle = QLabel("按功能、术语或别名搜索使用说明，按 Esc 关闭帮助窗口", self)
        subtitle.setProperty("tbTaskMeta", True)
        subtitle.setWordWrap(True)
        header_text.addWidget(heading)
        header_text.addWidget(subtitle)
        header.addLayout(header_text, 1)

        self._close_button = QPushButton("关闭", self)
        self._close_button.setAccessibleName("关闭功能与术语帮助")
        ComponentStyle.apply_static(self._close_button, ComponentKind.BUTTON)
        self._close_button.clicked.connect(self.close_requested.emit)
        header.addWidget(self._close_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)

        nav_card = QFrame(self)
        nav_card.setProperty("tbTaskSurface", True)
        nav_card.setMinimumWidth(260)
        nav_card.setMaximumWidth(310)
        nav_layout = QVBoxLayout(nav_card)
        nav_layout.setContentsMargins(12, 12, 12, 12)
        nav_layout.setSpacing(10)

        self._search = QLineEdit(nav_card)
        self._search.setPlaceholderText("搜索功能、术语或别名（如 ESP、快照）")
        self._search.setClearButtonEnabled(True)
        self._search.setAccessibleName("搜索帮助主题")
        ComponentStyle.apply_static(self._search, ComponentKind.INPUT)
        self._search.textChanged.connect(self._on_search_changed)
        self._search.installEventFilter(self)
        nav_layout.addWidget(self._search)

        self._result_hint = QLabel(nav_card)
        self._result_hint.setProperty("tbTaskMeta", True)
        self._result_hint.setWordWrap(True)
        nav_layout.addWidget(self._result_hint)

        self._topic_list = QListWidget(nav_card)
        self._topic_list.setProperty("tbTaskList", True)
        self._topic_list.setAccessibleName("帮助主题列表")
        self._topic_list.setWordWrap(True)
        self._topic_list.currentItemChanged.connect(self._on_current_item_changed)
        self._topic_list.installEventFilter(self)
        nav_layout.addWidget(self._topic_list, 1)
        body.addWidget(nav_card)

        self._scroll = QScrollArea(self)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body.addWidget(self._scroll, 1)

        detail_card = QFrame(self._scroll)
        detail_card.setProperty("tbTaskSurface", True)
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(24, 20, 24, 24)
        detail_layout.setSpacing(12)

        self._meta_label = QLabel(detail_card)
        self._meta_label.setProperty("tbTaskMeta", True)
        self._meta_label.setWordWrap(True)
        detail_layout.addWidget(self._meta_label)

        self._title = QLabel(detail_card)
        self._purpose = QLabel(detail_card)
        self._when = QLabel(detail_card)
        self._purpose.setWordWrap(True)
        self._when.setWordWrap(True)
        for label in (self._title, self._purpose, self._when):
            label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            ComponentStyle.apply_static(label, ComponentKind.LABEL)
        self._title.setProperty("tbTaskTitle", True)
        self._title.setAccessibleName("帮助主题")
        self._purpose.setAccessibleName("用途说明")
        self._when.setAccessibleName("使用时机")
        self._purpose.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._when.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ComponentStyle.apply_state(self._title, SemanticState.INFO)
        detail_layout.addWidget(self._title)
        detail_layout.addWidget(self._purpose)
        detail_layout.addWidget(self._when)

        self._entry_section, self._entry_body = self._build_text_section(detail_card, "入口位置")
        self._steps_section, self._steps_body = self._build_text_section(detail_card, "操作要点")
        self._notes_section, self._notes_body = self._build_text_section(detail_card, "注意与区分")
        detail_layout.addWidget(self._entry_section)
        detail_layout.addWidget(self._steps_section)
        detail_layout.addWidget(self._notes_section)

        self._related_section = QWidget(detail_card)
        related_outer = QVBoxLayout(self._related_section)
        related_outer.setContentsMargins(0, 6, 0, 0)
        related_outer.setSpacing(8)
        related_heading = QLabel("相关主题", self._related_section)
        related_heading.setProperty("tbTaskSectionTitle", True)
        related_outer.addWidget(related_heading)
        self._related_buttons_layout = QHBoxLayout()
        self._related_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self._related_buttons_layout.setSpacing(8)
        related_outer.addLayout(self._related_buttons_layout)
        detail_layout.addWidget(self._related_section)
        detail_layout.addStretch(1)

        self._scroll.setWidget(detail_card)
        self._populate_topic_list("")

    def _build_text_section(self, parent: QWidget, heading_text: str) -> tuple[QWidget, QLabel]:
        section = QWidget(parent)
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(6)
        heading = QLabel(heading_text, section)
        heading.setProperty("tbTaskSectionTitle", True)
        body = QLabel(section)
        body.setWordWrap(True)
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ComponentStyle.apply_static(body, ComponentKind.LABEL)
        layout.addWidget(heading)
        layout.addWidget(body)
        return section, body

    def show_topic(
        self,
        topic_id: str,
        *,
        context_identity: str,
        focus_title: bool = True,
    ) -> ContextHelpViewState:
        self._current_context_identity = context_identity
        state = self._controller.show(topic_id, context_identity=context_identity)
        if not self._select_topic_in_list(topic_id) and self._search.text():
            self._search.blockSignals(True)
            self._search.clear()
            self._search.blockSignals(False)
            self._populate_topic_list("")
            self._select_topic_in_list(topic_id)
        self._render_topic(state.topic)
        self._scroll.verticalScrollBar().setValue(0)
        if focus_title:
            self._title.setFocus(Qt.FocusReason.OtherFocusReason)
        return state

    def _render_topic(self, topic: ContextHelpTopic) -> None:
        meta_parts = [topic.section.value]
        if topic.aliases:
            meta_parts.append("别名：" + " / ".join(topic.aliases))
        self._meta_label.setText("  ·  ".join(meta_parts))
        self._title.setText(topic.title)
        self._purpose.setText(f"用途：{topic.purpose}")
        self._when.setText(f"何时使用：{topic.when_to_use}")
        update_accessible_state(self._title, topic.title, description="帮助主题")
        update_accessible_state(self._purpose, topic.purpose, description="用途")
        update_accessible_state(self._when, topic.when_to_use, description="使用时机")

        self._entry_body.setText(topic.entry_hint)
        self._entry_section.setVisible(bool(topic.entry_hint))

        self._steps_body.setText("\n".join(topic.steps))
        self._steps_section.setVisible(bool(topic.steps))

        self._notes_body.setText("\n".join(f"• {note}" for note in topic.notes))
        self._notes_section.setVisible(bool(topic.notes))

        self._rebuild_related_buttons(topic.related_topics)

    def _rebuild_related_buttons(self, related_ids: tuple[str, ...]) -> None:
        while self._related_buttons_layout.count():
            item = self._related_buttons_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        visible = False
        for target_id in related_ids:
            try:
                target = self._controller.topic(target_id)
            except KeyError:
                continue
            visible = True
            button = QPushButton(target.title, self._related_section)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(f"查看相关主题：{target.title}")
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            button.clicked.connect(
                lambda _checked=False, tid=target.topic_id: self.show_topic(
                    tid,
                    context_identity=self._current_context_identity,
                    focus_title=True,
                )
            )
            self._related_buttons_layout.addWidget(button)
        self._related_buttons_layout.addStretch(1)
        self._related_section.setVisible(visible)

    def _populate_topic_list(self, query: str) -> None:
        self._syncing_list = True
        try:
            self._topic_list.clear()
            grouped = self._controller.grouped_topics(query)
            total_matches = sum(len(items) for _, items in grouped)
            total_all = len(self._controller.all_topics())
            if query.strip():
                self._result_hint.setText(
                    f"找到 {total_matches} 条相关主题"
                    if total_matches
                    else "未找到匹配主题，可尝试更换关键词或清空搜索"
                )
            else:
                self._result_hint.setText(f"共 {total_all} 项主题，按使用阶段分组")

            header_font = QFont(self._topic_list.font())
            header_font.setBold(True)
            for section, items in grouped:
                header_item = QListWidgetItem(section.value, self._topic_list)
                header_item.setFlags(Qt.ItemFlag.NoItemFlags)
                header_item.setFont(header_font)
                for topic in items:
                    item = QListWidgetItem(f"  {topic.title}", self._topic_list)
                    item.setData(_TOPIC_ID_ROLE, topic.topic_id)
                    if topic.aliases:
                        item.setToolTip("别名：" + "、".join(topic.aliases))
            current = self._controller.current
            if current is not None:
                self._select_topic_in_list(current.topic.topic_id)
        finally:
            self._syncing_list = False

    def _select_topic_in_list(self, topic_id: str) -> bool:
        self._syncing_list = True
        try:
            for row in range(self._topic_list.count()):
                item = self._topic_list.item(row)
                if item.data(_TOPIC_ID_ROLE) == topic_id:
                    self._topic_list.setCurrentRow(row)
                    return True
            return False
        finally:
            self._syncing_list = False

    def _on_search_changed(self, query: str) -> None:
        self._populate_topic_list(query)

    def _on_current_item_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if self._syncing_list or current is None:
            return
        topic_id = current.data(_TOPIC_ID_ROLE)
        if not topic_id:
            return
        self.show_topic(
            str(topic_id),
            context_identity=self._current_context_identity,
            focus_title=False,
        )

    def eventFilter(self, watched, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if (
            watched in {self._search, self._topic_list}
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() == Qt.Key.Key_Escape
        ):
            self.close_requested.emit()
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.close_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._controller.close()
        super().closeEvent(event)


__all__ = ["ContextHelpPanel"]
