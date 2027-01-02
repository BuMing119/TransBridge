# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Use the desktop download reader, merge preferences and publication receipts."""

from dataclasses import dataclass

from transbridge.application.sync.download_context import DownloadContext
from transbridge.application.sync.download_run import run_download
from transbridge.application.sync.download_view import DownloadReceipt
from transbridge.config.task_results import TaskResultPreferences
from transbridge.paratranz.batch_download_snapshot import BatchDownloadSnapshotReader
from transbridge.paratranz.service import ParaTranzService


def prepare_download(ctx, project_id, *, session_factory, execute):
    context = DownloadContext(ctx, {"paratranz_project_id": project_id})
    context.runtime_context = ctx.request_context or ctx.runtime_context
    provider = getattr(ctx, "task_result_preferences_provider", None) or TaskResultPreferences
    return session_factory(
        context,
        execute=execute,
        reader_factory=BatchDownloadSnapshotReader,
        service_factory=ParaTranzService.from_config,
        default_policy=provider().download_policy.value,
    )


def download_sources(session, source_ids, progress, cancel):
    sources = session.load_sources(progress, cancel)
    if source_ids is None:
        return tuple(source for source in sources if source.selected)
    available = {source.source_id: source for source in sources}
    if not source_ids or len(set(source_ids)) != len(source_ids) or not set(source_ids) <= available.keys():
        raise ValueError("所选来源重复或不在当前下载范围内。")
    return tuple(available[key] for key in source_ids)


@dataclass(frozen=True, slots=True)
class DownloadOutcome:
    data: dict
    message: str
    warnings: tuple[str, ...]
    details: tuple[str, ...]
    result_id: str | None


def download_files(session, selected, progress, cancel):
    latest = result_id = None

    def compare(*values):
        nonlocal latest, result_id
        latest = session.compare(*values)
        if session.task_results is not None:
            result_id = session.task_results.run_id
        return latest

    outcome = run_download(selected, session.default_policy, (), compare, session.apply, progress, cancel)
    preview = (outcome.preview or latest) if isinstance(outcome, DownloadReceipt) else outcome
    updated = outcome.updated if isinstance(outcome, DownloadReceipt) else 0
    pending = preview.deferred if preview is not None else 0
    retryable = outcome.retryable
    unchanged = preview.unchanged if preview is not None else 0
    if isinstance(outcome, DownloadReceipt) and outcome.preview is None and latest is not None:
        unchanged += max(0, latest.updates - updated)
    if retryable:
        message = (
            f"已下载并保存 {updated} 条译文；其余来源未完成，请重新下载。"
            if updated
            else "本轮下载未完成，请重新下载。"
        )
    elif pending:
        message = f"已下载并保存 {updated} 条译文。" if updated else "本轮分歧译文未合入。"
    elif isinstance(outcome, DownloadReceipt):
        message = f"已下载并保存 {updated} 条译文。" if updated else "已保存当前本地版本，无新增译文。"
    else:
        message = "所选插件译文无需更新。"
    if pending:
        message += f"{pending} 条分歧保留本地内容，请在需要时重新下载并处理。"
    return DownloadOutcome(
        data={
            "updated_count": updated,
            "unchanged_count": unchanged,
            "pending_count": pending,
            "source_ids": list(selected),
            "retryable": retryable,
        },
        message=message,
        warnings=latest.archive_notices if latest is not None else (),
        details=outcome.details,
        result_id=result_id,
    )
