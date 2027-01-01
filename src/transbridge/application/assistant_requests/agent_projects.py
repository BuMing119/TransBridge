# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Trusted project operations, intentionally absent from the model and MCP tool registries."""

from collections.abc import Callable, Iterable
from contextlib import contextmanager
from threading import RLock

from transbridge.application.assistant_agents.projects import ProjectGrant, ProjectRequest
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.contracts import DomainError, RequestContext
from transbridge.application.tasks import JobState, OwnerRef, TaskRuntime, TransitionError

from .models import RequestError, RequestStatus
from .service import RequestService
from .task_controls import is_agent_job, request_task_control


class AgentProjects:
    """Bind each investigation to an independently authorized reader and terminology snapshot.

    Reader grants only exist in this application instance.
    Reopening a session requires the host to reestablish its authority from trusted resources.
    """

    def __init__(self, service: RequestService, tasks: TaskRuntime, capture: Callable[..., AgentScope]):
        self._service = service
        self._tasks = tasks
        self._capture = capture
        self._lock = RLock()
        self._bindings: dict[ProjectRequest, ProjectGrant] = {}
        self._withdrawn: set[ProjectRequest] = set()
        self._blocked_projects: set[str] = set()
        self._closed = False

    def _request(self, context, request_id):
        try:
            state = self._service.state(context)
        except (DomainError, FileNotFoundError) as exc:
            raise RequestError("REQUEST_SCOPE_MISMATCH", "调查会话已删除或不可访问") from exc
        matches = [r for r in self._service.requests(state) if r.request_id == request_id]
        if len(matches) != 1 or state.get("session_tombstone"):
            raise RequestError("REQUEST_SCOPE_MISMATCH", "调查请求已失效")
        request = matches[0]
        if request.status not in (RequestStatus.OPEN, RequestStatus.COMPLETED):
            raise RequestError("REQUEST_STATE_CHANGED", "当前请求已停止或失效")
        return request, state

    def authorize(
        self,
        context: RequestContext,
        request_id: str,
        *,
        workbench,
        terminology,
        tools: Iterable[str],
        current: Callable[[], bool],
        plugin_id: str | None = None,
    ) -> None:
        """Called only by a trusted project adapter, never with a model-supplied path or selection."""
        with self._service.serialized(context):
            request, state = self._request(context, request_id)
            key = ProjectRequest.from_request(context, request)
            if not current():
                raise PermissionError("工程读取授权已失效")
            scope = self._capture(
                context, request, state.get("ingress", ()), workbench, terminology=terminology, plugin_id=plugin_id
            )
            self._register(ProjectGrant(key, scope, tools, current))

    def _register(self, grant):
        key = grant.key
        with self._lock:
            if self._closed or key.project_id in self._blocked_projects:
                raise PermissionError("工程调查已关闭或工程正在删除")
            if key in self._bindings:
                raise ValueError("更换工程读取授权前请先撤销原授权")
            self._bindings[key] = grant
            self._withdrawn.discard(key)

    def has_binding(self, context: RequestContext, request) -> bool:
        """Fast UI hint only. Reads and commits must still call the validating operations."""
        if request.status not in (RequestStatus.OPEN, RequestStatus.COMPLETED):
            return False
        try:
            key = ProjectRequest.from_request(context, request)
        except PermissionError:
            return False
        with self._lock:
            return key.project_id not in self._blocked_projects and key in self._bindings

    def ensure_authorized(
        self, context: RequestContext, request, *, workbench, current, resolve_tools, state=None
    ) -> bool:
        """Restore the submitted selection once, without reviving an explicitly withdrawn grant."""
        key = ProjectRequest.from_request(context, request)
        with self._service.serialized(context):
            with self._lock:
                if self._closed or key in self._withdrawn or key.project_id in self._blocked_projects:
                    return False
                grant = self._bindings.get(key)
            if grant is not None:
                grant.scope.require_current()
                return True
            # Session restore already has a verified snapshot for all requests.
            # No result can be read or job admitted without its own fresh state check.
            if state is None:
                request, state = self._request(context, key.request_id)
            if state.get("session_tombstone") or key != ProjectRequest.from_request(context, request) or not current():
                return False
            source = next(
                (item for item in state.get("ingress", ()) if item["message_id"] in request.source_message_ids), None
            )
            if (
                source is None
                or source.get("status") != "applied"
                or any(source.get("context", {}).get(field) != value for field, value in request.scope)
                or not source.get("selection", {}).get("selected_entry_ids")
            ):
                return False
            terminology, tools = resolve_tools()
            scope = self._capture(context, request, (source,), workbench, terminology=terminology, plugin_id=None)
            self._register(ProjectGrant(key, scope, tools, current))
        return True

    def _grant(self, context, request) -> ProjectGrant:
        key = ProjectRequest.from_request(context, request)
        with self._lock:
            grant = None if key.project_id in self._blocked_projects else self._bindings.get(key)
        if grant is None:
            raise PermissionError("当前工程请求尚未获准调查")
        grant.scope.require_current()
        return grant

    def scope_for(self, context, request) -> AgentScope:
        return self._grant(context, request).scope

    def grants_for(self, context, request) -> frozenset[str]:
        return self._grant(context, request).tools

    def _stop(self, key: ProjectRequest):
        actor = OwnerRef(key.owner_id, "smart-assistant", key.project_id, key.variant_id, key.session_id)
        control = request_task_control(self._service, self._tasks)
        for job in self._tasks.list(actor):
            if job.owner != actor or not is_agent_job(job.specification):
                continue
            metadata = dict(job.specification.metadata)
            if (
                metadata.get("assistant_request_id") != key.request_id
                or metadata.get("assistant_request_revision") != str(key.revision)
                or job.is_terminal
                or job.state == JobState.CANCELLING
            ):
                continue
            try:
                control(job.ref, actor, "cancel")
            except TransitionError:
                if not self._tasks.get(job.ref, actor).is_terminal:
                    raise

    def _remove(self, matches, *, withdrawn=False):
        with self._lock:
            removed = [self._bindings.pop(key) for key in tuple(self._bindings) if matches(key)]
            for grant in removed:
                grant.revoke()
                if withdrawn:
                    self._withdrawn.add(grant.key)
        return removed

    def _withdraw(self, context, matches, *, withdrawn=False):
        with self._service.serialized(context):
            for grant in self._remove(matches, withdrawn=withdrawn):
                self._stop(grant.key)

    def revoke(self, context: RequestContext, request_id: str) -> None:
        """Revoke all revisions of one request without touching a sibling investigation."""
        self._withdraw(context, lambda key: key.matches(context) and key.request_id == request_id, withdrawn=True)

    def close_project(self, context: RequestContext) -> None:
        """Forget all sessions of this owner's project, optionally only the named variant."""
        if not context.project_id:
            raise ValueError("关闭工程调查需要工程标识")

        def matches(key):
            return (
                key.owner_id == context.owner_id
                and key.project_id == context.project_id
                and (context.variant_id is None or key.variant_id == context.variant_id)
            )

        self._close_matching(matches)

    def close_project_id(self, project_id: str) -> None:
        """A project deletion invalidates every owner, version and session of that project."""
        if not project_id:
            raise ValueError("删除工程调查授权需要工程标识")
        self._close_matching(lambda key: key.project_id == project_id)

    @contextmanager
    def deletion_scope(self, project_id: str):
        """Fence stale GUI captures before closing grants, including captures still being prepared."""
        with self._lock:
            if project_id in self._blocked_projects:
                raise PermissionError("工程正在删除或已删除")
            self._blocked_projects.add(project_id)
        try:
            self.close_project_id(project_id)
            yield
        except BaseException:
            with self._lock:
                self._blocked_projects.discard(project_id)
            raise

    def _close_matching(self, matches):
        with self._lock:
            first = next((key for key in self._bindings if matches(key)), None)
        if first:
            self._withdraw(first.context(), matches)

    def close(self) -> None:
        """AppRuntime shuts down jobs before releasing the process-local capabilities."""
        with self._lock:
            self._closed = True
            self._remove(lambda key: True)
            self._withdrawn.clear()
