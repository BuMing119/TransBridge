# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Confirmed ParaTranz file transfers on the workbench's background queue."""

from dataclasses import dataclass, replace
from types import SimpleNamespace

from transbridge.application.file_upload_modes import UPLOAD_MODES
from transbridge.application.file_upload_review import UploadReview, UploadReviewChanged
from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.ports.paratranz import ExternalServiceError
from transbridge.application.security import SecretRedactor
from transbridge.application.sync.project_download import ProjectDownloadSession
from transbridge.application.tasks import TaskCancelled
from transbridge.paratranz.artifact_file_reads import ARTIFACT_FILE_THRESHOLD
from transbridge.paratranz.management_queries import ProjectRequired, operation_target
from transbridge.paratranz.project_upload import upload_target_identity

from ..paratranz_account import account_stamp
from ..paratranz_diagnostics import UNBOUND, remote_reason
from .download import download_files, download_sources, prepare_download
from .upload import prepare_upload, publish_files

_IDS = {
    "type": "array",
    "items": {"type": "string", "minLength": 1},
    "uniqueItems": True,
    "minItems": 1,
}
_SOURCES = {"project_id": {"type": "integer", "minimum": 1}, "source_ids": _IDS}
_CONFIRM = {"preview_task_id": {"type": "string", "minLength": 1}, "confirmed": {"type": "boolean", "const": True}}
_COMPARE = "paratranz.compare_files"
_DOWNLOAD_PREVIEW = "paratranz.preview_download"
ACTIONS = {
    _COMPARE: Action(
        "Compare complete files against ParaTranz. Defaults to the bound project, active source and flat layout. "
        "Choose a mode explicitly. trans_force can overwrite remote translations.",
        {
            **_SOURCES,
            "mode": {"type": "string", "enum": list(UPLOAD_MODES)},
            "file_keys": _IDS,
            "categorized": {"type": "boolean"},
        },
        ("mode",),
        write=False,
    ),
    "paratranz.upload": Action(
        "After explicit user confirmation of the comparison, publish only the approved file_keys. "
        "Check each file status and verify uncertain outcomes before any new upload.",
        {**_CONFIRM, "file_keys": _IDS},
        ("preview_task_id", "file_keys", "confirmed"),
    ),
    _DOWNLOAD_PREVIEW: Action(
        "Check the download target, source IDs, save and conflict policy locally. Defaults to the current source. "
        "A large download can request a fresh remote project export.",
        _SOURCES,
        write=False,
    ),
    "paratranz.download": Action(
        "After explicit confirmation of preview_download, download matching translations, merge and save. "
        "Review pending_count, retryable, warnings and any saved result_id.",
        _CONFIRM,
        ("preview_task_id", "confirmed"),
    ),
}


@dataclass(frozen=True, slots=True)
class _Target:
    account: object
    identity: tuple
    revisions: tuple

    @classmethod
    def capture(cls, ctx, args):
        target = operation_target(ctx, args)
        account = account_stamp(ctx)
        if not target.account_user_id or account[0].account_user_id != target.account_user_id:
            raise TaskError("ACCOUNT_CHANGED", "ParaTranz 登录账号缺失或与目标账号不一致。")
        return cls(account, upload_target_identity(ctx, target), (ctx.project_revision, ctx.variant_revision))

    def check(self, ctx, args, *, check_revisions=True):
        current = self.capture(ctx, args)
        if self.account != current.account or self.identity != current.identity:
            raise TaskError("ACCOUNT_CHANGED", "ParaTranz 账号、服务地址或工程目标已变化，原预览失效。")
        if check_revisions and self.revisions != current.revisions:
            raise TaskError("PREVIEW_STALE", "本地工程内容已变化，原预览失效。")


@dataclass(frozen=True, slots=True)
class _Preview:
    target: _Target
    params: dict
    review: UploadReview | None = None


class _Transfer:
    """One invocation, with a fixed caller, cancellation token and reviewed target."""

    def __init__(self, run, action, params):
        self.run = run
        self.ctx = run.execution()
        token = self.ctx.cancellation_token
        self.cancel = SimpleNamespace(is_set=lambda: token.is_cancelled, wait=token.wait)
        self.redactor = SecretRedactor(
            known_secrets=(self.ctx.request_context.session_id, getattr(self.ctx.config, "token", None))
        )
        self.preview = None
        self.action = action
        self.args = params

    def progress(self, current, total, message):
        text = f"{current}/{total} {message}" if total else message
        self.run.progress(self.redactor.redact_text(text))

    def admit(self):
        self.run.check()
        if self.action in (_COMPARE, _DOWNLOAD_PREVIEW):
            self.target = _Target.capture(self.ctx, self.args)
            return
        if self.args.get("confirmed") is not True:
            raise TaskError("CONFIRMATION_REQUIRED", "文件传输预览尚未获得用户明确确认。")
        source = _COMPARE if self.action == "paratranz.upload" else _DOWNLOAD_PREVIEW
        task_id = self.args["preview_task_id"]
        self.preview = self.run.previous(task_id, source)
        self.target = self.preview.private.target
        reviewed = dict(self.preview.private.params)
        self.target.check(self.ctx, reviewed)
        if source == _COMPARE:
            keys = self.args["file_keys"]
            if not keys or not set(keys) <= {file["file_key"] for file in self.preview.data["files"]}:
                raise TaskError("INVALID_ARGUMENT", "上传范围仅限已比较的完整文件。")
            reviewed["file_keys"] = keys
        self.args = reviewed
        self.run.consume(task_id, source)

    def upload(self):
        session = None
        review = UploadReview() if self.preview is None else self.preview.private.review

        def verify():
            self.run.check()
            # Verify the snapshot actually selected for publication. Subsequent local
            # edits must not change its contents or interrupt the remaining files.
            snapshot = session.snapshot if session else None
            self.target.check(self.ctx, self.args, check_revisions=snapshot is None)
            if snapshot and (snapshot.project_revision, snapshot.variant_revision) != self.target.revisions:
                raise TaskError("PREVIEW_STALE", "上传文件内容已变化，原比较结果失效。")

        session, selection = prepare_upload(
            self.args,
            self.ctx,
            self.ctx.collection,
            compare=self.preview is None,
            check_allowed=verify,
            progress=self.progress,
            cancel=self.cancel,
            review=review,
        )
        if self.preview is None:
            files = session.compare(selection, self.cancel)
            verify()
            return Result(
                {
                    "project_id": session.target.project_id,
                    "account_user_id": session.target.account_user_id,
                    "source_ids": list(selection.source_ids),
                    "mode": selection.translation_mode,
                    "categorized": session.categorized,
                    "files": files,
                },
                private=_Preview(self.target, dict(self.args), review),
                cleanup=review.clear,
            )
        outcome = publish_files(session, selection, self.progress, self.cancel)
        for file in outcome.data["files"]:
            file["message"] = self.redactor.redact_text(file["message"])
        return Result({
            **outcome.data,
            "details": self.redactor.redact(outcome.data["details"]),
            "success": outcome.success,
            "partial": outcome.partial,
            "error_code": outcome.error_code,
        })

    def _execute_download(self, task_context, fingerprint, operation, _cancel):
        # A project command can hold a lock while publishing. Never wait for Qt inside commit.
        def commit(mutation):
            self.target.check(self.ctx, self.args, check_revisions=False)
            return self.run.commit(mutation)

        self.run.require_editable()
        request = replace(task_context, run_id=task_context.run_id or fingerprint)
        return operation(request, commit, self.ctx.cancellation_token)

    def download(self):
        session = prepare_download(
            self.ctx,
            self.args.get("project_id"),
            session_factory=ProjectDownloadSession,
            execute=self._execute_download,
        )
        try:
            sources = download_sources(session, self.args.get("source_ids"), self.progress, self.cancel)
            if not sources:
                raise TaskError("INVALID_ARGUMENT", "当前下载范围内没有工程来源。")
            selected = tuple(source.source_id for source in sources)
            self.target.check(self.ctx, self.args)
            data = {
                "project_id": session.target.project_id,
                "account_user_id": session.target.account_user_id,
                "source_ids": list(selected),
                "sources": [{"label": source.label, "count": source.count} for source in sources],
                "policy": session.default_policy,
                "export_threshold": ARTIFACT_FILE_THRESHOLD,
                "saves_variant": True,
            }
            if self.preview is None:
                return Result(data, private=_Preview(self.target, dict(self.args)))
            if data != self.preview.data:
                raise TaskError("PREVIEW_STALE", "下载来源或合入策略已变化，原预览失效。")
            self.run.require_editable()
            outcome = download_files(session, selected, self.progress, self.cancel)
            return Result({
                **outcome.data,
                "result_id": outcome.result_id,
                "warnings": self.redactor.redact(outcome.warnings),
                "details": self.redactor.redact(outcome.details[:100]),
                "details_truncated": len(outcome.details) > 100,
                "partial": bool(outcome.data["pending_count"] or outcome.data["retryable"]),
            })
        finally:
            session.discard()


def execute(run, action, params):
    if action not in ACTIONS:
        raise TaskError("INVALID_ARGUMENT", "未知的 ParaTranz 文件操作。")
    transfer = _Transfer(run, action, params)
    try:
        transfer.admit()
        return transfer.upload() if action in (_COMPARE, "paratranz.upload") else transfer.download()
    except TaskError:
        raise
    except TaskCancelled as exc:
        raise TaskError("CANCELLED", "ParaTranz 文件传输已取消，已提交的更改不会撤回。") from exc
    except UploadReviewChanged as exc:
        raise TaskError("PREVIEW_STALE", "云端文件路径、词条或身份已变化，上传预览失效。") from exc
    except ProjectRequired as exc:
        raise TaskError("TRANSFER_FAILED", UNBOUND) from exc
    except ExternalServiceError as exc:
        run.check()
        raise TaskError("TRANSFER_FAILED", remote_reason(f"REMOTE_{exc.category.name}")) from exc
    except Exception as exc:
        run.check()
        detail = transfer.redactor.redact(exc)
        raise TaskError("TRANSFER_FAILED", f"ParaTranz 文件操作未完成。{detail}") from exc
