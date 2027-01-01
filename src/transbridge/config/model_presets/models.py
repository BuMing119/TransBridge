# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Local model settings and the narrow projection used by assistant selectors."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import json
import re
from urllib.parse import urlsplit

from transbridge.application.security import SecretRedactor
from transbridge.config.llm import DEFAULT_MAX_CONCURRENT, MAX_CONCURRENT, LLMConfig
from transbridge.config.paratranz_credentials import CredentialRef
from transbridge.infra.llm_request_config import ANTHROPIC_DEFAULT_ENDPOINT, resolve_anthropic_endpoint


class ModelPresetError(ValueError):
    """Only actionable, non-sensitive messages may cross the settings boundary."""

    code = "MODEL_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class ModelChoice:
    preset_id: str
    revision: int
    name: str
    purpose: str
    account_id: str
    allow_subtasks: bool


@dataclass(frozen=True, slots=True)
class ModelCatalog:
    default_id: str
    choices: tuple[ModelChoice, ...]
    explicit: bool


def _fingerprint(*values: object) -> str:
    # Bindings survive restarts and must detect out-of-band key changes. Neither keys nor
    # private endpoints can be stored in a conversation for direct comparison.
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def effective_revision(config: LLMConfig, account_id: str, generation: int) -> int:
    identity = _fingerprint(
        account_id,
        generation,
        config.api_key,
        config.model,
        config.max_concurrent,
        config.max_output_tokens,
        config.assistant_context_window,
        config.assistant_prompt_cache,
        config.assistant_auto_compaction,
        config.llm_max_retries,
        config.temperature,
    )
    return int(identity[:16], 16) >> 1


def single_account_id(config: LLMConfig) -> str:
    # The original single-model settings have no separate account identifier.
    return _fingerprint(config.provider, config.base_url, config.credential_ref.target_name, config.api_key)[:32]


def validate_public_text(text: str, *, key: str = "") -> None:
    redactor = SecretRedactor(redact_paths=True, known_secrets=[key] if len(key) >= 6 else ())
    if redactor.redact_text(text) != text or re.search(r"://|\\|(?:^|\s)/\S", text) or (key and key == text):
        raise ModelPresetError("公开名称和用途不能包含地址、路径或密钥。")


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelPreset:
    name: str
    model: str
    base_url: str = field(repr=False)
    account: str = field(repr=False)
    provider: str = "openai_compatible"
    purpose: str = ""
    enabled: bool = True
    allow_subtasks: bool = False
    max_concurrent: int = DEFAULT_MAX_CONCURRENT
    assistant_context_window: int = 0
    max_output_tokens: int = 0
    preset_id: str = ""
    credential_id: str = field(default="", repr=False)
    generation: int = 0

    @property
    def account_id(self) -> str:
        return _fingerprint(self.provider, self.base_url, self.account)[:32]

    @property
    def credential_ref(self) -> CredentialRef:
        # A manually modified address or account cannot resolve another service's key.
        return CredentialRef("TransBridge.Assistant", f"{self.account_id}.{self.credential_id}")

    def checked(self) -> ModelPreset:
        if self.provider not in ("openai_compatible", "anthropic"):
            raise ModelPresetError("请选择受支持的服务商。")
        for value in (self.name, self.model, self.base_url, self.account, self.purpose):
            if not isinstance(value, str) or any(ord(char) < 32 for char in value):
                raise ModelPresetError("请检查预设文字，不能包含换行或控制字符。")
        if not self.name.strip() or not self.model.strip() or not self.account.strip():
            raise ModelPresetError("请填写预设名称、模型和服务账户。")
        if len(self.name) > 80 or len(self.purpose) > 400:
            raise ModelPresetError("预设名称最多 80 字，用途最多 400 字。")
        validate_public_text(self.name)
        validate_public_text(self.purpose)
        if type(self.enabled) is not bool or type(self.allow_subtasks) is not bool:
            raise ModelPresetError("请检查预设的启用状态和子任务许可。")
        for value, lower, upper in (
            (self.max_concurrent, 1, MAX_CONCURRENT),
            (self.max_output_tokens, 0, 1_000_000),
            (self.assistant_context_window, 0, 4_000_000),
        ):
            if type(value) is not int or not lower <= value <= upper:
                raise ModelPresetError("请检查预设的并发、窗口和输出上限。")
        return replace(
            self,
            name=self.name.strip(),
            model=self.model.strip(),
            purpose=self.purpose.strip(),
            account=self.account.strip(),
            base_url=checked_endpoint(self.provider, self.base_url),
        )


def checked_endpoint(provider: str, address: str) -> str:
    value = address.strip()
    if provider == "anthropic":
        # Never let an environment change redirect an explicitly configured credential.
        value = value or ANTHROPIC_DEFAULT_ENDPOINT
    try:
        endpoint = urlsplit(value)
        if provider == "anthropic":
            resolve_anthropic_endpoint(value)
        if (
            endpoint.scheme not in {"https", "http"}
            or not endpoint.hostname
            or endpoint.port == 0
            or endpoint.username is not None
            or any(char.isspace() or char in "?#\\" for char in value)
            or SecretRedactor.default().redact_text(value) != value
        ):
            raise ValueError
    except ValueError as exc:
        raise ModelPresetError("请填写有效的 HTTP(S) 服务地址，不含账户、密钥或查询参数。") from exc
    return endpoint._replace(netloc=endpoint.netloc.lower()).geturl().rstrip("/")


@dataclass(frozen=True, slots=True)
class PresetDirectory:
    revision: int
    presets: tuple[ModelPreset, ...] = ()
    default_id: str = ""

    def get(self, preset_id: str) -> ModelPreset:
        for item in self.presets:
            if item.preset_id == preset_id:
                return item
        raise ModelPresetError("所选模型预设已删除，请重新选择。")

    def find_account(self, provider: str, base_url: str, account: str) -> ModelPreset | None:
        """The settings form may be in the middle of typing an address."""
        try:
            endpoint = checked_endpoint(provider, base_url)
        except ModelPresetError:
            return None
        return next(
            (p for p in self.presets if (p.provider, p.base_url, p.account) == (provider, endpoint, account.strip())),
            None,
        )

    def validate(self) -> None:
        if len({item.name.casefold() for item in self.presets}) != len(self.presets):
            raise ModelPresetError("预设名称已使用，请换一个名称。")
        if len({item.preset_id for item in self.presets}) != len(self.presets):
            raise ModelPresetError("模型预设标识重复，请检查设置。")
        if self.default_id and not self.get(self.default_id).enabled:
            raise ModelPresetError("请先更换或取消默认模型，再停用该预设。")
        accounts = {}
        for item in self.presets:
            if (
                item.checked() != item
                or not re.fullmatch(r"[a-f0-9]{32}", item.preset_id)
                or not re.fullmatch(r"[a-f0-9]{32}", item.credential_id)
                or type(item.generation) is not int
                or not 1 <= item.generation <= self.revision
            ):
                raise ModelPresetError("模型预设配置无效，请检查设置。")
            binding = item.credential_id, item.max_concurrent
            if accounts.setdefault(item.account_id, binding) != binding:
                raise ModelPresetError("同一服务账户的模型必须共用密钥和并发上限。")
