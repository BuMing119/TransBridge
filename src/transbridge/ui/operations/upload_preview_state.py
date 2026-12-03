# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Incremental preview cache and file-selection state for upload dialogs."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import QListWidget, QTreeWidget, QTreeWidgetItem

from transbridge.paratranz.project_upload import Selection, SourceOption

UPLOAD_MODES = (
    ("仅更新原文（增量保留云端其他词条，不修改已有译文）", "orig_only"),
    ("仅安全导入译文（保留人工译文，不新增文件或词条）", "trans_safe"),
    ("仅强制导入差异译文（跳过空译文）", "trans_force"),
    ("增量更新原文并安全导入译文", "both"),
    ("仅填补云端空译文", "trans_fill_empty"),
)

PHASE_STATUSES = {
    "catalog": "正在读取工程中的插件…",
    "upload": "正在上传所选文件",
    "retry": "正在补传未完成文件",
}


class UploadPreviewState:
    """Cache loaded plugin previews by source_id and preserve file check states."""

    def __init__(self) -> None:
        self.cached_sources: dict[str, SourceOption] = {}
        self.file_selected: dict[str, bool] = {}
        self.file_counts: dict[str, int] = {}
        self._rendered_signature: tuple | None = None

    def clear_cache(self) -> None:
        self.cached_sources.clear()
        self._rendered_signature = None

    def replace_all(self, sources: tuple[SourceOption, ...]) -> None:
        self.clear_cache()
        self.merge_loaded(sources)

    def merge_loaded(self, sources: tuple[SourceOption, ...]) -> None:
        for source in sources:
            self.cached_sources[source.source_id] = source

    def missing_source_ids(self, selected_ids: tuple[str, ...], *, use_cache: bool = True) -> tuple[str, ...]:
        if not use_cache:
            return ()
        return tuple(source_id for source_id in selected_ids if source_id not in self.cached_sources)

    def visible_sources(self, selected_ids: tuple[str, ...]) -> tuple[SourceOption, ...]:
        return tuple(self.cached_sources[source_id] for source_id in selected_ids if source_id in self.cached_sources)

    def displayed_sources(
        self, selected_ids: tuple[str, ...], fallback_sources: tuple[SourceOption, ...] | None, *, use_cache: bool
    ) -> tuple[SourceOption, ...]:
        if use_cache:
            return self.visible_sources(selected_ids)
        selected = set(selected_ids)
        return tuple(source for source in (fallback_sources or ()) if source.source_id in selected)

    def begin_render(self, displayed: tuple[SourceOption, ...]) -> bool:
        signature = tuple((source.source_id, source.files) for source in displayed)
        if signature == self._rendered_signature:
            return False
        self._rendered_signature = signature
        self.file_counts = {file.file_key: file.count for source in displayed for file in source.files}
        return True

    def is_file_checked(self, file_key: str) -> bool:
        return self.file_selected.get(file_key, True)

    def set_file_checked(self, file_key: str, checked: bool) -> None:
        self.file_selected[file_key] = checked

    def count_entries(self, file_keys: Iterable[str]) -> int:
        return sum(self.file_counts.get(key, 0) for key in file_keys)

    def summary_text(
        self, selected_source_count: int, missing_count: int, file_keys: tuple[str, ...], file_label: str
    ) -> str:
        loading_note = f"（{missing_count} 个加载中）" if missing_count else ""
        count = self.count_entries(file_keys)
        return (
            f"已选择 {selected_source_count} 个插件{loading_note}、{len(file_keys)} 个{file_label}，共 {count} 条词条。"
        )

    def is_ready(
        self,
        selected_ids: tuple[str, ...],
        loaded_sources: tuple[SourceOption, ...] | None,
        catalog_loaded: bool,
        *,
        use_cache: bool,
    ) -> bool:
        if not use_cache:
            return loaded_sources is not None
        return catalog_loaded and not self.missing_source_ids(selected_ids)

    def upload_selection(self, selection: Selection) -> Selection:
        file_keys = set(selection.file_keys)
        visible = self.visible_sources(selection.source_ids)
        source_ids = tuple(
            source.source_id for source in visible if any(file.file_key in file_keys for file in source.files)
        )
        return Selection(source_ids, selection.file_keys, selection.translation_mode)

    def remaining_missing(
        self, selected_ids: tuple[str, ...], requested_ids: set[str], *, was_obsolete: bool
    ) -> tuple[str, ...]:
        return tuple(
            source_id
            for source_id in self.missing_source_ids(selected_ids)
            if was_obsolete or source_id not in requested_ids
        )

    def file_rows(self, displayed: tuple[SourceOption, ...]) -> tuple[tuple[str, str, str, bool], ...]:
        return tuple(
            (file.path, str(file.count), file.file_key, self.is_file_checked(file.file_key))
            for source in displayed
            for file in source.files
        )

    @staticmethod
    def selection_status(
        *, preview_pending: bool, selected_source_count: int, missing_count: int, displayed_file_count: int
    ) -> str:
        if preview_pending:
            return "正在准备文件预览…"
        if selected_source_count and not missing_count and not displayed_file_count:
            return "所选插件中没有可上传的文件。"
        return ""


def checked_source_ids(widget: QListWidget) -> tuple[str, ...]:
    return tuple(
        widget.item(index).data(Qt.ItemDataRole.UserRole)
        for index in range(widget.count())
        if widget.item(index).checkState() == Qt.CheckState.Checked
    )


def set_list_checked(widget: QListWidget, checked: bool) -> None:
    state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
    with QSignalBlocker(widget):
        for index in range(widget.count()):
            widget.item(index).setCheckState(state)


def set_tree_checked(tree: QTreeWidget, checked: bool, on_item: Callable[[str, bool], None]) -> None:
    state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
    tree.setUpdatesEnabled(False)
    try:
        with QSignalBlocker(tree):
            for index in range(tree.topLevelItemCount()):
                item = tree.topLevelItem(index)
                on_item(item.data(0, Qt.ItemDataRole.UserRole), checked)
                item.setCheckState(0, state)
    finally:
        tree.setUpdatesEnabled(True)


def populate_file_tree(tree: QTreeWidget, rows: tuple[tuple[str, str, str, bool], ...]) -> None:
    items = []
    for path, count_text, file_key, checked in rows:
        item = QTreeWidgetItem([path, count_text])
        item.setToolTip(0, path)
        item.setData(0, Qt.ItemDataRole.UserRole, file_key)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        items.append(item)
    tree.setUpdatesEnabled(False)
    try:
        with QSignalBlocker(tree):
            tree.clear()
            if items:
                tree.addTopLevelItems(items)
    finally:
        tree.setUpdatesEnabled(True)
    if items:
        tree.resizeColumnToContents(1)
        tree.setColumnWidth(1, max(72, tree.columnWidth(1)))
