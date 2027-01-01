# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Join the native project save and refresh lifecycle from a mod task worker."""

from concurrent.futures import Future
import logging

from transbridge.application.mod_tasks.types import TaskError
from transbridge.ui.project_feedback import project_failure

_logger = logging.getLogger(__name__)


class ModMigration:
    def __init__(self, window, dispatch):
        self._window = window
        self._dispatch = dispatch

    def save(self, run) -> None:
        saved = Future()

        def start(view):
            if not view.dirty:
                saved.set_result(True)
                return True
            return self._window.save_current_project_async(on_finished=saved.set_result)

        if run.ui(start) is False:
            raise TaskError("MIGRATION_BUSY", "正在执行其他操作，请稍后再预览。")
        while not saved.done():
            try:
                saved.result(timeout=0.25)
            except TimeoutError:
                run.check()
        if not saved.result():
            raise TaskError("MIGRATION_SAVE", "工程尚未保存，请完成保存后重新预览。")

    def commit(self, run, operation, *, before_begin):
        host = self._window

        def begin():
            view = host.context
            if host.close_pending or host.project_open_worker or host.foreground_worker or host.save_worker:
                raise TaskError("MIGRATION_BUSY", "正在执行其他操作，请稍后重新预览。")
            run.check()
            before_begin(view)
            return view.begin_project_open()

        run.check()
        view_token = self._dispatch(begin)

        def failed(message):
            if host.context.finish_project_open(view_token):
                host.show_message(message, error=True)

        fallback = "迁移未完成，请核对工程和新版文件后重新预览。"
        try:
            result = operation()
        except Exception:
            self._dispatch(lambda: failed(fallback))
            raise
        if not result.is_success or result.value is None:
            self._dispatch(lambda: failed(project_failure(result, fallback)))
            return result, False
        return result, self._refresh(result.value, run.request, view_token)

    def _refresh(self, value, request, view_token) -> bool:
        """Once committed, refresh failure must never suggest repeating the migration."""
        ready = Future()

        def start():
            host = self._window
            view = host.context
            token = value.active_token
            try:
                if token is not None:
                    host.show_message(f"源文件已更新，全部版本已迁移。更新前备份：{value.backup_path}")
                    return host.project_coordinator.refresh_committed_sources(
                        token, request, view_token=view_token, on_finished=ready.set_result
                    )
            except Exception:
                _logger.exception("Could not start workbench refresh after source migration")
            if view.project_open_generation == view_token:
                view.project_view_failed = True
                view.finish_project_open(view_token)
            return False

        try:
            return bool(self._dispatch(start) and ready.result(timeout=120))
        except Exception:
            _logger.exception("Could not confirm workbench refresh after source migration")
            return False
