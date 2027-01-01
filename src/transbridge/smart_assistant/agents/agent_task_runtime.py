# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reserve native jobs now and schedule only after the parent transaction commits."""

from collections.abc import Callable
from threading import Condition, Event

from transbridge.application.assistant_agents.models import AgentResult
from transbridge.application.assistant_requests.task_controls import AGENT_JOB_METADATA, AGENT_JOB_TYPE
from transbridge.application.contracts import JobRef, RequestContext
from transbridge.application.security import diagnostic_exception_text
from transbridge.application.tasks import (
    CancellationToken,
    JobCapabilities,
    JobEventType,
    JobSnapshot,
    JobSpec,
    JobState,
    OwnerRef,
    TaskCancelled,
    TaskEventFilter,
    TaskRuntime,
    TransitionError,
)


class AgentTaskRuntime:
    def __init__(self, runtime: TaskRuntime, context: RequestContext):
        if not context.session_id:
            raise ValueError("委派任务缺少所属会话")
        self._runtime = runtime
        self._owner = OwnerRef(
            context.owner_id, "smart-assistant", context.project_id, context.variant_id, context.session_id
        )

    def reserve(self, request_id: str, revision: int, dispatch_id: str, goal: str) -> "AgentTaskHandle":
        if (
            not all(isinstance(value, str) and value.strip() for value in (request_id, dispatch_id, goal))
            or type(revision) is not int
            or revision < 1
        ):
            raise ValueError("委派任务的请求、修订、分派和目标不能为空")
        spec = JobSpec(
            job_type=AGENT_JOB_TYPE,
            input_ref=dispatch_id,
            input_fingerprint=f"{request_id}:{revision}:{dispatch_id}",
            display_name="助手调查",
            activity_title=goal,
            capabilities=JobCapabilities(supports_pause=True, supports_resume=True),
            metadata=(
                (AGENT_JOB_METADATA, "true"),
                ("assistant_request_id", request_id),
                ("assistant_request_revision", str(revision)),
                ("assistant_dispatch_id", dispatch_id),
            ),
        )
        ref = self._runtime.submit(spec, self._owner).ref
        try:
            return AgentTaskHandle(self._runtime, ref, self._owner)
        except Exception:
            if not self._runtime.get(ref, self._owner).is_terminal:
                self._runtime.cancel(ref, self._owner)
            raise


class AgentTaskHandle:
    """Forward cancellation to one client. TaskRuntime owns all state transitions."""

    def __init__(self, runtime: TaskRuntime, ref: JobRef, owner: OwnerRef):
        self.ref = ref
        self.owner = owner
        self.job_id, self.run_id = ref.job_id, ref.run_id
        self._runtime = runtime
        self._condition = Condition()
        self.running = Event()
        self._claimed = False
        self._finished = None
        self._result = None
        self._cancel_client = None
        transitions = frozenset({JobEventType.STATE_CHANGED, JobEventType.FINISHED})
        self._subscription = runtime.subscribe(
            self._observe, event_filter=TaskEventFilter(run_id=self.run_id, event_types=transitions)
        )

    def discard(self) -> None:
        with self._condition:
            if self._claimed:
                raise RuntimeError("委派任务已经启动或撤销")
            self._claimed = True
        self._subscription.close()
        self.cancel()

    def cancel(self) -> None:
        try:
            self._runtime.cancel(self.ref, self.owner)
        except TransitionError as exc:
            if exc.current is not JobState.CANCELLING and not self._runtime.get(self.ref, self.owner).is_terminal:
                raise

    def bind_cancel(self, callback: Callable[[], None]) -> None:
        with self._condition:
            self._cancel_client = callback
        self._reconcile()

    def progress(self, **fields) -> bool:
        """Publish progress without treating a late update as a run failure."""
        if self._runtime.get(self.ref, self.owner).state != JobState.RUNNING:
            return False
        try:
            self._runtime.update_progress(self.ref, self.owner, fields)
        except TransitionError as exc:
            if exc.code != "terminal_state":
                raise
            return False
        return True

    def checkpoint(self) -> None:
        """Worker safe point, never called while holding an outbound slot."""
        with self._condition:
            while True:
                snapshot = self._runtime.get(self.ref, self.owner)
                if snapshot.state is JobState.RUNNING:
                    return
                if snapshot.state is not JobState.PAUSED:
                    raise TaskCancelled("调查已停止或未获运行许可")
                self._condition.wait()

    def start(
        self,
        work: Callable[[CancellationToken], AgentResult],
        finished: Callable[[JobSnapshot, AgentResult | None], None],
    ) -> None:
        with self._condition:
            if self._claimed:
                raise RuntimeError("委派任务已经启动或撤销")
            self._claimed = True
            self._finished = finished

        def execute(token):
            self.checkpoint()
            try:
                result = work(token)
            except TaskCancelled:
                raise
            except Exception as exc:
                raise RuntimeError(diagnostic_exception_text(exc)) from exc
            with self._condition:
                self._result = result
            if result.status == "cancelled":
                raise TaskCancelled("调查已取消")
            if result.status == "partial":
                self.progress(operation_outcome="partial")
            if result.status not in {"completed", "partial"}:
                raise RuntimeError("调查未能完成")

        try:
            self._runtime.schedule(self.ref, self.owner, execute)
        except Exception:
            # Queued cancellation may precede start. Backend startup failures
            # also publish a terminal snapshot, sometimes before schedule raises.
            if not self._runtime.get(self.ref, self.owner).is_terminal:
                self.cancel()
                raise
            self._reconcile()

    def _observe(self, _event):
        self._reconcile()

    def _reconcile(self):
        cancel = finished = None
        with self._condition:
            snapshot = self._runtime.get(self.ref, self.owner)
            if snapshot.state is JobState.RUNNING:
                self.running.set()
            else:
                self.running.clear()
            self._condition.notify_all()
            if snapshot.state in {JobState.CANCELLED, JobState.CANCELLING}:
                cancel, self._cancel_client = self._cancel_client, None
            if snapshot.is_terminal and self._finished is not None:
                finished, self._finished = self._finished, None
                self._cancel_client = None
                self._subscription.close()
        try:
            if cancel is not None:
                cancel()
        finally:
            if finished is not None:
                finished(snapshot, self._result)
