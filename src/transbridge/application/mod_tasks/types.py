# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Contracts shared by the desktop mod operations."""

from collections.abc import Callable
from dataclasses import KW_ONLY, dataclass


@dataclass(frozen=True, slots=True)
class Action:
    description: str
    properties: dict
    required: tuple[str, ...] = ()
    _: KW_ONLY
    write: bool = True
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()

    def schema(self) -> dict:
        return {
            "type": "object",
            "properties": self.properties,
            "required": list(self.required),
            "additionalProperties": False,
        }


@dataclass(frozen=True, slots=True)
class Result:
    data: dict
    private: object = None
    cleanup: Callable[[], None] | None = None


class TaskError(Exception):
    """An error safe to show in either desktop client."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
