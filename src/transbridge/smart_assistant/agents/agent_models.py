# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Allow only explicitly configured model services for optional investigation overrides."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import re
from threading import RLock

from transbridge.application.assistant_agents.options import AgentOptionError
from transbridge.application.security.redaction import SecretRedactor
from transbridge.config.llm import MAX_CONCURRENT, LLMConfig
from transbridge.infra.llm_client import create_llm_client
from transbridge.infra.llm_request_config import resolve_anthropic_endpoint

from ..context_budget import ContextBudget, budget_for_config
from ..service_readiness import service_availability
from .service_budget import ServiceBudget, ServiceCapacity, account_budget


def checked_identifier(value: str) -> str:
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[\w-][\w.-]{0,127}", value)
        or SecretRedactor.default().redact_text(value) != value
    ):
        raise AgentOptionError("调查服务仅允许本地标识，不能包含地址、路径或凭据。")
    return value


@dataclass(frozen=True)
class ModelSelection:
    config_revision: int
    model_name: str = field(repr=False)
    window: ContextBudget
    client_factory: Callable = field(repr=False)
    outbound: ServiceBudget
    require_current: Callable[[], None] = field(repr=False)
    display_name: str = ""


def _service_config(config: LLMConfig) -> LLMConfig:
    # Do not keep unrelated MCP, embedding or project settings on agent clients.
    snapshot = LLMConfig(
        provider=config.provider,
        api_key=config.api_key,
        base_url=config.base_url,
        model=config.model,
        max_concurrent=config.max_concurrent,
        max_output_tokens=config.max_output_tokens,
        assistant_context_window=config.assistant_context_window,
        assistant_prompt_cache=config.assistant_prompt_cache,
        llm_max_retries=0,
    )
    snapshot.config_revision = config.config_revision
    if snapshot.provider == "anthropic":
        snapshot.base_url = resolve_anthropic_endpoint(snapshot.base_url)
    if snapshot.provider not in {"anthropic", "openai_compatible"} or not service_availability(snapshot).ready:
        raise AgentOptionError("调查模型服务不可用，请检查服务商、模型名称、地址和凭据。")
    if (
        type(snapshot.config_revision) is not int
        or snapshot.config_revision < 0
        or type(snapshot.max_concurrent) is not int
        or not 1 <= snapshot.max_concurrent <= MAX_CONCURRENT
    ):
        raise AgentOptionError("调查模型服务的版本或并发设置无效。")
    return snapshot


class AgentModels:
    """Create one isolated model client per investigation, from a preset or injected config."""

    def __init__(
        self,
        services: Mapping[str, LLMConfig],
        *,
        client_factory=create_llm_client,
        default_service_id: str = "",
        shared_capacity: bool = False,
    ):
        self.default_service_id = checked_identifier(default_service_id) if default_service_id else ""
        self._shared_capacity = shared_capacity
        self._factory = client_factory
        self._lock = RLock()
        self._capacities = {}
        self._services = {}
        self.reload(services)

    def reload(self, services: Mapping[str, LLMConfig]):
        selected = {}
        issues = {}
        for service_id, source in services.items():
            checked_identifier(service_id)
            if not isinstance(source, LLMConfig):
                raise AgentOptionError("调查服务必须引用已配置的模型。")
            try:
                config = _service_config(source)
                selected[service_id] = (config, budget_for_config(config))
            except AgentOptionError as exc:
                issues[service_id] = str(exc)
            except ValueError:
                issues[service_id] = "调查模型的上下文、输出上限或地址配置无效。"

        with self._lock:
            for service_id, selection in selected.items():
                previous = self._services.get(service_id)
                if previous is not None and previous == selection:
                    selected[service_id] = previous
            self._services = selected if not self.default_service_id or self.default_service_id in selected else {}
            self._issues = issues

    def catalog(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._services))

    def resolve_preset(self, store, choice, *, outbound) -> ModelSelection:
        def read():
            try:
                config = store.resolve(
                    choice.preset_id, choice.revision, for_subtasks=True, account_id=choice.account_id
                )
                return _service_config(config)
            except (OSError, ValueError, RuntimeError) as exc:
                raise AgentOptionError("指定模型无法用于这项检查，请重新选择可用模型。") from exc

        config = read()
        try:
            window = budget_for_config(config)
        except ValueError as exc:
            raise AgentOptionError("所选模型的上下文或输出上限无效。") from exc

        def require_current():
            if read() != config:
                raise AgentOptionError("所选模型的服务或账户已变更，请重新选择。")

        def factory():
            require_current()
            return self._factory(config.copy_for_execution())

        return ModelSelection(
            config.config_revision,
            config.model,
            window,
            factory,
            account_budget(outbound, choice.account_id, config.max_concurrent, require_current),
            require_current,
            choice.name,
        )

    def resolve(self, service_id: str, *, outbound) -> ModelSelection:
        with self._lock:
            selected = self._services.get(service_id)
            if selected is None:
                raise AgentOptionError(self._issues.get(service_id, "指定的调查模型服务未配置或已禁用。"))
            capacity = self._capacities.setdefault("" if self._shared_capacity else service_id, ServiceCapacity())

        def require_current():
            with self._lock:
                if self._services.get(service_id) is not selected:
                    raise AgentOptionError("模型服务配置已变更，请确认后重新调查。")

        def factory():
            require_current()
            return self._factory(config.copy_for_execution())

        config, window = selected
        return ModelSelection(
            config.config_revision,
            config.model,
            window,
            factory,
            ServiceBudget(outbound, capacity, config.max_concurrent, require_current),
            require_current,
        )
