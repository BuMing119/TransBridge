# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""词条模块共享常量与工具函数。"""

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QMenu, QTableWidget, QTableWidgetItem

from transbridge.converter.translation_entry import STAGE_LABELS

from ._ui_primitives import style_paratranz_table

# 扩展：添加 ParaTranz UI 哨兵值 "全部"（-2）
_STAGE_LABELS = {-2: "全部", **STAGE_LABELS}
_KEY_ROLE = Qt.ItemDataRole.UserRole + 1
STAGE_ROLE = Qt.ItemDataRole.UserRole + 2
EMPTY_TRANSLATION_ROLE = Qt.ItemDataRole.UserRole + 3
EMPTY_TRANSLATION_PLACEHOLDER = "（无译文）"

COL_KEY = 0
COL_ORIGINAL = 1
COL_TRANSLATION = 2
COL_FILE = 3
COL_USER = 4
COL_UPDATED = 5


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def extract_strings_page(data) -> tuple[list, int | None, int | None]:
    """Return `(strings, total_pages, total_rows)` from either list or ParaTranz page dict."""

    strings = _extract_list(data)
    if not isinstance(data, dict):
        return strings, None, None
    page_count = data.get("pageCount")
    row_count = data.get("rowCount")
    total_pages = page_count if type(page_count) is int and page_count > 0 else None
    total_rows = row_count if type(row_count) is int and row_count >= 0 else None
    return strings, total_pages, total_rows


def format_strings_page_status(
    page: int,
    row_count: int,
    total_pages: int | None,
    total_rows: int | None,
) -> str:
    """Format the summary label shown after loading a strings page."""

    if row_count <= 0:
        return f"第 {page} 页没有匹配的词条"
    if total_pages and total_rows is not None:
        return f"第 {page} / {total_pages} 页 · 共 {total_rows} 条"
    return f"第 {page} 页 · 共 {row_count} 条"


def _single_line(text: object) -> str:
    return str(text or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def _cell_tooltip(col: int, record: dict, stage_text: str) -> str:
    if col == COL_KEY:
        key = str(record.get("key") or "")
        return f"{key}\n状态：{stage_text}" if key else f"状态：{stage_text}"
    if col == COL_ORIGINAL:
        original = str(record.get("original") or "")
        return f"{original}\n\n状态：{stage_text}" if original else f"状态：{stage_text}"
    if col == COL_TRANSLATION:
        translation = str(record.get("translation") or "")
        body = translation if translation else EMPTY_TRANSLATION_PLACEHOLDER
        return f"{body}\n\n状态：{stage_text}"
    if col == COL_FILE:
        file_info = record.get("file") or {}
        name = file_info.get("name", "—") if isinstance(file_info, dict) else "—"
        return f"{name}\n状态：{stage_text}"
    if col == COL_USER:
        user_info = record.get("user") or {}
        nickname = user_info.get("nickname", "—") if isinstance(user_info, dict) else "—"
        return f"{nickname}\n状态：{stage_text}"
    updated = str(record.get("updatedAt") or "")[:10] or "—"
    return f"{updated}\n状态：{stage_text}"


def apply_stage_brush(table: QTableWidget, row: int, stage: int, domain_brushes) -> None:
    """Refresh stage metadata, tooltip, and accessible description on a row without altering items."""

    del domain_brushes  # Stage row tints and accent bars are painted by ParaTranzStringsDelegate.
    stage_text = _STAGE_LABELS.get(stage, str(stage))
    accessible_stage = f"状态：{stage_text}"
    for col in range(table.columnCount()):
        item = table.item(row, col)
        if item is None:
            continue
        item.setData(STAGE_ROLE, stage)
        item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, accessible_stage)
        payload = item.data(Qt.ItemDataRole.UserRole)
        tooltip = _cell_tooltip(col, payload, stage_text) if isinstance(payload, dict) else accessible_stage
        item.setToolTip(tooltip)


def populate_strings_table(table: QTableWidget, strings: list, domain_brushes) -> None:
    """Populate the ParaTranz strings table rows while keeping payload references intact."""

    table.setRowCount(len(strings))
    for row, s in enumerate(strings):
        stage = s.get("stage", 0)
        raw_translation = str(s.get("translation") or "")
        has_translation = bool(raw_translation)
        file_info = s.get("file") or {}
        user_info = s.get("user") or {}
        cells = (
            _single_line(s.get("key", "")),
            _single_line(s.get("original", "")),
            _single_line(raw_translation) if has_translation else EMPTY_TRANSLATION_PLACEHOLDER,
            file_info.get("name", "—") if isinstance(file_info, dict) else "—",
            user_info.get("nickname", "—") if isinstance(user_info, dict) else "—",
            str(s.get("updatedAt", ""))[:10],
        )
        for col, val in enumerate(cells):
            item = QTableWidgetItem(val)
            item.setData(Qt.ItemDataRole.UserRole, s)
            if col == COL_TRANSLATION:
                item.setData(EMPTY_TRANSLATION_ROLE, not has_translation)
            table.setItem(row, col, item)
        apply_stage_brush(table, row, stage, domain_brushes)


def show_strings_header_menu(
    table: QTableWidget,
    pos: QPoint,
    user_overrides: dict[int, bool],
) -> None:
    """Display the horizontal-header context menu for toggling optional columns."""

    menu = QMenu(table)
    for col, title in ((COL_FILE, "所属文件"), (COL_USER, "操作者"), (COL_UPDATED, "更新时间")):
        action = menu.addAction(title)
        action.setCheckable(True)
        action.setChecked(not table.isColumnHidden(col))

        def _toggle(checked: bool, *, column: int = col) -> None:
            user_overrides[column] = checked
            table.setColumnHidden(column, not checked)

        action.toggled.connect(_toggle)
    header = table.horizontalHeader()
    menu.aboutToHide.connect(menu.deleteLater)
    menu.popup(header.mapToGlobal(pos))


def configure_strings_table(
    table: QTableWidget,
    *,
    domain_brushes,
    user_column_overrides: dict[int, bool],
):
    """Apply Workbench-aligned columns, delegate, accessibility text, and header menu."""

    from .strings_table_delegate import ParaTranzStringsDelegate

    table.setHorizontalHeaderLabels(["键名", "原文", "译文", "所属文件", "操作者", "更新时间"])
    style_paratranz_table(
        table,
        fixed_widths={COL_KEY: 145, COL_FILE: 130, COL_USER: 80, COL_UPDATED: 104},
        stretch_columns=(COL_ORIGINAL, COL_TRANSLATION),
    )
    table.setWordWrap(False)
    delegate = ParaTranzStringsDelegate(table, domain_brushes=domain_brushes)
    table.setItemDelegate(delegate)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
    table.setAccessibleName("ParaTranz 词条列表")
    table.setToolTip("双击词条可查看详情/编辑；右键表头可配置显示列")
    table.setAccessibleDescription(
        "词条行颜色表示翻译状态，悬停与辅助说明同时显示状态文字；双击所选行可查看或编辑详情。"
    )
    header = table.horizontalHeader()
    header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    header.customContextMenuRequested.connect(lambda pos: show_strings_header_menu(table, pos, user_column_overrides))
    return delegate
