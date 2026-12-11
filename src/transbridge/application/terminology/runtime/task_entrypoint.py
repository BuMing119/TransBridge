# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
import threading
import time

from transbridge.application.contracts import Deferred, JobRef
from transbridge.application.tasks import CancellationToken, OwnerRef, TaskCancelled, TaskRuntime

from ..workloads import (
    AnyTerminologyWorkloadRequest,
    BuildWorkloadRequest,
    TerminologyPhase,
    TerminologyProgress,
    TerminologyWorkloadResult,
    TerminologyWorkloadType,
    terminology_job_spec,
)
from .commit_guard import TerminologyCommitGuard, TerminologyCommitPort
from .execution import TerminologyExecutionContext
from .heartbeat import DEFAULT_TERMINOLOGY_HEARTBEAT_SECONDS, ProgressHeartbeat
from .run_lease import TerminologyRunLease
from .workload_registry import TerminologyWorkloadRegistry


class TerminologyTaskEntrypoint:
    """Submit and observe terminology workloads through the shared TaskRuntime."""

    def __init__(
        self,
        runtime: TaskRuntime,
        registry: TerminologyWorkloadRegistry,
        commit_port: TerminologyCommitPort,
        *,
        monotonic_clock: Callable[[], float] = time.monotonic,
        heartbeat_seconds: float = DEFAULT_TERMINOLOGY_HEARTBEAT_SECONDS,
    ) -> None:
        self._runtime = runtime
        self._registry = registry
        self._commit_port = commit_port
        self._monotonic_clock = monotonic_clock
        self._heartbeat_seconds = heartbeat_seconds
        self._lock = threading.RLock()
        self._requests: dict[str, AnyTerminologyWorkloadRequest] = {}
        self._results: dict[str, TerminologyWorkloadResult] = {}
        self._refs: dict[str, JobRef] = {}
        self._failures: dict[str, str] = {}

    @property
    def runtime(self) -> TaskRuntime:
        return self._runtime

    def submit(
        self,
        request: AnyTerminologyWorkloadRequest,
        owner: OwnerRef,
    ) -> Deferred[JobRef]:
        self._validate_owner(request, owner)
        runner = self._registry.runner_for(request.workload_type)
        specification = terminology_job_spec(request)
        deferred = self._runtime.submit(specification, owner)
        ref = deferred.ref
        run_id = ref.run_id or ref.job_id
        with self._lock:
            self._requests[run_id] = (
                replace(request, input_snapshot=None) if isinstance(request, BuildWorkloadRequest) else request
            )
            self._refs[run_id] = ref

        def execute(cancellation: CancellationToken) -> None:
            lease = TerminologyRunLease(
                self._runtime,
                ref,
                owner,
                input_fingerprint=specification.input_fingerprint,
                cancellation=cancellation,
            )
            heartbeat = ProgressHeartbeat(
                self._runtime,
                lease,
                monotonic_clock=self._monotonic_clock,
                interval_seconds=self._heartbeat_seconds,
            )
            context = TerminologyExecutionContext(cancellation, lease, heartbeat)
            heartbeat.update(TerminologyProgress(phase=_initial_phase(request.workload_type)))
            execution = runner(request, context)
            if execution.result.workload_type is not request.workload_type:
                raise ValueError("terminology runner returned a result for another workload type")
            context.checkpoint()

            latest = heartbeat.latest or TerminologyProgress(phase=TerminologyPhase.FINALIZE)
            heartbeat.update(replace(latest, phase=TerminologyPhase.FINALIZE), force=True)
            # No progress may be emitted after this point: progress invalidates
            # the formal permit by advancing the runtime revision.
            outcome = TerminologyCommitGuard(self._runtime, lease, self._commit_port).commit(
                request.expected,
                execution.mutation,
            )
            result = (
                execution.result.published()
                if outcome.committed
                else execution.result.stale(outcome.diagnostic or "TERMINOLOGY_EXPECTED_STATE_STALE")
            )
            with self._lock:
                self._results[run_id] = result

        def workload(cancellation: CancellationToken) -> None:
            try:
                execute(cancellation)
            except TaskCancelled:
                raise
            except Exception as exc:
                with self._lock:
                    self._failures[run_id] = str(exc) or type(exc).__name__
                raise

        self._runtime.schedule(ref, owner, workload)
        return deferred

    def request(self, ref: JobRef, actor: OwnerRef) -> AnyTerminologyWorkloadRequest:
        self._runtime.get(ref, actor)
        run_id = ref.run_id or ref.job_id
        with self._lock:
            return self._requests[run_id]

    def result(self, ref: JobRef, actor: OwnerRef) -> TerminologyWorkloadResult | None:
        self._runtime.get(ref, actor)
        run_id = ref.run_id or ref.job_id
        with self._lock:
            return self._results.get(run_id)

    def cancel(self, ref: JobRef, actor: OwnerRef) -> None:
        self._runtime.cancel(ref, actor)

    def failure(self, run_id: str, actor: OwnerRef) -> str | None:
        with self._lock:
            ref = self._refs[run_id]
        self._runtime.get(ref, actor)
        with self._lock:
            return self._failures.get(run_id)

    def result_for_run(self, run_id: str, actor: OwnerRef) -> TerminologyWorkloadResult | None:
        with self._lock:
            ref = self._refs[run_id]
        return self.result(ref, actor)

    @staticmethod
    def _validate_owner(request: AnyTerminologyWorkloadRequest, owner: OwnerRef) -> None:
        if owner.project_id is None or owner.variant_id is None:
            raise ValueError("terminology workload owner requires Project and Variant scope")
        if (owner.project_id, owner.variant_id) != (request.project_id, request.variant_id):
            raise ValueError("terminology workload owner scope does not match the request")


def _initial_phase(workload_type: TerminologyWorkloadType) -> TerminologyPhase:
    if workload_type is TerminologyWorkloadType.BUILD:
        return TerminologyPhase.CAPTURE
    if workload_type is TerminologyWorkloadType.PUBLISH:
        return TerminologyPhase.VALIDATE
    return TerminologyPhase.RENDER
