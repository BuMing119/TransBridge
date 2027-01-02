# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt-free configuration orchestration for the AI translator."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import Protocol

from transbridge.application.translation.ai_execution_profile import (
    AiExecutionProfile,
    AiWorkflowPreset,
    apply_profile_settings,
    ensure_workflow_profiles,
    store_profile_settings,
)
from transbridge.application.translation.connection_feedback import Failure, classify_failure, connection_failure_text
from transbridge.application.translation.custom_workflow_profile import CustomWorkflowProfile
from transbridge.config.llm import LLMConfig, apply_codex_translation, workflow_config


class ConfigViewPort(Protocol):
    def render_config(self, config: LLMConfig) -> None: ...

    def render_service(self, config: LLMConfig) -> None: ...

    def update_config(self, config: LLMConfig) -> LLMConfig: ...


@dataclass(frozen=True, slots=True)
class ConnectionTestResult:
    level: str
    title: str
    message: str
    failure: Failure | None = None


class ConfigPresenter:
    """Maps the persisted config to/from a narrow view port."""

    def __init__(self, view: ConfigViewPort, *, task_draft: bool = False) -> None:
        self._view = view
        self._task_draft = task_draft
        self._draft_config: LLMConfig | None = None
        self._continuing = False
        self._active_preset: AiWorkflowPreset = "translate"
        self._profiles: dict[str, dict[str, object]] = {}
        self._custom_mode = False
        self._active_custom_profile: CustomWorkflowProfile | None = None
        self._persist_custom: Callable[[CustomWorkflowProfile], None] | None = None

    @property
    def task_draft(self) -> bool:
        return self._task_draft

    @property
    def active_custom_profile(self) -> CustomWorkflowProfile | None:
        return self._active_custom_profile

    def load(self) -> LLMConfig:
        config = LLMConfig.load_from_file()
        if self._task_draft:
            config = config.copy_for_execution()
        self._draft_config = config.copy_for_execution() if self._task_draft else None
        self._profiles = deepcopy(ensure_workflow_profiles(config))
        apply_profile_settings(config, self._active_preset)
        self._view.render_config(config)
        return config

    def build(self) -> LLMConfig:
        # A saved custom workflow carries its own flattened settings. Recapturing
        # the base preset here would replace them and change the recovery digest.
        if self._continuing:
            return self._load_base()
        profile = self.profile_config()
        return workflow_config(profile, allow_incomplete=True) if self._task_draft else profile

    def profile_config(self) -> LLMConfig:
        """Capture the configured limits before applying a service-specific cap."""
        if self._active_custom_profile is not None:
            config, _profile = self._capture_active_custom()
            return config
        if self._custom_mode:
            return self._capture_empty_custom()
        return self._capture_active_profile()

    def restore_task_config(self, snapshot: dict, mode: str) -> LLMConfig:
        """Restore a local recovery draft while preserving this session's credentials."""
        from transbridge.application.translation.task_config_snapshot import restore_execution_snapshot

        if not self._task_draft:
            raise ValueError("任务恢复只能更新临时任务配置。")
        # A current Codex preference must not strip the credentials needed to
        # resume a previous API task. The snapshot owns the service choice.
        config = restore_execution_snapshot(self._load_base(), snapshot)
        config.workflow_codex_model = ""
        if config.provider == "codex":
            profile = AiExecutionProfile.from_config(mode, config)
            local_checks = mode in {"polish", "mixed"} and profile.has_proofread_work and not profile.requires_llm
            valid_model = isinstance(config.model, str) and config.model.isprintable() and bool(config.model.strip())
            if not valid_model and not (local_checks and config.model == ""):
                raise ValueError("Codex 任务的模型无效，请重新开始。")
            apply_codex_translation(config, config.model)
        self._exit_custom()
        self._custom_mode = mode == "custom"
        if not self._custom_mode:
            self._active_preset = mode
        self._profiles = deepcopy(config.workflow_profiles)
        self._draft_config = config.copy_for_execution()
        self._continuing = True
        self._view.render_config(config)
        return config

    def save(self) -> LLMConfig:
        if self._task_draft:
            return self.build()
        if self._active_custom_profile is not None:
            config, profile = self._capture_active_custom()
            if self._persist_custom is not None:
                self._persist_custom(profile)
            self._save_global_fields_from_custom(config)
            return config
        if self._custom_mode:
            config = self._capture_empty_custom()
            self._save_global_fields_from_custom(config)
            return config
        config = self._capture_active_profile()
        apply_profile_settings(config, "translate")
        try:
            config.save_to_file()
        finally:
            apply_profile_settings(config, self._active_preset)
        return config

    def switch_preset(self, preset: AiWorkflowPreset) -> LLMConfig:
        was_custom = self._custom_mode
        if self._custom_mode:
            self.save()
            self._exit_custom()
        if was_custom:
            self._active_preset = preset
            config = self._load_base()
            config.workflow_profiles = deepcopy(self._profiles)
            apply_profile_settings(config, preset)
            self._view.render_config(config)
            return config
        if preset == self._active_preset:
            return self.build()
        config = self._capture_active_profile()
        self._active_preset = preset
        apply_profile_settings(config, preset)
        self._view.render_config(config)
        return config

    def activate_custom(
        self,
        profile: CustomWorkflowProfile,
        persist: Callable[[CustomWorkflowProfile], None],
    ) -> LLMConfig:
        if not self._custom_mode:
            self._capture_active_profile()
        self._custom_mode = True
        self._active_custom_profile = profile
        self._persist_custom = persist
        config = self._load_base()
        config.workflow_profiles = deepcopy(self._profiles)
        execution = profile.apply_to(config)
        self._view.render_config(execution)
        return execution

    def clear_custom(self) -> None:
        if not self._custom_mode:
            self._capture_active_profile()
        self._custom_mode = True
        self._active_custom_profile = None
        self._persist_custom = None

    def _exit_custom(self) -> None:
        self._custom_mode = False
        self._active_custom_profile = None
        self._persist_custom = None

    def _capture_active_profile(self) -> LLMConfig:
        config = self._load_base()
        config.workflow_profiles = deepcopy(self._profiles)
        apply_profile_settings(config, self._active_preset)
        config = self._view.update_config(config)
        store_profile_settings(config, self._active_preset)
        self._profiles = deepcopy(config.workflow_profiles)
        return config

    def _capture_active_custom(self) -> tuple[LLMConfig, CustomWorkflowProfile]:
        profile = self._active_custom_profile
        if profile is None:  # pragma: no cover - guarded by callers
            raise RuntimeError("no custom workflow profile is active")
        config = self._load_base()
        config.workflow_profiles = deepcopy(self._profiles)
        execution = profile.apply_to(config)
        execution = self._view.update_config(execution)
        updated = CustomWorkflowProfile.from_config(
            profile.name,
            profile.base_mode,
            execution,
            description=profile.description,
            profile_id=profile.id,
        )
        self._active_custom_profile = updated
        return execution, updated

    def _capture_empty_custom(self) -> LLMConfig:
        config = self._load_base()
        config.workflow_profiles = deepcopy(self._profiles)
        return self._view.update_config(config)

    def _load_base(self) -> LLMConfig:
        return self._draft_config.copy_for_execution() if self._draft_config is not None else LLMConfig.load_from_file()

    def refresh_service(self, config: LLMConfig) -> bool:
        """Only update the provider fields, preserving edits to the current task."""
        if self._continuing or self._draft_config is None:
            return False
        fields = ("provider", "model", "api_key", "base_url", "workflow_codex_model")
        if all(getattr(self._draft_config, field) == getattr(config, field) for field in fields):
            return False
        for field in fields:
            setattr(self._draft_config, field, getattr(config, field))
        self._view.render_service(self._draft_config)
        return True

    def _save_global_fields_from_custom(self, execution: LLMConfig) -> None:
        global_config = LLMConfig.load_from_file()
        global_config.workflow_profiles = deepcopy(self._profiles)
        for field in (
            "provider",
            "target_lang",
            "model",
            "api_key",
            "base_url",
            "local_json_path",
            "local_csv_path",
            "local_excel_path",
            "excel_original_col",
            "excel_translation_col",
            "term_priority",
        ):
            setattr(global_config, field, deepcopy(getattr(execution, field)))
        global_config.embedding = deepcopy(execution.embedding)
        global_config.save_to_file()

    def execution_profile(self) -> AiExecutionProfile:
        preset = (
            self._active_custom_profile.base_mode if self._active_custom_profile is not None else self._active_preset
        )
        return AiExecutionProfile.from_config(preset, self.build())

    def test_connection(self) -> ConnectionTestResult:
        return check_llm_connection(self.build())

    def test_embedding_connection(self, config: LLMConfig | None = None) -> ConnectionTestResult:
        """Run an explicit, user-triggered Embedding capability check."""

        config = self.build() if config is None else config
        embedding = config.embedding
        mode = str(getattr(embedding, "mode", "disabled") or "disabled").casefold()
        if mode == "disabled":
            return ConnectionTestResult("info", "语义检索已关闭", "当前仅使用精确和字面术语匹配。")
        if mode == "api":
            provider = str(getattr(embedding, "provider", "")).strip().casefold()
            if provider not in {"openai", "custom", "api"}:
                return ConnectionTestResult("warning", "检查语义检索", "请选择受支持的 Embedding API 服务商。")
            if not str(getattr(embedding, "api_key", "")).strip():
                return ConnectionTestResult("warning", "检查语义检索", "请填写独立的 Embedding API Key。")
            if not str(getattr(embedding, "model", "")).strip():
                return ConnectionTestResult("warning", "检查语义检索", "请填写 Embedding API 模型名。")
            if not str(getattr(embedding, "base_url", "")).strip():
                return ConnectionTestResult("warning", "检查语义检索", "请填写独立的 Embedding Base URL。")
        elif mode != "local":
            return ConnectionTestResult("warning", "检查语义检索", f"不支持的 Embedding 模式：{mode}")

        try:
            from transbridge.infra.embedding_client import create_embedding_client

            client = create_embedding_client(config)
            if not client.available:
                return ConnectionTestResult(
                    "critical",
                    "语义检索不可用",
                    client.error_message or "Embedding 客户端初始化失败。",
                )
            vectors = client.encode(["TransBridge semantic retrieval check"])
            if getattr(vectors, "shape", (0, 0))[0] != 1:
                raise RuntimeError("Embedding 服务未返回预期的一条向量")
            dimension = int(vectors.shape[1])
            backend = "本地模型" if mode == "local" else "API 服务"
            return ConnectionTestResult("info", "语义检索可用", f"{backend}编码成功，向量维度 {dimension}。")
        except Exception as exc:
            return ConnectionTestResult("critical", "语义检索检查失败", str(exc))


def check_llm_connection(config: LLMConfig) -> ConnectionTestResult:
    """Check a detached config snapshot without retaining any Qt-backed presenter."""
    if getattr(config, "provider", None) != "codex" and not (config.api_key or "").strip():
        return ConnectionTestResult("warning", "测试 LLM 连接", "请先填写 LLM API Key。")
    if not (config.model or "").strip():
        return ConnectionTestResult("warning", "测试 LLM 连接", "请先填写 LLM 模型名。")
    try:
        from transbridge.infra.llm_client import create_llm_client

        create_llm_client(config).chat(
            [{"role": "user", "content": "Say 'OK' in one word."}],
            max_tokens=10,
        )
        return ConnectionTestResult("info", "LLM 连接成功", "已收到所选模型的回复。")
    except Exception as exc:
        reason = classify_failure(exc)
        return ConnectionTestResult("critical", "LLM 连接失败", connection_failure_text(reason), reason)
