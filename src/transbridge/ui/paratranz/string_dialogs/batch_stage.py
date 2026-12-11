# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from PyQt6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from transbridge.ui.foundation.components import SemanticState

from .._strings_common import _STAGE_LABELS
from .._ui_primitives import style_paratranz_button, style_paratranz_input


class _BatchStageDialog(QDialog):
    """批量设置状态对话框：选择目标 stage 后确认。"""

    def __init__(self, count: int, stages: tuple[int, ...], parent=None):
        super().__init__(parent)
        self.setWindowTitle("批量设置状态")
        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel(f"为选中的 {count} 条词条选择目标状态"))

        self._stage_combo = QComboBox()
        for stage in stages:
            self._stage_combo.addItem(_STAGE_LABELS[stage], stage)
        style_paratranz_input(self._stage_combo)
        layout.addWidget(self._stage_combo)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("更新")
        style_paratranz_button(ok_btn, SemanticState.PRIMARY)
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("取消")
        style_paratranz_button(cancel_btn)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

    def get_stage(self) -> int:
        return self._stage_combo.currentData()
