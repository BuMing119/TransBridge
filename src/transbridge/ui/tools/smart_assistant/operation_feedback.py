# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Business outcomes for confirmation cards. Raw receipts belong to the conversation model."""

from transbridge.application.assistant_feedback import WRITE_UNKNOWN, Failure, failure_text

from .change_preview_view import entry_label


def operation_feedback(result) -> tuple[str, str]:
    data = result.data if isinstance(result.data, dict) else {}
    code = getattr(result, "error_code", None)
    if data.get("status") == "cancelled":
        return "cancelled", "操作已取消。"
    if data.get("status") == "declined" or code == "CONFIRMATION_DENIED":
        return "declined", "你已拒绝这项操作，未执行。"
    if code == "NEXUS_RELEASE_UNVERIFIED":
        return "unknown", "发布结果待核实，请先查阅发布记录，勿重新上传。"
    if code == "TASK_SCOPE_CHANGED":
        return "unknown", "操作已结束，请切回原工程或账号核实结果。"
    if data.get("action") == "nexus.publish":
        if code == "TASK_CANCELLED":
            return "cancelled", "发布已取消。"
        if getattr(result, "partial", False):
            return "partial", "文件已发布，附加操作尚未完成，请勿重新上传。"
    if code == "OUTCOME_UNKNOWN" or data.get("status") == "outcome_unknown":
        return "unknown", WRITE_UNKNOWN
    if code == "RESULT_UNAVAILABLE":
        return "unknown", "未收到操作结果，请查看操作记录。"
    if code == "EDIT_REVIEW_STALE" or data.get("status") == "edit_stale":
        changed = [
            entry_label(item["entry_id"])
            for item in getattr(result, "failed_items", None) or data.get("failed_items") or ()
            if item.get("status") == "changed" and isinstance(item.get("entry_id"), str)
        ]
        where = "、".join(changed) or "词条"
        return "", f"{where}已改动，未提交本批修改，请重新核对。"
    if getattr(result, "partial", False):
        return "partial", "仅完成了部分操作，请查看操作记录。"
    if not result.success:
        category = getattr(result, "error_category", None)
        if category == "permission":
            return "", failure_text(Failure.DENIED)
        if category == "auth":
            return "", "服务未能验证账户，请检查连接设置。"
        if category == "network":
            return "", "网络连接中断，操作未完成，请查看操作记录。"
        return "", "操作未完成，请查看操作记录。"
    if data.get("task_id"):
        return "started", "任务已启动。"
    count = data.get("updated_count")
    if type(count) is int and count >= 0:
        return "", f"已更新 {count} 条词条。"
    return "", "操作已完成。"
