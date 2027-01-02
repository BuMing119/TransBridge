# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Wait on the task worker for a safe point to start a single navigation."""

from time import monotonic

from transbridge.application.mod_tasks.types import TaskError
from transbridge.sdk.protocol import WorkbenchError

_ADMISSION_TIMEOUT = 10.0


def navigation_idle(host):
    if getattr(host, "close_pending", False):
        raise TaskError("BINDING_EXPIRED", "窗口正在关闭，未执行操作。")
    workers = ("foreground_worker", "project_open_worker", "save_worker")
    return all(getattr(host, name, None) is None for name in workers)


def admit_on_window(dispatch, check, stopped, attempt):
    """Only None means still waiting. Never retry a callback that raised after admission."""
    deadline = monotonic() + _ADMISSION_TIMEOUT

    def time_left():
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TaskError("BUSY", "等待工作台空闲超时，未执行操作。")
        return remaining

    def enter():
        time_left()
        try:
            return attempt()
        except WorkbenchError as error:
            raise TaskError(error.code, error.message) from error

    while True:
        try:
            result = dispatch.call(enter, check)
        except WorkbenchError as error:
            if error.code != "BUSY" or not error.retryable:
                raise TaskError(error.code, error.message) from error
        else:
            if result is not None:
                return result
        if stopped.wait(min(time_left(), 0.05)):
            raise TaskError("CANCELLED", "等待期间操作已取消。")
