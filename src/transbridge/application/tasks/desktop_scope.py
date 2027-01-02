# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Origin and visibility of desktop and workbench tasks."""

WORKBENCH_OWNER = "workbench"


def is_workbench_origin(origin: str | None) -> bool:
    """Keep archived Codex results under the same restrictions without aliasing owners."""
    return origin in (WORKBENCH_OWNER, "codex")


def is_retired_entrypoint(entrypoint: str | None) -> bool:
    """Keep archived results readable without replaying jobs whose request context is gone."""
    return entrypoint in ("smart-assistant", "assistant", "graph")


def task_origin(context) -> str:
    """Use the exact reserved owner when recording or checking a session."""
    owner = getattr(context, "owner_id", None)
    return owner if is_workbench_origin(owner) else "gui"


def require_task_owner(record, context) -> None:
    origin = task_origin(context)
    if (
        record.get("origin") != origin
        or (is_workbench_origin(origin) and record.get("entrypoint", origin) != origin)
        or record.get("owner_id") != context.owner_id
        or record.get("session_id") != context.session_id
    ):
        raise ValueError("成果不属于当前调用者会话。")
    # A workbench connection is strictly project/variant bound.
    if is_workbench_origin(origin) and (
        not context.session_id
        or not context.project_id
        or not context.variant_id
        or record.get("project_id") != context.project_id
        or record.get("variant_id") != context.variant_id
    ):
        raise ValueError("成果不属于当前工程和翻译版本。")
