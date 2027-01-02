# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Classify provider failures consistently for installer and plugin translation."""

import httpx


def provider_failure(exc: Exception) -> tuple[str, bool] | None:
    from transbridge.infra.codex_app_server import CodexError
    from transbridge.infra.llm_structured_outputs import LlmStructuredOutputError

    if isinstance(exc, CodexError):
        return "Codex 翻译请求失败，请检查 ChatGPT 登录、模型和可用额度后重试。", True
    if isinstance(exc, LlmStructuredOutputError):
        return f"翻译结果无法验证（{type(exc).__name__}）", False
    if not isinstance(exc, (TimeoutError, ConnectionError, httpx.HTTPError)) and (
        type(exc).__module__.split(".")[0] not in {"openai", "anthropic"}
    ):
        return None
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    outage = isinstance(exc, (ConnectionError, httpx.ConnectError)) or status in {401, 403, 429, 503}
    return f"翻译服务请求失败（{type(exc).__name__}）", outage
