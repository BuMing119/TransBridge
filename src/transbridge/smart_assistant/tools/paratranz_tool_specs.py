# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Declarative paratranz tool descriptions, parameters and permission defaults."""

from transbridge.paratranz.management_queries import HISTORY_LAST_PAGE

_FILE_PARAMETERS = {
    "mode": {
        "type": "str",
        "required": True,
        "description": (
            "Desktop upload mode: orig_only, trans_safe, trans_force, both or trans_fill_empty. "
            "trans_fill_empty safely imports nonblank local text only for matches read as blank on the server."
        ),
    },
    "source_ids": {
        "type": "list",
        "required": False,
        "description": "Registered sources; defaults to the active plugin",
    },
    "categorized": {
        "type": "bool",
        "required": False,
        "description": "Use the desktop category layout; defaults to ordinary plugin files",
    },
    "project_id": {"type": "int", "required": False, "description": "Remote project; defaults to the current binding"},
}
_PARAM_SCHEMAS = {
    "list_projects": {
        "uid": {
            "type": "str",
            "required": False,
            "enum": ["my", ""],
            "description": 'Pass "my" to list my projects (default), or "" to list all projects',
        },
    },
    "get_project_info": {
        "project_id": {
            "type": "str",
            "required": False,
            "description": "Project ID (uses the current project binding when omitted)",
        },
    },
    "download_entries": {
        "project_id": {
            "type": "str",
            "required": False,
            "description": "Project ID (uses the current project binding when omitted)",
        },
        "source_ids": {
            "type": "list",
            "required": False,
            "description": "Registered source IDs to download; defaults to the currently active plugin",
        },
    },
    "export_artifact": {
        "action": {
            "type": "str",
            "required": False,
            "enum": ["trigger", "download"],
            "default": "trigger",
            "description": "trigger creates an export (default); download saves the existing ZIP.",
        },
        "output_path": {
            "type": "str",
            "required": False,
            "description": "Suggested desktop ZIP name. A granted output path is required for headless downloads.",
        },
        "project_id": {
            "type": "str",
            "required": False,
            "description": "Project ID (uses the current project binding when omitted)",
        },
    },
    "get_upload_history": {
        "project_id": {
            "type": "str",
            "required": False,
            "description": "Project ID (uses the current project binding when omitted)",
        },
        "page": {
            "type": "int",
            "required": False,
            "min": 1,
            "max": HISTORY_LAST_PAGE,
            "default": 1,
            "description": "History page (1–9999, default 1); 50 revisions per page.",
        },
    },
    "switch_paratranz_project": {
        "project_id": {"type": "int", "required": True, "description": "Target project ID"},
    },
}


def paratranz_tool_specs() -> list[dict]:
    return [
        {
            "name": "list_projects",
            "display_name": "列出项目",
            "description": (
                '①List ParaTranz projects. ②Parameters: uid ("my" lists only my projects '
                'and is the default; "" lists '
                "all projects). Read-only. ③Returns: {projects:[{id,name,visibility}]}. "
                "Rule: use get_project_info to "
                "inspect a single project."
            ),
            "permission": "read",
            "parameters": _PARAM_SCHEMAS.get("list_projects", {}),
        },
        {
            "name": "get_project_info",
            "display_name": "项目信息",
            "description": (
                "①Get detailed project information. ②Parameters: project_id "
                "(optional; uses the current project binding "
                "when omitted). Read-only. ③Returns: {id,name,visibility,member_count}. "
                "Rule: use this tool for details "
                "about a specific project or member_count; use get_paratranz_project "
                "for a quick lookup of the project "
                "binding."
            ),
            "permission": "read",
            "parameters": _PARAM_SCHEMAS.get("get_project_info", {}),
        },
        {
            "name": "compare_with_remote",
            "display_name": "比较上传文件",
            "description": (
                "Preview upload differences for whole plugin files. Returns source_id, file_key, path, "
                "existence, source changes, key renames and translation change counts. Read only."
            ),
            "permission": "read",
            "parameters": {
                **_FILE_PARAMETERS,
                "file_keys": {
                    "type": "list",
                    "required": False,
                    "description": "Files to compare; defaults to all files of the selected sources",
                },
            },
        },
        {
            "name": "upload_entries",
            "display_name": "上传工程文件",
            "description": (
                "Publish explicitly selected complete project files using the desktop file upload workflow. "
                "Use file_keys from compare_with_remote with the same remote target, layout, sources and mode. "
                "trans_force overwrites differing nonblank translations. Requires confirmation. "
                "Returns file counts and details."
            ),
            "permission": "write",
            "is_long_running": True,
            "require_confirmation": True,
            "parameters": {
                **_FILE_PARAMETERS,
                "file_keys": {
                    "type": "list",
                    "required": True,
                    "description": "Exact file keys authorized for upload",
                },
            },
        },
        {
            "name": "download_entries",
            "display_name": "下载条目",
            "description": (
                "Download all files under the selected plugin directories, match local entries, and save "
                "translations directly using the same project workflow as the GUI. project_id is optional; "
                "source_ids selects registered sources and defaults to the active plugin. Returns updated_count, "
                "unchanged_count, pending_count, source_ids and retryable. Does not create local source entries. "
                "There is no 2000-entry pagination limit or saved result_id. At 50 or more selected remote files, "
                "this triggers a fresh project export (requires "
                "ParaTranz admin permission), downloads its ZIP and matches only the selected files. Otherwise "
                "files are downloaded individually. Export failure is reported without using a stale ZIP. "
                "ZIP and extracted files are removed after reading; in-memory download content is cleared "
                "when this call ends; do not call get_task_result or merge_task_result for this operation. "
                "Unresolved translations keep their local content. Write permission and confirmation required."
            ),
            "permission": "write",
            "is_long_running": True,
            "require_confirmation": True,
            "parameters": _PARAM_SCHEMAS.get("download_entries", {}),
        },
        {
            "name": "export_artifact",
            "display_name": "导出工件",
            "description": (
                "Trigger a new ParaTranz export or download the existing ZIP. "
                "The default trigger action returns fresh artifact metadata or the pending job. "
                "Download saves the existing ZIP without triggering an export. The desktop user selects the file. "
                "Headless downloads require an authorized output_path. "
                "Both actions require write permission and confirmation."
            ),
            "permission": "write",
            "is_long_running": True,
            "require_confirmation": True,
            "parameters": _PARAM_SCHEMAS.get("export_artifact", {}),
        },
        {
            "name": "get_upload_history",
            "display_name": "上传历史",
            "description": (
                "①Get the upload history for a ParaTranz project. "
                "②Parameters: project_id (optional), page (default 1). "
                "Read-only. ③Returns {history} containing remote file revisions with time, "
                "filename, operation, user and insert/update/remove counts."
            ),
            "permission": "read",
            "parameters": _PARAM_SCHEMAS.get("get_upload_history", {}),
        },
        # Story 15: 项目查询与切换
        {
            "name": "get_paratranz_project",
            "display_name": "PT同步目标",
            "description": (
                "①Get the ParaTranz synchronization target bound to the current local project. ②No parameters. "
                "Local read, works offline. ③Returns {id,name,status,reason,local_project_id,local_project_name}, "
                "or {selected_project:null} "
                "when no project is bound. Rule: use "
                "get_project_info for details about a specific project or member_count."
            ),
            "permission": "read",
            "parameters": _PARAM_SCHEMAS.get("get_paratranz_project", {}),
        },
        {
            "name": "switch_paratranz_project",
            "display_name": "绑定PT同步目标",
            "description": (
                "①Explicitly bind a ParaTranz project as the default synchronization target for the current local "
                "project. ②Parameters: project_id (required int from the signed-in account's projects). "
                "Write permission. ③Returns: "
                "{id,name,visibility}. Rules: a local project must already exist; "
                "browsing the management page does "
                "not change the binding; local translation data remains unchanged when switching bindings."
            ),
            "permission": "write",
            "parameters": _PARAM_SCHEMAS.get("switch_paratranz_project", {}),
        },
    ]
