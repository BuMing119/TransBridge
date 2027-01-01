# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Standard-library-only client for a running TransBridge translation workbench."""

from .client import Client, open_client
from .context import Capture
from .operations import Operation
from .protocol import WorkbenchError
from .session import new_operation_id
from .tasks import Task
from .translation import TranslationEdit
from .values import Record

__all__ = [
    "Capture",
    "Client",
    "Operation",
    "Record",
    "Task",
    "TranslationEdit",
    "WorkbenchError",
    "connect",
    "new_operation_id",
]

# Set only for the lifetime of a script run by python -I -m transbridge.sdk.
_launch_id: str | None = None


def connect(launch_id: str | None = None) -> Client:
    """Connect to the named launch or the one explicitly supplied by the script launcher."""
    identifier = _launch_id if launch_id is None else launch_id
    if not identifier:
        raise WorkbenchError("MISSING_LAUNCH", "请使用本次工作台提供的 --launch 命令或显式指定 launch_id。")
    return open_client(identifier)
