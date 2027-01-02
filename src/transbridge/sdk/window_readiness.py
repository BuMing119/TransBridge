# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Window readiness on the discovery channel."""

from enum import StrEnum


class WindowIssue(StrEnum):
    # Older clients require an exact field set and display the error string verbatim.
    PROJECT_LOADING = "工程正在加载。"
    VIEW_PENDING = "筛选和选区尚未就绪。"
    PROJECT_FAILED = "工程加载失败。"
    UNAVAILABLE = "当前工程或来源不可用。"
    UNPAGED = "此来源尚未启用分页。"


# A running S25 desktop can outlive an SDK update. Retire this translation when
# that discovery protocol is no longer supported.
_LEGACY = {
    "工程正在加载，请等待工作台恢复后再连接。": WindowIssue.PROJECT_LOADING.value,
    "请等待工作台筛选和选区准备完成后再连接。": WindowIssue.VIEW_PENDING.value,
    "当前工程未能加载，请重新打开工程后再连接。": WindowIssue.PROJECT_FAILED.value,
    "请先打开本地翻译工程并核对当前来源。": WindowIssue.UNAVAILABLE.value,
    "此来源尚未启用分页，请先保存并重新打开工程。": WindowIssue.UNPAGED.value,
}


def normalize_window_error(message: str) -> str:
    return _LEGACY.get(message, message)
