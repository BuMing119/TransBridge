# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate independent release targets, then use the single-file path once per item."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .contracts import NexusError
from .journal import JournalError, ReleaseIntent, ReleaseRecord
from .release_plan import ReleasePlan, require_confirmation


@dataclass(frozen=True, slots=True)
class BatchResult:
    plan: ReleasePlan
    record: ReleaseRecord | None = None
    error: str = ""


def _context(plan: ReleasePlan) -> tuple:
    scope = plan.scope
    return (
        plan.account.account_id,
        scope.generation,
        scope.project_id,
        scope.project_revision,
        scope.translation_version,
        scope.variant_revision,
    )


def plan_batch(plans: tuple[ReleasePlan, ...]) -> tuple[ReleasePlan, ...]:
    """Keep the original immutable plans, putting the one page writer after other files."""
    if not plans:
        raise NexusError("请先加入一个文件。")
    targets = set()
    writers = {}
    logs = set()
    independent = []
    for plan in plans:
        if _context(plan) != _context(plans[0]):
            raise NexusError("账号、工程或翻译版本已更改，请移除原来的文件后重新添加。")
        page = plan.selection.page
        file = plan.selection.file
        if file is not None and file.mod_id != page.mod_id:
            raise NexusError("这个文件不属于所选汉化页面，请重新选择。")
        intent = ReleaseIntent.from_plan(plan)
        key = (None if file else page.mod_id, intent.target)
        if key in targets:
            raise NexusError("不能重复添加同一文件。请选择其他文件或使用不同的新文件名。")
        targets.add(key)
        metadata = plan.metadata
        if metadata.changelog:
            log = (page.mod_id, metadata.version, metadata.changelog.strip())
            if log in logs:
                raise NexusError("同一页面和版本的更新日志重复，请只保留一份。")
            logs.add(log)
        if metadata.sync_version or metadata.summary is not None or metadata.page_description is not None:
            if page.mod_id in writers:
                raise NexusError("同一页面的版本号、简介和正文只能修改一次。请在一个文件里设置这些改动。")
            writers[page.mod_id] = plan
        else:
            independent.append(plan)
    return (*independent, *writers.values())


def publish_batch(
    plans: tuple[ReleasePlan, ...],
    publish: Callable[[ReleasePlan], ReleaseRecord],
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> tuple[BatchResult, ...]:
    """Run only the confirmed set. Individual releases own durable retries and reconciliation."""
    ordered = plan_batch(plans)
    for plan in ordered:
        require_confirmation(plan)
    results = []
    for index, plan in enumerate(ordered):
        if cancelled():
            break
        try:
            record = publish(plan)
        except JournalError as exc:
            results.append(BatchResult(plan, error=str(exc)))
            results.extend(BatchResult(rest, error="本机发布记录不可用，未提交。") for rest in ordered[index + 1 :])
            break
        except NexusError as exc:
            results.append(BatchResult(plan, error=str(exc)))
        else:
            results.append(BatchResult(plan, record))
    return tuple(results)
