# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Atomic model directory updates and account-scoped execution snapshots."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, replace
import json
import logging
from uuid import uuid4

from transbridge.config.llm import LLMConfig, read_stored_secret, store_verified_secret
from transbridge.config.paratranz_credentials import CredentialRef, CredentialStorageError, CredentialStore
from transbridge.config.repository import (
    ConfigRepository,
    ConfigRepositoryError,
    ConfigSnapshot,
    default_config_repository,
)
from transbridge.infra.llm_request_config import resolve_anthropic_endpoint

from .models import (
    ModelCatalog,
    ModelChoice,
    ModelPreset,
    ModelPresetError,
    PresetDirectory,
    effective_revision,
    single_account_id,
    validate_public_text,
)

_SECTION = "assistant_models"
_STALE = "设置已在其他窗口中更改，请重新打开预设后再试。"
_UNAVAILABLE = "所选模型已变更或不可用，请检查设置并重新选择。"
_MISSING = "请为这个服务账户填写有效的 API 密钥。"
logger = logging.getLogger(__name__)


def _read_directory(snapshot: ConfigSnapshot) -> PresetDirectory:
    raw = snapshot.value(_SECTION, "directory")
    if raw is None:
        return PresetDirectory(snapshot.revision)
    try:
        data = json.loads(raw)
        if (
            set(data) != {"version", "default_id", "presets"}
            or type(data["version"]) is not int
            or data["version"] != 1
            or not isinstance(data["default_id"], str)
            or not isinstance(data["presets"], list)
        ):
            raise ValueError
        directory = PresetDirectory(
            snapshot.revision, tuple(ModelPreset(**item) for item in data["presets"]), data["default_id"]
        )
        directory.validate()
        return directory
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModelPresetError("无法读取模型预设，请检查设置文件及其版本。") from exc


def _execution_config(preset: ModelPreset, key: str, snapshot: ConfigSnapshot) -> LLMConfig:
    if not key.strip():
        raise ModelPresetError(_MISSING)
    for text in (preset.name, preset.purpose):
        validate_public_text(text, key=key)
    for text in (preset.account, preset.base_url, preset.model):
        if key == text or (len(key) >= 6 and key in text):
            raise ModelPresetError("密钥只能填在 API 密钥栏。")
    config = LLMConfig(
        provider=preset.provider,
        base_url=preset.base_url,
        api_key=key,
        credential_ref=preset.credential_ref,
        model=preset.model,
        assistant_context_window=preset.assistant_context_window,
        max_output_tokens=preset.max_output_tokens,
        max_concurrent=preset.max_concurrent,
    )
    config.apply_assistant_policy(snapshot)
    config.config_revision = effective_revision(config, preset.account_id, preset.generation)
    return config


class ModelPresetStore:
    """Local trusted boundary. No operation here connects to a model service."""

    def __init__(
        self,
        repository: ConfigRepository | None = None,
        *,
        credential_store: CredentialStore | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self._repository = repository or default_config_repository(credential_store=credential_store)
        self._credentials = credential_store or self._repository.credential_store
        self._environment = environment

    def _snapshot(self, expected_revision: int | None = None) -> ConfigSnapshot:
        try:
            snapshot = self._repository.load()
        except (ConfigRepositoryError, OSError) as exc:
            raise ModelPresetError("无法读取模型设置，请检查设置文件。") from exc
        if expected_revision is not None and snapshot.revision != expected_revision:
            raise ModelPresetError(_STALE)
        return snapshot

    def load(self) -> PresetDirectory:
        """Return editable local metadata without accessing any credentials."""
        return _read_directory(self._snapshot())

    def _prepare(self, directory: PresetDirectory, source: ModelPreset, api_key: str) -> tuple[ModelPreset, str, bool]:
        edited = source.checked()
        previous = directory.get(edited.preset_id) if edited.preset_id else None
        account = directory.find_account(edited.provider, edited.base_url, edited.account)
        key = read_stored_secret(self._credentials, account.credential_ref) if account else ""
        replacement = api_key.strip()
        rotate = bool(replacement and replacement != key)
        if not (key or replacement) and edited.enabled:
            raise ModelPresetError(_MISSING)
        updated = replace(
            edited,
            preset_id=previous.preset_id if previous else uuid4().hex,
            credential_id=account.credential_id if account and not rotate else uuid4().hex,
            generation=directory.revision + 1,
        )
        if (
            previous
            and replace(
                previous,
                name=updated.name,
                purpose=updated.purpose,
                allow_subtasks=updated.allow_subtasks,
                generation=updated.generation,
            )
            == updated
        ):
            updated = replace(updated, generation=previous.generation)
        return updated, replacement or key, rotate

    def prepare_test(self, preset: ModelPreset, *, api_key: str = "", expected_revision: int) -> LLMConfig:
        """Resolve an unsaved draft without touching persistent settings or keys."""
        snapshot = self._snapshot(expected_revision)
        prepared, key, _ = self._prepare(_read_directory(snapshot), preset, api_key)
        if not prepared.enabled:
            raise ModelPresetError("请先启用预设，再测试连接。")
        return _execution_config(prepared, key, snapshot)

    def save(
        self,
        preset: ModelPreset,
        *,
        expected_revision: int,
        api_key: str = "",
        default: bool | None = None,
    ) -> ModelPreset:
        snapshot = self._snapshot(expected_revision)
        current = _read_directory(snapshot)
        updated, key, rotate = self._prepare(current, preset, api_key)
        if key:
            _execution_config(updated, key, snapshot)
        default_id = current.default_id
        if default is True:
            default_id = updated.preset_id
        elif default is False and default_id == updated.preset_id:
            default_id = ""
        presets = []
        for item in current.presets:
            if item.preset_id == updated.preset_id:
                item = updated
            elif item.account_id == updated.account_id and (rotate or item.max_concurrent != updated.max_concurrent):
                item = replace(
                    item,
                    credential_id=updated.credential_id,
                    max_concurrent=updated.max_concurrent,
                    generation=expected_revision + 1,
                )
            presets.append(item)
        if not preset.preset_id:
            presets.append(updated)
        result = PresetDirectory(expected_revision + 1, tuple(presets), default_id)
        self._commit(current, result, new_key=(updated.credential_ref, key) if rotate else None)
        return updated

    def delete(self, preset_id: str, *, expected_revision: int, replacement_id: str | None = None) -> None:
        current = _read_directory(self._snapshot(expected_revision))
        current.get(preset_id)
        default_id = current.default_id
        if preset_id == default_id:
            if replacement_id is None:
                raise ModelPresetError("请先更换或明确清空默认模型。")
            default_id = replacement_id
        remaining = tuple(p for p in current.presets if p.preset_id != preset_id)
        self._commit(current, PresetDirectory(current.revision + 1, remaining, default_id))

    def _commit(
        self, current: PresetDirectory, updated: PresetDirectory, *, new_key: tuple[CredentialRef, str] | None = None
    ) -> None:
        updated.validate()
        payload = json.dumps(
            {"version": 1, "default_id": updated.default_id, "presets": [asdict(p) for p in updated.presets]},
            ensure_ascii=False,
        )
        # Stage a fresh reference, then atomically publish it. A losing writer never
        # changes the winning writer's key, including when both edited the same account.
        try:
            if new_key:
                store_verified_secret(self._credentials, *new_key)
            self._repository.update_sections({_SECTION: {"directory": payload}}, expected_revision=current.revision)
        except (CredentialStorageError, ConfigRepositoryError, OSError) as exc:
            if new_key:
                self._discard_unpublished(new_key[0])
            if isinstance(exc, ConfigRepositoryError) and exc.code == "config_revision_conflict":
                raise ModelPresetError(_STALE) from exc
            raise ModelPresetError("无法保存预设，请检查设置文件和系统凭据存储。") from exc
        retained = {p.credential_ref for p in updated.presets}
        for orphan in {p.credential_ref for p in current.presets} - retained:
            self._retire(orphan)

    def _discard_unpublished(self, reference: CredentialRef) -> None:
        # A verification read can fail *after* replacement. Never remove a credential
        # while the committed directory might already refer to it.
        try:
            active = self.load()
        except ModelPresetError:
            logger.warning("无法确认预设是否已保存，保留待核对的密钥。")
            return
        if all(p.credential_ref != reference for p in active.presets):
            self._retire(reference)

    def _retire(self, reference: CredentialRef) -> None:
        try:
            self._credentials.delete(reference)
        except (CredentialStorageError, OSError):
            logger.warning("无法清理不再使用的助手模型密钥，请检查系统凭据存储。")

    def _single(self, snapshot: ConfigSnapshot) -> tuple[ModelChoice, LLMConfig]:
        from transbridge.smart_assistant.service_readiness import service_availability

        config = LLMConfig.from_snapshot(
            snapshot, repository=self._repository, credential_store=self._credentials, environment=self._environment
        ).copy_for_execution()
        if config.provider not in {"openai_compatible", "anthropic"} or not service_availability(config).ready:
            raise ModelPresetError(_UNAVAILABLE)
        if config.provider == "anthropic":
            config.base_url = resolve_anthropic_endpoint(config.base_url)
        validate_public_text(config.model, key=config.api_key)
        account = single_account_id(config)
        config.config_revision = effective_revision(config, account, 0)
        return ModelChoice("default", config.config_revision, config.model, "", account, True), config

    def catalog(self, *, for_subtasks: bool = False) -> ModelCatalog:
        snapshot = self._snapshot()
        directory = _read_directory(snapshot)
        if not directory.presets:
            try:
                choice, _ = self._single(snapshot)
            except ModelPresetError:
                return ModelCatalog("", (), False)
            return ModelCatalog(choice.preset_id, (choice,), False)
        choices = []
        for p in directory.presets:
            if not p.enabled or (for_subtasks and not p.allow_subtasks):
                continue
            key = read_stored_secret(self._credentials, p.credential_ref)
            if not key.strip():
                continue
            config = _execution_config(p, key, snapshot)
            choices.append(
                ModelChoice(p.preset_id, config.config_revision, p.name, p.purpose, p.account_id, p.allow_subtasks)
            )
        default = directory.default_id if any(c.preset_id == directory.default_id for c in choices) else ""
        return ModelCatalog(default, tuple(choices), True)

    def resolve(
        self, preset_id: str, revision: int, *, for_subtasks: bool = False, account_id: str | None = None
    ) -> LLMConfig:
        snapshot = self._snapshot()
        directory = _read_directory(snapshot)
        if not directory.presets and preset_id == "default":
            choice, config = self._single(snapshot)
            actual_account = choice.account_id
        else:
            preset = directory.get(preset_id)
            if not preset.enabled or (for_subtasks and not preset.allow_subtasks):
                raise ModelPresetError(_UNAVAILABLE)
            key = read_stored_secret(self._credentials, preset.credential_ref)
            config = _execution_config(preset, key, snapshot)
            actual_account = preset.account_id
        if account_id is not None and actual_account != account_id:
            raise ModelPresetError(_UNAVAILABLE)
        if type(revision) is not int or config.config_revision != revision:
            raise ModelPresetError(_UNAVAILABLE)
        return config
