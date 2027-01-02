# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translation workers and their results, controlled by the desktop TaskRuntime."""

from __future__ import annotations

from collections.abc import Callable
import logging
import threading

from transbridge.application.tasks import (
    JobCapabilities,
    JobSpec,
    JobState,
    OwnerRef,
    RuntimeTaskProjection,
    TaskAccessError,
    TaskProjectionPort,
    TaskRuntime,
    TransitionError,
    job_snapshot_to_view,
)
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator

from .task_runtime_bridge import BRIDGE_JOB_METADATA, TaskRuntimeBridge

logger = logging.getLogger(__name__)


class TaskManager:
    """Track desktop translation handles for the lifetime of the bound runtime."""

    _instance: TaskManager | None = None
    _instance_lock: threading.Lock = threading.Lock()

    def __new__(cls) -> TaskManager:
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    instance = object.__new__(cls)
                    instance._lock = threading.Lock()
                    instance._tasks: dict[str, TaskRuntimeBridge] = {}
                    instance._runtime = TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock())
                    instance._projection = None
                    instance._owns_runtime = True
                    cls._instance = instance
        return cls._instance

    def bind_runtime(self, runtime: TaskRuntime, *, projection=None) -> None:
        """Bind the desktop translation workers to the application runtime.

        Binding is only legal before any task is registered, preventing live
        task identities from being split across two authorities.
        """
        if not isinstance(runtime, TaskRuntime):
            raise TypeError("runtime must be a TaskRuntime")
        previous: TaskRuntime | None = None
        with self._lock:
            if self._runtime is runtime:
                if projection is not None:
                    self._projection = projection
                return
            if self._tasks:
                raise RuntimeError("cannot rebind TaskManager while tasks exist")
            if self._owns_runtime:
                previous = self._runtime
            self._runtime = runtime
            self._projection = projection
            self._owns_runtime = False
        if previous is not None:
            previous.close()

    @property
    def runtime(self) -> TaskRuntime:
        """The bound application authority, shared with all other task entrypoints."""
        return self._runtime

    @property
    def task_projection(self) -> TaskProjectionPort:
        """Use the task center's projection when the application has bound one."""
        return self._projection if self._projection is not None else RuntimeTaskProjection(self._runtime)

    def register(self, *, metadata: dict) -> str:
        """Register a paused-capable worker, including its scope and input identity."""
        task_metadata = dict(metadata)
        owner = OwnerRef(
            owner_id=task_metadata["owner_id"],
            entrypoint=task_metadata.get("entrypoint", "gui"),
            project_id=task_metadata.get("project_id"),
            variant_id=task_metadata.get("variant_id"),
            session_id=task_metadata.get("session_id"),
        )
        spec_metadata = task_metadata | {BRIDGE_JOB_METADATA: "true"}
        specification = JobSpec(
            job_type=str(task_metadata.get("job_type", "workbench.translation")),
            input_ref=str(task_metadata.get("input_ref", "workbench:unspecified")),
            input_fingerprint=str(task_metadata.get("input_fingerprint", "workbench:unspecified")),
            display_name=str(task_metadata.get("display_name", "")),
            capabilities=JobCapabilities(
                supports_pause=True,
                supports_resume=True,
                supports_cancel=True,
            ),
            metadata=tuple(sorted((str(key), str(value)) for key, value in spec_metadata.items())),
        )
        ref = self._runtime.submit(specification, owner).ref
        task_id = ref.job_id
        handle = None
        try:
            handle = TaskRuntimeBridge(self._runtime, ref, owner, task_metadata)
            with self._lock:
                self._tasks[task_id] = handle
            handle.schedule()
        except Exception:
            with self._lock:
                self._tasks.pop(task_id, None)
            self._runtime.cancel(ref, owner)
            if handle is not None:
                handle.close()
            raise
        return task_id

    def control(self, task_id, action, *, expected_revision=None):
        """Dispatch a revision-checked control through the task center."""
        handle = self.get_handle(task_id)
        if handle is None:
            return False
        projection = self.task_projection
        snapshot = projection.get(handle.ref, handle.owner)
        if action == "cancel" and snapshot.state in {JobState.CANCELLING, JobState.CANCELLED}:
            return True
        if expected_revision is None and (
            (action == "resume" and snapshot.state is JobState.RUNNING)
            or (action == "pause" and snapshot.state is JobState.PAUSED)
        ):
            handle.refresh_controls()
            return True
        outcome = projection.control(handle.ref, handle.owner, action, expected_revision=expected_revision)
        if (
            outcome.accepted
            and action == "cancel"
            and projection.get(handle.ref, handle.owner).state is JobState.CANCELLED
        ):
            self.notify_finished(task_id, False, "任务已取消")
        return outcome.accepted

    def cancel(self, task_id: str) -> bool:
        return self.control(task_id, "cancel")

    def pause(self, task_id: str) -> bool:
        return self.control(task_id, "pause")

    def resume(self, task_id: str) -> bool:
        return self.control(task_id, "resume")

    def get_status(self, task_id: str) -> dict:
        """Read progress from the shared runtime and append the worker receipt."""
        with self._lock:
            handle = self._tasks.get(task_id)
            if handle is None:
                return {"error": "任务不存在", "task_id": task_id}
            try:
                snapshot = self._runtime.get(handle.ref, handle.owner)
            except TaskAccessError:
                return {"error": "任务不存在", "task_id": task_id}
            view = job_snapshot_to_view(snapshot)
            view["metadata"].update(handle.metadata)
            view["result"] = handle.result
            view["message"] = handle.message
            return view

    def update_progress(self, task_id: str, progress: dict) -> None:
        handle = self.get_handle(task_id)
        if handle is None:
            return
        try:
            self._runtime.update_progress(handle.ref, handle.owner, progress)
        except (TaskAccessError, TransitionError):
            logger.debug("Translation progress arrived after task shutdown: %s", task_id, exc_info=True)

    def list_active(self) -> list[str]:
        """列出所有活跃任务 ID（含 running 和 paused 状态）。"""
        with self._lock:
            task_ids = tuple(self._tasks)
        return [
            task_id
            for task_id in task_ids
            if self.get_status(task_id).get("status") in ("queued", "running", "paused", "cancelling")
        ]

    def list_all(self) -> list[str]:
        """列出所有任务 ID（含已完成的）。"""
        with self._lock:
            return list(self._tasks.keys())

    def set_status(self, task_id: str, status: str, *, result: dict | None = None) -> bool:
        """Publish a worker receipt before the runtime notifies terminal observers."""
        if status not in {"completed", "failed", "cancelled"}:
            return False
        with self._lock:
            handle = self._tasks.get(task_id)
            if handle is None:
                return False
            ref, owner = handle.ref, handle.owner
            # Runtime transitions notify observers synchronously. A poll from a terminal
            # observer must see the worker receipt, even before notify_finished returns.
            if not handle.notified and result is not None:
                handle.result = result
        try:
            current = self._runtime.get(ref, owner)
            if current.state.value == status:
                return True
            if current.is_terminal:
                return False
            if status == "completed":
                snapshot = self._runtime.complete(ref, owner)
            elif status == "failed":
                snapshot = self._runtime.fail(ref, owner)
            else:
                snapshot = self._runtime.cancel(ref, owner)
                if snapshot.state is JobState.CANCELLING:
                    snapshot = self._runtime.finish_cancelled(ref, owner)
        except (TaskAccessError, TransitionError):
            return False
        return True

    def get_handle(self, task_id: str) -> TaskRuntimeBridge | None:
        """Return the registered worker handle under the task lock."""
        with self._lock:
            return self._tasks.get(task_id)

    def start_thread(self, task_id: str, target: Callable[[], None]) -> threading.Thread:
        """Launch a registered worker after capturing its input."""
        handle = self.get_handle(task_id)
        if handle is None:
            raise ValueError(f"unknown task: {task_id}")

        def finished() -> None:
            if not handle.notified:
                snapshot = self.get_status(task_id)
                self.notify_finished(task_id, snapshot.get("status") == "completed", handle.message, handle.result)

        return handle.start(target, finished)

    def notify_finished(self, task_id: str, success: bool, message: str = "", data: dict | None = None) -> None:
        """Settle a worker once, preserving any earlier cancellation decision."""
        current_status = self.get_status(task_id).get("status")
        if current_status in {"completed", "failed", "cancelled"}:
            late_success = success and current_status != "completed"
            late_failure = not success and current_status == "completed"
            if late_success or late_failure:
                logger.warning(
                    "丢弃任务 %s 的迟到终态通知: current=%s requested_success=%s",
                    task_id,
                    current_status,
                    success,
                )
                return
        elif not self.set_status(task_id, "completed" if success else "failed", result=data):
            # Cancellation settles after the running worker unwinds. Keep its
            # publication receipt for start_thread.finished to deliver then.
            if current_status == "cancelling" and data is not None:
                with self._lock:
                    handle = self._tasks.get(task_id)
                    if handle is not None and not handle.notified:
                        handle.result = data
                        handle.message = message
            return
        with self._lock:
            handle = self._tasks.get(task_id)
            if handle is not None:
                if handle.notified:
                    return
                handle.result = data
                handle.message = message
                handle.notified = True

    def cleanup(self, task_id: str) -> None:
        """Detach one stopped worker without holding the registry lock during join."""
        with self._lock:
            handle = self._tasks.pop(task_id, None)
        if handle is not None:
            handle.close()
            handle.join(handle.ref.run_id, timeout=5)

    @classmethod
    def reset(cls) -> None:
        """Release worker resources and close only a privately owned runtime."""
        with cls._instance_lock:
            instance = cls._instance
            if instance is None:
                return
            for task_id in instance.list_all():
                instance.cancel(task_id)
            for task_id in instance.list_all():
                instance.cleanup(task_id)
            if instance._owns_runtime:
                instance._runtime.close()
            cls._instance = None
