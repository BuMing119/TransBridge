# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Public local service availability, without exposing credentials to UI code."""

from dataclasses import dataclass
import logging
from urllib.parse import urlsplit

from transbridge.infra.llm_request_config import resolve_anthropic_endpoint, resolve_output_tokens

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ServiceAvailability:
    model_name: str
    ready: bool
    missing_fields: tuple[str, ...] = ()
    message: str = ""


def service_availability(config) -> ServiceAvailability:
    """Validate the same local requirements used before creating the model client."""
    model = str(getattr(config, "model", "") or "").strip()
    provider = getattr(config, "provider", "")
    missing, labels = [], []
    required = [("model", "模型名称"), ("api_key", "API Key")]
    if provider != "anthropic":
        required.insert(1, ("base_url", "服务地址"))
    for name, label in required:
        if not str(getattr(config, name, "") or "").strip():
            missing.append(name)
            labels.append(label)
    if provider == "anthropic":
        try:
            resolve_anthropic_endpoint(getattr(config, "base_url", None))
        except ValueError:
            return ServiceAvailability(
                model, False, (*missing, "base_url"), "请检查 Anthropic 服务地址，不能指向 OpenAI 或带有查询参数。"
            )
    elif "base_url" not in missing:
        try:
            endpoint = urlsplit(str(config.base_url))
            valid_address = endpoint.scheme in {"http", "https"} and bool(endpoint.hostname)
        except ValueError:
            valid_address = False
        if not valid_address:
            missing.append("base_url")
            labels.append("有效的 HTTP(S) 服务地址")
    try:
        resolve_output_tokens(provider, getattr(config, "max_output_tokens", 0))
    except ValueError:
        return ServiceAvailability(model, False, (*missing, "max_output_tokens"), "请在设置中检查输出上限。")
    message = "请在设置 → AI 服务中配置" + "、".join(labels) + "。" if missing else "AI 服务配置就绪。"
    return ServiceAvailability(model, not missing, tuple(missing), message)


def read_service_availability(store=None) -> ServiceAvailability:
    """Resolve credentials inside the service boundary; return only safe status fields."""
    try:
        from transbridge.config.llm import LLMConfig
        from transbridge.config.model_presets import ModelPresetStore

        source = store or ModelPresetStore()
        if store is not None or source.load().presets:
            catalog = source.catalog()
            selected = next((choice for choice in catalog.choices if choice.preset_id == catalog.default_id), None)
            if selected is None:
                return ServiceAvailability("", False, ("model",), "请选择可用的主模型，或在设置中检查预设。")
            return ServiceAvailability(selected.name, True, message="AI 服务配置就绪。")

        return service_availability(LLMConfig.load_from_file())
    except Exception as exc:
        logger.warning("读取智能助手服务配置失败 (%s)", type(exc).__name__)
        return ServiceAvailability("", False, ("configuration",), "无法读取 AI 服务配置，请打开设置检查后重试。")
