# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Adapt Assistant calls to the same project download used by the GUI."""

from dataclasses import replace
import logging
from threading import Event
from types import SimpleNamespace

from transbridge.application.sync.project_download import ProjectDownloadSession
from transbridge.application.tasks import TaskCancelled
from transbridge.desktop_actions.transfer.download import download_files, prepare_download
from transbridge.paratranz.file_transport import UploadCancellation

from ._project_tool_mutations import ProjectToolTarget
from .base import ToolResult
from .diagnostics import technical_error
from .types import ExecutionContext

logger = logging.getLogger(__name__)


def download_entries(args, ctx):
    """Download selected plugin directories, merge existing entries and save once."""
    dispatch = ctx if isinstance(ctx, ExecutionContext) else ExecutionContext(app_context=ctx)
    target = ProjectToolTarget.capture(dispatch)
    token = getattr(ctx, "cancellation_token", None)
    cancel = Event() if token is None else SimpleNamespace(is_set=lambda: token.is_cancelled, wait=token.wait)
    cancellation = token or UploadCancellation(cancel)
    session = None
    delivery_warnings = []
    try:
        cancellation.raise_if_cancelled()
        target.check()

        def execute(task_context, _fingerprint, operation, _cancel):
            def commit(mutation):
                cancellation.raise_if_cancelled()
                target.check()
                # The project command owns its worker-safe commit and projection.
                # Reuse Assistant admission here without moving a held lock to Qt.
                return dispatch.run_admitted(mutation)

            result = operation(replace(task_context, run_id=task_context.run_id or _fingerprint), commit, cancellation)

            def acknowledge():
                target.check()
                target.acknowledge_projection()

            # Only acknowledge delivery on Qt, after the worker's project commit
            # and Assistant admission have both released their locks.
            try:
                ExecutionContext(app_context=target.app).safe_mutate_wait(acknowledge)
            except Exception as exc:
                logger.exception("Assistant download committed but projection acknowledgement failed")
                delivery_warnings.append(f"译文已保存，但界面交付确认暂未完成：{technical_error(exc)}")
            return result

        session = prepare_download(
            dispatch, args.get("project_id"), session_factory=ProjectDownloadSession, execute=execute
        )

        def progress(*_):
            pass

        sources = session.load_sources(progress, cancel)
        # Preserve partial receipts if an explicitly requested source has since been removed.
        selected = args.get("source_ids")
        selected = (
            tuple(source.source_id for source in sources if source.selected) if selected is None else tuple(selected)
        )
        outcome = download_files(session, selected, progress, cancel)
        retryable = outcome.data["retryable"]
        delivery_warnings.extend(outcome.warnings)
        return ToolResult(
            success=not retryable,
            partial=bool(outcome.data["pending_count"] or retryable),
            message=outcome.message,
            data=outcome.data,
            error_code="DOWNLOAD_INCOMPLETE" if retryable else None,
            warnings=delivery_warnings or None,
        )
    except TaskCancelled:
        raise
    except Exception as exc:
        cancellation.raise_if_cancelled()
        return ToolResult.fail(f"下载失败: {technical_error(exc)}", error_code="DOWNLOAD_FAILED")
    finally:
        if session is not None:
            session.discard()
