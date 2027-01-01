# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read one page of original check evidence after revalidating its request and run."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from transbridge.application.assistant_requests.agent_results import verified_material
from transbridge.application.io.identity import EntryKey
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import style_readonly_field

_PAGE = 8000


def _lines(data):
    for finding in data["findings"]:
        yield finding["reason"]
        if finding.get("suggestion"):
            yield "建议译文 · " + finding["suggestion"]
        for evidence in finding["evidence"]:
            if "entry_key" in evidence:
                yield "词条 · " + EntryKey.deserialize(evidence["entry_key"]).local_key
            elif "term_id" in evidence:
                yield "术语表"
            for key, title in (("original", "原文"), ("translation", "检查时译文"), ("context", "语境")):
                value = evidence.get(key)
                if value is not None and (key != "context" or value):
                    yield f"{title} · {value}"
        yield ""


def evidence_page(service, context, request_id, run_id, version, page):
    data = verified_material(service, context, request_id, run_id, version)
    text = "\n".join(_lines(data))
    start = page * _PAGE if page >= 0 else max(0, (len(text) - 1) // _PAGE) * _PAGE
    return text[start : start + _PAGE], start // _PAGE, start + _PAGE < len(text)


class CheckEvidence(QWidget):
    """Continue paging across checks without asking users to distinguish identical titles."""

    requested = pyqtSignal(str, int, int)

    def __init__(self, rows):
        super().__init__()
        self._rows = rows
        self._index = 0
        self._page = 0
        self._more = False
        self._started = False
        layout = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.title)
        self.material = QPlainTextEdit()
        style_readonly_field(self.material)
        self.material.setAccessibleName("检查依据")
        layout.addWidget(self.material, 1)
        buttons = QHBoxLayout()
        self.previous = QPushButton("上一页")
        self.next = QPushButton("下一页")
        for button in (self.previous, self.next):
            button.setAutoDefault(False)
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.previous.clicked.connect(lambda: self._load(-1))
        self.next.clicked.connect(lambda: self._load(1))

    def start(self):
        if not self._started:
            self._started = True
            self._load(0)

    def _load(self, step):
        page = self._page + step
        if step == 1 and not self._more:
            self._index += 1
            page = 0
        elif page < 0:
            self._index -= 1
        self.material.clear()
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.title.setText("正在读取依据……")
        row = self._rows[self._index]
        self.requested.emit(row["run_id"], row["version"], page)

    def display(self, result):
        text, self._page, self._more = result
        self.title.setText(f"{self._rows[self._index]['goal']} · 第 {self._page + 1} 页")
        self.material.setPlainText(text)
        self.previous.setEnabled(self._page > 0 or self._index > 0)
        self.next.setEnabled(self._more or self._index + 1 < len(self._rows))

    def unavailable(self):
        self.material.clear()
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.title.setText("无法读取检查依据，请核对权限和词条是否有变动。")
