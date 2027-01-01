# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Decide how an admitted operation must be reviewed, independently of its UI."""

from enum import Enum, auto

from .models import RequestError
from .undo_capabilities import FILE_IMPORT_TOOLS

_REVIEWED_WRITES = frozenset({
    "edit_translation",
    "set_stage",
    "apply_dictionary",
    "save_dictionary",
    "pack_archive",
    "extract_archive",
})


class OperationConfirmation(Enum):
    DIRECT = auto()
    OPTIONAL = auto()
    REQUIRED = auto()
    ADMIN = auto()

    def needs_card(self, *, automatic: bool, plan: bool) -> bool:
        # The execution engine requests a decision just before an administrative step.
        if self is self.ADMIN:
            return not plan
        return self is self.REQUIRED or (self is self.OPTIONAL and not automatic)


def operation_confirmation(name, args, spec, *, confirm_writes=False) -> OperationConfirmation:
    if (
        spec is None
        or not getattr(spec, "available", True)
        or getattr(spec, "deprecated", False)
        or spec.permission not in {"read", "write", "admin"}
    ):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "此操作不可用，请重新选择。")
    if spec.permission == "admin":
        return OperationConfirmation.ADMIN
    if name == "stop_task":
        if args.get("all_tasks", False):
            return OperationConfirmation.REQUIRED
        if args.get("action", "stop") == "stop":
            return OperationConfirmation.DIRECT
    if (
        getattr(spec, "require_confirmation", False)
        or any(key in args for key in getattr(spec, "input_paths", ()))
        or name in _REVIEWED_WRITES
        or (name in FILE_IMPORT_TOOLS and args.get("action") == "append")
    ):
        return OperationConfirmation.REQUIRED
    if spec.permission == "read":
        return OperationConfirmation.DIRECT
    return OperationConfirmation.REQUIRED if confirm_writes else OperationConfirmation.OPTIONAL
