# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Closed request shapes shared by the SDK and the workbench dispatcher."""

from collections.abc import Callable
import re

MAX_PAGE_SIZE = 200
MAX_CHANGES = 200
MAX_TIMEOUT_MS = 30_000
ENTRY_FIELDS = frozenset({"original", "translation", "stage", "editing", "id", "key", "context", "revision", "labels"})

type Check = Callable[[object], bool]


def is_id(value: object) -> bool:
    return type(value) is str and re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", value) is not None


def _integer(value: object) -> bool:
    return type(value) is int


def _index(value: object) -> bool:
    return _integer(value) and value >= 0


def _text(value: object) -> bool:
    return type(value) is str


def _boolean(value: object) -> bool:
    return type(value) is bool


def _one_of(*choices: str) -> Check:
    return lambda value: _text(value) and value in choices


def _array(check: Check, *, minimum: int = 0, maximum: int) -> Check:
    return lambda value: type(value) is list and minimum <= len(value) <= maximum and all(check(item) for item in value)


def _shape(required: dict[str, Check], optional: dict[str, Check] | None = None) -> Check:
    checks = required | (optional or {})

    def valid(value: object) -> bool:
        return (
            type(value) is dict
            and required.keys() <= value.keys() <= checks.keys()
            and all(checks[key](item) for key, item in value.items())
        )

    return valid


def _fields(value: object) -> bool:
    return (
        type(value) is list
        and 1 <= len(value) <= len(ENTRY_FIELDS)
        and all(_text(field) and field in ENTRY_FIELDS for field in value)
        and len(set(value)) == len(value)
    )


_edit = _shape({"ref": is_id}, {"translation": _text, "stage": _integer, "reason": _text})


def _change(value: object) -> bool:
    return _edit(value) and ("translation" in value or "stage" in value)


valid_changes = _array(_change, minimum=1, maximum=MAX_CHANGES)
_view = {"expected_view": _index}
_results = {**_view, "title": _text, "select": _one_of("all"), "focus": _one_of("first")}
_inline = _shape({**_results, "refs": _array(is_id, maximum=MAX_PAGE_SIZE)})
_staged = _shape({**_results, "batch_id": is_id, "parts": lambda n: _integer(n) and n > 0})

_queries = {
    "hello": _shape({}),
    "context.snapshot": _shape({}),
    "context.capture_selection": _shape({"at": _one_of("launch", "current"), "for_edit": _boolean}),
    "context.capture_filtered": _shape(_view),
    "entries.scan": _shape({
        "scope": is_id,
        "fields": _fields,
        "page_size": lambda n: _integer(n) and 1 <= n <= MAX_PAGE_SIZE,
    }),
    "entries.next": _shape({"cursor": is_id}),
    "entries.close": _shape({"cursor": is_id}),
    "entries.read": _shape({"refs": _array(is_id, maximum=MAX_PAGE_SIZE), "fields": _fields}),
    "terminology.lookup": _shape({"term": _text}),
    "dialogue.context": _shape({"ref": is_id}),
    "events.changes_since": _shape({"cursor": _index, "timeout_ms": lambda n: _index(n) and n <= MAX_TIMEOUT_MS}),
    "history.status": _shape({"id": is_id}),
}

_effects = {
    "workbench.filter": _shape(
        _view,
        {
            "clear": _boolean,
            "search_query": _text,
            "search_field": _one_of("all", "original", "translation", "key"),
            "stages": _array(_integer, maximum=MAX_PAGE_SIZE),
            "labels": _array(_text, maximum=MAX_PAGE_SIZE),
            "categories": _array(_text, maximum=MAX_PAGE_SIZE),
        },
    ),
    "workbench.select": _shape({
        **_view,
        "refs": _array(is_id, maximum=MAX_PAGE_SIZE),
        "mode": _one_of("replace", "add", "remove"),
    }),
    "workbench.focus": _shape({**_view, "ref": is_id, "select": _boolean}),
    "workbench.stage_results": _shape({
        "batch_id": is_id,
        "index": _index,
        "refs": _array(is_id, minimum=1, maximum=MAX_PAGE_SIZE),
    }),
    "workbench.show_results": lambda params: _inline(params) or _staged(params),
    "workbench.restore_view": _shape(_view),
    "translation.propose": _shape({
        "scope_id": is_id,
        "changes": valid_changes,
    }),
    "history.cancel": _shape({"id": is_id}),
    "history.request_undo": _shape({"id": is_id}),
}
PARAMETERS = _queries | _effects
METHODS = frozenset(PARAMETERS)
EFFECT_METHODS = frozenset(_effects)
