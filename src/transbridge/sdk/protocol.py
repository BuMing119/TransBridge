# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Versioned JSON messages. Only standard-library dependencies are available to scripts."""

import json
import math

from ._schema import (
    EFFECT_METHODS,
    ENTRY_FIELDS,
    MAX_CHANGES,
    MAX_PAGE_SIZE,
    MAX_TASK_BYTES,
    MAX_TASK_DEPTH,
    MAX_TIMEOUT_MS,
    METHODS,
    PARAMETERS,
    TASK_METHODS,
    is_id,
    valid_changes,
)

__all__ = [
    "EFFECT_METHODS",
    "ENTRY_FIELDS",
    "MAX_CHANGES",
    "MAX_FRAME",
    "MAX_PAGE_SIZE",
    "MAX_TASK_BYTES",
    "MAX_TASK_DEPTH",
    "MAX_TIMEOUT_MS",
    "METHODS",
    "PIPE_IDLE_SECONDS",
    "TASK_METHODS",
    "VERSION",
    "WorkbenchError",
    "decode_request",
    "decode_response",
    "encode_request",
    "encode_response",
    "validate_changes",
]

VERSION = (1, 0)
MAX_FRAME = 1 << 20
PIPE_IDLE_SECONDS = 120
_REQUEST_KEYS = {"version", "request_id", "grant_id", "method", "timeout_ms", "params"}
_RESPONSE_KEYS = {"version", "request_id"}


class WorkbenchError(Exception):
    """Public failure. Use a user-facing message, never raw request data or tracebacks."""

    def __init__(self, code: str, message: str = "", *, retryable: bool = False, next_step: str = ""):
        self.code = code
        self.message = message
        self.retryable = retryable
        self.next_step = next_step
        self.request_id = ""
        super().__init__(f"{code}: {message}" if message else code)


def _unique(items: list[tuple[str, object]]) -> dict:
    value = dict(items)
    if len(value) != len(items):
        raise ValueError("Duplicate JSON key")
    return value


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def _check_size(data: bytes) -> None:
    if len(data) > MAX_FRAME:
        raise WorkbenchError("FRAME_TOO_LARGE", "消息超过 1 MiB。", next_step="请缩小范围、减少字段或分批读取。")


def _load(data: bytes) -> dict:
    if type(data) is not bytes:
        raise WorkbenchError("INVALID_FRAME", "需要 UTF-8 字节帧。")
    _check_size(data)
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_finite, parse_float=_finite)
        # JSON may decode an escaped, unpaired surrogate even when its byte stream was valid UTF-8.
        if b"\\u" in data:
            json.dumps(obj, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise WorkbenchError("INVALID_FRAME", "消息不是有效的 UTF-8 JSON。") from None
    if type(obj) is not dict:
        raise WorkbenchError("INVALID_FRAME", "消息必须是 JSON 对象。")
    return obj


def _dump(obj: dict) -> bytes:
    try:
        data = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise WorkbenchError("INVALID_FRAME", "无法将消息编码为 UTF-8 JSON。") from None
    _check_size(data)
    return data


def _version(version: object, *, negotiate: bool = False) -> None:
    if (
        type(version) is not list
        or len(version) != 2
        or any(type(n) is not int or n < 0 for n in version)
        or version[0] != VERSION[0]
        or (not negotiate and version[1] > VERSION[1])
    ):
        raise WorkbenchError("VERSION_MISMATCH", "工作台协议版本不兼容。", next_step="请使用工作台提供的 SDK。")


def validate_changes(changes: list) -> None:
    """Validate an edit's shape independently of conflict checks."""
    if not valid_changes(changes):
        raise WorkbenchError("INVALID_PARAMS", "修改内容的字段、类型或数量不符合协议。")


def _check_request(obj: dict) -> None:
    method = obj.get("method")
    _version(obj.get("version"), negotiate=method == "hello")
    if type(method) is not str or method not in METHODS:
        raise WorkbenchError("UNKNOWN_METHOD", "工作台未提供此操作。", next_step="请先检查 app.info。")
    keys = _REQUEST_KEYS
    if method in EFFECT_METHODS:
        keys = keys | {"operation_id"}
        if not is_id(obj.get("operation_id")):
            raise WorkbenchError("INVALID_REQUEST", "该操作需要有效的操作 ID。")
    if obj.keys() != keys or not is_id(obj["request_id"]) or not is_id(obj["grant_id"]):
        raise WorkbenchError("INVALID_REQUEST", "请求字段或关联标识无效。")
    if type(obj["timeout_ms"]) is not int or not 1 <= obj["timeout_ms"] <= MAX_TIMEOUT_MS:
        raise WorkbenchError("INVALID_REQUEST", "请求时限必须是 1 到 30000 毫秒之间的整数。")
    if not PARAMETERS[method](obj["params"]):
        raise WorkbenchError("INVALID_PARAMS", "操作参数不符合协议。", next_step="请核对字段、类型及数量限制。")


def encode_request(
    method: str,
    params: dict,
    *,
    grant_id: str,
    request_id: str,
    operation_id: str | None = None,
    timeout_ms: int = 10000,
) -> bytes:
    request = {
        "version": list(VERSION),
        "request_id": request_id,
        "grant_id": grant_id,
        "method": method,
        "timeout_ms": timeout_ms,
        "params": params,
    }
    if operation_id is not None:
        request["operation_id"] = operation_id
    _check_request(request)
    return _dump(request)


def decode_request(data: bytes) -> dict:
    request = _load(data)
    try:
        _check_request(request)
    except WorkbenchError as error:
        if is_id(request.get("request_id")):
            error.request_id = request["request_id"]
        raise
    return request


def _check_error(details: dict) -> None:
    if (
        type(details) is not dict
        or details.keys() != {"code", "message", "retryable", "next_step"}
        or not is_id(details["code"])
        or type(details["message"]) is not str
        or type(details["retryable"]) is not bool
        or type(details["next_step"]) is not str
    ):
        raise WorkbenchError("INVALID_RESPONSE", "工作台返回了无效的错误信息。")


def encode_response(request_id: str, result: dict | None = None, *, error: WorkbenchError | None = None) -> bytes:
    response = {"version": list(VERSION), "request_id": request_id}
    if not is_id(request_id) and not (error is not None and request_id == ""):
        raise WorkbenchError("INVALID_RESPONSE", "缺少请求标识。")
    if error is not None and result is None:
        details = {
            "code": error.code,
            "message": error.message,
            "retryable": error.retryable,
            "next_step": error.next_step,
        }
        _check_error(details)
        response["error"] = details
    elif error is None and type(result) is dict:
        response["result"] = result
    else:
        raise WorkbenchError("INVALID_RESPONSE", "需要唯一的操作结果或错误。")
    return _dump(response)


def decode_response(data: bytes, *, request_id: str) -> dict:
    response = _load(data)
    _version(response.get("version"))
    if not is_id(request_id) or response.get("request_id") != request_id:
        raise WorkbenchError("INVALID_RESPONSE", "响应与请求不匹配。", next_step="请重新连接并核对操作状态。")
    if response.keys() == _RESPONSE_KEYS | {"result"} and type(response["result"]) is dict:
        return response["result"]
    if response.keys() == _RESPONSE_KEYS | {"error"}:
        details = response["error"]
        _check_error(details)
        error = WorkbenchError(**details)
        error.request_id = request_id
        raise error
    raise WorkbenchError("INVALID_RESPONSE", "需要唯一的操作结果或错误。")
