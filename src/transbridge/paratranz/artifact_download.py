# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Download a verified project export for one batch read."""

from collections.abc import Mapping
from datetime import datetime
from time import sleep

from transbridge.application.ports.paratranz import ExportJobStatus, ExternalServiceError, ParaTranzExportJob

from .api.paratranz_export_api import ParatranzExportAPI


class FreshArtifactDownload:
    def __init__(self, config, *, api_factory=ParatranzExportAPI, poll_interval=3.0, max_polls=100):
        self.config, self.api_factory = config, api_factory
        if poll_interval <= 0 or type(max_polls) is not int or max_polls < 1:
            raise ValueError("导出轮询间隔和次数必须为正数。")
        self.poll_interval, self.max_polls = poll_interval, max_polls

    def download(self, project_id, destination, *, cancellation=None, progress=None, allow_existing=False):
        """Return a dated notice when the caller allows an existing export after a trigger 403."""

        def notify(message):
            _check_cancelled(cancellation)
            if progress is not None:
                progress(message)
            _check_cancelled(cancellation)

        api = self.api_factory(config=self.config)

        def read_artifact(operation, *args):
            _check_cancelled(cancellation)
            try:
                return operation(project_id, *args, cancellation=cancellation)
            except ExternalServiceError as exc:
                if allow_existing and exc.status == 403:
                    raise PermissionError("你没有下载此项目压缩包的权限，请联系项目管理员。") from exc
                raise

        try:
            notify("正在生成新的压缩包…")
            baseline = read_artifact(api.get_latest_artifact)
            if baseline is not None:
                _identity(baseline)
            _check_cancelled(cancellation)
            notice = ""
            try:
                started = api.trigger_export(project_id, cancellation=cancellation)
            except ExternalServiceError as exc:
                if exc.status != 403 or not allow_existing:
                    raise
                latest = read_artifact(api.get_latest_artifact)
                if latest is None:
                    raise ValueError("项目暂无可下载的压缩包，请联系项目管理员先导出一次。") from exc
                created = _identity(latest)[1].astimezone().isoformat(sep=" ", timespec="seconds")
                notify("无法触发新导出，正在下载项目最近一次导出的压缩包…")
                notice = f"已下载项目最近一次导出的压缩包，生成于 {created}。此后的译文修改可能尚未包含。"
            else:
                latest = self._wait_for_export(api, project_id, started, baseline, cancellation, notify)
                notify("正在下载新压缩包…")
            read_artifact(api.download_artifacts, str(destination))
            after = read_artifact(api.get_latest_artifact)
            if after is None or _identity(after) != _identity(latest):
                raise ValueError("下载期间项目导出已变化，本轮未采用压缩包，请重试。")
            if notice:
                notify(notice)
            return notice
        finally:
            api.close()

    def _wait_for_export(self, api, project_id, started, baseline, cancellation, notify):
        get_job = getattr(api, "get_job", None)
        job = ParaTranzExportJob.from_mapping(started) if get_job is not None else None
        if job is not None:
            job.raise_if_failed()
        elif not isinstance(started, dict) or started.get("status") == -1:
            raise ValueError("ParaTranz 未能启动压缩包生成，请检查项目导出状态。")
        for attempt in range(self.max_polls):
            notify(f"正在等待新压缩包生成（{attempt + 1}/{self.max_polls}）…")
            if job is not None and job.status is ExportJobStatus.PENDING:
                payload = get_job(project_id, job.job_id, cancellation=cancellation)
                job = ParaTranzExportJob.from_mapping(payload, expected_id=job.job_id)
                job.raise_if_failed()
            if job is None or job.status is ExportJobStatus.SUCCEEDED:
                latest = api.get_latest_artifact(project_id, cancellation=cancellation)
                if latest is not None and is_new_artifact(latest, baseline):
                    return latest
            if attempt + 1 < self.max_polls:
                if cancellation is None:
                    sleep(self.poll_interval)
                else:
                    cancellation.wait(self.poll_interval)
        raise TimeoutError("等待 ParaTranz 新压缩包超时；未下载旧包，请稍后重试。")


def _identity(artifact):
    if not isinstance(artifact, Mapping) or type(artifact.get("id")) is not int or artifact["id"] < 1:
        raise ValueError("ParaTranz 导出结果缺少有效身份。")
    timestamp = artifact.get("createdAt")
    try:
        created = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("ParaTranz 导出结果缺少有效生成时间。") from exc
    if created.tzinfo is None:
        raise ValueError("ParaTranz 导出生成时间缺少时区。")
    return artifact["id"], created


def is_new_artifact(artifact, baseline):
    """Check that a project's latest artifact is distinct from and newer than the baseline."""
    identity = _identity(artifact)
    if baseline is None:
        return True
    previous = _identity(baseline)
    return identity[0] != previous[0] and identity[1] > previous[1]


def _check_cancelled(cancellation):
    if cancellation is not None:
        cancellation.raise_if_cancelled()
