# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench translation preferences and the scope shared by preview and launch."""

from dataclasses import replace
from functools import partial

from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.security import diagnostic_exception_text
from transbridge.application.translation.task_scope import TranslationScope
from transbridge.application.workbench_labels import resolve_label_id
from transbridge.config.translation_preferences import TERM_SOURCES
from transbridge.converter.context_categories import ALL_DISPLAY_CATEGORIES
from transbridge.converter.translation_entry import STAGE_LABELS

from .scope import TARGET_PROPERTIES
from .source_read import read_stable_scope
from .translation_endpoint import APPROVAL_PROPERTIES, describe_api, prepare_api, service_host

_FILTERS = {
    "stages": {"type": "array", "uniqueItems": True, "items": {"type": "integer", "enum": list(STAGE_LABELS)}},
    "labels": {
        "type": "array",
        "uniqueItems": True,
        "items": {"type": "string", "minLength": 1},
        "description": "Label IDs or unambiguous workbench names.",
    },
    "categories": {"type": "array", "uniqueItems": True, "items": {"enum": list(ALL_DISPLAY_CATEGORIES)}},
}
START_PROPERTIES = {
    **TARGET_PROPERTIES,
    **_FILTERS,
    "mode": {"enum": ["translate", "polish", "mixed"], "default": "translate"},
    "agent": {
        "enum": ["codex"],
        "description": "Use the signed-in local Codex for this task only. Omit to use the saved API.",
    },
    "profile": {"type": "string", "minLength": 1, "description": "Saved workflow name or ID for this mode."},
    "strategy": {"enum": ["proofread", "strict"], "description": "Polish mode only."},
    "intensity": {"enum": ["light", "medium", "heavy"], "description": "Polish mode only."},
}
_PATH = {"type": "string", "maxLength": 4096, "description": "Absolute local path, or empty to clear."}

ACTIONS = {
    "translation.config": Action(
        "Read the saved API, config revision, business settings, glossary and saved scope. "
        "saved_api.api_key_configured is null when credential storage cannot be checked.",
        {},
        write=False,
    ),
    "translation.set_config": Action(
        "Change shared defaults. A model alone edits the saved API "
        "model. Supply provider, base_url, model and confirmed=true together to set an endpoint. Changing a "
        "configured key's destination also requires config_revision and reuse_api_key=true. Never supply credentials.",
        {
            "provider": {"enum": ["openai_compatible", "anthropic"]},
            "base_url": {
                "type": "string",
                "maxLength": 4096,
                "description": "HTTPS, or HTTP on loopback. Empty pins the official Anthropic endpoint.",
            },
            "model": {"type": "string", "minLength": 1, "maxLength": 256},
            **APPROVAL_PROPERTIES,
            "temperature": {"type": "number", "minimum": 0, "maximum": 2},
            "max_tokens": {"type": "integer", "minimum": 0, "maximum": 1000000},
            "target_lang": {"type": "string", "minLength": 1},
        },
    ),
    "translation.set_terms": Action(
        "Set translation glossary priority or paths. No changes to formal terms or remote projects.",
        {
            "term_sources": {
                "type": "array",
                "items": {"enum": list(TERM_SOURCES)},
                "minItems": len(TERM_SOURCES),
                "maxItems": len(TERM_SOURCES),
                "uniqueItems": True,
            },
            "json_path": _PATH,
            "csv_path": _PATH,
            "excel_path": _PATH,
        },
    ),
    "translation.set_scope": Action(
        "Replace the workbench translation scope. Combine dimensions with AND and values with OR. "
        "An empty object selects all eligible entries.",
        _FILTERS,
    ),
    "translation.preview": Action(
        "Count entries eligible for translation.start with the same arguments. No model calls. "
        "Omit targets and filters to use the saved scope or mode defaults. Explicit filters apply only to this "
        "request and narrow any supplied row selection.",
        START_PROPERTIES,
        write=False,
    ),
}


def _filters(params, app):
    filters = {name: params[name] for name in _FILTERS if name in params}
    if "labels" in filters:
        library = app.label_library
        try:
            filters["labels"] = [
                label if label in library else resolve_label_id(library, label) for label in filters["labels"]
            ]
        except ValueError as exc:
            raise TaskError("INVALID_ARGUMENT", str(exc)) from exc
    return filters


def prepare_start(run, params: dict, ctx) -> tuple[dict, object]:
    """Keep row handles out of model arguments and preserve an explicitly empty target."""
    args = {name: params[name] for name in ("mode", "profile", "strategy", "intensity", "agent") if name in params}
    mode = args.get("mode", "translate")
    if mode != "polish" and ("strategy" in args or "intensity" in args):
        raise TaskError("INVALID_ARGUMENT", "strategy 和 intensity 仅适用于 polish 模式。")

    def capture(app):
        if app.collection is None:
            raise TaskError("SOURCE_REQUIRED", "当前没有打开的来源文件。")
        if app.collection is not ctx.captured_collection:
            raise TaskError("SOURCE_CHANGED", "当前来源已改变，原翻译范围已失效。")
        return app.collection, _filters(params, app)

    collection, filters = run.ui(capture)
    if filters or run.keys is not None:
        target = TranslationScope.from_filters(filters)
        if run.keys is not None:
            target = replace(target, preset="selection", selected_entry_ids=frozenset(k.serialize() for k in run.keys))
        args["target_scope"] = target
    elif params.get("scope") == "source":
        args["target_scope"] = TranslationScope.default_for_mode(mode)
    return args, collection


def execute(run, action: str, params: dict) -> Result:
    from .execution.translation_settings import TranslationSettings

    ctx = run.execution()
    settings = TranslationSettings(commit=run.commit)
    try:
        if action == "translation.preview":
            args, _ = prepare_start(run, params, ctx)
            result = read_stable_scope(
                run, lambda collection, _: settings.get_scope_preview(args, ctx, collection=collection)
            )
        elif action == "translation.set_scope":
            result = settings.set_scope(run.ui(lambda app: _filters(params, app)), ctx)
        elif action == "translation.config":
            result = settings.get_translation_config(params, ctx, describe_api=describe_api)
        elif action == "translation.set_config":
            updates = {key: value for key, value in params.items() if key not in APPROVAL_PROPERTIES}
            result = settings.set_translation_config(updates, prepare_api=partial(prepare_api, params=params))
        elif action == "translation.set_terms":
            for field in ("json_path", "csv_path", "excel_path"):
                if value := params.get(field, "").strip():
                    absolute_path(value)
            result = settings.set_term_config(params)
        else:
            raise TaskError("INVALID_ARGUMENT", "未知的翻译配置操作。")
    except (ValueError, OSError) as exc:
        raise TaskError("CONFIG_ERROR", diagnostic_exception_text(exc)) from exc

    if not result.success:
        if result.error_code == "CONFIG_LOAD_FAILED":
            raise TaskError(result.error_code, "无法读取当前翻译设置。")
        raise TaskError(result.error_code or "INVALID_ARGUMENT", result.message)
    data = result.data or {"unchanged": True}
    if action == "translation.config":
        data.update(data["saved_api"])
        remote = data["paratranz"]
        remote["base_url_host"] = service_host(remote.pop("api_url"))
        data["scope"] = run.ui(lambda app: app.translation_scope)
    return Result(data)
