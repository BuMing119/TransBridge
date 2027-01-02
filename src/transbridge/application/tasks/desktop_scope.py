# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Origin and visibility of translation tasks launched from a desktop conversation."""


def task_origin(context) -> str:
    """Only the workbench bridge supplies the reserved Codex owner."""
    return "codex" if getattr(context, "owner_id", None) == "codex" else "smart-assistant"


def require_task_owner(record, context) -> None:
    origin = task_origin(context)
    if (
        record.get("origin") != origin
        or record.get("owner_id") != context.owner_id
        or record.get("session_id") != context.session_id
    ):
        raise ValueError("成果不属于当前调用者会话。")
    # Assistant history spans its session. An external launch is strictly project/variant bound.
    if origin == "codex" and (
        not context.session_id
        or not context.project_id
        or not context.variant_id
        or record.get("project_id") != context.project_id
        or record.get("variant_id") != context.variant_id
    ):
        raise ValueError("成果不属于当前工程和翻译版本。")
