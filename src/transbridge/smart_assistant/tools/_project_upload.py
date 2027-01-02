# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Map confirmed file selections to the workbench's project upload session."""

from threading import Event
from types import SimpleNamespace

from transbridge.application.assistant_requests.admission import validate_effect
from transbridge.application.tasks import TaskCancelled
from transbridge.desktop_actions.transfer.upload import prepare_upload, publish_files, upload_context
from transbridge.paratranz.project_upload import upload_target_identity

from ._project_tool_mutations import ProjectToolTarget
from .base import ToolResult
from .diagnostics import technical_error


def capture_upload_target(args, ctx):
    """Pin the workbench destination before the confirmation dialog yields to Qt."""
    context = upload_context(args, ctx)
    ctx.confirmed_upload_target = upload_target_identity(context, context.resolve_paratranz_target())


def project_files(args, ctx, *, compare):
    try:
        target = ProjectToolTarget.capture(ctx)

        def check_allowed():
            target.check()
            effect_id = getattr(ctx, "assistant_effect_id", "")
            if effect_id:
                validate_effect(ctx.assistant_gate.current_request(), effect_id)

        token = getattr(ctx, "cancellation_token", None)
        if token is not None:
            token.raise_if_cancelled()
        cancel = Event() if token is None else SimpleNamespace(is_set=lambda: token.is_cancelled, wait=token.wait)
        session, selection = prepare_upload(
            args,
            ctx,
            target.collection,
            compare=compare,
            check_allowed=check_allowed,
            progress=_progress,
            cancel=cancel,
        )
        if compare:
            files = session.compare(selection, cancel)
            return ToolResult.ok("文件差异比较完成", data={"files": files, "mode": selection.translation_mode})
        result = publish_files(session, selection, _progress, cancel)
        return ToolResult(
            success=result.success,
            partial=result.partial,
            message=result.message,
            data=result.data,
            error_code=result.error_code,
        )
    except TaskCancelled:
        raise
    except Exception as exc:
        return ToolResult.fail(f"文件操作失败：{technical_error(exc)}", error_code="PROJECT_FILE_OPERATION_FAILED")


def _progress(*_):
    pass
