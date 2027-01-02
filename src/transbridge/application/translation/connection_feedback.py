# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Safe failure messages shared by translation service connection tests."""

from enum import StrEnum


class Failure(StrEnum):
    NETWORK = "network"
    CREDENTIALS = "credentials"
    DENIED = "denied"
    UNKNOWN = "unknown"


def classify_failure(error: BaseException) -> Failure:
    """Inspect structured provider errors without exposing exception text or secrets."""
    for _ in range(6):
        status = getattr(error, "status_code", None) or getattr(getattr(error, "response", None), "status_code", None)
        if status == 401 or getattr(error, "code", None) == "invalid_api_key":
            return Failure.CREDENTIALS
        if status == 403 or isinstance(error, PermissionError):
            return Failure.DENIED
        if isinstance(error, (TimeoutError, ConnectionError)) or type(error).__name__ in {
            "APIConnectionError",
            "APITimeoutError",
        }:
            return Failure.NETWORK
        if error.__cause__ is None:
            break
        error = error.__cause__
    return Failure.UNKNOWN


def connection_failure_text(reason: str) -> str:
    if reason == Failure.NETWORK:
        return "网络连接中断，未能验证连接。请检查网络后重试。"
    if reason == Failure.DENIED:
        return "服务拒绝访问，请检查账户是否可使用所选模型。"
    if reason == Failure.CREDENTIALS:
        return "所选模型的密钥未通过验证，请在设置中检查。"
    return "连接失败，请检查服务地址、模型和凭据。"
