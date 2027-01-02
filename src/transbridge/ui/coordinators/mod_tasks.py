# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Connect workbench scripts to one window's background mod actions."""

from dataclasses import dataclass
from uuid import uuid4

from transbridge.application.mod_tasks import catalog
from transbridge.application.mod_tasks.queue import Job, Scope, TaskQueue
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.tasks.desktop_scope import WORKBENCH_OWNER
from transbridge.sdk.protocol import WorkbenchError

from .mod_migration import ModMigration
from .workbench_dispatch import GuiDispatch
from .workbench_navigation import admit_on_window


@dataclass(frozen=True, slots=True)
class _Project:
    identity: tuple[str, str] | None
    opened: int
    unavailable: bool


class _Run:
    """One action's pinned services and cooperative cancellation checks."""

    def __init__(self, desktop, job, check):
        self._desktop = desktop
        self._job = job
        self._check = check
        # Public operation IDs are supplied by scripts. Never use them as a file or journal identifier.
        self.id = uuid4().hex
        self.project_id, self.variant_id = job.scope.project or (None, None)
        self.request = desktop.request
        self.use_cases = desktop.runtime.use_cases
        self.tasks = desktop.runtime.tasks
        self.nexus = desktop.services
        self.generation = job.scope.generation
        self.migration = desktop.migration

    def _verify(self):
        if self._job.stopped.is_set():
            raise TaskError("CANCELLED", "任务已取消。")
        try:
            self._check()
        except WorkbenchError as exc:
            raise TaskError("CANCELLED", "工作台连接已结束。") from exc
        project = self._desktop.project
        if (
            project.unavailable
            or project.identity != self._job.scope.project
            or project.opened != self._job.scope.opened
        ):
            raise TaskError("PROJECT_CHANGED", "当前工程或翻译版本已变化，请重新操作。")
        self._validate_authority()

    def _validate_authority(self):
        if self.generation is not None and self.nexus.config.generation != self.generation:
            raise TaskError("ACCOUNT_CHANGED", "Nexus 账号已切换，请重新查询。")

    def check(self):
        self._verify()

    def cancelled(self):
        try:
            self._verify()
            return False
        except TaskError:
            return True

    def migration_cancelled(self):
        # begin_project_open deliberately retires the old project visit. The in-flight
        # commit still respects explicit cancellation and account changes during refresh.
        if self._desktop.closing or self._job.cancel_requested:
            return True
        try:
            self._validate_authority()
        except TaskError:
            return True
        return not self.nexus.config.is_current(self.generation)

    def progress(self, text):
        self._desktop.queue.progress(self._job, text)

    def previous(self, task_id, *allowed):
        self.check()
        return self._desktop.queue.previous(self._job.scope, task_id, allowed)

    def consume(self, task_id, *allowed):
        self.check()
        return self._desktop.queue.previous(self._job.scope, task_id, allowed, consume=True)

    def ui(self, callback):
        self.check()
        return self._desktop.dispatch.call(lambda: callback(self._desktop.context), self._verify)

    def admit(self, attempt):
        return admit_on_window(self._desktop.dispatch, self.check, self._job.stopped, attempt)

    def commit(self, operation):
        self.check()
        return operation()


class ModTasks:
    """One queue per desktop. Qt signals maintain a worker-readable project snapshot."""

    def __init__(self, ctx, window):
        self.closing = False
        self.context = ctx
        self.runtime = window.app_runtime
        self.request = ctx.runtime_context
        self.services = None
        self.queue = TaskQueue()
        self.dispatch = GuiDispatch(window)
        self.migration = ModMigration(window, lambda callback: self.dispatch.call(callback, lambda: None))
        ctx.project_installed.connect(self.migration.clear)
        self._capture()
        for signal in (
            ctx.project_changed,
            ctx.project_installed,
            ctx.variant_changed,
            ctx.project_editability_changed,
        ):
            signal.connect(self._capture)
        window.destroyed.connect(self.close)
        if (cancelled := getattr(window, "close_cancelled", None)) is not None:
            cancelled.connect(self._resume)

    def _capture(self):
        ctx = self.context
        previous = getattr(self, "project", None)
        self.project = _Project(
            ctx.active_version_identity,
            ctx.project_open_generation,
            ctx.project_opening or ctx.project_installing or ctx.project_view_failed,
        )
        if previous != self.project:
            self.migration.clear()
            self.queue.discard_previews(self.project.identity, self.project.opened)

    def _scope(self, owner, action):
        self._capture()
        if action.startswith("nexus.") and self.services is None:
            from transbridge.bootstrap.nexus_services import NexusServices

            self.services = NexusServices(
                self.runtime.use_cases,
                writes_enabled=self.runtime.settings.get("nexus_writes_enabled", True) is True,
            )
        generation = None
        if self.services and action.startswith(("nexus.", "tasks.")):
            generation = self.services.config.generation
        return Scope(owner, self.project.identity, self.project.opened, generation)

    def _submit(self, owner, action, params, identifier, check, request_check):
        scope = self.dispatch.call(lambda: self._scope(owner, action), request_check)
        if action in ("tasks.status", "tasks.cancel"):
            return self.queue.status(scope, params["id"], cancel=action == "tasks.cancel")
        return self.queue.start(
            Job(scope, identifier, action),
            params,
            lambda job: _Run(self, job, check),
            request_check,
        )

    def handle(self, grant_id, method, params, operation_id, check, request_check):
        try:
            if method == "tasks.actions":
                return catalog.describe()
            if method == "tasks.start" and params["action"] not in catalog.actions():
                raise TaskError("INVALID_ARGUMENT", "没有这个操作，请查看可用任务。")
            action, args = (params["action"], params["params"]) if method == "tasks.start" else (method, params)
            return self._submit((WORKBENCH_OWNER, grant_id), action, args, operation_id, check, request_check)
        except TaskError as exc:
            raise WorkbenchError(exc.code, exc.message) from exc

    def revoke(self, grant_id):
        self.queue.revoke((WORKBENCH_OWNER, grant_id))

    def drain(self):
        self.closing = True
        return self.queue.drain()

    def _resume(self):
        self.queue.resume()
        self.closing = False

    def close(self):
        self.closing = True
        self.queue.close()
