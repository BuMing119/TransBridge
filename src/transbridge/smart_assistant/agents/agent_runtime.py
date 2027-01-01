# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind a read-only investigation to the application's existing task and Session services."""

from dataclasses import dataclass, replace
import logging
from threading import RLock

from transbridge.application.assistant_agents.budget import AgentLimits
from transbridge.application.assistant_agents.models import AgentRun
from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.assistant_requests.agent_messages import AgentInbox
from transbridge.application.assistant_requests.agent_results import publish_result
from transbridge.application.assistant_requests.agent_usage import (
    AgentUsage,
    remaining_parent_tokens,
    require_active_run,
)
from transbridge.application.assistant_requests.models import RequestError, digest
from transbridge.application.local_logs import current_group
from transbridge.application.security.diagnostic_logging import protect_client_credentials
from transbridge.application.tasks import JobState
from transbridge.infra.limited_llm_client import LimitedLLMClient

from ..tools.entry_queries import ScopedQueries
from .agent_context import fit_turn, material_instructions
from .agent_loop import investigate
from .agent_options import AgentOptions, resolve_options
from .agent_prompt import instructions_for
from .agent_protocol import FINISH_DEFINITION
from .agent_task_runtime import AgentTaskRuntime

logger = logging.getLogger(__name__)


def _scope_ref(scope):
    # Each receipt carries this reference. Avoid repeating a large selection
    # (including original text) in every dispatch and derived history page.
    return digest([
        scope.source_id,
        scope.version,
        [key.serialize() for key in scope.keys] if scope.keys is not None else None,
        scope.plugin_id,
        scope.terminology.ref.snapshot_identity if scope.terminology else None,
    ])


class AgentRuntime:
    """One shared outbound budget. Providers and permission grants come from trusted composition."""

    def __init__(
        self,
        service,
        tasks,
        *,
        scope_for,
        grants_for,
        outbound,
        client_factory=None,
        window=None,
        limits=AgentLimits(),
        enabled=False,
        models=None,
        messaging_enabled=False,
        resume_enabled=False,
        edits_enabled=False,
        desktop_catalog=None,
    ):
        if desktop_catalog is None and (client_factory is None or window is None):
            raise ValueError("调查需要可用的模型客户端和上下文窗口。")
        self.desktop_catalog = desktop_catalog
        self.service = service
        self.tasks = tasks
        self.scope_for = scope_for
        self.grants_for = grants_for
        self.client_factory = client_factory
        self.window = window
        self.outbound = outbound
        self.limits = limits
        self.enabled = enabled
        self.models = desktop_catalog.models if self.desktop else models
        self.messaging_enabled = messaging_enabled
        self.resume_enabled = resume_enabled
        self._edits_enabled = edits_enabled
        self.projects = None
        self._lock = RLock()
        self._pending = {}

    @property
    def desktop(self):
        return self.desktop_catalog is not None

    @property
    def edits_enabled(self):
        """Turning off delegation leaves history readable but invalidates outstanding edit cards."""
        return self.enabled and self._edits_enabled

    @edits_enabled.setter
    def edits_enabled(self, value):
        self._edits_enabled = value

    def authorized(self, context, request, dispatch):
        scope = self.scope_for(context, request)
        scope.require_current()
        return _scope_ref(scope) == dispatch.delegation.scope_ref and set(dispatch.delegation.tools).issubset(
            self.grants_for(context, request)
        )

    def for_request(self, context, admission):
        return _Batch(self, context, admission.turn_id) if self.enabled else None

    def finish(self, context, run, snapshot, result):
        self._save(context, run, snapshot, result, retry=True)

    def _save(self, context, run, snapshot, result, *, retry):
        try:
            publish_result(self.service, context, run, snapshot, result)
        except (OSError, RequestError) as exc:
            if isinstance(exc, RequestError) and exc.code == "REQUEST_SCOPE_MISMATCH":
                logger.warning("丢弃归属已失效的调查终态 %s", run.run_id)
                with self._lock:
                    self._pending.pop(run.run_id, None)
                return
            if retry:
                logger.warning("调查终态写入失败，仅重试保存 %s (%s)", run.run_id, type(exc).__name__)
                return self._save(context, run, snapshot, result, retry=False)
            with self._lock:
                self._pending[run.run_id] = (context, run, snapshot, result)
            logger.warning("调查终态保存失败，待重试 %s (%s)", run.run_id, type(exc).__name__)
        else:
            with self._lock:
                self._pending.pop(run.run_id, None)

    def retry_pending(self, session_id):
        with self._lock:
            pending = tuple(self._pending.values())
        for data in pending:
            if data[0].session_id == session_id:
                self._save(*data, retry=False)


class _Batch:
    def __init__(self, runtime, context, turn_id):
        self.turn_id = turn_id
        self.runtime = runtime
        self.context = context
        self.jobs = AgentTaskRuntime(runtime.tasks, context)
        self.prepared = {}
        self.models_enabled = runtime.models is not None

    def validate_batch(self, request, tasks, *, continuation=None):
        runtime = self.runtime
        self.scope = runtime.scope_for(self.context, request)
        self.scope.require_current()
        self.scope_ref = _scope_ref(self.scope)
        self.resume_material = continuation.material if continuation else None
        if not self.scope.keys:
            raise RequestError("SELECTION_REQUIRED", "请先选择要检查的词条。")
        grants = runtime.grants_for(self.context, request)
        available = ScopedQueries(
            self.scope,
            request_id=request.request_id,
            revision=request.revision,
            dispatch_id="preview",
            run_id="preview",
        ).definitions
        state = runtime.service.state(self.context)
        remaining = remaining_parent_tokens(state, request.request_id)
        for task in tasks:
            if task.material_refs:
                raise ValueError("选区调查不允许追加未授权材料")
            bound, selection = task, None
            if runtime.desktop:
                bound, selection = runtime.desktop_catalog.bind(
                    self.turn_id, request, state, task, continuation=continuation, outbound=runtime.outbound
                )
            elif continuation and continuation.service_id:
                raise AgentOptionError("当前检查不支持更换模型。")
            options = resolve_options(
                bound,
                selection=selection,
                parent=grants,
                available=available,
                models=runtime.models,
                window=runtime.window,
                client_factory=runtime.client_factory,
                outbound=runtime.outbound,
            )
            if continuation:
                continuation.check_options(
                    scope_ref=self.scope_ref,
                    task=options.task,
                    config_revision=options.config_revision,
                )
                if (
                    options.model_name
                    and not continuation.service_id
                    and any(
                        row["model"] != options.model_name
                        for row in state.get("agent_usage", {}).values()
                        if row["run_id"] == continuation.run_id and row["status"] != "unsent"
                    )
                ):
                    raise AgentOptionError("调查模型已变化，请重新发起调查。")
            preview = AgentRun(
                request.request_id,
                request.revision,
                "preview",
                "preview",
                options.task,
                options.capabilities,
                options.skills,
                options.config_revision,
                options.display_name,
            )
            tools = [*(available[name] for name in sorted(options.capabilities)), FINISH_DEFINITION]
            instructions = material_instructions(instructions_for(preview), resume_material=self.resume_material)
            _, inputs, output = fit_turn(instructions, [], tools, options.window, min(remaining, runtime.limits.tokens))
            remaining -= inputs + output
            self.prepared[task] = (options, preview)

    def reserve(self, request, task, dispatch_id):
        options, preview = self.prepared[task]
        options.require_current()
        job = self.jobs.reserve(request.request_id, request.revision, dispatch_id, task.goal)
        run = replace(preview, dispatch_id=dispatch_id, run_id=job.run_id)
        return _Reservation(
            self.runtime, self.context, self.scope, run, job, self.scope_ref, options, self.resume_material
        )


@dataclass
class _Reservation:
    runtime: AgentRuntime
    context: object
    scope: object
    run: AgentRun
    job: object
    scope_ref: str
    options: AgentOptions
    resume_material: dict | None

    @property
    def job_id(self):
        return self.job.job_id

    def discard(self):
        self.job.discard()

    def start(self):
        try:
            self.job.start(
                self._work, lambda snapshot, result: self.runtime.finish(self.context, self.run, snapshot, result)
            )
        except Exception:
            logger.exception("无法启动调查 %s", self.run.run_id)
            self.job.cancel()

    def _work(self, token):
        trace = self.runtime.service.local_history.delegation(self.context, self.run)
        with trace.bind():
            result = self._investigate(token)
            trace.event(
                "agent_result",
                status=result.status,
                findings=result.findings,
                gaps=result.gaps,
                coverage=result.coverage,
            )
            return result

    def _investigate(self, token):
        runtime = self.runtime
        service = runtime.service
        run = self.run
        with service.serialized(self.context):
            requests = service.requests(service.state(self.context))
            request = next(r for r in requests if r.request_id == run.request_id)
            if request.pause_reasons and runtime.tasks.get(self.job.ref, self.job.owner).state == JobState.RUNNING:
                runtime.tasks.pause(self.job.ref, self.job.owner)
        self.job.checkpoint()
        reader = ScopedQueries(
            self.scope, request_id=run.request_id, revision=run.revision, dispatch_id=run.dispatch_id, run_id=run.run_id
        )

        def permission(run):
            self.options.require_current()
            self.scope.require_current()
            state = service.state(self.context)
            dispatch = require_active_run(service, self.context, state, run)
            if (
                dispatch.delegation.scope_ref != self.scope_ref
                or runtime.tasks.get(self.job.ref, self.job.owner).state != JobState.RUNNING
            ):
                raise PermissionError("调查已暂停或作用域已变化")
            request = next(r for r in service.requests(state) if r.request_id == run.request_id)
            current = runtime.scope_for(self.context, request)
            current.require_current()
            if current is not self.scope and _scope_ref(current) != self.scope_ref:
                raise PermissionError("授权选区已变化")
            return frozenset(runtime.grants_for(self.context, request))

        def client_factory():
            client = self.options.client_factory()
            protect_client_credentials(client, current_group().protect_credentials)
            if isinstance(client, LimitedLLMClient):
                raise ValueError("调查需要独立的未包装模型客户端")
            limited = LimitedLLMClient(client, self.options.outbound, lane_key=run.run_id, pause_event=self.job.running)
            self.job.bind_cancel(limited.cancel)
            return limited

        return investigate(
            run,
            client_factory=client_factory,
            reader=reader,
            definitions=reader.definitions,
            permission=permission,
            window=self.options.window,
            inbox=AgentInbox(service, self.context, run) if runtime.messaging_enabled else None,
            resume_material=self.resume_material,
            limits=runtime.limits,
            checkpoint=self.job.checkpoint,
            progress=self.job.progress,
            cancelled=lambda: token.is_cancelled,
            accounting=AgentUsage(service, self.context, run, limits=runtime.limits),
        )
