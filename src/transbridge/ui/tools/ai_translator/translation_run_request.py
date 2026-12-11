# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable request admitted for a translation run."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from transbridge.application.contracts import JobRef
from transbridge.application.translation.ai_request_budget import AiRequestBudget

from .run_spec import AiRunSpec, FrozenExecutionConfig

RunMode = Literal["translate", "mixed", "polish", "batch"]


@dataclass(frozen=True, slots=True)
class TranslationRunRequest[EntryT]:
    spec: AiRunSpec
    config_snapshot: FrozenExecutionConfig
    entries: tuple[EntryT, ...]
    request_budget: AiRequestBudget
    terminology_binding: object
    runtime_ref: JobRef | None = None
    reuse_proofread: bool = False
    recovery_task_id: str | None = None
    recovery_record: dict | None = None
    recovery_directory: Path | None = None

    @property
    def mode(self) -> RunMode:
        return self.spec.mode  # type: ignore[return-value]

    @property
    def owner_id(self) -> str:
        return self.spec.owner.owner_id

    @property
    def run_id(self) -> str:
        return self.spec.run_id

    @property
    def generation(self) -> int:
        return self.spec.generation

    @property
    def config(self) -> object:
        """Return a private copy; preference edits cannot mutate this run."""

        return self.config_snapshot.copy()
