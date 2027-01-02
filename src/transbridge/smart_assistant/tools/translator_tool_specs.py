# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Declarative translator tool descriptions, parameters and permission defaults."""

from transbridge.config.translation_preferences import TERM_SOURCES

_WORKFLOW_PROFILE = {
    "type": "str",
    "required": False,
    "description": "Saved desktop workflow name or ID with the same base mode; omit to use the mode preset",
}

_PARAM_SCHEMAS = {
    "start_translation": {
        "profile": _WORKFLOW_PROFILE,
        "mode": {
            "type": "str",
            "required": False,
            "description": "Translation mode: translate/polish/mixed; default translate",
        },
        "entry_ids": {
            "type": "list",
            "required": False,
            "description": "Explicit entry IDs; omit to use the saved translation scope or mode default",
        },
    },
    "start_polish": {
        "profile": _WORKFLOW_PROFILE,
        "entry_ids": {"type": "list", "required": False, "description": "Entry IDs to polish; omit to use the scope"},
        "scope": {
            "type": "str",
            "required": False,
            "description": "Use all to include every eligible translated stage within the configured scope",
        },
        "intensity": {
            "type": "str",
            "required": False,
            "description": "Override the saved polish intensity for this task: light/medium/heavy",
        },
        "strategy": {
            "type": "str",
            "required": False,
            "description": "Override the saved polish strategy for this task: proofread or strict",
        },
    },
    "stop_task": {
        "task_id": {
            "type": "str",
            "required": False,
            "description": "Session task ID; omit only for a unique active root task (plan children excluded)",
        },
        "all_tasks": {
            "type": "bool",
            "required": False,
            "description": "Explicitly target all active tasks in current session; never combine with task_id",
        },
        "action": {"type": "str", "required": False, "description": "Action: stop (default), pause, or resume"},
    },
    "get_task_status": {
        "task_id": {
            "type": "str",
            "required": False,
            "description": "Task ID; omitted returns summaries for all tasks",
        },
    },
    "get_task_result": {
        "result_id": {
            "type": "str",
            "required": False,
            "description": "Durable result ID; omit to list session results",
        },
    },
    "merge_task_result": {
        "result_id": {
            "type": "str",
            "required": True,
            "description": "Saved task result ID; never repeats computation or remote reads",
        },
        "policy": {
            "type": "str",
            "required": False,
            "description": "Conflict policy: keep_current/prefer_incoming/defer; default is the frozen AI preference",
        },
    },
    # Story 09: 翻译配置
    "get_translation_config": {},
    "set_translation_config": {
        "provider": {
            "type": "str",
            "required": False,
            "description": "openai_compatible or anthropic; supply together with base_url and model",
            "enum": ["openai_compatible", "anthropic"],
        },
        "base_url": {
            "type": "str",
            "required": False,
            "description": "Must be provided together with provider and model",
        },
        "model": {"type": "str", "required": False, "description": "Model name"},
        "temperature": {"type": "float", "min": 0, "max": 2, "description": "Temperature, up to two decimal places"},
        "max_tokens": {"type": "int", "min": 0, "max": 1000000, "description": "Output token limit, 0=auto"},
        "target_lang": {"type": "str", "required": False, "description": "Target language code"},
    },
    "set_scope": {
        "stages": {"type": "list", "required": False, "description": "Target stages"},
        "labels": {"type": "list", "required": False, "description": "Target labels"},
        "categories": {"type": "list", "required": False, "description": "Target categories"},
    },
    "get_scope_preview": {
        "profile": _WORKFLOW_PROFILE,
        "mode": {"type": "str", "required": False, "description": "translate (default), mixed, or polish"},
        "entry_ids": {"type": "list", "required": False, "description": "Explicit target IDs, as at launch"},
        "scope": {"type": "str", "required": False, "description": "For polish, all selects all eligible stages"},
    },
    # Story 24: 术语配置
    "set_term_config": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "term_sources": {
                "type": "array",
                "description": "All five sources in priority order, once each",
                "minItems": len(TERM_SOURCES),
                "maxItems": len(TERM_SOURCES),
                "uniqueItems": True,
                "items": {"type": "string", "enum": list(TERM_SOURCES)},
            },
            "json_path": {"type": "string", "description": "Local JSON glossary path"},
            "csv_path": {"type": "string", "description": "Local CSV glossary path"},
            "excel_path": {"type": "string", "description": "Local Excel glossary path"},
        },
    },
}


def translator_tool_specs() -> list[dict]:
    return [
        {
            "name": "start_translation",
            "display_name": "启动翻译",
            "description": (
                "①Start an AI translation background task. ②Arguments: mode=translate (default)/polish/mixed, "
                "optional entry_ids; omit to use the saved scope. Without a saved scope, translate uses stage 0, "
                "polish uses stages 1/2/3/5, and mixed applies the configured action rules to all eligible stages. "
                "③Returns {task_id, mode}. "
                "④Rules: inspect get_translation_config first. Codex uses ChatGPT login. "
                "Other providers require an API key. "
                "parallel tasks are allowed."
            ),
            "permission": "write",
            "is_long_running": True,
            "require_confirmation": True,
            "parameters": _PARAM_SCHEMAS.get("start_translation", {}),
        },
        {
            "name": "start_polish",
            "display_name": "启动校对",
            "description": (
                "①Start an AI proofreading background task. ②Optional entry_ids or the saved translation scope. "
                "Default stages 1/2/3/5; scope=all includes all eligible stages within the saved scope. "
                "intensity=light/medium/heavy, "
                "strategy=proofread/strict. "
                "③Returns {task_id, strategy, intensity, scope, entry_count}. "
                "Omitted intensity and strategy use the saved desktop polish preset."
            ),
            "permission": "write",
            "is_long_running": True,
            "require_confirmation": True,
            "parameters": _PARAM_SCHEMAS.get("start_polish", {}),
        },
        {
            "name": "stop_task",
            "display_name": "停止/暂停/恢复",
            "description": (
                "①Stop, pause, or resume background tasks in the current session. "
                "②Optional task_id selects one task; omit only when there is one active root task. "
                "Children of an active plan are controlled through that plan unless explicitly selected. "
                "Use all_tasks=true only when the user explicitly requests all tasks; "
                "action=stop (default)/pause/resume. ③Returns affected_task_ids, action and task_states. "
                "④A cancelling task has received the signal but has not stopped yet. "
                "Narrow stop needs no additional confirmation; batch/pause/resume require confirmation."
            ),
            "permission": "write",
            "require_confirmation": False,
            "parameters": _PARAM_SCHEMAS.get("stop_task", {}),
        },
        {
            "name": "get_task_status",
            "display_name": "查询任务状态",
            "description": (
                "①Query task progress. ②Optional task_id. ③One task returns "
                "{task_id,status,progress{current,total,message},created_at,metadata}; all tasks return "
                "{active_count,total_count,tasks[{task_id,status,metadata}]}. ④status is "
                "queued/running/paused/cancelling/cancelled/completed/failed."
            ),
            "permission": "read",
            "parameters": _PARAM_SCHEMAS.get("get_task_status", {}),
        },
        {
            "name": "get_task_result",
            "display_name": "查询任务成果",
            "description": "Read saved task results and per-entry evidence in the current caller session.",
            "permission": "read",
            "request_scope": "target",
            "parameters": _PARAM_SCHEMAS["get_task_result"],
        },
        {
            "name": "merge_task_result",
            "display_name": "重新合入任务成果",
            "description": (
                "Apply saved translation candidates owned by this session to their original project version "
                "without repeating computation."
            ),
            "permission": "write",
            "require_confirmation": True,
            "parameters": _PARAM_SCHEMAS["merge_task_result"],
        },
        # Story 09: 翻译配置
        {
            "name": "get_translation_config",
            "display_name": "翻译配置",
            "description": (
                "①Return the effective translation workflow configuration. ②No arguments. "
                "③Returns provider, model, api_key_required, base_url_host and config_revision. "
                "④Rule: never returns plaintext credentials."
            ),
            "permission": "read",
            "parameters": _PARAM_SCHEMAS.get("get_translation_config", {}),
        },
        {
            "name": "set_translation_config",
            "display_name": "设置翻译配置",
            "description": (
                "①Update API settings and shared preferences. If Codex is selected, it stays active. "
                "②Supply provider/base_url/model together. "
                "temperature/max_tokens/target_lang are optional. "
                "③Returns changed_fields/config_revision."
            ),
            "permission": "write",
            "parameters": _PARAM_SCHEMAS.get("set_translation_config", {}),
        },
        {
            "name": "set_scope",
            "display_name": "设置作用域",
            "description": (
                "①Set the default translation scope used by start_translation without entry_ids. "
                "②Arguments: stages, "
                "labels, categories. ③Returns a scope snapshot. ④Rules: AND across "
                "dimensions, OR within one. Verify labels/categories with list_labels/get_statistics."
            ),
            "permission": "write",
            "parameters": _PARAM_SCHEMAS.get("set_scope", {}),
        },
        {
            "name": "get_scope_preview",
            "display_name": "作用域预览",
            "description": (
                "①Preview the actual task range. ②Optional mode, entry_ids and polish scope. ③Returns "
                "{matched,total,scope{stages,labels,categories}}. "
                "④Defaults: translate uses stage 0, polish uses stages 1/2/3/5, mixed applies configured rules "
                "to all eligible stages. Explicit entry_ids select those identities. Use after set_scope to verify."
            ),
            "permission": "read",
            "parameters": _PARAM_SCHEMAS.get("get_scope_preview", {}),
        },
        {
            "name": "set_term_config",
            "display_name": "术语配置",
            "description": (
                "①Set terminology-source priority and local paths. ②Arguments: ordered term_sources "
                "(dynamic/paratranz/json/csv/excel), json_path, csv_path, excel_path. "
                "③Returns {changed}. ④Rules: inspect get_translation_config first. "
                "To reorder, include each of the five sources exactly once."
            ),
            "permission": "write",
            "parameters": _PARAM_SCHEMAS.get("set_term_config", {}),
        },
    ]
