# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Send a bounded proposal for review on the user's own workbench."""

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

    def propose(self, target: Capture, changes: Iterable[TranslationEdit], *, operation_id: str) -> Operation:
        """Read a for_edit capture first. Keep operation_id to check the outcome on reconnect."""
        params = {"scope_id": target.scope_for(self._session), "changes": [change.to_dict() for change in changes]}
        return command(self._session, "translation.propose", params, operation_id)
