# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Deduplicate user-requested upstream checks for the current account session."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .checks import CheckRow


class UpdateReminders:
    def __init__(self) -> None:
        self._announced: set[tuple[str, str, str]] = set()

    def collect(self, rows: tuple[CheckRow, ...]) -> tuple[CheckRow, ...]:
        fresh = []
        for row in rows:
            if (
                row.cached
                or row.error
                or row.checked_at is None
                or row.update_status != "有更新"
                or row.track is None
                or row.latest is None
                or row.latest.file_id != row.track.file_id
                or not row.latest.version_id
            ):
                continue
            key = row.project_id, row.track.file_id, row.latest.version_id
            if key not in self._announced:
                self._announced.add(key)
                fresh.append(row)
        return tuple(fresh)
