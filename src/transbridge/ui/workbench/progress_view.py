# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Operation progress view shared by Workbench operations."""

from PyQt6.QtWidgets import QProgressBar, QSizePolicy, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel


class ProgressView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        policy.setVerticalPolicy(QSizePolicy.Policy.Fixed)
        self.setSizePolicy(policy)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.bar = QProgressBar()
        ComponentStyle.apply_static(self.bar, ComponentKind.PROGRESS)
        self.bar.setAccessibleName("操作进度")
        self.label = ElidedLabel("")
        self.label.setProperty("tbSecondary", True)
        ComponentStyle.apply_static(self.label, ComponentKind.LABEL)
        self.label.setAccessibleName("操作进度状态")
        layout.addWidget(self.bar)
        layout.addWidget(self.label)
        self.hide()

    def show_progress(self, total: int, message: str = "") -> None:
        self.update_progress(0, total, message)
        self.show()

    def update_progress(self, current: int, total: int, message: str) -> None:
        self.bar.setRange(0, max(0, total))
        if total > 0:
            self.bar.setValue(current)
        self.label.set_full_text(message)
        self.label.setToolTip(message)

    def hide_progress(self) -> None:
        self.hide()
        self.bar.setValue(0)
        self.label.set_full_text("")
        self.label.setToolTip("")
