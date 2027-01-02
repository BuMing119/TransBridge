# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt-free detached settings draft and guarded persistence coordination."""

from __future__ import annotations

from collections.abc import Callable
from copy import copy, deepcopy
from dataclasses import dataclass
import logging
import os
from urllib.parse import urlsplit

from transbridge.application.nexus.contracts import NexusError
from transbridge.config.llm import workflow_config
from transbridge.config.nexus import NexusConfig, VerifiedConnection
from transbridge.config.translation_preferences import is_http_url, validate_llm_preferences


@dataclass(slots=True)
class ParaTranzSettingsDraft:
    base_url: str
    timeout: int
    user_id: int | None
    replacement_token: str = ""
    disconnect_requested: bool = False


@dataclass(frozen=True, slots=True)
class SettingsSaveResult:
    saved: bool
    message: str = ""


class NexusSettingsDraft:
    """Keep the replacement key only in its masked editor and the verification receipt."""

    def __init__(self, source: NexusConfig) -> None:
        self.source = source
        self.source.refresh()
        self.reset()

    def reset(self) -> None:
        self.generation = self.source.generation
        self.original = self.preferences = self.source.preferences
        self.verified: VerifiedConnection | None = None
        self.replacing = False
        self.disconnect = False
        self.error = ""

    @property
    def dirty(self) -> bool:
        return bool(self.error or self.disconnect or self.replacing or self.preferences != self.original)

    def validate(self) -> str:
        if not self.dirty:
            return ""
        if not self.source.is_current(self.generation) or self.original != self.source.preferences:
            return "其他窗口已更改 Nexus Mods 设置，请重新打开后再试。"
        if self.replacing and self.verified is None and not self.disconnect:
            return "请先点击「验证密钥」，再应用设置。"
        return self.error

    def save(self) -> SettingsSaveResult:
        if error := self.validate():
            return SettingsSaveResult(False, error)
        if not self.dirty:
            return SettingsSaveResult(True)
        try:
            warning = self.source.apply(
                self.preferences,
                generation=self.generation,
                verified=self.verified if self.replacing else None,
                disconnect=self.disconnect,
            )
        except NexusError as exc:
            return SettingsSaveResult(False, str(exc))
        self.reset()
        return SettingsSaveResult(True, warning)


class SettingsConfigDraft:
    """Keep service edits detached until the settings dialog is applied."""

    def __init__(
        self,
        llm_config: object | None = None,
        paratranz_config: object | None = None,
        *,
        nexus_config: NexusConfig | None = None,
        reload_llm: Callable[[], object] | None = None,
        on_llm_saved: Callable[[object], None] | None = None,
        on_paratranz_saved: Callable[[object], None] | None = None,
    ) -> None:
        self._llm_source = llm_config
        self._paratranz_source = paratranz_config
        self._reload_llm = reload_llm
        self._on_llm_saved = on_llm_saved
        self._on_paratranz_saved = on_paratranz_saved
        self.nexus = NexusSettingsDraft(nexus_config) if nexus_config is not None else None
        self.llm = _detached_copy(llm_config)
        self.llm_revision = int(getattr(llm_config, "config_revision", 0) or 0)
        self.paratranz = (
            None
            if paratranz_config is None
            else ParaTranzSettingsDraft(
                base_url=str(getattr(paratranz_config, "base_url", "") or ""),
                timeout=int(getattr(paratranz_config, "timeout", 30) or 30),
                user_id=getattr(paratranz_config, "user_id", None),
            )
        )

    @property
    def has_llm(self) -> bool:
        return self.llm is not None

    @property
    def has_paratranz(self) -> bool:
        return self.paratranz is not None

    @property
    def llm_secret_read_only(self) -> bool:
        return _environment_has(self._llm_source, "TRANSBRIDGE_LLM_API_KEY")

    @property
    def embedding_secret_read_only(self) -> bool:
        return _environment_has(self._llm_source, "TRANSBRIDGE_EMBEDDING_API_KEY")

    @property
    def mcp_secret_read_only(self) -> bool:
        return _environment_has(self._llm_source, "TRANSBRIDGE_MCP_AUTH_TOKEN")

    def validate(self) -> str | None:
        if self.nexus is not None and (error := self.nexus.validate()):
            return error
        if self.llm is not None:
            # Only validate the active endpoint. Independent embedding and term
            # preferences still need validation when a saved API is dormant.
            try:
                active = workflow_config(self.llm) if getattr(self.llm, "workflow_codex_model", "") else self.llm
            except ValueError as exc:
                return str(exc)
            validation = validate_llm_preferences(active)
            if validation:
                return validation
        if self.paratranz is not None:
            if not _is_paratranz_url(self.paratranz.base_url.strip()):
                return "ParaTranz Base URL 必须是有效的 HTTP(S) 地址。"
            if not 5 <= int(self.paratranz.timeout) <= 300:
                return "ParaTranz 请求超时必须在 5 到 300 秒之间。"
        return None

    def presets_saved(self, previous: int, committed: int) -> None:
        """Only advance past our own preset transaction, never past another window's changes."""
        if self.llm_revision == previous:
            self.llm_revision = committed

    def save(self) -> SettingsSaveResult:
        if getattr(self.llm, "workflow_codex_model", ""):
            # A failed apply can leave an API draft in memory. Selecting
            # Codex must never commit those hidden edits.
            for name in ("provider", "base_url", "model", "api_key"):
                setattr(self.llm, name, getattr(self._llm_source, name))
        validation = self.validate()
        if validation:
            return SettingsSaveResult(False, validation)
        if self.llm is not None and self._reload_llm is not None and self.llm_revision:
            try:
                latest = self._reload_llm()
            except Exception:
                return SettingsSaveResult(False, "无法确认 AI 设置版本，请重新打开设置后再试。")
            latest_revision = int(getattr(latest, "config_revision", 0) or 0)
            if latest_revision != self.llm_revision:
                return SettingsSaveResult(False, "AI 设置已在其他窗口中更改，请重新打开设置后再试。")
        try:
            if self.llm is not None:
                self.llm.save_to_file()
                if self._on_llm_saved is not None:
                    try:
                        self._on_llm_saved(self.llm)
                    except Exception:
                        logging.getLogger(__name__).exception(
                            "AI settings saved but open task drafts could not refresh"
                        )
            if self.paratranz is not None and self._paratranz_source is not None:
                self._save_paratranz()
        except Exception:
            return SettingsSaveResult(False, "无法保存设置；更改尚未完整应用，请检查凭据存储后重试。")
        return self.save_nexus()

    def save_nexus(self) -> SettingsSaveResult:
        if self.nexus is None or not self.nexus.dirty:
            return SettingsSaveResult(True)
        previous = self.llm_revision
        result = self.nexus.save()
        if result.saved and previous and self._reload_llm:
            # Only advance past our own INI revision, never another window's edit.
            self.llm_revision = previous + 1
        return result

    def _save_paratranz(self) -> None:
        draft = self.paratranz
        source = self._paratranz_source
        assert draft is not None and source is not None
        endpoint_changed = source.base_url != draft.base_url.strip()
        connection_changed = bool(endpoint_changed or draft.replacement_token or draft.disconnect_requested)
        if connection_changed and self._on_paratranz_saved is not None:
            # Pending requests keep the original connection. Publish the new one only after saving succeeds.
            source = copy(source)
        previous = (
            getattr(source, "base_url", ""),
            getattr(source, "timeout", 30),
            getattr(source, "user_id", None),
            getattr(source, "_secret", None),
            getattr(source, "_secret_source", "missing"),
            getattr(source, "credential_capability", None),
        )
        try:
            source.base_url = draft.base_url.strip()
            source.update_timeout(int(draft.timeout))
            if draft.replacement_token and not draft.disconnect_requested:
                source.update_token(draft.replacement_token)
            if connection_changed:
                source.user_id = None
            source.save_to_file()
            if draft.disconnect_requested:
                source.delete_token()
        except Exception:
            (
                source.base_url,
                source.timeout,
                source.user_id,
                source._secret,
                source._secret_source,
                source.credential_capability,
            ) = previous
            raise
        if self._on_paratranz_saved is not None:
            self._paratranz_source = source
            self._on_paratranz_saved(source)


def _detached_copy(config: object | None) -> object | None:
    if config is None:
        return None
    copy_for_execution = getattr(config, "copy_for_execution", None)
    if callable(copy_for_execution):
        copied = copy_for_execution()
        # Execution copies intentionally drop persistence providers.  A settings
        # draft remains detached from values but must commit through the same
        # repository, credential store and environment boundary it was loaded from.
        for attr in ("_repository", "_credential_store", "_environment"):
            if hasattr(config, attr) and hasattr(copied, attr):
                setattr(copied, attr, getattr(config, attr))
        return copied
    return deepcopy(config)


def _environment_has(source: object | None, variable: str) -> bool:
    environment = getattr(source, "_environment", None)
    if environment is None:
        environment = os.environ
    return bool(str(environment.get(variable, "") or "").strip())


def _is_paratranz_url(value: str) -> bool:
    if not is_http_url(value):
        return False
    parsed = urlsplit(value)
    return not parsed.query and not parsed.fragment


__all__ = ["ParaTranzSettingsDraft", "SettingsConfigDraft", "SettingsSaveResult"]
