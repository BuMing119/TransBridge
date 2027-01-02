# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Report remote failures to the SDK without server payloads or client credentials."""

UNBOUND = "本地工程尚未绑定 ParaTranz 项目，也未指定 project_id。"

_REASONS = {
    "REMOTE_AUTHENTICATION": "ParaTranz 身份验证失败。",
    "REMOTE_AUTHORIZATION": "当前账号没有执行此操作的 ParaTranz 权限。",
    "REMOTE_NOT_FOUND": "ParaTranz 未找到指定资源。",
    "REMOTE_CONFLICT": "ParaTranz 数据发生冲突。",
    "REMOTE_RATE_LIMITED": "ParaTranz 请求受到限流。",
    "REMOTE_TIMEOUT": "ParaTranz 请求超时。",
    "REMOTE_UNAVAILABLE": "ParaTranz 暂时不可用。",
    "REMOTE_TRANSPORT": "ParaTranz 网络连接异常。",
    "REMOTE_INVALID_RESPONSE": "ParaTranz 响应无效。",
    "REMOTE_CANCELLED": "ParaTranz 请求已取消。",
    "REMOTE_INVALID_REQUEST": "ParaTranz 请求参数无效。",
    "REMOTE_METHOD_NOT_ALLOWED": "ParaTranz 不支持该请求方式。",
    "REMOTE_LOCKED": "ParaTranz 资源已锁定。",
    "REMOTE_FAILED_DEPENDENCY": "ParaTranz 依赖的操作失败。",
}


def remote_reason(code):
    return _REASONS.get(code, "ParaTranz 请求失败。")
