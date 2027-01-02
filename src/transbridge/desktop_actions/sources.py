# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Parse local sources and import translations through the desktop project commands."""

from transbridge.application.io.open_translation_file import OpenFileError
from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.security import diagnostic_exception_text

from .paths import file_request

_PATH = {
    "type": "string",
    "minLength": 1,
    "maxLength": 4096,
    "description": "Absolute local path to ESP/ESM/ESL, EET, ESP-ESM Translator or xTranslator XML, SST or JSON.",
}
_FORMAT = {
    "type": "string",
    "enum": ["auto", "paratranz", "dsd"],
    "default": "auto",
    "description": "Choose an explicit JSON format when detection is ambiguous.",
}
ACTIONS = {
    "sources.inspect": Action(
        "Parse one source and report format, label and entry count without registering it or applying a dictionary.",
        {"path": _PATH, "format": _FORMAT},
        ("path",),
        write=False,
        inputs=("path",),
    ),
    "sources.register": Action(
        "Register and activate a source in this project, including its first source. "
        "Keep native write-back data. Re-read the workbench state and row references after activation.",
        {"path": _PATH, "format": _FORMAT},
        ("path",),
        inputs=("path",),
    ),
    "sources.append": Action(
        "Import matching translations into the current source, preserving protected entries. "
        "Does not add a source. TransBridge JSON is accepted only here.",
        {
            "path": _PATH,
            "format": {**_FORMAT, "enum": [*_FORMAT["enum"], "transbridge"]},
            "replace_existing": {
                "type": "boolean",
                "default": False,
                "description": "Only replace existing translations when explicitly requested.",
            },
        },
        ("path",),
        inputs=("path",),
    ),
}


def execute(run, action: str, params: dict) -> Result:
    from transbridge.smart_assistant.tools.file_input_access import authorized_input_path

    from .source_import import SOURCE_TYPES, run_file_operation

    if action not in ACTIONS:
        raise TaskError("INVALID_ARGUMENT", "未知来源操作。")
    path = absolute_path(params["path"])
    file_type = SOURCE_TYPES.get(path.suffix.lower())
    if file_type is None:
        raise TaskError("SOURCE_FILE_REQUIRED", "不支持该扩展名，仅支持插件、EET、XML、SST 和 JSON。")
    if not path.is_file():
        raise TaskError("SOURCE_FILE_REQUIRED", "来源文件不存在或不可访问。")
    register = action == "sources.register"
    append = action == "sources.append"
    execution = run.execution(transition=register)
    execution.request_context = file_request(execution.request_context, path.parent)
    options = {**params, "action": "append" if append else "create_slot"}
    if options.get("format") == "auto":
        del options["format"]
    try:
        resolved = authorized_input_path(execution, path, plugin=file_type == "esp")
        run.progress("正在匹配当前来源的译文" if append else "正在解析翻译文件")
        result = run_file_operation(
            file_type,
            str(resolved),
            options,
            execution,
            inspect_only=action == "sources.inspect",
            registration=run.registration if register else None,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        run.check()
        if isinstance(exc, OpenFileError):
            code = exc.diagnostics[0].code if exc.diagnostics else "SOURCE_OPEN_FAILED"
            raise TaskError(code, exc.reason) from exc
        message = diagnostic_exception_text(exc).replace(str(path), path.name)
        raise TaskError(getattr(exc, "code", "SOURCE_IMPORT_FAILED"), f"文件操作失败：{message}") from exc
    if not result.success:
        raise TaskError(result.error_code or "SOURCE_IMPORT_FAILED", result.message)
    data = {key: value for key, value in result.data.items() if key != "action"}
    return Result({**data, "warnings": result.warnings or []})
