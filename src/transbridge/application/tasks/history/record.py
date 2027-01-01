# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from ..activity import TaskArtifactRef, TaskOwnerScope, has_partial_outcome
from ..events import JobEvent, JobEventType
from ..models import TERMINAL_STATES, JobState, OwnerRef

TASKS_MANAGE_PERMISSION = "tasks:manage"

TASK_HISTORY_SCHEMA_VERSION = 1


class TaskHistoryError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class TaskHistoryRecord:
    """Safe terminal summary; workload inputs, prompts, secrets and paths are absent."""

    run_id: str
    job_id: str
    owner: TaskOwnerScope
    job_type: str
    display_name: str
    state: JobState
    terminal_revision: int
    terminal_sequence: int
    created_at: datetime
    finished_at: datetime
    diagnostic_code: str | None = None
    artifact_refs: tuple[TaskArtifactRef, ...] = ()
    schema_version: int = TASK_HISTORY_SCHEMA_VERSION
    partial: bool = False

    def __post_init__(self) -> None:
        for name, value in (
            ("run_id", self.run_id),
            ("job_id", self.job_id),
            ("job_type", self.job_type),
            ("display_name", self.display_name),
        ):
            if not value.strip():
                raise ValueError(f"{name} must not be empty")
        if self.state not in TERMINAL_STATES:
            raise ValueError("task history accepts terminal states only")
        if type(self.partial) is not bool or self.partial and self.state is not JobState.COMPLETED:
            raise ValueError("only a completed task can report a partial outcome")
        if self.terminal_revision < 0 or self.terminal_sequence < 0:
            raise ValueError("terminal revision and sequence must not be negative")
        if self.finished_at < self.created_at:
            raise ValueError("finished_at must not precede created_at")
        if self.schema_version != TASK_HISTORY_SCHEMA_VERSION:
            raise ValueError("TaskHistoryRecord can only create the current schema")

    @classmethod
    def from_terminal_event(
        cls,
        event: JobEvent,
        *,
        artifact_refs: tuple[TaskArtifactRef, ...] = (),
    ) -> TaskHistoryRecord:
        snapshot = event.snapshot
        if event.event_type is not JobEventType.FINISHED or not snapshot.is_terminal:
            raise ValueError("history records require a terminal FINISHED event")
        return cls(
            run_id=snapshot.ref.run_id or snapshot.ref.job_id,
            job_id=snapshot.ref.job_id,
            owner=TaskOwnerScope.from_owner(snapshot.owner),
            job_type=snapshot.specification.job_type,
            display_name=snapshot.specification.display_name.strip() or snapshot.specification.job_type,
            state=snapshot.state,
            partial=has_partial_outcome(snapshot.state, snapshot.progress),
            terminal_revision=snapshot.revision,
            terminal_sequence=snapshot.sequence,
            created_at=snapshot.created_at,
            finished_at=event.occurred_at,
            diagnostic_code=event.code,
            artifact_refs=artifact_refs,
        )

    def visible_to(self, actor: OwnerRef) -> bool:
        if TASKS_MANAGE_PERMISSION in actor.permissions:
            return True
        return self.owner == TaskOwnerScope.from_owner(actor)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "job_id": self.job_id,
            "owner": asdict(self.owner),
            "job_type": self.job_type,
            "display_name": self.display_name,
            "state": self.state.value,
            **({"partial": True} if self.partial else {}),
            "terminal_revision": self.terminal_revision,
            "terminal_sequence": self.terminal_sequence,
            "created_at": self.created_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "diagnostic_code": self.diagnostic_code,
            "artifact_refs": [asdict(reference) for reference in self.artifact_refs],
        }

    @classmethod
    def from_dict(cls, value: Any) -> TaskHistoryRecord:
        if not isinstance(value, dict):
            raise TaskHistoryError("history_invalid_record", "history record must be an object")
        try:
            version = int(value.get("schema_version", 0))
            if version != TASK_HISTORY_SCHEMA_VERSION:
                raise TaskHistoryError(
                    "history_schema_unsupported",
                    f"unsupported history schema version {version}",
                )
            owner_value = value["owner"]
            if not isinstance(owner_value, dict):
                raise TypeError("owner must be an object")
            artifacts_value = value.get("artifact_refs", [])
            if not isinstance(artifacts_value, list):
                raise TypeError("artifact_refs must be an array")
            return cls(
                run_id=str(value["run_id"]),
                job_id=str(value["job_id"]),
                owner=TaskOwnerScope(
                    owner_id=str(owner_value["owner_id"]),
                    entrypoint=str(owner_value["entrypoint"]),
                    project_id=_optional_string(owner_value.get("project_id")),
                    variant_id=_optional_string(owner_value.get("variant_id")),
                    session_id=_optional_string(owner_value.get("session_id")),
                ),
                job_type=str(value["job_type"]),
                display_name=str(value["display_name"]),
                state=JobState(str(value["state"])),
                partial=value.get("partial", False),
                terminal_revision=int(value["terminal_revision"]),
                terminal_sequence=int(value["terminal_sequence"]),
                created_at=datetime.fromisoformat(str(value["created_at"])),
                finished_at=datetime.fromisoformat(str(value["finished_at"])),
                diagnostic_code=_optional_string(value.get("diagnostic_code")),
                artifact_refs=tuple(
                    TaskArtifactRef(
                        artifact_id=str(item["artifact_id"]),
                        kind=str(item["kind"]),
                        label=str(item.get("label", "")),
                    )
                    for item in artifacts_value
                    if isinstance(item, dict)
                ),
                schema_version=version,
            )
        except TaskHistoryError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise TaskHistoryError("history_invalid_record", str(exc)) from exc


def _optional_string(value: object) -> str | None:
    return None if value is None else str(value)
