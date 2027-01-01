# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Navigation between archive selection, local operation pages and the translation editor."""

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.tabler_icons import tabler_pixmap


def action(text, callback, *, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    if primary:
        ComponentStyle.apply_state(button, SemanticState.PRIMARY)
    button.clicked.connect(callback)
    return button


class FomodWorkspace(QWidget):
    """Keep edits with the report they were made against, including while going back."""

    review_accepted = pyqtSignal(object)
    choose_output = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(14)
        self.header = QWidget()
        title = QHBoxLayout(self.header)
        title.setContentsMargins(0, 0, 0, 0)
        title.setSpacing(12)
        self.brand = QLabel()
        self.brand.setObjectName("startBrandTile")
        self.brand.setFixedSize(44, 44)
        self.brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._refresh_icon()
        title.addWidget(self.brand)
        heading = QLabel("FOMOD 翻译")
        heading.setObjectName("startCenterTitle")
        title.addWidget(heading, 1)
        layout.addWidget(self.header)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.inputs = QWidget()
        self.pages.addWidget(self.inputs)
        self.editor = None
        self._origin = self.inputs
        self._result = None
        self.pages.currentChanged.connect(self._sync_header)

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if event.type() in {QEvent.Type.PaletteChange, QEvent.Type.DevicePixelRatioChange} and hasattr(self, "brand"):
            self._refresh_icon()

    def _refresh_icon(self):
        self.brand.setPixmap(tabler_pixmap("language", 24, self.palette().base().color(), dpr=self.devicePixelRatioF()))

    def _sync_header(self):
        editing = self.pages.currentWidget() is self.editor
        self.header.setVisible(not editing)
        self.layout().setContentsMargins(*((0, 0, 0, 0) if editing else (20, 16, 20, 16)))

    def discard_editor(self):
        if self.editor is not None:
            self.pages.removeWidget(self.editor)
            self.editor.deleteLater()
            self.editor = None

    def show_inputs(self):
        self._origin = self.inputs
        self.pages.setCurrentWidget(self.inputs)
        if self._result is not None:
            self.pages.removeWidget(self._result)
            self._result.deleteLater()
            self._result = None

    def show_report(self, report, *, archive_name, output, plan, review):
        from .result_view import ResultView

        self.discard_editor()
        view = ResultView()
        view.show_report(report, output, archive_name=archive_name)
        view.filter_requested.connect(review)
        label = "检查翻译" if report.status != "published" else "查看译文"
        examine = action(
            label if report.rows else "查看文件", lambda: review("" if report.rows else "files"), primary=True
        )
        if plan is not None:
            plan.display_report(view, examine)
        else:
            self._result = QWidget()
            layout = QVBoxLayout(self._result)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(view, 1)
            footer = QHBoxLayout()
            footer.addWidget(action("返回", self.show_inputs))
            footer.addStretch(1)
            footer.addWidget(examine)
            layout.addLayout(footer)
            self.pages.addWidget(self._result)
            self.pages.setCurrentWidget(self._result)
        examine.setFocus()

    def open_editor(self, report, *, context, source, has_output, ai):
        from .review_dialog import ReviewDialog

        if self.editor is None:
            editor = ReviewDialog(
                report,
                self.pages,
                dictionary_context=context,
                can_continue=has_output,
                ai_enabled=ai,
                initial_filter=source,
            )
            editor.setWindowFlags(Qt.WindowType.Widget)
            editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            self.pages.addWidget(editor)
            self.editor = editor
            editor.output_requested.connect(self.choose_output)
            editor.finished.connect(self._editor_closed)
        else:
            self.editor.set_can_continue(has_output)
            self.editor.set_ai_enabled(ai)
            self.editor.apply_filter(source)
        self._origin = self.pages.currentWidget()
        self.pages.setCurrentWidget(self.editor)
        self.editor.show()

    def _editor_closed(self, result):
        self.pages.setCurrentWidget(self._origin)
        if result == QDialog.DialogCode.Accepted:
            self.review_accepted.emit(self.editor)

    def back(self):
        if self.editor is not None and self.pages.currentWidget() is self.editor:
            self.editor.reject()
            return True
        if self._result is not None:
            self.show_inputs()
            return True
        return False
