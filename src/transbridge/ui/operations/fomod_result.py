# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project FOMOD reports into the operation result presentation contract."""

from dataclasses import asdict
import re

from transbridge.application.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)
from transbridge.application.fomod.coverage import summary_text
from transbridge.application.fomod.review import ReviewReport
from transbridge.application.nexus.fomod import build_summary


def valid_archive_digest(value) -> bool:
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _project_package(report, archives, published):
    """Keep the original display text separate from the compact release evidence."""
    review = getattr(report, "review", None)
    value = {}
    if review is not None or hasattr(report, "fomod_status"):
        if (
            not isinstance(review, ReviewReport)
            or review.status not in ("analysis", "review", "published")
            or getattr(report, "fomod_status", review.status) != review.status
        ):
            return {"fomod_status": "unknown", "fomod_summary": "无法确认审校结果，请重新检查译文。"}
        value["fomod_status"] = review.status
        value["fomod_summary"] = (
            "未找到生成的汉化包，请检查保存位置。"
            if review.status == "published" and not published
            else summary_text(review)
        )
    if len(archives) != 1 or not published:
        return value
    archive = published[0]
    source_run = dict(getattr(archive, "attributes", ())).get("run_id", report.run_id)
    if not valid_archive_digest(archive.fingerprint) or source_run != report.run_id:
        return value
    if review is not None:
        summary = build_summary(review, partial=report.outcome is OperationOutcome.PARTIAL)
        if summary is None:
            return value
        value["fomod"] = asdict(summary)
    value["archive_sha256"] = archive.fingerprint
    return value


def fomod_operation_result(report, *, history_failed=False):
    archives = tuple(item for item in report.artifacts if item.kind == "published-archive")
    published = tuple(item for item in archives if item.verified is True)
    artifacts = tuple(item.location for item in published)
    committed = report.outcome in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}
    diagnostics = report.diagnostics
    if history_failed:
        diagnostics = (
            *diagnostics,
            Diagnostic("FOMOD_HISTORY_SAVE_FAILED", "未能保存本次翻译记录。", severity=DiagnosticSeverity.WARNING),
        )
    return OperationResult(
        report.outcome,
        value=_project_package(report, archives, published) if committed else None,
        counts=OperationCounts(
            succeeded=max(int(report.outcome is OperationOutcome.PARTIAL), len(artifacts)) if committed else 0,
            failed=int(report.outcome in {OperationOutcome.FAILED, OperationOutcome.PARTIAL}),
            cancelled=int(report.outcome is OperationOutcome.CANCELLED),
        ),
        diagnostics=diagnostics,
        artifact_refs=artifacts if committed else (),
        run_id=report.run_id,
    )


def fomod_check_message(code):
    labels = {
        "FOMOD_OUTPUT_FORMAT_UNSUPPORTED": "请选择 ZIP 或 7Z 输出格式。",
        "FOMOD_CONFIG_INCOMPLETE": "请选择翻译语言和保存格式。",
        "FOMOD_OUTPUT_UNWRITABLE": "输出目录不存在或不可写，请选择其他输出位置。",
        "FOMOD_OUTPUT_IS_INPUT": "不能覆盖原文件，请换个文件名。",
        "FOMOD_OVERWRITE_CONFIRMATION_REQUIRED": "已有同名文件。请换个文件名，或选择替换已有文件。",
    }
    for prefix, archive in (("NEW", "要翻译的 MOD"), ("OLD", "以前的汉化包"), ("OLD_ORIGINAL", "以前的原版 MOD")):
        labels.update({
            f"FOMOD_{prefix}_ARCHIVE_UNREADABLE": f"无法读取{archive}，请重新选择文件。",
            f"FOMOD_{prefix}_ARCHIVE_EMPTY": f"{archive}为空，请重新选择。",
            f"FOMOD_{prefix}_ARCHIVE_POLICY_REJECTED": f"{archive}未通过安全检查，请检查压缩包里的文件。",
        })
    return labels.get(code, "无法读取安装包，请检查文件后重试。")


def stage_label(stage, *, preview):
    return {
        "discover": "正在检查安装包…",
        "extract": "正在解压…",
        "diff": "正在对比文件…",
        "migrate": "正在查找以前的翻译…",
        "translate": "正在读取插件…" if preview else "正在翻译插件…",
        "xml": "正在读取安装界面…" if preview else "正在翻译安装界面…",
        "filter": "正在检查打包内容…",
        "build": "正在打包…",
        "publish": "正在保存汉化包…",
    }.get(stage, "正在处理安装包…")
