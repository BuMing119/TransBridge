# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only investigation rows and evidence, keyed by immutable run identity."""

from dataclasses import dataclass

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import style_readonly_field
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout


@dataclass(frozen=True)
class AgentProgress:
    run_id: str
    job_id: str
    dispatch_id: str
    goal: str
    details: str
    actions: tuple[str, ...] = ()
    revision: int = -1
    version: int = -1
    command: str = ""


def investigation_count(request) -> int:
    return sum(
        1
        for dispatch in request.dispatches
        if getattr(dispatch, "delegation", None) and dispatch.execution.request_revision == request.revision
    )


def _label(text=""):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    label.setText(text)
    return label


def _button(text):
    button = QPushButton(text)
    button.setAutoDefault(False)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    return button


class _RunRow(QWidget):
    def __init__(self, data, act):
        super().__init__()
        self.data = data
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary = _label()
        layout.addWidget(self.summary)
        actions = FilterFlowLayout()
        self.buttons = {}
        for key, text in (("pause", "暂停"), ("resume", "继续"), ("cancel", "停止调查"), ("read", "查看依据")):
            button = _button(text)
            button.clicked.connect(lambda _checked=False, action=key: act(self.data, action, 0))
            self.buttons[key] = button
            actions.addWidget(button)
        layout.addLayout(actions)
        self.command = _label()
        self.command.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.command.setAccessibleName("本次调查的可复制指令")
        layout.addWidget(self.command)
        self.display(data)

    def display(self, data):
        self.data = data
        self.summary.setText(f"{data.goal}\n{data.details}")
        self.command.setVisible(bool(data.command))
        hint = (
            "复制下行指令，在下一行填写补充材料，再发到本会话。"
            if data.command.startswith("补充调查 ")
            else "复制以下指令发到本会话可追加调查，可能产生费用。"
        )
        self.command.setText(f"{hint}\n{data.command}" if data.command else "")
        focused = self.focusWidget()
        for key, button in self.buttons.items():
            button.setAccessibleName(f"{button.text()} · {data.goal}")
            button.setVisible(key in data.actions)
        if focused is not None and focused.isHidden():
            for button in self.buttons.values():
                if not button.isHidden():
                    button.setFocus()
                    break


class AgentProgressView(QDialog):
    action = pyqtSignal(object, str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("调查进度与依据")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(540, 520)
        self.rows = {}
        self._selected = None
        self._page = 0
        layout = QVBoxLayout(self)
        self.status = _label("正在读取调查进度……")
        layout.addWidget(self.status)
        self.scroll = QScrollArea()
        self.scroll.setAccessibleName("本次请求的调查")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        self._layout = QVBoxLayout(container)
        self._layout.addStretch()
        self.scroll.setWidget(container)
        layout.addWidget(self.scroll, 2)
        self.material = QPlainTextEdit()
        style_readonly_field(self.material)
        self.material.setAccessibleName("只读调查结果与依据")
        self.material.hide()
        layout.addWidget(self.material, 1)
        actions = FilterFlowLayout()
        self.previous = _button("上一页")
        self.next = _button("下一页")
        self.previous.clicked.connect(lambda: self._navigate(-1))
        self.next.clicked.connect(lambda: self._navigate(1))
        for button in (self.previous, self.next):
            actions.addWidget(button)
            button.hide()
        self.review = _button("审查建议")
        self.review.hide()
        actions.addWidget(self.review)
        close = _button("关闭")
        close.clicked.connect(self.close)
        actions.addWidget(close)
        layout.addLayout(actions)

    def display(self, entries):
        self.review.setVisible(any("read" in entry.actions for entry in entries))
        visible = {entry.run_id for entry in entries}
        for run_id in self.rows.keys() - visible:
            row = self.rows.pop(run_id)
            self._layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        for index, entry in enumerate(entries):
            row = self.rows.get(entry.run_id)
            if row is None:
                row = self.rows[entry.run_id] = _RunRow(entry, self.action.emit)
            elif row.data != entry:
                row.display(entry)
            if self._layout.indexOf(row) != index:
                self._layout.insertWidget(index, row)
        if self._selected and not any(
            (entry.run_id, entry.version) == self._selected and "read" in entry.actions for entry in entries
        ):
            self.clear_material()
        self.status.setText(f"共 {len(entries)} 项只读调查" if entries else "此请求没有可显示的调查。")

    def clear_material(self):
        self._selected = None
        self.material.clear()
        self.material.hide()
        self.previous.hide()
        self.next.hide()

    def display_page(self, entry, page, text, more):
        self._selected = (entry.run_id, entry.version)
        self._page = page
        self.material.setPlainText(f"{entry.goal} · 第 {page + 1} 页\n{text}")
        self.material.show()
        self.previous.setVisible(page > 0 or more)
        self.next.setVisible(page > 0 or more)
        self.previous.setEnabled(page > 0)
        self.next.setEnabled(more)

    def _navigate(self, step):
        if self._selected:
            self.action.emit(self.rows[self._selected[0]].data, "read", self._page + step)
