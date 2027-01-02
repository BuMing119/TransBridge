# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorization for changing the destination of the workbench's shared API credential."""

from ipaddress import ip_address
import os
import re
from urllib.parse import unquote, urlsplit

import httpx

from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.security import SecretRedactor
from transbridge.config.llm import LLMConfig
from transbridge.config.repository import validate_llm_endpoint_update
from transbridge.infra.llm_request_config import ANTHROPIC_DEFAULT_ENDPOINT, resolve_anthropic_endpoint

APPROVAL_PROPERTIES = {
    "confirmed": {
        "type": "boolean",
        "description": "Set true only after the user approves the exact provider, address and model.",
    },
    "config_revision": {"type": "integer", "minimum": 0, "description": "Revision from translation.config."},
    "reuse_api_key": {
        "type": "boolean",
        "description": "Requires approval to reuse credentials at this destination, including ANTHROPIC_AUTH_TOKEN "
        "for Anthropic even if no TransBridge API key is configured.",
    },
}


def _service_redactor(key: str, *, redact_paths: bool = False) -> SecretRedactor:
    secrets = (key, os.environ.get("ANTHROPIC_AUTH_TOKEN", ""))
    return SecretRedactor(redact_paths=redact_paths, known_secrets=[value for value in secrets if len(value) >= 6])


def service_host(address: str, *, key: str = "") -> str | None:
    """Expose just a hostname, including for legacy URLs with userinfo or query secrets."""
    try:
        endpoint = urlsplit(address)
        host = endpoint.hostname
    except ValueError:
        return None
    if endpoint.scheme not in {"https", "http"} or not host or any(c.isspace() or c in "%\\" for c in host):
        return None
    return host if _service_redactor(key).redact_text(host) == host else None


def describe_api(config: LLMConfig) -> dict:
    redactor = _service_redactor(config.api_key)
    return {
        "provider": redactor.redact_text(config.provider),
        "model": redactor.redact_text(config.model),
        "base_url_host": service_host(config.base_url, key=config.api_key),
        "api_key_configured": config.api_key_configured,
    }


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _checked_address(provider: str, address: str, key: str) -> str:
    try:
        # An empty Anthropic URL must not silently follow a future environment override.
        value = address.strip()
        if provider == "anthropic":
            value = value or ANTHROPIC_DEFAULT_ENDPOINT
            resolve_anthropic_endpoint(value)
        endpoint = urlsplit(value)
        if (
            endpoint.scheme not in {"https", "http"}
            or not endpoint.hostname
            or endpoint.port == 0
            or endpoint.username is not None
            or any(char.isspace() or char in "?#\\" for char in value)
            or SecretRedactor.default().redact_text(value) != value
        ):
            raise ValueError
        value = endpoint._replace(netloc=endpoint.netloc.lower()).geturl().rstrip("/")
        parsed = httpx.URL(value)
        decoded = unquote(value)
        if not parsed.host or parsed.userinfo or not decoded.isprintable() or "%" in parsed.host:
            raise ValueError
        if _service_redactor(key).redact_text(decoded) != decoded:
            raise ValueError
    except (ValueError, httpx.InvalidURL):
        raise TaskError("INVALID_ARGUMENT", "API 服务地址无效或含有账户、密钥、查询参数或片段。") from None
    if parsed.scheme != "https" and not _is_loopback(parsed.host):
        raise TaskError("INVALID_ARGUMENT", "远程 API 服务地址必须使用 HTTPS，只有本机回环地址允许 HTTP。")
    return value


def prepare_api(config: LLMConfig, updates: dict, *, params: dict) -> None:
    """Check approval against the settings revision used by the final compare-and-save."""
    if "config_revision" in params and (
        type(params["config_revision"]) is not int or params["config_revision"] != config.config_revision
    ):
        raise TaskError("config_revision_conflict", "配置版本已变化，未保存本次修改。")
    if "model" in updates:
        model = updates["model"]
        if (
            not model.isprintable()
            or (config.api_key and config.api_key == model)
            or _service_redactor(config.api_key, redact_paths=True).redact_text(model) != model
            or re.search(r"://|\\|(?:^|\s)/\S", model)
        ):
            raise TaskError("INVALID_ARGUMENT", "模型名不能包含控制字符、地址、路径或凭据。")
    if not {"provider", "base_url"}.intersection(updates):
        if "model" in updates:
            updates.update(provider=config.provider, base_url=config.base_url)
        return
    validate_llm_endpoint_update(updates)
    if params.get("confirmed") is not True:
        raise TaskError("CONFIRMATION_REQUIRED", "更改服务需要用户明确确认供应商、完整服务地址及模型。")
    provider = updates["provider"]
    address = updates["base_url"] = _checked_address(provider, updates["base_url"], config.api_key)
    if (provider, address) == (config.provider, config.base_url):
        return
    configured = config.api_key_configured
    if configured is None:
        raise TaskError("CREDENTIAL_UNAVAILABLE", "无法确认系统凭据存储中是否有 API 密钥，未更改服务。")
    # Anthropic independently adds a Bearer token even when TransBridge supplies its own API key.
    bearer = provider == "anthropic" and bool(os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    if (configured or bearer) and ("config_revision" not in params or params.get("reuse_api_key") is not True):
        credentials = "已有服务凭据（含 Anthropic 环境凭据）" if bearer else "已有 API 密钥"
        raise TaskError(
            "CONFIRMATION_REQUIRED",
            f"向新服务发送{credentials}需要用户明确确认，"
            "同时提供 translation.config 中的 config_revision 和 reuse_api_key=true。",
        )
