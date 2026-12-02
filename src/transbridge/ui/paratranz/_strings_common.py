# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""词条模块共享常量与工具函数。"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QTableWidget, QTableWidgetItem

from transbridge.converter.translation_entry import STAGE_LABELS

# 扩展：添加 ParaTranz UI 哨兵值 "全部"（-2）
_STAGE_LABELS = {-2: "全部", **STAGE_LABELS}
_KEY_ROLE = Qt.ItemDataRole.UserRole + 1


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def apply_stage_brush(table: QTableWidget, row: int, stage: int, domain_brushes) -> None:
    """Apply localized stage tooltip and semantic brush to column 3 of a strings table."""

    item = table.item(row, 3)
    if item is None:
        return
    item.setToolTip(f"状态：{_STAGE_LABELS.get(stage, str(stage))}")
    if domain_brushes is None:
        return
    brush = domain_brushes.stage(stage)
    item.setForeground(brush.foreground)
    item.setBackground(brush.background)


def populate_strings_table(table: QTableWidget, strings: list, domain_brushes) -> None:
    """Populate the ParaTranz strings table rows while keeping payload references intact."""

    table.setRowCount(len(strings))
    for row, s in enumerate(strings):
        stage = s.get("stage", 0)
        stage_text = _STAGE_LABELS.get(stage, str(stage))
        file_info = s.get("file") or {}
        user_info = s.get("user") or {}
        cells = [
            s.get("key", ""),
            s.get("original", "")[:80],
            s.get("translation", "")[:80],
            stage_text,
            file_info.get("name", "—") if isinstance(file_info, dict) else "—",
            user_info.get("nickname", "—") if isinstance(user_info, dict) else "—",
            str(s.get("updatedAt", ""))[:10],
        ]
        for col, val in enumerate(cells):
            item = QTableWidgetItem(val)
            item.setData(Qt.ItemDataRole.UserRole, s)
            table.setItem(row, col, item)
        apply_stage_brush(table, row, stage, domain_brushes)
