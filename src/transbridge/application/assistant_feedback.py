# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Classify failures before crossing worker, model and presentation boundaries."""

from enum import StrEnum

from .assistant_agents.budget import LimitReached
from .assistant_agents.options import AgentOptionError


class Failure(StrEnum):
    NETWORK = "network"
    CREDENTIALS = "credentials"
    DENIED = "denied"
    MODEL = "model"
    LIMIT = "limit"
    TIME = "time"
    SAVE = "save"
    CONTEXT = "context"
    MATERIAL = "material"
    SELECTION = "selection"
    CHANGED = "changed"
    CANCELLED = "cancelled"
    WRITE_UNKNOWN = "write_unknown"
    UNVERIFIED = "unverified"
    UNKNOWN = "unknown"


WRITE_UNKNOWN = "尚未确认修改是否生效，请先查看操作记录。"
_CHECK = {
    Failure.NETWORK: "网络连接中断，检查未完成。",
    Failure.CREDENTIALS: "所选模型的密钥未通过验证，请在设置中检查。",
    Failure.DENIED: "当前没有执行这项操作的权限，请核对检查范围。",
    Failure.MODEL: "指定模型不可用于这项检查，请重新选择模型。",
    Failure.LIMIT: "已达到本次检查的用量上限，检查未完成。",
    Failure.TIME: "这项检查已超时，检查未完成。",
    Failure.SAVE: "操作记录未能保存，请核对后继续。",
    Failure.CONTEXT: "材料超出模型容量，请缩小检查范围后继续。",
    Failure.MATERIAL: "无法读取检查材料，请核对选区后重新检查。",
    Failure.SELECTION: "请先选择要检查的词条。",
    Failure.CHANGED: "检查范围或任务状态已改变，请重新核对。",
    Failure.CANCELLED: "检查已停止。",
    Failure.WRITE_UNKNOWN: WRITE_UNKNOWN,
    Failure.UNVERIFIED: "没有可核对的检查结果，请重新检查。",
}
_CODES = {
    "OUTCOME_UNKNOWN": Failure.WRITE_UNKNOWN,
    "REQUEST_SCOPE_MISMATCH": Failure.DENIED,
    "SESSION_CONTEXT_SCOPE_MISMATCH": Failure.DENIED,
    "CONTEXT_SCOPE_CHANGED": Failure.CHANGED,
    "CONTEXT_SOURCE_CHANGED": Failure.CHANGED,
    "TURN_LEASE_STALE": Failure.CHANGED,
    "REQUEST_REVISION_CONFLICT": Failure.CHANGED,
    "REQUEST_STATE_CHANGED": Failure.CHANGED,
    "ARTIFACT_UNAVAILABLE": Failure.MATERIAL,
    "SELECTION_REQUIRED": Failure.SELECTION,
    "MODEL_UNAVAILABLE": Failure.MODEL,
    "ADMISSION_PERSIST_FAILED": Failure.SAVE,
    "CONTEXT_PERSIST_FAILED": Failure.SAVE,
    "CONTEXT_WAIT_PERSIST_FAILED": Failure.SAVE,
    "AGENT_TIMEOUT": Failure.TIME,
    "CONTROL_CANCELLED": Failure.CANCELLED,
    "CONTEXT_BUDGET_EXCEEDED": Failure.CONTEXT,
    "CONTEXT_REQUIRED_TOO_LARGE": Failure.CONTEXT,
    "CONTEXT_SUMMARY_CAPACITY": Failure.CONTEXT,
    "COMPACTION_CALL_LIMIT": Failure.LIMIT,
    "context_length_exceeded": Failure.CONTEXT,
    "invalid_api_key": Failure.CREDENTIALS,
    "insufficient_quota": Failure.LIMIT,
}


def classify_failure(error: BaseException) -> Failure:
    """Use structured provider and application facts. Never parse an exception's prose."""
    for _ in range(6):
        code = getattr(error, "code", None)
        if isinstance(code, str) and code in _CODES:
            return _CODES[code]
        status = getattr(error, "status_code", None) or getattr(getattr(error, "response", None), "status_code", None)
        if status == 401:
            return Failure.CREDENTIALS
        if status == 403 or isinstance(error, PermissionError):
            return Failure.DENIED
        if isinstance(error, AgentOptionError):
            return Failure.MODEL
        if isinstance(error, LimitReached):
            return Failure.LIMIT
        if isinstance(error, (TimeoutError, ConnectionError)) or type(error).__name__ in {
            "APIConnectionError",
            "APITimeoutError",
        }:
            return Failure.NETWORK
        if error.__cause__ is None:
            break
        error = error.__cause__
    return Failure.UNKNOWN


def failure_text(reason: str, *, fallback: str = "检查未完成，请查看操作记录。") -> str:
    return _CHECK.get(reason, fallback) if isinstance(reason, str) else fallback


def context_failure_text(error: BaseException) -> str:
    return failure_text(classify_failure(error), fallback="无法准备本次对话，请核对检查范围后继续。")


def connection_failure_text(reason: str) -> str:
    if reason == Failure.NETWORK:
        return "网络连接中断，未能验证连接。请检查网络后重试。"
    if reason == Failure.DENIED:
        return "服务拒绝访问，请检查账户是否可使用所选模型。"
    if reason == Failure.CREDENTIALS:
        return _CHECK[reason]
    return "连接失败，请检查服务地址、模型和凭据。"


def outcome_unknown(request) -> bool:
    return any(
        row.status == "outcome_unknown"
        for collection in ("effects", "dispatches")
        for row in getattr(request, collection, ())
    )
