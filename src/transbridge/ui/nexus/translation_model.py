# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only, paged presentation of saved projects and checked file versions."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from transbridge.application.nexus.checks import CheckResult, CheckRow


def checked_time(row: CheckRow) -> str:
    if row.checked_at is None:
        return "还没检查过"
    try:
        return datetime.fromtimestamp(row.checked_at).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, TypeError, ValueError):
        return "时间不详，请重新检查"


def row_identity(row: CheckRow) -> tuple:
    return row.project_id, row.variant_id, row.source_ids, row.track and row.track.file_id, row.target


def version_text(row: CheckRow) -> str:
    text = []
    if row.track:
        previous = row.adapted_version
        latest = row.latest.version if row.latest else ""
        if previous and latest and row.update_status == "有更新":
            text.append(f"原版 {previous} → {latest}")
        elif previous and latest and previous != latest:
            text.append(f"已适配 {previous} · 上次查到 {latest}")
        elif latest:
            text.append(f"原版 {latest}")
        elif previous:
            text.append(f"已适配 {previous}")
    if row.published_version:
        text.append(f"汉化 {row.published_version}")
    return "  ·  ".join(text)


def source_text(row: CheckRow) -> str:
    return (
        "、".join(row.source_names)
        or row.original_name
        or row.original_page_name
        or row.target_name
        or row.target_page_name
    )


def _search(row: CheckRow) -> str:
    parts = [
        row.project_name,
        row.project_id,
        row.variant_name,
        row.scheme_name,
        row.original_name,
        row.original_page_name,
        row.target_name,
        row.target_page_name,
        source_text(row),
        version_text(row),
    ]
    for item in (row.track, row.target):
        if item:
            parts.extend((str(item.page_id), item.file_id or ""))
    return "\n".join(parts).casefold()


def _status(row: CheckRow, status: str) -> bool:
    if status == "检查失败":
        return bool(row.error) or row.update_status == status
    return not status or status in (row.update_status, row.release_status)


def _merged(
    previous: tuple[CheckRow, ...], result: CheckResult, project_id: str | None, file_id: str | None
) -> tuple[CheckRow, ...]:
    """Keep untouched rows explicitly local when only one file was rechecked."""
    if not project_id and not result.cancelled and not result.errors:
        return result.rows
    returned = {row_identity(row) for row in result.rows}
    retained = []
    for row in previous:
        if row_identity(row) in returned:
            continue
        requested = row.project_id == project_id and (
            not file_id
            or (row.track and row.track.file_id == file_id)
            or (row.target and row.target.file_id == file_id)
        )
        if not requested or result.cancelled or result.errors:
            retained.append(replace(row, cached=True))
    return (*result.rows, *retained)


class TranslationModel:
    """Rows stay bound to the immutable CheckRow, including across search and sort."""

    PAGE_SIZE = 10

    def __init__(self) -> None:
        self.rows: tuple[CheckRow, ...] = ()
        self._searchable: tuple[str, ...] = ()
        self._visible: list[CheckRow] = []
        self._duplicates: set[str] = set()
        self.page = 0

    def update(self, result: CheckResult, project_id: str | None, file_id: str | None) -> None:
        self.rows = _merged(self.rows, result, project_id, file_id)
        self._searchable = tuple(_search(row) for row in self.rows)
        projects = {}
        self._duplicates.clear()
        for row in self.rows:
            if projects.setdefault(row.project_name, row.project_id) != row.project_id:
                self._duplicates.add(row.project_name)

    def title(self, row: CheckRow) -> str:
        page = row.target or row.track
        if row.project_name in self._duplicates and page:
            return f"{row.project_name} · #{page.page_id}"
        return row.project_name

    def filter(self, search: str, status: str, order: str, *, reset_page: bool = True) -> None:
        needle = search.strip().casefold()
        self._visible = [
            row
            for row, text in zip(self.rows, self._searchable, strict=True)
            if needle in text and _status(row, status)
        ]
        if order == "time":
            self._visible.sort(key=lambda row: row.checked_at or 0, reverse=True)
        elif order == "source":
            self._visible.sort(key=lambda row: source_text(row).casefold())
        else:
            self._visible.sort(key=lambda row: row.project_name.casefold(), reverse=order == "desc")
        self.page = 0 if reset_page else min(self.page, self.pages - 1)

    @property
    def pages(self) -> int:
        return max(1, (len(self._visible) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)

    @property
    def visible(self) -> list[CheckRow]:
        start = self.page * self.PAGE_SIZE
        return self._visible[start : start + self.PAGE_SIZE]

    def project_count(self, status: str) -> int | None:
        # A failed check is not evidence that no updates exist.
        projects = {row.project_id for row in self.rows if _status(row, status)}
        if not projects and any(row.error or row.checked_at is None for row in self.rows):
            return None
        return len(projects)
