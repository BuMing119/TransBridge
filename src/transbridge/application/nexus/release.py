# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Execute a confirmed Nexus publication, keeping each network write recoverable."""

from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from transbridge.application.tasks import TaskCancelled

from .catalog import CatalogPort
from .contracts import NexusAccount, NexusError
from .journal import JournalError, ReleaseConflict, ReleaseIntent, ReleaseJournal, ReleaseRecord
from .reconciliation import check_file_target, check_manual_file, check_supplement, verify_file, verify_supplement
from .release_plan import ReleasePlan, recheck, stable_archive

Progress = Callable[[str, int, int], None]
Cancelled = Callable[[], bool]
_LABELS = {"upload": "上传汉化包", "file": "发布汉化包", "changelog": "保存更新日志", "page": "更新汉化页面"}
_CONTEXT_CHANGED = "账号、工程或翻译版本已变化。请重新预览并确认。"


class Publisher(Protocol):
    def upload(
        self, path: str, *, filename: str, on_created: Callable[[str], None], progress: Progress, cancelled: Cancelled
    ) -> str: ...

    def upload_state(self, upload_id: str) -> str: ...

    def publish(
        self,
        upload_id: str,
        *,
        mod_id: str,
        file_id: str | None,
        name: str,
        version: str,
        category: str,
        description: str,
        archive_previous: bool,
        sync_version: bool,
        on_file: Callable[[str], None],
    ) -> tuple[str, str]: ...

    def append_changelog(self, mod_id: str, version: str, changelog: str) -> None: ...

    def update_page(self, mod_id: str, *, summary: str | None, description: str | None) -> None: ...


def _check_cancelled(cancelled: Cancelled) -> None:
    if cancelled():
        raise TaskCancelled("已取消后续操作。")


class ReleaseService:
    """A worker-side service bound to one account and its revocable network ports."""

    def __init__(
        self,
        *,
        account: NexusAccount,
        catalog: CatalogPort,
        publisher: Publisher,
        journal: ReleaseJournal,
        is_current: Callable[[ReleasePlan], bool],
        writes_enabled: bool = True,
    ) -> None:
        self._account = account
        self._catalog = catalog
        self._publisher = publisher
        self._journal = journal
        self._is_current = is_current
        self._writes_enabled = writes_enabled

    def _require_write_access(self) -> None:
        if not self._writes_enabled:
            raise NexusError("已暂停向 Nexus Mods 发布。仍可离线打包、查看发布记录。")

    def conflict(self, plan: ReleasePlan) -> ReleaseRecord | None:
        self._require_account(plan)
        existing = self._journal.find_duplicate(ReleaseIntent.from_plan(plan))
        if existing is None:
            self._require_write_access()
        return existing

    def publish(
        self,
        plan: ReleasePlan,
        *,
        cancelled: Cancelled = lambda: False,
        progress: Progress = lambda *_: None,
        run_id: str | None = None,
    ) -> ReleaseRecord:
        self._require_write_access()
        _check_cancelled(cancelled)
        self._require_account(plan)
        recheck(plan, account=self._account, selection=plan.selection, scope=plan.scope)
        self._require_current(plan)
        with stable_archive(plan) as archive:
            _check_cancelled(cancelled)
            record = self._journal.reserve(ReleaseIntent.from_plan(plan), run_id or uuid4().hex)
            with self._journal.execution(record.release_id):
                return self._execute(record, archive, cancelled, progress)

    def resume(
        self,
        release_id: str,
        *,
        cancelled: Cancelled = lambda: False,
        progress: Progress = lambda *_: None,
        run_id: str | None = None,
        expected_run_id: str | None = None,
        expected_step: str | None = None,
    ) -> ReleaseRecord:
        """Only explicit retries of unsent or conclusively rejected steps can write."""
        self._require_write_access()
        with self._journal.execution(release_id):
            record = self._original(release_id, expected_run_id, expected_step)
            if record.status in {"done", "unknown"}:
                raise ReleaseConflict(release_id)
            _check_cancelled(cancelled)
            new_run = self._journal.resume(release_id, previous_run_id=record.run_id, run_id=run_id or uuid4().hex)
            # The server already has the file. Do not require the user's original
            # disk or project to be present to submit confirmed page changes.
            if new_run.state("file") == "done":
                return self._execute(new_run, "", cancelled, progress)
            with ExitStack() as stack:
                # Claim the previous run before validating. A crash before begin()
                # may leave a pending reservation whose inputs no longer exist.
                plan = new_run.intent.plan()
                try:
                    self._require_current(plan)
                    recheck(plan, account=self._account, selection=plan.selection, scope=plan.scope)
                    archive = stack.enter_context(stable_archive(plan))
                except (NexusError, OSError) as exc:
                    detail = str(exc) if isinstance(exc, NexusError) else "无法读取上次选择的汉化包，请重新选择。"
                    return self._journal.finish(
                        release_id, new_run.next_step.step, "failed", run_id=new_run.run_id, detail=detail
                    )
                return self._execute(new_run, archive, cancelled, progress)

    def verify(
        self, release_id: str, *, run_id: str | None = None, expected_run_id: str | None = None
    ) -> ReleaseRecord:
        """Network reads only. Never infer a failed write from missing evidence."""
        with self._journal.execution(release_id):
            record = self._original(release_id, expected_run_id)
            if record.status != "unknown" or record.next_step is None:
                return record
            step = record.next_step.step
            file_id = version_id = ""
            if step == "upload":
                if not record.upload_id or self._publisher.upload_state(record.upload_id) != "available":
                    return record
            elif step == "file":
                match = verify_file(self._catalog, record)
                if match is None:
                    return record
                file_id, version_id = match
            elif not verify_supplement(self._catalog, record, step):
                return record
            return self._journal.reconcile(
                release_id,
                step,
                "done",
                run_id=run_id or uuid4().hex,
                previous_run_id=record.run_id,
                file_id=file_id,
                version_id=version_id,
                detail="已确认这一步在 Nexus Mods 上完成。",
            )

    def resolve(
        self,
        release_id: str,
        *,
        submitted: bool,
        detail: str,
        file_id: str = "",
        version_id: str = "",
        run_id: str | None = None,
        expected_run_id: str | None = None,
        expected_step: str | None = None,
    ) -> ReleaseRecord:
        with self._journal.execution(release_id):
            record = self._original(release_id, expected_run_id, expected_step)
            if record.status != "unknown" or record.next_step is None:
                raise ReleaseConflict(release_id)
            if not detail.strip() or type(submitted) is not bool:
                raise NexusError("请选择是否已提交，并说明你在官网看到的结果。")
            step = record.next_step.step
            if step == "upload" and submitted:
                raise NexusError("请在发布记录中选择「检查结果」，确认汉化包是否已上传。")
            if step == "file" and submitted:
                check_manual_file(self._catalog, record, file_id, version_id)
            else:
                if step == "file" and (record.file_id or record.version_id):
                    raise NexusError("Nexus Mods 上已有这个文件，不能标为未提交。请到汉化页面核对版本。")
                file_id = version_id = ""
            return self._journal.reconcile(
                release_id,
                step,
                "done" if submitted else "failed",
                run_id=run_id or uuid4().hex,
                previous_run_id=record.run_id,
                file_id=file_id,
                version_id=version_id,
                detail=detail.strip(),
                operator_id=self._account.account_id,
            )

    def _original(
        self, release_id: str, expected_run_id: str | None, expected_step: str | None = None
    ) -> ReleaseRecord:
        record = self._journal.get(release_id)
        self._require_account(record.intent.plan())
        if expected_run_id is not None and record.run_id != expected_run_id:
            raise ReleaseConflict(release_id)
        if expected_step is not None and (not record.next_step or record.next_step.step != expected_step):
            raise ReleaseConflict(release_id)
        return record

    def _require_account(self, plan: ReleasePlan) -> None:
        if self._account.account_id != plan.account.account_id:
            raise NexusError("这条发布记录属于其他账号，请切换回发布时使用的账号。")

    def _require_current(self, plan: ReleasePlan) -> None:
        if not self._is_current(plan):
            raise NexusError(_CONTEXT_CHANGED)

    def _prepare(self, record: ReleaseRecord, step: str) -> tuple[str, ...] | None:
        plan = record.intent.plan()
        if step in {"changelog", "page"}:
            return check_supplement(self._catalog, record, step)
        self._require_current(plan)
        if step == "file" and self._publisher.upload_state(record.upload_id) != "available":
            raise NexusError("Nexus Mods 还在处理汉化包，尚未发布。请稍后从发布记录继续。")
        refreshed = self._catalog.refresh(plan.selection)
        recheck(plan, account=self._account, selection=refreshed, scope=plan.scope)
        return None

    def _execute(self, record: ReleaseRecord, archive: str, cancelled: Cancelled, progress: Progress) -> ReleaseRecord:
        release_id, run_id = record.release_id, record.run_id
        while record.next_step is not None:
            step = record.next_step.step
            try:
                _check_cancelled(cancelled)
                progress(_LABELS[step], 0, 0)
                previous = self._prepare(record, step)
                _check_cancelled(cancelled)
            except (NexusError, TaskCancelled) as exc:
                state = "cancelled" if isinstance(exc, TaskCancelled) else "failed"
                return self._journal.finish(release_id, step, state, run_id=run_id, detail=str(exc))
            sending = self._journal.begin(release_id, step, run_id=run_id, previous_entries=previous)
            # The durable checkpoint may have waited on a competing writer.
            if cancelled():
                return self._journal.finish(
                    release_id, step, "cancelled", run_id=run_id, detail="这一步已取消，未提交。"
                )
            if step in {"upload", "file"}:
                try:
                    self._require_current(sending.intent.plan())
                except NexusError as exc:
                    return self._journal.finish(release_id, step, "failed", run_id=run_id, detail=str(exc))
            try:
                receipt = self._send(sending, step, archive, cancelled, progress)
            except JournalError:
                raise
            except TaskCancelled:
                # Cancellation may interrupt storage transfer. Never discard an
                # issued upload ID or retry a potentially accepted file write.
                known = self._journal.get(release_id)
                state = "cancelled" if step == "upload" and not known.upload_id else "unknown"
                return self._journal.finish(
                    release_id, step, state, run_id=run_id, detail="已停止发送。请先查看发布记录，避免重复提交。"
                )
            except (NexusError, OSError) as exc:
                status = exc.status if isinstance(exc, NexusError) else None
                state = "failed" if status in {400, 401, 403, 404, 413, 415, 422, 429} else "unknown"
                detail = str(exc) if isinstance(exc, NexusError) else "传输中断。请先选择「检查结果」，勿重复提交。"
                return self._journal.finish(release_id, step, state, run_id=run_id, detail=detail)
            record = self._journal.finish(release_id, step, "done", run_id=run_id, **receipt)
        return record

    def _send(
        self, record: ReleaseRecord, step: str, archive: str, cancelled: Cancelled, progress: Progress
    ) -> dict[str, str]:
        plan = record.intent.plan()
        metadata, mod_id = plan.metadata, plan.selection.page.mod_id
        release_id, run_id = record.release_id, record.run_id

        def remember_upload(upload_id: str) -> None:
            try:
                self._journal.note_upload(release_id, upload_id, run_id=run_id)
            except (NexusError, OSError) as exc:
                raise JournalError("本机无法保存上传记录，已停止上传。请检查磁盘空间和文件夹权限。") from exc

        def remember_file(file_id: str, version_id: str = "") -> None:
            check_file_target(plan, file_id)
            try:
                self._journal.note_file(release_id, file_id, run_id=run_id, version_id=version_id)
            except (NexusError, OSError) as exc:
                raise JournalError("本机无法保存发布结果。请先到汉化页面查看版本，勿重复发布。") from exc

        if step == "upload":
            upload_id = self._publisher.upload(
                archive,
                filename=metadata.name + Path(archive).suffix.lower(),
                on_created=remember_upload,
                cancelled=cancelled,
                progress=progress,
            )
            return {"upload_id": upload_id}
        if step == "file":
            target = plan.selection.file
            file_id, version_id = self._publisher.publish(
                record.upload_id,
                mod_id=mod_id,
                file_id=target.file_id if target else None,
                name=metadata.name,
                version=metadata.version,
                category=metadata.category,
                description=metadata.description,
                archive_previous=metadata.archive_previous,
                sync_version=metadata.sync_version,
                on_file=remember_file,
            )
            if not file_id or not version_id or any(v.version_id == version_id for v in plan.selection.versions):
                raise NexusError("无法确认新版本是否已发布。请先到汉化页面查看，勿重复发布。")
            remember_file(file_id, version_id)
            return {"file_id": file_id, "version_id": version_id}
        if step == "changelog":
            self._publisher.append_changelog(mod_id, metadata.version, metadata.changelog)
        elif step == "page":
            self._publisher.update_page(mod_id, summary=metadata.summary, description=metadata.page_description)
        else:
            raise NexusError("无法继续发布，请刷新发布记录查看进度。")
        return {}
