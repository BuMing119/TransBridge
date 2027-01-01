# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply a bounded edit to previously read workbench entries."""

from collections.abc import Iterable
from dataclasses import dataclass

from .context import Capture
from .operations import Operation, command
from .session import Session


@dataclass(frozen=True, slots=True)
class TranslationEdit:
    ref: str
    translation: str | None = None
    stage: int | None = None
    reason: str | None = None

    def to_dict(self) -> dict:
        values = {"ref": self.ref, "translation": self.translation, "stage": self.stage, "reason": self.reason}
        return {key: value for key, value in values.items() if value is not None}


@dataclass(frozen=True, slots=True)
class Translation:
    _session: Session

    def apply(self, target: Capture, changes: Iterable[TranslationEdit], *, operation_id: str) -> Operation:
        """Apply changes immediately. Read a for_edit capture first and keep operation_id for status checks."""
        params = {"scope_id": target.scope_for(self._session), "changes": [change.to_dict() for change in changes]}
        return command(self._session, "translation.apply", params, operation_id)
