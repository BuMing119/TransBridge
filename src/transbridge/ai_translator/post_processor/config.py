# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Configuration of the translation review stages."""

from dataclasses import dataclass


@dataclass
class PostProcessorConfig:
    """后处理器配置。"""

    # ── 阶段1: 检测 ──────────────────────────────────────────────────────
    enable_consistency_check: bool = True
    enable_format_validation: bool = True
    enable_quality_gate: bool = True

    # 质量关卡检测批大小
    quality_gate_batch_size: int = 10

    # ── 阶段2a: 修复（LLMRefiner）─────────────────────────────────────────
    enable_refinement: bool = True
    refinement_batch_size: int = 5

    # ── 阶段2b: 润色（LLMPolisher）────────────────────────────────────────
    enable_polish: bool = False
    polish_scope: str = "all"  # "all" | "passed" | "has_issues"
    polish_level: str = "moderate"  # light/moderate/aggressive
    polish_batch_size: int = 5

    # ── 阶段3: 裁决（LLMArbiter）─────────────────────────────────────────
    enable_llm_arbitration: bool = True
    strict_arbitration: bool = False  # True: uncertain -> reject
    arbitration_batch_size: int = 10

    # ── 通用配置 ──────────────────────────────────────────────────────────
    game_profile: str = "skyrim_se"
    target_lang: str = "zh_CN"
    model: str = ""
    max_tokens_per_batch: int = 2000
    max_output_tokens: int | None = None

    # 遗留配置（向后兼容）
    auto_fix: bool = False
    reset_stage_on_error: bool = False

    @classmethod
    def from_llm_config(cls, llm_config=None) -> "PostProcessorConfig":
        """从 LLMConfig 加载配置创建 PostProcessorConfig。

        Args:
            llm_config: LLMConfig实例，为None时从文件加载
        """
        if llm_config is None:
            from transbridge.config.llm import LLMConfig, workflow_config

            llm_config = workflow_config(LLMConfig.load_from_file())
        return cls(
            game_profile=llm_config.game_profile,
            target_lang=llm_config.target_lang,
            model=llm_config.model,
            max_tokens_per_batch=llm_config.max_tokens_per_batch,
            max_output_tokens=llm_config.max_output_tokens,
            # 阶段1: 检测
            enable_consistency_check=llm_config.pp_enable_consistency_check,
            enable_format_validation=llm_config.pp_enable_format_validation,
            enable_quality_gate=llm_config.pp_enable_quality_gate,
            quality_gate_batch_size=llm_config.pp_quality_gate_batch_size,
            # 阶段2a: 修复
            enable_refinement=llm_config.pp_enable_refinement,
            refinement_batch_size=llm_config.pp_refinement_batch_size,
            # 阶段2b: 润色
            enable_polish=llm_config.pp_enable_polish,
            polish_scope=llm_config.pp_polish_scope,
            polish_level=llm_config.pp_polish_level,
            polish_batch_size=llm_config.pp_polish_batch_size,
            # 阶段3: 裁决
            enable_llm_arbitration=llm_config.pp_enable_arbitration,
            strict_arbitration=llm_config.pp_strict_arbitration,
            arbitration_batch_size=llm_config.pp_arbitration_batch_size,
        )
