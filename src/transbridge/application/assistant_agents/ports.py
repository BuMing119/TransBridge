# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The reader can only serve and attest material for its own investigation."""

from collections.abc import Iterable
from typing import Protocol

from .models import AgentRun


class RunPermission(Protocol):
    def __call__(self, run: AgentRun) -> frozenset[str]:
        """Return currently granted tools or raise PermissionError."""


class InvestigationReader(Protocol):
    def execute(self, name: str, arguments: dict) -> dict: ...
    def confirm_delivery(self, attempt_id: str, messages: Iterable[dict]) -> None: ...
    def evidence(self, evidence_ids: Iterable[str]) -> list[dict]: ...
    def coverage(self) -> dict: ...
