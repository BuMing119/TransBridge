# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Find a window and verify a single new launch without running user code."""

from time import monotonic, sleep

from .protocol import WorkbenchError
from .window_readiness import WindowIssue

_READY_TIMEOUT = 10.0
_TARGET = ("project_id", "project", "variant_id", "variant", "source")
_WINDOW = ("window_id", *_TARGET, "error")
_SNAPSHOT = (*_TARGET, "source_id", "selected_count", "editable", "knowledge_dir", "target_id", "dirty", "ready")


def _summaries(windows):
    # Discovery records include a private ticket. Never serialize the whole record.
    return [{key: window[key] for key in _WINDOW} for window in windows]


def _matches(windows, *, window_id, criteria, allow_mismatch):
    if window_id is not None:
        return [window for window in windows if window["window_id"] == window_id]
    if allow_mismatch and len(windows) == 1:
        return windows
    return [window for window in windows if all(window[key] == name for key, name in criteria.items())]


def _choose(matches):
    if not matches:
        raise WorkbenchError("NO_MATCHING_WINDOW", "没有窗口符合全部条件。")
    if len(matches) != 1:
        raise WorkbenchError("AMBIGUOUS_WINDOW", "多个窗口符合条件。")
    if error := matches[0]["error"]:
        raise WorkbenchError("WINDOW_NOT_READY", error)
    return matches[0]


def _snapshot(context):
    for attempt in range(3):
        try:
            return context.snapshot()
        except WorkbenchError as error:
            if attempt == 2 or error.code not in {"BUSY", "VIEW_CHANGED", "READ_STALE", "QUERY_PENDING"}:
                raise
            sleep(0.1)


def _connect(window, criteria):
    from . import connect
    from ._pipe import validate_launch_id
    from ._rendezvous import request_session
    from ._reservation import abandon

    # A lost response could already have created a launch. Never repeat the request.
    launch_id = request_session(window)
    validate_launch_id(launch_id)
    if launch_id in (window["window_id"], window["ticket"]):
        raise WorkbenchError("INVALID_RESPONSE", "工作台没有返回独立的连接标识。")
    try:
        with connect(launch_id) as client:
            state = _snapshot(client.context)
        if any((state.get(key) or "") != (window[key] or "") for key in _TARGET):
            raise WorkbenchError("TARGET_CHANGED", "连接期间工作台目标已改变。")
    except BaseException:
        abandon(window["window_id"], launch_id)
        raise
    result = {key: state.get(key) for key in _SNAPSHOT}
    result.update(window_id=window["window_id"], launch_id=launch_id)
    for key, name in criteria.items():
        result[f"{key}_match"] = state.get(key) == name
        if not result[f"{key}_match"]:
            result["warning"] = "唯一窗口与匹配条件不符。"
    return result


def probe(
    *,
    list_only: bool,
    window_id: str | None = None,
    project: str | None = None,
    variant: str | None = None,
    source: str | None = None,
) -> dict:
    """Return one public JSON response. A selection failure never starts a replacement window."""
    from ._rendezvous import discover

    names = {"project": project, "variant": variant, "source": source}
    criteria = {key: name for key, name in names.items() if name is not None}
    windows = []
    try:
        windows = discover(window_id=window_id)
        if list_only:
            return {"windows": _summaries(windows)}
        if not windows and window_id is None:
            from ._startup import ensure_windows

            windows = ensure_windows(discover)
        if not windows and window_id is None:
            raise WorkbenchError("NO_WINDOWS", "未发现工作台窗口。")
        original = {window["window_id"] for window in windows}
        pinned = window_id
        deadline = monotonic() + _READY_TIMEOUT
        while True:
            if pinned is not None and not any(window["window_id"] == pinned for window in windows):
                raise WorkbenchError("WINDOW_NOT_FOUND", "指定窗口已关闭或不可用。")
            matches = _matches(windows, window_id=window_id, criteria=criteria, allow_mismatch=len(original) == 1)
            if len(matches) == 1:
                candidate = matches[0]["window_id"]
                if candidate not in original or (pinned is not None and pinned != candidate):
                    raise WorkbenchError("TARGET_CHANGED", "等待期间匹配的工作台窗口已改变。")
                pinned = candidate
            # A loading project can still duplicate a match. Filter changes in other
            # windows cannot affect the target and must not hold up the selected one.
            project_loading = any(window["error"] == WindowIssue.PROJECT_LOADING for window in windows)
            view_pending = len(matches) == 1 and matches[0]["error"] == WindowIssue.VIEW_PENDING
            if not project_loading and not view_pending:
                return _connect(_choose(matches), criteria)
            if monotonic() >= deadline:
                raise WorkbenchError("WINDOW_NOT_READY", "等待工作台加载超时。", retryable=True)
            sleep(0.25)
            windows = discover(window_id=window_id)
    except WorkbenchError as error:
        return {
            "error": error.code,
            "message": error.message,
            "retryable": error.retryable,
            "windows": _summaries(windows),
        }
    except (OSError, ValueError):
        return {
            "error": "UNAVAILABLE",
            "message": "无法连接本机工作台。",
            "retryable": False,
            "windows": _summaries(windows),
        }
