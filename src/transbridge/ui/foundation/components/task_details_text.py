# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A scrollable task detail area with a compact initial height."""

from PyQt6.QtWidgets import QPlainTextEdit


class TaskDetailsText(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)

    def reserve_space(self, reserve):
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(reserve)
        self.setSizePolicy(policy)

    def sizeHint(self):
        size = super().sizeHint()
        padding = 2 * (self.frameWidth() + int(self.document().documentMargin()))
        size.setHeight(4 * self.fontMetrics().lineSpacing() + padding)
        return size
