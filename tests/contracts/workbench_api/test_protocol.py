# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate both ends of the window API independently of transport and Qt."""

import json

import pytest

from transbridge.sdk.protocol import (
    EFFECT_METHODS,
    MAX_CHANGES,
    MAX_FRAME,
    MAX_PAGE_SIZE,
    MAX_TIMEOUT_MS,
    METHODS,
    VERSION,
    WorkbenchError,
    decode_request,
    decode_response,
    encode_request,
    encode_response,
    validate_changes,
)

_VIEW = {"expected_view": 22}
_RESULTS = {**_VIEW, "select": "all", "focus": "first", "title": "同原文多种译法"}
_EDIT = {"ref": "r3", "translation": "  token = 示例\n（无译文）", "stage": -1, "reason": "原文"}
_READS = {
    "hello": {},
    "context.snapshot": {},
    "context.capture_selection": {"at": "launch", "for_edit": True},
    "context.capture_filtered": _VIEW,
    "entries.scan": {"scope": "source", "fields": ["original", "translation"], "page_size": MAX_PAGE_SIZE},
    "entries.next": {"cursor": "c1"},
    "entries.close": {"cursor": "c1"},
    "entries.read": {"refs": ["r3", "r4"], "fields": ["stage", "editing"]},
    "terminology.lookup": {"term": "Dwemer"},
    "dialogue.context": {"ref": "r3"},
    "events.changes_since": {"cursor": 0, "timeout_ms": 0},
    "history.status": {"id": "op9"},
}
_WRITES = {
    "workbench.filter": {**_VIEW, "search_field": "original", "search_query": "Dwemer", "stages": [-1, 0]},
    "workbench.select": {**_VIEW, "mode": "replace", "refs": []},
    "workbench.focus": {**_VIEW, "ref": "r4", "select": False},
    "workbench.stage_results": {"batch_id": "b1", "index": 0, "refs": ["r3", "r4"]},
    "workbench.show_results": {**_RESULTS, "batch_id": "b1", "parts": 1},
    "workbench.restore_view": _VIEW,
    "translation.propose": {"scope_id": "s1", "changes": [_EDIT, {"ref": "r4", "stage": 0}]},
    "history.cancel": {"id": "op8"},
    "history.request_undo": {"id": "op8"},
}


def _request(method="hello", params=None, **extra):
    request = {
        "version": list(VERSION),
        "request_id": "r17",
        "grant_id": "g4",
        "method": method,
        "timeout_ms": 10000,
        "params": {} if params is None else params,
    }
    if method in _WRITES:
        request["operation_id"] = "op9"
    return request | extra


def test_allowlist_does_not_expose_host_or_approval_methods():
    assert METHODS == _READS.keys() | _WRITES.keys()
    assert EFFECT_METHODS == _WRITES.keys()


@pytest.mark.parametrize(
    ("method", "params"),
    [*_READS.items(), *_WRITES.items(), ("workbench.show_results", {**_RESULTS, "refs": []})],
)
def test_closed_arguments_and_stable_operation_ids(method, params):
    request = _request(method, params)
    data = encode_request(method, params, grant_id="g4", request_id="r17", operation_id=request.get("operation_id"))
    assert decode_request(data) == request
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        decode_request(json.dumps(_request(method, params | {"approve": True})).encode())
    with pytest.raises(WorkbenchError, match="INVALID_REQUEST"):
        extra = {} if method in _WRITES else {"operation_id": "op9"}
        encode_request(method, params, grant_id="g4", request_id="r17", **extra)


@pytest.mark.parametrize("mode", ["replace", "add", "remove"])
def test_direct_selection_accepts_one_page_and_rejects_larger_requests_at_both_ends(mode):
    refs = [f"r{i}" for i in range(MAX_PAGE_SIZE)]
    params = {**_VIEW, "mode": mode, "refs": refs}
    ids = {"grant_id": "g4", "request_id": "r17", "operation_id": "op9"}
    assert decode_request(encode_request("workbench.select", params, **ids))["params"] == params
    refs.append("extra")
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        encode_request("workbench.select", params, **ids)
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        decode_request(json.dumps(_request("workbench.select", params)).encode())


@pytest.mark.parametrize("version", [[2, 0], [1, -1], [True, 0], [1.0, 0], [1], "1.0", None])
def test_reject_incompatible_versions_at_both_ends(version):
    with pytest.raises(WorkbenchError, match="VERSION_MISMATCH") as caught:
        decode_request(json.dumps(_request(version=version)).encode())
    assert caught.value.request_id == "r17"
    frame = json.dumps({"version": version, "request_id": "r17", "result": {}}).encode()
    with pytest.raises(WorkbenchError, match="VERSION_MISMATCH"):
        decode_response(frame, request_id="r17")


def test_negotiate_higher_minor_only_in_hello():
    assert decode_request(json.dumps(_request(version=[1, 1])).encode())["method"] == "hello"
    with pytest.raises(WorkbenchError, match="VERSION_MISMATCH"):
        decode_request(json.dumps(_request("context.snapshot", version=[1, 1])).encode())


@pytest.mark.parametrize(
    "data",
    [
        b'{"a":1,"a":2}',
        b'{"params":{"ref":"r1","\\u0072ef":"r2"}}',
        b'{"params":[{"x":NaN}]}',
        b'{"params":[{"x":Infinity}]}',
        b'{"params":[{"x":-Infinity}]}',
        b'{"params":[{"x":1e9999}]}',
        b'{"params":"\\ud800"}',
        b'{"name":"\xff"}',
        b"{}{}",
        b"[]",
        b"[" * 5000 + b"]" * 5000,
    ],
)
def test_ambiguous_or_malformed_frames_fail_before_dispatch(data):
    with pytest.raises(WorkbenchError, match="INVALID_FRAME"):
        decode_request(data)
    with pytest.raises(WorkbenchError, match="INVALID_FRAME"):
        decode_response(data, request_id="r17")


@pytest.mark.parametrize(
    "request_data",
    [
        _request("history.approve"),
        _request("context.snapshot", {"credentials": True}),
        _request("entries.scan", {**_READS["entries.scan"], "fields": ["original", "original"]}),
        _request("entries.scan", {**_READS["entries.scan"], "fields": ["private"]}),
        _request("entries.scan", {**_READS["entries.scan"], "fields": [{}]}),
        _request("entries.scan", {**_READS["entries.scan"], "page_size": MAX_PAGE_SIZE + 1}),
        _request("entries.read", {"refs": ["r"] * (MAX_PAGE_SIZE + 1), "fields": ["original"]}),
        _request("workbench.select", {**_VIEW, "mode": "add", "refs": [0]}),
        _request("workbench.focus", {**_VIEW, "ref": "r1", "select": 1}),
        _request("workbench.filter", {**_VIEW, "stages": [True]}),
        _request("workbench.filter", {**_VIEW, "categories": ["x"] * (MAX_PAGE_SIZE + 1)}),
        _request("workbench.filter", {"expected_view": 22.0}),
        _request("workbench.show_results", {**_RESULTS, "refs": [], "batch_id": "b1", "parts": 1}),
        _request("workbench.show_results", {**_RESULTS, "batch_id": "b1", "parts": 0}),
        _request("workbench.stage_results", {"batch_id": "b1", "index": -1, "refs": ["r1"]}),
        _request() | {"method": ["hello"]},
        _request(request_id=""),
        _request(grant_id=None),
        _request(grant_id="../folder"),
        _request(operation_id=None),
        _request(timeout_ms=True),
        _request(timeout_ms=0),
        _request(timeout_ms=MAX_TIMEOUT_MS + 1),
        _request(auth="private-value"),
    ],
)
def test_untrusted_requests_fail_closed_without_echoing_input(request_data, caplog):
    with pytest.raises(WorkbenchError) as caught:
        decode_request(json.dumps(request_data).encode())
    error = caught.value
    assert error.code in {"INVALID_PARAMS", "INVALID_REQUEST", "UNKNOWN_METHOD"}
    assert "private-value" not in repr(error) + caplog.text
    assert b"private-value" not in encode_response(error.request_id, error=error)


@pytest.mark.parametrize(
    "changes",
    [
        [],
        [_EDIT] * (MAX_CHANGES + 1),
        [{"ref": "r1", "reason": "no edit"}],
        [_EDIT | {"stage": False}],
        [_EDIT | {"translation": None}],
        [_EDIT | {"approve": True}],
    ],
)
def test_same_proposal_shape_is_required_at_the_review_boundary(changes):
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        validate_changes(changes)
    with pytest.raises(WorkbenchError, match="INVALID_PARAMS"):
        decode_request(json.dumps(_request("translation.propose", {"scope_id": "s1", "changes": changes})).encode())


def test_response_binds_request_and_preserves_business_text():
    result = {"rows": [_EDIT, {"original": '🚀 token = "原文"\\u0001', "translation": ""}]}
    encoded = encode_response("r17", result)
    assert decode_response(encoded, request_id="r17") == result
    with pytest.raises(WorkbenchError, match="INVALID_RESPONSE"):
        decode_response(encoded, request_id="r18")


def test_structured_failure_cannot_be_interpreted_as_empty_success():
    error = WorkbenchError("READ_STALE", "读取版本已变化。", retryable=True, next_step="请重新扫描。")
    frame = encode_response("r17", error=error)
    with pytest.raises(WorkbenchError, match="READ_STALE") as caught:
        decode_response(frame, request_id="r17")
    assert caught.value.retryable
    assert caught.value.next_step == error.next_step
    assert caught.value.request_id == "r17"
    ambiguous = json.loads(frame) | {"result": {}}
    with pytest.raises(WorkbenchError, match="INVALID_RESPONSE"):
        decode_response(json.dumps(ambiguous).encode(), request_id="r17")
    with pytest.raises(WorkbenchError, match="INVALID_RESPONSE"):
        encode_response("r17", {}, error=error)


def test_frame_limit_uses_encoded_bytes_and_never_truncates():
    available = MAX_FRAME - len(encode_response("r17", {"translation": ""}))
    text = "甲" * (available // 3) + "a" * (available % 3)
    assert len(encode_response("r17", {"translation": text})) == MAX_FRAME
    with pytest.raises(WorkbenchError, match="FRAME_TOO_LARGE"):
        encode_response("r17", {"translation": text + "b"})
    with pytest.raises(WorkbenchError, match="FRAME_TOO_LARGE"):
        decode_request(b"x" * (MAX_FRAME + 1))
