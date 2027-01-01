# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Permission-scoped reference data. Dialogue context is never an edit capture."""

from dataclasses import dataclass

from .session import Session
from .values import Record


@dataclass(frozen=True, slots=True)
class Terminology:
    _session: Session

    def lookup(self, term: str) -> Record:
        return self._session.call("terminology.lookup", {"term": term})


@dataclass(frozen=True, slots=True)
class Dialogue:
    _session: Session

    def context(self, ref: str) -> Record:
        return self._session.call("dialogue.context", {"ref": ref})
