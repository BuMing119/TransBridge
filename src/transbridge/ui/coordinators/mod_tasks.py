# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Connect the two desktop clients to one window's background mod actions."""

from dataclasses import dataclass
import logging
from threading import get_ident
from time import monotonic
from uuid import uuid4

from transbridge.application.assistant_requests.admission import validate_effect
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.mod_tasks import catalog
from transbridge.application.mod_tasks.queue import Job, Scope, TaskQueue
from transbridge.application.mod_tasks.types import TaskError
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

    def __init__(self, desktop, job, check, execution):
        self._desktop = desktop
        self._job = job
        self._check = check
        self._execution = execution
        self._next_validation = 0.0
        # Public operation IDs are supplied by scripts. Never use them as a file or journal identifier.
        self.id = uuid4().hex
        self.project_id, self.variant_id = job.scope.project or (None, None)
        self.request = desktop.request
        self.use_cases = desktop.runtime.use_cases
        self.tasks = desktop.runtime.tasks
        self.nexus = desktop.services
        self.generation = job.scope.generation
        self.migration = desktop.migration

    def _verify(self, *, poll=False):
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
        self._validate_authority(poll)

    def _validate_authority(self, poll):
        if self.generation is not None and self.nexus.config.generation != self.generation:
            raise TaskError("ACCOUNT_CHANGED", "Nexus 账号已切换，请重新查询。")
        ctx = self._execution
        if ctx and ctx.assistant_gate and ctx.assistant_effect_id:
            if get_ident() == self._desktop.gui_thread or (poll and monotonic() < self._next_validation):
                return
            try:
                validate_effect(ctx.assistant_gate.current_request(), ctx.assistant_effect_id)
                self._next_validation = monotonic() + 0.25
            except RequestError as exc:
                raise TaskError("CANCELLED", "助手请求已暂停或结束。") from exc

    def check(self):
        self._verify()

    def cancelled(self):
        try:
            self._verify(poll=True)
            return False
        except TaskError:
            return True

    def migration_cancelled(self):
        # begin_project_open deliberately retires the old project visit. The in-flight
        # commit retains its own account and assistant guards while installing the new view.
        if self._desktop.closing or (self._execution is not None and self._job.stopped.is_set()):
            return True
        try:
            self._validate_authority(True)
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
        return self._desktop.dispatch.call(lambda: callback(self._desktop.context), lambda: self._verify(poll=True))

    def admit(self, attempt):
        return admit_on_window(self._desktop.dispatch, self.check, self._job.stopped, attempt)

    def commit(self, operation):
        """Keep short local mutations within the assistant request's existing commit guard."""
        self.check()
        ctx = self._execution
        if not ctx or not ctx.assistant_gate or not ctx.assistant_effect_id:
            return operation()
        values = []
        decision = ctx.assistant_gate.commit(ctx.assistant_effect_id, lambda: values.append(operation()))
        if not decision.accepted:
            if not values:
                raise TaskError("CANCELLED", "助手请求已结束，请先核对本地结果。")
            # A local write can finish before persisting its request receipt fails.
            logging.getLogger(__name__).error("Could not save assistant receipt after %s", self._job.action)
        return values[0]


class ModTasks:
    """One queue per desktop. Qt signals maintain a worker-readable project snapshot."""

    def __init__(self, ctx, window):
        self.closing = False
        self.gui_thread = get_ident()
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

    def _submit(self, owner, action, params, identifier, check, request_check, execution=None):
        scope = self.dispatch.call(lambda: self._scope(owner, action), request_check)
        if action in ("tasks.status", "tasks.cancel"):
            return self.queue.status(scope, params["id"], cancel=action == "tasks.cancel")
        if execution and execution.captured_version_identity != scope.project:
            raise TaskError("PROJECT_CHANGED", "工程或翻译版本已切换，请重新提出请求。")
        return self.queue.start(
            Job(scope, identifier, action),
            params,
            lambda job: _Run(self, job, check, execution),
            request_check,
        )

    def handle(self, grant_id, method, params, operation_id, check, request_check):
        try:
            if method == "tasks.actions":
                return catalog.describe()
            if method == "tasks.start" and params["action"] not in catalog.actions():
                raise TaskError("INVALID_ARGUMENT", "没有这个操作，请查看可用任务。")
            action, args = (params["action"], params["params"]) if method == "tasks.start" else (method, params)
            return self._submit(("codex", grant_id), action, args, operation_id, check, request_check)
        except TaskError as exc:
            raise WorkbenchError(exc.code, exc.message) from exc

    @staticmethod
    def _owner(ctx):
        admission = getattr(ctx.assistant_gate, "admission", None)
        session = getattr(admission, "session_id", None) or getattr(ctx.request_context, "session_id", None)
        if not session and not ctx.owner_id:
            raise TaskError("SCOPE_DENIED", "请在当前助手会话中执行这项操作。")
        return "assistant", session or ctx.owner_id

    def follow(self, ctx, identifier, *, cancel=False):
        """Only for the tool worker already holding the original effect, never a public command."""
        generation = self.services.config.generation if self.services else None
        project = self.project
        scope = Scope(self._owner(ctx), project.identity, project.opened, generation)
        return self.queue.status(scope, identifier, cancel=cancel, follow=True)

    def assistant(self, ctx, action, params):
        owner = self._owner(ctx)
        if ctx.assistant_required and ctx.assistant_gate is None:
            raise TaskError("SCOPE_DENIED", "助手请求已结束。")
        try:
            if ctx.assistant_gate and action not in ("tasks.status", "tasks.cancel"):
                ctx.assistant_gate.validate_start(ctx.assistant_effect_id)
            return self._submit(owner, action, params, uuid4().hex, lambda: None, lambda: None, ctx)
        except (RequestError, WorkbenchError) as exc:
            raise TaskError("UNAVAILABLE", "助手请求已结束或工作台暂不可用。") from exc

    def revoke(self, grant_id):
        self.queue.revoke(("codex", grant_id))

    def drain(self):
        self.closing = True
        return self.queue.drain()

    def _resume(self):
        self.queue.resume()
        self.closing = False

    def close(self):
        self.closing = True
        self.queue.close()
