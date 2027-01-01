# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Player-facing ParaTranz feedback derived only from structured service facts."""

from math import ceil, isfinite

from transbridge.application.ports.paratranz import (
    ExportJobFailed,
    ExternalServiceCategory as Category,
    ExternalServiceError,
)
from transbridge.application.tasks.controls import TaskCancelled

_REASONS = {
    Category.AUTHENTICATION: "ParaTranz 登录已失效，请重新登录。",
    Category.AUTHORIZATION: "当前账号没有操作权限，请联系项目管理员。",
    Category.NOT_FOUND: "找不到所选内容，请核对项目和选择。",
    Category.CONFLICT: "远端内容有冲突，请先查看最新内容。",
    Category.RATE_LIMITED: "请求过于频繁，请稍后再操作。",
    Category.TIMEOUT: "等待 ParaTranz 响应超时。",
    Category.UNAVAILABLE: "ParaTranz 暂时无法提供服务。",
    Category.TRANSPORT: "与 ParaTranz 的连接中断，请检查网络。",
    Category.INVALID_RESPONSE: "未能读取 ParaTranz 返回的结果。",
    Category.CANCELLED: "操作已取消。",
    Category.INVALID_REQUEST: "ParaTranz 未接受此请求，请检查填写的内容。",
    Category.METHOD_NOT_ALLOWED: "ParaTranz 不支持此操作。",
    Category.LOCKED: "所选内容已锁定，请联系项目管理员。",
    Category.FAILED_DEPENDENCY: "此操作所需的其他步骤未完成。",
}


def rejected(error: Exception) -> bool:
    """Only explicit refusal is proof of non-delivery. A timeout is ambiguous."""
    return isinstance(error, ExternalServiceError) and error.status in {
        400,
        401,
        403,
        404,
        405,
        409,
        410,
        412,
        413,
        415,
        422,
        423,
        424,
        429,
    }


def service_feedback(error: Exception, *, forbidden_hint: str = "", write_target: str = "") -> str:
    if isinstance(error, ExportJobFailed):
        return "ParaTranz 未能生成导出包。"
    if isinstance(error, ExternalServiceError):
        category = Category.TIMEOUT if error.status == 408 else error.category
        message = _REASONS.get(category, "未能取得操作结果。")
        if category == Category.AUTHORIZATION and forbidden_hint:
            message = forbidden_hint
        wait = error.retry_after
        if category == Category.RATE_LIMITED and wait and isfinite(wait) and 0 < wait <= 86400:
            message = f"请求过于频繁，请等待 {ceil(wait)} 秒再操作。"
    elif isinstance(error, TaskCancelled):
        message = _REASONS[Category.CANCELLED]
    elif isinstance(error, TimeoutError):
        message = _REASONS[Category.TIMEOUT]
    elif isinstance(error, ConnectionError):
        message = _REASONS[Category.TRANSPORT]
    elif isinstance(error, OSError):
        message = "无法读写本地文件，请检查位置和访问权限。"
    else:
        message = "未能取得操作结果。"
    if write_target and not rejected(error):
        return f"{message}还不能确认{write_target}，请先核对远端内容。"
    return message
