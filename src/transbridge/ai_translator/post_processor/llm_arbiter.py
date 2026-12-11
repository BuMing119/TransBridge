# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
LLM裁决者。

对"模棱两可"的问题做最终判定，决定条目是接受、打回还是待审。
"""

from typing import TYPE_CHECKING
import warnings

from transbridge.ai_translator.prompt_resources import load_review_prompts
from transbridge.application.security.diagnostic_logging import client_diagnostic_redactor, diagnostic_exception_text
from transbridge.application.translation.entry_alias import ai_entry_id, ai_entry_key

from .arbitration_response import parse_arbitration_response, parse_batch_arbitration_response
from .arbitration_rules import failed_arbitration, quick_decision
from .base import output_token_limit, validate_max_output_tokens
from .prompt_contract import (
    PromptTemplateContractError,
    build_postprocess_messages,
    render_prompt_template,
    validate_prompt_template,
)
from .review_decision import ArbiterDecision, ArbitrationContext
from .review_evidence import capture_arbitration, format_review_evidence

if TYPE_CHECKING:
    from ..llm_client import LLMClient
    from .llm_refiner import RefineResult
    from .polisher import PolishResult


# ── 内置默认提示词 ─────────────────────────────────────────────────────────

_DEFAULT_SYSTEM = """You are a $game_name localization quality arbiter.
Make a final quality decision on $target_lang translations of $source_lang source text.

Judge only the final candidate and return pass, reject, or pending.
Candidate priority is polished result > corrected result > initial translation. Never generate or rewrite a translation.

Decision criteria:
- "pass": publishable, natural, contextually appropriate, and free of clear errors
- "reject": a severe semantic, formatting, or style problem requires retranslation
- "pending": uncertainty, ambiguity, creative judgment, or substantial changes require human review
Prefer pending over accepting risk. Explain reject decisions and identify review points for pending.
Consider refiner and polisher confidence.
Terminology and detector findings are advisory. A glossary mismatch alone never warrants rejection.
Keep valid contextual translations and respect earlier semantic explanations of an unsuitable reference.
Set review_status to revised, retained, term_suspect, or needs_review, with the explanation in review_reason.

Return only the structured arbitration decision. Confidence above 0.9 means high certainty; below 0.7 suggests pending.
alternatives is especially useful for reject decisions."""

_DEFAULT_USER = """[SOURCE]
$original

[INITIAL TRANSLATION]
$initial_translation

[CORRECTED TRANSLATION]
$refined_translation

[POLISHED TRANSLATION]
$polished_translation

[CONTEXT]
$context

[DETECTED ISSUES]
$original_issues

[CORRECTION DETAILS]
$fix_details

[POLISHING DETAILS]
$polish_details

[REFINER CONFIDENCE]
$refiner_confidence

[POLISHER CONFIDENCE]
$polisher_confidence

[ORIGINAL QUALITY-GATE VERDICT]
$quality_gate_verdict

As the final arbiter, decide this entry's outcome.

Analyze whether original issues were corrected, polishing improved quality, and new problems were introduced.
Decide whether the result is publishable or needs human review.

When present, the polished translation is final.
Correction and polishing may both be present; evaluate the final result as a whole.

Return only the final arbitration decision."""

_DEFAULT_BATCH_SYSTEM = """You are a $game_name localization quality arbiter.
Make final quality decisions on multiple $target_lang translations of $source_lang source text.

Judge only final candidates and return pass, reject, or pending.
Candidate priority is polished result > corrected result > initial translation. Never generate or rewrite translations.

Decision criteria:
- "pass": publishable
- "reject": a severe problem requires retranslation
- "pending": uncertainty requires human review

Prefer pending over accepting a risky translation.
Terminology and detector findings are advisory. A glossary mismatch alone never warrants rejection.
Respect earlier semantic judgments. Set review_status to revised, retained, term_suspect, or needs_review,
with the explanation in review_reason.

Return only the structured arbitration decisions, with one decision for every input entry. Preserve each entry ID
exactly. Confidence above 0.9 means high certainty; below 0.7 suggests pending."""


# System 只允许稳定变量：game_name / source_lang / target_lang
_SYSTEM_ALLOWED = frozenset({"game_name", "source_lang", "target_lang"})
_SYSTEM_REQUIRED = frozenset({"game_name", "source_lang", "target_lang"})
# 单条 User 模板的 required 动态变量（含 Python 已传入的润色字段）
_ARB_USER_REQUIRED = frozenset({
    "original",
    "initial_translation",
    "refined_translation",
    "polished_translation",
    "context",
    "original_issues",
    "fix_details",
    "polish_details",
    "refiner_confidence",
    "polisher_confidence",
    "quality_gate_verdict",
})


def _resolve_system_template(name: str, template: str, fallback: str, ctx: dict) -> str:
    """校验 System 模板；违规记录 warning 并回退到内置默认模板。"""
    try:
        validate_prompt_template(
            name=name,
            template=template,
            allowed_variables=_SYSTEM_ALLOWED,
            required_variables=_SYSTEM_REQUIRED,
        )
        return template
    except PromptTemplateContractError as e:
        warnings.warn(f"{name}: {e}；使用内置默认模板")
        return fallback


def _render_system(name: str, template: str, ctx: dict) -> str:
    """严格渲染 System；失败抛 PromptTemplateContractError（进入 LLM 降级路径）。"""
    return render_prompt_template(name=name, template=template, values=ctx)


def _resolve_user_template(name: str, template: str, fallback: str, required: frozenset) -> str:
    """校验 User 模板；违规记录 warning 并回退到内置默认模板。"""
    try:
        validate_prompt_template(
            name=name,
            template=template,
            allowed_variables=frozenset({
                "game_name",
                "source_lang",
                "target_lang",
                *required,
            }),
            required_variables=required,
        )
        return template
    except PromptTemplateContractError as e:
        warnings.warn(f"{name}: {e}；使用内置默认模板")
        return fallback


class LLMArbiter:
    """
    LLM裁决者。

    职责：
    1. 对"模棱两可"的问题做最终判定
    2. 评估修复结果是否有效
    3. 决定条目是接受、打回还是待审

    裁决策略：
    - 明确的问题（如格式错误已修复）-> 直接判定
    - 质量存疑（uncertain）-> 深度分析后裁决
    - 高置信度修复 -> 接受
    - 低置信度或重大改动 -> 建议人工审核
    """

    def __init__(
        self,
        llm_client: "LLMClient",
        game_profile: str = "skyrim_se",
        target_lang: str = "zh_CN",
        strict_mode: bool = False,  # 严格模式：uncertain->reject
        max_output_tokens: int | None = None,
    ):
        """
        初始化裁决者。

        Args:
            llm_client: LLM客户端
            game_profile: 游戏配置文件名
            target_lang: 目标语言配置文件名
            strict_mode: 严格模式，uncertain时倾向reject而非pending
        """
        self._llm = llm_client
        self._strict_mode = strict_mode
        self._max_output_tokens = validate_max_output_tokens(max_output_tokens)
        self._prompts = self._load_prompts(game_profile, target_lang)

    def _load_prompts(self, game_profile: str, target_lang: str) -> dict:
        """从 TOML 文件加载提示词配置。"""
        arb_data, ctx = load_review_prompts("arbitration", game_profile=game_profile, target_lang=target_lang)

        arb_cfg = arb_data.get("arbitration", {})

        # System 只允许稳定变量（game_name / source_lang / target_lang）。
        system_tpl = _resolve_system_template(
            "arbitration.system",
            arb_cfg.get("system", _DEFAULT_SYSTEM),
            _DEFAULT_SYSTEM,
            ctx,
        )
        batch_system_tpl = _resolve_system_template(
            "arbitration.batch_system",
            arb_cfg.get("batch_system", _DEFAULT_BATCH_SYSTEM),
            _DEFAULT_BATCH_SYSTEM,
            ctx,
        )
        user_tpl = _resolve_user_template(
            "arbitration.user",
            arb_cfg.get("user", _DEFAULT_USER),
            _DEFAULT_USER,
            _ARB_USER_REQUIRED,
        )

        return {
            "ctx": ctx,
            "system": system_tpl,
            "system_rendered": _render_system("arbitration.system", system_tpl, ctx),
            "batch_system": batch_system_tpl,
            "batch_system_rendered": _render_system("arbitration.batch_system", batch_system_tpl, ctx),
            "user": user_tpl,
        }

    def _render_user(self, **extra) -> str:
        """严格渲染单条 User 模板；失败抛 PromptTemplateContractError。"""
        return render_prompt_template(
            name="arbitration.user",
            template=self._prompts["user"],
            values={**self._prompts["ctx"], **extra},
        )

    def arbitrate(
        self,
        ctx: ArbitrationContext,
    ) -> ArbiterDecision:
        """
        对单个条目进行裁决。

        Args:
            ctx: 裁决上下文

        Returns:
            裁决结果
        """
        # 首先尝试快速判定（无需LLM）
        quick_decision = self.quick_decide(ctx)
        if quick_decision:
            return quick_decision

        # 复杂情况使用LLM裁决
        try:
            evidence = capture_arbitration(ctx)
            messages = self._build_arbitration_prompt(ctx, evidence=evidence)
            response = self._llm.chat(
                messages=messages,
                max_tokens=output_token_limit(self._max_output_tokens, 1000),
            )
            return parse_arbitration_response(ai_entry_id(ctx.entry), response, evidence)
        except Exception as e:
            # LLM调用失败，基于规则做保守判定
            return self._fallback_decision(
                ctx, client_diagnostic_redactor(self._llm).redact_text(diagnostic_exception_text(e))
            )

    def arbitrate_batch(
        self,
        contexts: list[ArbitrationContext],
    ) -> dict[str, ArbiterDecision]:
        """
        批量裁决条目。

        Args:
            contexts: 裁决上下文列表

        Returns:
            entry_id -> 裁决结果的映射
        """
        if not contexts:
            return {}

        # 尝试快速判定
        decisions = {}
        needs_llm = []

        for ctx in contexts:
            quick = self.quick_decide(ctx)
            if quick:
                decisions[ai_entry_key(ctx.entry)] = quick
            else:
                needs_llm.append(ctx)

        # 对需要LLM的条目进行批量裁决
        if needs_llm:
            try:
                evidence = {ai_entry_id(ctx.entry): capture_arbitration(ctx) for ctx in needs_llm}
                messages = self._build_batch_arbitration_prompt(needs_llm, evidence=evidence)
                response = self._llm.chat(
                    messages=messages,
                    max_tokens=output_token_limit(self._max_output_tokens, 3000),
                )
                batch_decisions = parse_batch_arbitration_response(
                    needs_llm, response, evidence, strict_mode=self._strict_mode
                )
                decisions.update(batch_decisions)
            except Exception as e:
                # 批量失败，逐个使用fallback
                for ctx in needs_llm:
                    decisions[ai_entry_key(ctx.entry)] = self._fallback_decision(
                        ctx, client_diagnostic_redactor(self._llm).redact_text(diagnostic_exception_text(e))
                    )

        return decisions

    def quick_decide(self, ctx: ArbitrationContext) -> ArbiterDecision | None:
        """Return a deterministic result, or None when the model must decide."""
        return self._quick_decide(ctx)

    def _quick_decide(self, ctx: ArbitrationContext) -> ArbiterDecision | None:
        return quick_decision(ctx, strict_mode=self._strict_mode)

    def _fallback_decision(self, ctx: ArbitrationContext, error_msg: str) -> ArbiterDecision:
        return failed_arbitration(ctx, error_msg, strict_mode=self._strict_mode)

    def _build_arbitration_prompt(
        self,
        ctx: ArbitrationContext,
        *,
        evidence=None,
    ) -> list[dict]:
        """构建裁决Prompt。"""
        entry = ctx.entry
        refine = ctx.refine_result
        polish = ctx.polish_result

        # 格式化原问题
        issues_text = format_review_evidence(evidence if evidence is not None else capture_arbitration(ctx))

        # 格式化修复和润色详情
        fix_details = self._format_fix_details(refine)
        polish_details = self._format_polish_details(polish)

        # 确定最终译文展示
        # 优先级：润色 > 修复 > 原文
        if polish and polish.polished_translation:
            final_translation = polish.polished_translation
        elif refine and refine.refined_translation:
            final_translation = refine.refined_translation
        else:
            final_translation = entry.translation or ""

        # 渲染用户Prompt（严格渲染，含润色后译文/详情/信心度）
        user_content = self._render_user(
            original=entry.original or "",
            initial_translation=entry.translation or "",
            refined_translation=refine.refined_translation if refine else entry.translation or "",
            polished_translation=polish.polished_translation if polish else final_translation,
            context=entry.context or "unknown",
            original_issues=issues_text,
            fix_details=fix_details,
            polish_details=polish_details,
            refiner_confidence=f"{refine.confidence:.2f}" if refine else "N/A",
            polisher_confidence=f"{polish.confidence:.2f}" if polish else "N/A",
            quality_gate_verdict=ctx.quality_gate_verdict or "N/A",
        )

        return build_postprocess_messages(
            stage="arbitration",
            shape="single",
            rendered_system=self._prompts["system_rendered"],
            user_content=user_content,
        )

    def _build_batch_arbitration_prompt(
        self,
        contexts: list[ArbitrationContext],
        *,
        evidence=None,
    ) -> list[dict]:
        """构建批量裁决Prompt。"""
        lines = ["Judge the final quality of the following translation entries.\n"]

        for ctx in contexts:
            entry = ctx.entry
            refine = ctx.refine_result
            polish = ctx.polish_result

            # 确定最终译文（优先级：润色 > 修复 > 原文）
            if polish and polish.polished_translation:
                final_translation = polish.polished_translation
            elif refine and refine.refined_translation:
                final_translation = refine.refined_translation
            else:
                final_translation = entry.translation or ""

            lines.append(f"\n{'=' * 60}")
            lines.append(f"【ENTRY_ID: {ai_entry_id(entry)}】")
            lines.append(f"Source: {entry.original or ''}")
            lines.append(f"Initial translation: {entry.translation or ''}")
            lines.append(f"Corrected translation: {refine.refined_translation if refine else 'N/A'}")
            lines.append(f"Polished translation: {polish.polished_translation if polish else 'N/A'}")
            lines.append(f"Final translation: {final_translation}")
            lines.append(f"Context: {entry.context or 'unknown'}")

            captured = (evidence or {}).get(ai_entry_id(entry))
            lines.append("Reference terminology and detected issues:")
            lines.append(format_review_evidence(captured if captured is not None else capture_arbitration(ctx)))

            if refine:
                lines.append(f"Refiner confidence: {refine.confidence:.2f}")
                lines.append(f"Semantic review: {refine.review_status}; {refine.review_reason}")
                if refine.fixes_applied:
                    lines.append("Applied corrections:")
                    for fix in refine.fixes_applied:
                        lines.append(f"  - {fix.issue_type}: {fix.fix_description}")

            if polish:
                lines.append(f"Polisher confidence: {polish.confidence:.2f}")
                if polish.changes:
                    lines.append("Polishing changes:")
                    for change in polish.changes[:3]:  # 最多显示3个改动
                        if isinstance(change, dict):
                            aspect = change.get("aspect", "unknown")
                            lines.append(f"  - [{aspect}] {change.get('before', '')} -> {change.get('after', '')}")
                        else:
                            lines.append(f"  - [{change}]")

            lines.append(f"Original quality-gate verdict: {ctx.quality_gate_verdict or 'N/A'}")

        lines.append(f"\n{'=' * 60}")

        return build_postprocess_messages(
            stage="arbitration",
            shape="batch",
            rendered_system=self._prompts["batch_system_rendered"],
            user_content="\n".join(lines),
        )

    def _format_fix_details(self, refine: "RefineResult | None") -> str:
        """格式化修复详情。"""
        if not refine:
            return "no correction"

        lines = []
        lines.append(f"Corrected translation: {refine.refined_translation}")
        lines.append(f"Refiner confidence: {refine.confidence:.2f}")
        lines.append(f"Semantic review: {refine.review_status}; {refine.review_reason}")

        if refine.fixes_applied:
            lines.append("Applied corrections:")
            for fix in refine.fixes_applied:
                lines.append(f"  - {fix.issue_type}: {fix.fix_description}")

        if refine.note:
            lines.append(f"Note: {refine.note}")

        return "\n".join(lines)

    def _format_polish_details(self, polish: "PolishResult | None") -> str:
        """格式化润色详情。"""
        if not polish:
            return "no polishing"

        lines = []
        lines.append(f"Polished translation: {polish.polished_translation}")
        lines.append(f"Polisher confidence: {polish.confidence:.2f}")

        if polish.changes:
            lines.append("Polishing changes:")
            for change in polish.changes:
                if isinstance(change, dict):
                    aspect = change.get("aspect", "unknown")
                    before = change.get("before", "")
                    after = change.get("after", "")
                    reason = change.get("reason", "")
                else:
                    aspect = str(change)
                    before = ""
                    after = ""
                    reason = ""
                lines.append(f"  - [{aspect}] {before} -> {after}")
                if reason:
                    lines.append(f"    Reason: {reason}")

        if polish.note:
            lines.append(f"Note: {polish.note}")

        return "\n".join(lines)
