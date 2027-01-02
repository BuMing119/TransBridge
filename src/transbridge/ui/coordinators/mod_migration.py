# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Join the native project save and refresh lifecycle from a mod task worker."""

from concurrent.futures import Future
from dataclasses import dataclass
import logging

from transbridge.application.mod_tasks.migration import CommittedMigration
from transbridge.application.mod_tasks.types import TaskError
from transbridge.ui.project_feedback import project_failure

from .workbench_navigation import navigation_idle

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Installation:
    identity: tuple[str, str]
    opened: int
    generation: int
    outcome: CommittedMigration

    def matches(self, view, config) -> bool:
        return (
            self.identity == view.active_version_identity
            and self.opened == view.project_open_generation
            and not (view.project_opening or view.project_installing or view.project_view_failed)
            and config.is_current(self.generation)
        )


class ModMigration:
    def __init__(self, window, dispatch):
        self._window = window
        self._dispatch = dispatch
        self._installed: _Installation | None = None

    def clear(self) -> None:
        self._installed = None

    def status(self, run) -> CommittedMigration | None:
        def current(view):
            installed = self._installed
            if installed and installed.generation == run.generation and installed.matches(view, run.nexus.config):
                return installed.outcome
            return None

        return run.ui(current)

    def _admit(self, run, start):
        def attempt():
            if not navigation_idle(self._window):
                run.progress("正在等待工作台空闲…")
                return None
            return start()

        try:
            return run.admit(attempt)
        except TaskError as exc:
            if exc.code != "BUSY":
                raise
            raise TaskError("MIGRATION_BUSY", "等待工作台空闲超时，尚未迁移。") from exc

    def save(self, run) -> None:
        saved = Future()

        def revision(view):
            return view.project_revision, view.variant_revision, view.nexus_binding, view.dirty

        original = run.ui(revision)

        def start():
            view = self._window.context
            if not view.dirty:
                saved.set_result(True)
                return True
            if revision(view) != original:
                raise TaskError("MIGRATION_STALE", "等待期间工程内容已变化，未保存或迁移。")
            if not self._window.save_current_project_async(on_finished=saved.set_result):
                raise TaskError("MIGRATION_BUSY", "未能开始保存，尚未迁移。")
            return True

        self._admit(run, start)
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
            run.check()
            variant_count = before_begin(view)
            return view.begin_project_open(), variant_count

        view_token, variant_count = self._admit(run, begin)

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
        installed = _Installation(
            (run.project_id, run.variant_id),
            view_token,
            run.generation,
            CommittedMigration(variant_count, result.value.backup_path),
        )
        return result, self._refresh(result.value, run.request, installed, run.nexus.config)

    def _refresh(self, value, request, installed: _Installation, config) -> bool:
        """Once committed, refresh failure must never suggest repeating the migration."""
        ready = Future()
        view_token = installed.opened

        def finished(success):
            # Only the Qt completion owns this window's installed state. The
            # refreshed project visit will use a fresh read task.
            if success and installed.matches(self._window.context, config):
                self._installed = installed
            ready.set_result(success)

        def start():
            host = self._window
            view = host.context
            token = value.active_token
            try:
                if token is not None and (token.project_id.value, token.variant_id.value) == installed.identity:
                    host.show_message(f"源文件已更新，全部版本已迁移。更新前备份：{value.backup_path}")
                    return host.project_coordinator.refresh_committed_sources(
                        token, request, view_token=view_token, on_finished=finished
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
