# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""User-facing completion receipts, separate from technical diagnostics."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from transbridge.application.contracts import OperationResult
from transbridge.application.tasks import JobState

from .runtime_adapter import operation_object_results

_REASONS = {
    "TRANSFER_FILES_CHANGED": "所选插件或输出文件已变化，请核对文件后重新导出。",
    "TARGET_FINGERPRINT_CONFLICT": "输出文件已变化，请核对当前文件后再决定是否替换。",
    "TARGET_PATH_CHANGED": "输出位置已变化，请重新选择保存位置。",
    "PERMISSION_DENIED": "无法写入输出位置，请关闭占用文件的程序并检查目录权限。",
    "DISK_FULL": "输出位置空间不足，请释放空间或选择其他位置。",
    "PUBLISH_IO_FAILED": "无法完成写入，请检查输出目录和文件是否可访问。",
    "BATCH_OUTPUT_CONFLICT": "多个来源的输出位置重叠，请分别选择不同的目录。",
    "WRITE_SOURCE_INCOMPLETE": "来源不完整，请补齐原文件和译文后重新导出。",
    "RENDER_FAILED": "生成文件失败，请检查来源与词条是否匹配。",
    "WRITE_DENIED": "无法写入输出位置，请检查文件权限或选择其他位置。",
    "FIDELITY_MISMATCH": "写出的内容与预期不符，请检查输出文件。",
    "ROLLBACK_FAILED": "恢复旧文件失败，请保留恢复目录。",
    "FOMOD_CHECK_FAILED": "未能检查完安装包。",
    "FOMOD_REVIEW_STALE": "安装包、打包内容或语言已更改，请重新预览。",
    "FOMOD_INPUT_CHANGED": "安装包已更改，请重新选择文件。",
    "FOMOD_XML_PARSE_FAILED": "无法读取新版安装界面，请检查 XML 文件是否完整。",
    "FOMOD_ROOT_CONFIRMATION_REQUIRED": "发现多个安装目录，请检查压缩包内的文件夹。",
    "FOMOD_HISTORY_SAVE_FAILED": "未能保存翻译记录，关闭窗口后无法再查看本次翻译。",
    "WRITE_BATCH_INCOMPLETE": "部分文件未能导出，请核对文件列表。",
}
_OBJECT_LABELS = {
    "succeeded": "已完成",
    "failed": "未能导出",
    "cancelled": "已取消",
    "skipped": "已跳过",
    "unknown": "待核实",
}


@dataclass(frozen=True, slots=True)
class ExecutionReceipt:
    status: str
    text: str
    details: str


def execution_receipt(
    activity, result: OperationResult | None, *, label: str, is_batch: bool | None, show_transfer_counts: bool = True
) -> ExecutionReceipt:
    status = {
        JobState.FAILED: "failed",
        JobState.CANCELLED: "cancelled",
    }.get(activity.state, result.outcome.value if result is not None else "unknown")
    headings = {
        "completed": f"{label}完成。",
        "partial": f"{label}部分完成。",
        "failed": f"{label}失败。",
        "cancelled": f"{label}已取消。",
        "unknown": f"{label}结果待核实。",
    }
    lines = [headings[status]]
    details = [f"任务 ID：{activity.run_id}", f"状态：{activity.state.value}"]
    if result is None:
        lines.append("未能读取结果，请先核对目标内容。")
        details.extend(item.code for item in activity.diagnostic_refs)
    else:
        value = result.value if isinstance(result.value, dict) else {}
        if status in {"completed", "partial"} and value.get("fomod_summary"):
            if status == "completed":
                lines.clear()
            lines.append(value["fomod_summary"])
        report = value.get("transfer_report")
        if isinstance(report, dict):
            if status == "completed" and show_transfer_counts:
                lines.append(
                    f"已套用 {report.get('writable_count', 0)} 条译文，目标保留 {report.get('preserved_count', 0)} 条。"
                )
            elif status != "completed":
                lines.append("套用未完整完成，请检查已产生文件。")
            for issue in report.get("issues", ()):
                if isinstance(issue, dict):
                    original = str(issue.get("original", ""))
                    excerpt = original[:120] + ("…" if len(original) > 120 else "")
                    details.append(f"{issue.get('key', '')} · 原文 {excerpt!r}：{issue.get('message', '')}")
        objects = operation_object_results(result)
        if not is_batch:
            is_batch = (
                value.get("is_batch")
                or len(objects) > 1
                or any(item.code == "WRITE_BATCH_RESULTS" for item in result.diagnostics)
            )
        counts = Counter(item.status.value for item in objects)
        if counts["unknown"] and status == "failed":
            status = "unknown"
            lines[0] = headings[status]
        if is_batch and objects:
            lines.append(
                "，".join(
                    f"{name} {counts[key]} 个{'文件' if key == 'succeeded' else ''}"
                    for key, name in _OBJECT_LABELS.items()
                    if counts[key]
                )
                + "。"
            )
        if any(item.code in {"DURABILITY_FAILED", "DIRECTORY_FSYNC_FAILED"} for item in result.diagnostics):
            lines.append("文件已写出，但未能确认已安全保存。请先核对输出文件。")
        elif counts["unknown"]:
            lines.append("请先核对输出文件。")
            if not is_batch:
                lines.extend(item.object_ref for item in objects if item.status.value == "unknown")
        object_codes = {item.code for item in objects if is_batch and item.status.value == "failed"}
        for diagnostic in result.diagnostics:
            reason = _REASONS.get(diagnostic.code)
            if reason and reason not in lines and diagnostic.code not in object_codes:
                lines.append(reason)
        if is_batch:
            for item in objects:
                reason = ""
                if item.status.value == "failed":
                    reason = _REASONS.get(item.code, "请核对来源文件和输出位置。")
                lines.append(
                    f"{item.object_ref}：{_OBJECT_LABELS[item.status.value]}" + (f"。{reason}" if reason else "")
                )
        if result.artifact_refs:
            listed = {Path(item.object_ref) for item in objects} if is_batch else set()
            remaining = tuple(path for path in result.artifact_refs if Path(path) not in listed)
            if remaining:
                lines.append("已输出文件：" if status == "completed" else "已产生文件：")
                lines.extend(remaining)
        backup_paths = tuple(value.get("backup_paths", ()))
        if value.get("backup_path"):
            backup_paths = (*backup_paths, value["backup_path"])
        if backup_paths:
            lines.append("备份文件：")
            lines.extend(backup_paths)
        for diagnostic in result.diagnostics:
            if backup := dict(diagnostic.details).get("backup_path"):
                lines.append(f"备份文件：{backup}")
            recovery = dict(diagnostic.details).get("recovery_directory")
            if recovery:
                lines.append(f"恢复目录：{recovery}")
            details.append(f"{diagnostic.code}：{diagnostic.message}")
        details.extend(f"{item.object_ref}：{item.code}" for item in objects if item.code)
    return ExecutionReceipt(status, "\n".join(lines), "\n".join(details))
