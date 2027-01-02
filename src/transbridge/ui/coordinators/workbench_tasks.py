# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route desktop actions through the owning window's queue."""

from contextlib import contextmanager
from dataclasses import replace
from threading import Event
from uuid import uuid4

from transbridge.application.mod_tasks import catalog as mods
from transbridge.application.mod_tasks.queue import Job, Scope
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.tasks import TASKS_MANAGE_PERMISSION
from transbridge.application.tasks.controls import CancellationToken
from transbridge.application.tasks.desktop_scope import WORKBENCH_OWNER
from transbridge.desktop_actions import catalog
from transbridge.sdk.protocol import WorkbenchError

from .workbench_navigation import admit_on_window
from .workbench_projects import WindowProjects

_CATALOG = {"project.list", "project.state", "project.variants"}
_EMPTY_WINDOW = {"project.list", "project.state", "project.open", "project.create"}


class WorkbenchTasks:
    def __init__(self, desktop, target, host):
        self._desktop = desktop
        self._target = target
        self._projects = WindowProjects(desktop, target, host)
        self._translations = Event()
        self._sync = Event()

    def revoke(self):
        self._projects.revoke()

    def verify_receipt(self, receipt):
        if not self._projects.current(receipt):
            raise WorkbenchError("TARGET_CHANGED", "回执属于之前的工作台目标。")

    def retire(self, owner_id, binding):
        self._desktop.revoke(owner_id)
        if self._translations.is_set():
            from transbridge.desktop_actions import translation

            translation.revoke(owner_id)
            self._translations.clear()
        if self._sync.is_set():
            from transbridge.desktop_actions import term_sync

            term_sync.revoke(owner_id, self._desktop.runtime.tasks, (binding.project_id, binding.variant_id))
            self._sync.clear()

    def handle(self, grant_id, method, params, operation_id, check, request_check, *, keys=None):
        if method == "tasks.actions":
            return mods.describe() | catalog.describe()
        if method != "tasks.start":
            if self._projects.has(params["id"]):
                try:
                    receipt = self._projects.status(params["id"], cancel=method == "tasks.cancel")
                except TaskError as exc:
                    raise WorkbenchError(exc.code, exc.message) from exc
                self.verify_receipt(receipt)
                return receipt
            return self._desktop.handle(grant_id, method, params, operation_id, check, request_check)
        grant = self._target.grant
        binding = grant.binding
        action = params["action"]
        expected = params.get("expected_target")
        require_target = action in catalog.NAVIGATION_ACTIONS or (grant_id != grant.id and action not in _CATALOG)
        if (expected is not None or require_target) and expected != grant.target_id:
            raise WorkbenchError("TARGET_CHANGED", "expected_target 缺失或与当前工作台目标不一致。")
        if not binding.project_id and action not in _EMPTY_WINDOW:
            raise WorkbenchError("PROJECT_REQUIRED", "当前窗口未打开本地工程。")
        if not binding.available and action not in _EMPTY_WINDOW:
            raise WorkbenchError("UNAVAILABLE", "当前工程不可用。")
        if action in mods.actions():
            return self._desktop.handle(grant_id, method, params, operation_id, check, request_check)
        if action == "translation.start":
            self._translations.set()
        if action in ("terms.execute", "terms.retry", "terms.reconcile"):
            self._sync.set()
        project = (binding.project_id, binding.variant_id) if binding.project_id else None
        scope = Scope((WORKBENCH_OWNER, grant_id), project, binding.generation, None, grant.epoch)
        try:
            if action in catalog.NAVIGATION_ACTIONS:
                return self._projects.start(action, params["params"], operation_id, request_check)
            return self._desktop.queue.start(
                Job(scope, operation_id, action),
                params["params"],
                lambda job: WorkbenchRun(self._desktop, self._target, job, keys),
                request_check,
                operations=catalog,
            )
        except TaskError as exc:
            raise WorkbenchError(exc.code, exc.message) from exc


class WorkbenchRun:
    """Work with a frozen row set on the queue worker. Only bounded callbacks go to Qt."""

    def __init__(self, desktop, target, job, keys):
        self._desktop = desktop
        self._target = target
        self._job = job
        self._epoch = job.scope.epoch
        self._registering = False
        self.id = uuid4().hex
        self.cancellation_token = CancellationToken(job.stopped)
        self.project_id, self.variant_id = job.scope.project or (None, None)
        self.keys = keys
        self.request = desktop.request
        self.tasks = desktop.runtime.tasks
        self.use_cases = desktop.runtime.use_cases

    def _guard(self, *, detached=False):
        if not detached and self._job.stopped.is_set():
            raise TaskError("CANCELLED", "任务已取消。")
        try:
            if self._registering:
                self._target.grant.check()
                if self._job.scope.owner[1] != self._target.grant.owner_id:
                    raise TaskError("TARGET_CHANGED", "来源登记期间工作台目标已变化。")
            else:
                self._target.grant.check_source(self._epoch)
        except WorkbenchError as exc:
            raise TaskError(exc.code, exc.message) from exc

    def check(self):
        self._guard()

    def cancelled(self):
        try:
            self.check()
        except TaskError:
            return True
        return False

    def progress(self, text):
        self._desktop.queue.progress(self._job, text)

    def previous(self, task_id, *allowed):
        self.check()
        return self._desktop.queue.previous(self._job.scope, task_id, allowed)

    def consume(self, task_id, *allowed):
        self.check()
        return self._desktop.queue.previous(self._job.scope, task_id, allowed, consume=True)

    def ui(self, callback):
        return self._desktop.dispatch.call(lambda: callback(self._desktop.context), self.check)

    def commit(self, operation):
        self.check()
        return operation()

    def require_editable(self, keys=None):
        self.ui(lambda _: self._target.require_editable(keys))

    def switch(self, key):
        return admit_on_window(self._desktop.dispatch, self.check, self._job.stopped, lambda: self._target.switch(key))

    @contextmanager
    def registration(self):
        def begin():
            if not self._target.navigation_idle():
                return None
            self._target.begin()
            return self._target.grant.epoch

        self._epoch = admit_on_window(self._desktop.dispatch, self.check, self._job.stopped, begin)
        self._registering = True
        try:
            yield
        finally:
            self._desktop.dispatch.call(self._target.finish, lambda: None)
            self._registering = False

    def execution(self, *, detached=False, transition=False):
        from .workbench_execution import WorkbenchExecution

        def guard():
            self._guard(detached=detached)

        def dispatch(callback):
            if transition and self._registering:
                # The native source transaction checks cancellation at admission and before commit.
                # Its finalizer must release the project view token even after revocation.
                return self._desktop.dispatch.call(lambda: self._target.mutate(callback), lambda: None)
            return self._desktop.dispatch.call(callback, guard)

        request = replace(
            self.request,
            owner_id=WORKBENCH_OWNER,
            permissions=self.request.permissions.difference({"gui", TASKS_MANAGE_PERMISSION}),
            metadata=tuple((dict(self.request.metadata) | {"entrypoint": WORKBENCH_OWNER}).items()),
            session_id=self._job.scope.owner[1],
            project_id=self.project_id,
            variant_id=self.variant_id,
            run_id=self.id,
        )
        return self.ui(
            lambda app: WorkbenchExecution(
                app,
                request,
                dispatch,
                self._target.require_editable,
                CancellationToken() if detached else self.cancellation_token,
            )
        )
