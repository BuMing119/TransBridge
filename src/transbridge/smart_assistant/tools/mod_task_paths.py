# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve mod task paths without extending a card approval to sibling files."""

from pathlib import Path

from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.types import TaskError

from .file_input_access import authorized_input_path
from .file_undo_capture import authorize_file_outputs


def authorize_task_paths(spec, args: dict, ctx) -> dict:
    """Keep the original invocation intact for confirmation and request bookkeeping."""
    request = getattr(ctx, "request_context", None) or getattr(ctx, "runtime_context", None)
    roots = getattr(request, "authorized_roots", ()) or getattr(ctx, "authorized_roots", ())
    confirmed = getattr(ctx, "confirmed_task_paths", None) == (spec.name, args)

    def resolve(value: str, *, output: bool) -> str:
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise RequestError("PATH_GRANT_INVALID", "请提供有效的文件或目录路径。")
        try:
            if roots:
                path = authorize_file_outputs(ctx, [value])[0] if output else authorized_input_path(ctx, value)
            else:
                if not confirmed:
                    raise RequestError("PATH_GRANT_REQUIRED", "请先确认本次操作使用的文件和保存位置。")
                path = Path(value)
                if path.drive.startswith("\\\\"):
                    raise RequestError("PATH_UNSAFE", "请使用本机文件或目录的绝对路径。")
            path = absolute_path(path)
            if not output and not path.is_file():
                raise RequestError("PATH_NOT_FOUND", "找不到要读取的文件，请核对文件路径。")
            return str(path)
        except TaskError as exc:
            raise RequestError(exc.code, exc.message) from exc
        except (OSError, RuntimeError) as exc:
            raise RequestError("PATH_GRANT_INVALID", "无法安全解析路径，请核对文件及授权目录。") from exc

    normalized = dict(args)
    for key in (*spec.input_paths, *spec.output_paths):
        if key not in args:
            continue
        output = key in spec.output_paths
        value = args[key]
        if isinstance(value, list):
            normalized[key] = [resolve(item, output=output) for item in value]
        else:
            normalized[key] = resolve(value, output=output)
    return normalized
