# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Deterministic rules for model-backed and offline arbitration."""

from transbridge.application.translation.entry_alias import ai_entry_id, ai_entry_key

from .review_decision import ArbiterDecision, ArbitrationContext, reviewed_decision, substantive_errors


def quick_decision(ctx: ArbitrationContext, *, strict_mode: bool) -> ArbiterDecision | None:
    """
    快速判定：基于规则直接裁决，无需LLM。

    返回 None 表示需要LLM裁决。
    """
    entry = ctx.entry
    issues = ctx.original_issues
    refine = ctx.refine_result
    polish = ctx.polish_result

    # 情况1：无问题且无修复/润色 -> 直接通过
    if not issues and not refine and not polish:
        return ArbiterDecision(
            entry_id=ai_entry_key(entry),
            verdict="pass",
            reason="无检测到的问题，无需修复或润色",
            confidence=1.0,
            suggested_action="无需操作",
        )

    # 情况2：修复失败（confidence=0）-> 根据严格模式决定
    if refine and refine.confidence == 0 and refine.note.startswith("LLM修复失败"):
        if strict_mode:
            return ArbiterDecision(
                entry_id=ai_entry_key(entry),
                verdict="reject",
                reason=f"修复失败: {refine.note}",
                confidence=0.9,
                suggested_action="打回重翻",
            )
        return ArbiterDecision(
            entry_id=ai_entry_key(entry),
            verdict="pending",
            reason=f"修复失败: {refine.note}，需人工处理",
            confidence=0.8,
            suggested_action="人工审核",
        )

    if polish and polish.confidence == 0 and polish.note:
        return ArbiterDecision(
            entry_id=ai_entry_key(entry),
            verdict="reject" if strict_mode else "pending",
            reason=f"润色失败: {polish.note}",
            confidence=0.0,
            suggested_action="打回重翻" if strict_mode else "人工审核",
        )

    semantic_decision = reviewed_decision(ctx)
    if semantic_decision is not None:
        return semantic_decision

    # Historical terminology findings remain advisory, even if stored as errors.
    error_issues = substantive_errors(issues)
    if refine and not polish and refine.confidence > 0.9 and not error_issues:
        # 检查是否修复了所有问题
        fixed_types = {f.issue_type for f in refine.fixes_applied}
        remaining_issues = [i for i in issues if i.issue_type not in fixed_types]
        if not remaining_issues:
            return ArbiterDecision(
                entry_id=ai_entry_key(entry),
                verdict="pass",
                reason=f"修复信心度高({refine.confidence:.2f})，所有问题已修复",
                confidence=refine.confidence,
                suggested_action="接受修复后译文",
            )

    # 情况4：修复信心度很低（<0.5）-> pending或reject
    if refine and refine.confidence < 0.5:
        advisory_only = issues and all(
            issue.issue_type in {"term_mismatch", "cross_entry_inconsistency"} for issue in issues
        )
        if strict_mode and not advisory_only:
            return ArbiterDecision(
                entry_id=ai_entry_key(entry),
                verdict="reject",
                reason=f"修复信心度过低({refine.confidence:.2f})，存在风险",
                confidence=0.8,
                suggested_action="打回重翻",
            )
        else:
            return ArbiterDecision(
                entry_id=ai_entry_key(entry),
                verdict="pending",
                reason=f"修复信心度低({refine.confidence:.2f})，需要人工确认",
                confidence=0.7,
                suggested_action="人工审核",
            )

    # 情况5：有严重error且未修复 -> 根据严格模式
    if error_issues:
        if strict_mode:
            return ArbiterDecision(
                entry_id=ai_entry_key(entry),
                verdict="reject",
                reason=f"存在未修复的严重问题: {error_issues[0].message}",
                confidence=0.85,
                suggested_action="打回重翻",
            )
        # 非严格模式需要LLM判断是否可以接受

    # 需要LLM进行复杂判定
    return None


def failed_arbitration(ctx: ArbitrationContext, error_msg: str, *, strict_mode: bool) -> ArbiterDecision:
    """LLM失败时的降级裁决。"""
    # 保守策略：有问题就pending
    has_errors = bool(substantive_errors(ctx.original_issues))

    if has_errors:
        verdict = "reject" if strict_mode else "pending"
    else:
        verdict = "pending"

    return ArbiterDecision(
        entry_id=ai_entry_key(ctx.entry),
        verdict=verdict,
        reason=f"LLM裁决失败: {error_msg}，使用保守策略",
        confidence=0.5,
        suggested_action="人工审核" if verdict == "pending" else "打回重翻",
        valid=False,
    )


def decide_without_arbiter(ctx: ArbitrationContext, *, strict_mode: bool) -> ArbiterDecision:
    """Decide an entry when model arbitration is disabled."""
    entry_id = ai_entry_id(ctx.entry)
    issues, refine, polish = ctx.original_issues, ctx.refine_result, ctx.polish_result
    has_errors = bool(substantive_errors(issues))
    semantic_decision = reviewed_decision(ctx)
    failed_stage = next(
        (
            value.note
            for value in (refine, polish)
            if value
            and value.confidence == 0
            and getattr(value, "review_status", "") != "needs_review"
            and getattr(value, "note", "")
        ),
        None,
    )

    if failed_stage:
        return ArbiterDecision(
            entry_id=entry_id,
            verdict="reject" if strict_mode else "pending",
            reason=failed_stage,
            confidence=0.0,
            suggested_action="人工审核" if not strict_mode else "打回重翻",
        )
    elif semantic_decision is not None:
        return semantic_decision
    elif issues and all(issue.issue_type in {"term_mismatch", "cross_entry_inconsistency"} for issue in issues):
        return ArbiterDecision(
            entry_id,
            "pending",
            "参考差异尚未取得综合判断，已保留译文",
            0.0,
            "待复核",
            review_status="needs_review",
            review_reason="参考差异尚未取得综合判断，已保留译文",
        )
    elif not issues:
        # 无问题 -> 通过
        return ArbiterDecision(
            entry_id=entry_id,
            verdict="pass",
            reason="无检测到的问题",
            confidence=1.0,
            suggested_action="无需操作",
        )
    elif refine and refine.confidence > 0.8 and not has_errors:
        # 修复信心度高且无error -> 通过
        return ArbiterDecision(
            entry_id=entry_id,
            verdict="pass",
            reason=f"修复信心度高({refine.confidence:.2f})",
            confidence=refine.confidence,
            suggested_action="接受修复后译文",
        )
    elif has_errors:
        # 有error -> 根据strict模式
        if strict_mode:
            return ArbiterDecision(
                entry_id=entry_id,
                verdict="reject",
                reason="存在未修复的严重问题",
                confidence=0.8,
                suggested_action="打回重翻",
            )
        else:
            return ArbiterDecision(
                entry_id=entry_id,
                verdict="pending",
                reason="存在需要关注的问题",
                confidence=0.6,
                suggested_action="人工审核",
            )
    else:
        # 只有warning -> pending
        return ArbiterDecision(
            entry_id=entry_id,
            verdict="pending",
            reason="存在警告级别的问题",
            confidence=0.7,
            suggested_action="人工审核",
        )
