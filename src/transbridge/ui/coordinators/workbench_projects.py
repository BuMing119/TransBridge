# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Serialize window navigation with desktop actions, without transferring their project ownership."""

from concurrent.futures import Future
import logging
from uuid import uuid4

from transbridge.application.mod_tasks.queue import Job, Scope
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.tasks.desktop_scope import WORKBENCH_OWNER
from transbridge.desktop_actions import catalog

from . import workbench_project_ops, workbench_variant_ops
from .agent_workspace import ensure_project_knowledge
from .workbench_navigation import admit_on_window

_LOG = logging.getLogger(__name__)
_OPERATIONS = {
    "project.create": workbench_project_ops.create_project,
    "project.open": workbench_project_ops.open_project,
    "project.create_variant": workbench_variant_ops.create_variant,
    "project.switch_variant": workbench_variant_ops.switch_variant,
}


class WindowProjects:
    """Only the navigation receipt may follow a change into its destination visit."""

    def __init__(self, desktop, target, host):
        self._desktop = desktop
        self._target = target
        self._host = host
        self._owner = (WORKBENCH_OWNER, uuid4().hex)
        self._visits = {}

    def revoke(self):
        self._desktop.queue.revoke(self._owner)

    def has(self, identifier):
        return identifier in self._visits

    def start(self, action, params, identifier, check):
        grant = self._target.grant
        scope = Scope(self._owner, None, 0, None, grant.epoch)
        job = Job(scope, identifier, action)
        self._visits[identifier] = grant.target_id
        run = _Navigation(self._host, self._target, job, self._visits)
        return self._desktop.queue.start(job, params, lambda _: run, check, operations=catalog)

    def status(self, identifier, *, cancel):
        scope = Scope(self._owner, None, 0, None)
        return self._desktop.queue.status(scope, identifier, cancel=cancel)

    def current(self, receipt):
        visit = self._visits.get(receipt["id"])
        return visit is not None and (receipt["status"] == "running" or visit == self._target.grant.target_id)


class _Navigation:
    """Keep admission pinned through an optional save, then let the native installer own completion."""

    def __init__(self, host, target, job, visits):
        self._host = host
        self._target = target
        self._job = job
        self._visits = visits
        self._result = Future()
        self._save_revision = None

    def check(self):
        if self._job.stopped.is_set() or self._target.grant.revoked.is_set():
            raise TaskError("CANCELLED", "窗口会话已结束或操作已取消。")

    def _verify_target(self):
        self.check()
        target, host = self._target, self._host
        if target.grant.epoch != self._job.scope.epoch or target.grant.binding != target.port.state.binding():
            raise TaskError("TARGET_CHANGED", "工作台目标已改变，未继续切换。")
        if not hasattr(host, "project_coordinator"):
            raise TaskError("UNAVAILABLE", "当前窗口未提供工程管理功能。")
        if target.port.state.editing():
            raise TaskError("ENTRY_EDITING", "工作台有未完成的编辑，未执行切换。")

    def _settle(self, error=None):
        if self._result.done():
            return
        grant = self._target.grant
        self._visits[self._job.id] = grant.target_id
        if error is not None:
            self._result.set_exception(error)
            return
        binding = grant.binding
        if grant.transitioning or not binding.available or not binding.project_id or not binding.variant_id:
            self._result.set_exception(TaskError("PROJECT_CHANGED", "工作台尚未加载目标工程或版本，切换结果未确认。"))
            return
        self._result.set_result((binding.project_id, binding.variant_id))

    def _begin(self, action, params, save):
        self._verify_target()
        if save and self._save_revision is None:
            self._save_revision = self._target.port.state.revision()
        if not self._target.navigation_idle():
            return None
        if save and self._host.context.dirty:
            if self._save_revision != self._target.port.state.revision():
                raise TaskError("DIRTY_PROJECT", "等待期间工作台内容已变化，未保存或切换。")
            saved = Future()
            return saved if self._host.save_current_project_async(on_finished=saved.set_result) else None
        _OPERATIONS[action](
            self._host,
            **params,
            check=self.check,
            done=self._settle,
            fail=lambda code, message: self._settle(TaskError(code, message)),
        )
        return self._result

    def _await_completion(self, pending):
        while not pending.done():
            try:
                pending.result(timeout=0.25)
            except TimeoutError:
                # Only the native operation can tell a cancelled preparation from an
                # already committed project. Let it finish installing the latter.
                if pending is not self._result or self._target.grant.revoked.is_set():
                    self.check()
        return pending.result()

    def _admit(self, action, options, *, save):
        return admit_on_window(
            self._target.port.dispatch, self.check, self._job.stopped, lambda: self._begin(action, options, save)
        )

    def navigate(self, action, params):
        options = dict(params)
        save = options.pop("save_current", False)
        if action == "project.create":
            options.setdefault("variant_name", "默认")
        elif action == "project.create_variant":
            options.setdefault("copy_active", False)
        pending = self._admit(action, options, save=save)
        if pending is not self._result:
            if not self._await_completion(pending):
                raise TaskError("SAVE_FAILED", "保存失败或仍有未保存的修改，未执行切换。")
            self._admit(action, options, save=False)
        project, variant = self._await_completion(self._result)
        try:
            knowledge = ensure_project_knowledge(project)
        except (OSError, ValueError) as exc:
            # The project is already installed. An unavailable workspace must not invite a second creation.
            _LOG.warning("Could not prepare workbench project knowledge (%s)", type(exc).__name__)
            knowledge = None
        return {"project_id": project, "variant_id": variant, "knowledge_dir": knowledge}
