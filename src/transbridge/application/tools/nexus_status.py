# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only, account-scoped projection of saved Nexus checks for the desktop assistant."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from transbridge.application.nexus.privacy import safe_detail

if TYPE_CHECKING:
    from transbridge.application.nexus.checks import CheckResult, CheckRow
    from transbridge.application.projects.nexus_binding import NexusProjectBinding


@dataclass(frozen=True, slots=True)
class StatusScope:
    project_id: str
    variant_id: str
    binding: NexusProjectBinding
    project_revision: int
    variant_revision: int


@dataclass(frozen=True, slots=True)
class StatusGrant:
    account_id: int
    generation: int


class StatusUnavailable(Exception):
    """Only predefined, actionable messages may reach the assistant."""


def _belongs_to(row: CheckRow, scope: StatusScope, grant: StatusGrant) -> bool:
    if (row.project_id, row.variant_id) != (scope.project_id, scope.variant_id):
        return False
    if row.track is not None and row.track not in scope.binding.tracks:
        return False
    if row.target is not None:
        return row.target.account_id == grant.account_id and row.target in scope.binding.targets
    return row.track is not None


def _summary(row: CheckRow) -> dict:
    # Keep filenames, account details, notes and raw errors out of model context and transcripts.
    result = {"checked_at": row.checked_at, "check_failed": bool(row.error)}
    if row.track:
        result["original"] = {
            "page": row.track.page_id,
            "file": row.track.file_id,
            "latest": safe_detail(row.latest.version) if row.latest else None,
            "adapted": safe_detail(row.adapted_version) or None,
            "status": row.update_status,
        }
    if row.target:
        result["translation"] = {
            "page": row.target.page_id,
            "file": row.target.file_id,
            "scheme": row.target.scheme_id,
            "published": safe_detail(row.published_version) or None,
            "status": row.release_status,
        }
    return result


@dataclass(frozen=True, slots=True)
class NexusStatusQuery:
    authorize: Callable[[], StatusGrant | None]
    read_cached: Callable[[int, str], CheckResult]

    def run(self, current_scope: Callable[[], StatusScope | None]) -> list[dict]:
        scope = current_scope()
        if scope is None:
            raise StatusUnavailable("请打开已关联 Nexus Mods 的工程，并核实当前翻译版本。")
        grant = self.authorize()
        if grant is None:
            raise StatusUnavailable("请在设置中连接并验证 Nexus Mods 账号。")
        result = self.read_cached(grant.account_id, scope.project_id)
        details = [_summary(row) for row in result.rows if _belongs_to(row, scope, grant)]
        if current_scope() != scope or self.authorize() != grant:
            raise StatusUnavailable("工程、翻译版本、关联或授权已变化，请重新查询。")
        if result.errors or result.cancelled:
            raise StatusUnavailable("无法完整读取检查结果，请打开汉化管理核实。")
        if not details:
            raise StatusUnavailable("当前账号和翻译版本没有可用状态，请保存工程后到汉化管理检查关联。")
        return details
