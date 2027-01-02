# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One set of actions for both desktop clients. Load the adapters on demand."""

from functools import cache

from .types import Action, Result, TaskError


@cache
def _handlers():
    from . import archive, fomod, migration, nexus, package, release

    return handlers_for(archive, fomod, migration, nexus, package, release)


def handlers_for(*modules):
    handlers = {}
    for module in modules:
        for name, action in module.ACTIONS.items():
            if name in handlers:
                raise ValueError(f"Duplicate action {name}")
            handlers[name] = (action, module.execute)
    return handlers


def actions() -> dict[str, Action]:
    return {name: entry[0] for name, entry in _handlers().items()}


def describe(*, handlers=None) -> dict:
    handlers = _handlers() if handlers is None else handlers
    return {
        name: {"description": action.description, "parameters": action.schema(), "write": action.write}
        for name, (action, _) in handlers.items()
    }


def validate(name: str, params: dict, *, handlers=None) -> None:
    from jsonschema import Draft202012Validator

    handlers = _handlers() if handlers is None else handlers
    if name not in handlers:
        raise TaskError("INVALID_ARGUMENT", "没有这个操作，请查看可用任务。")
    error = next(Draft202012Validator(handlers[name][0].schema()).iter_errors(params), None)
    if error is not None:
        field = next(iter(error.path), "")
        hint = f"（{field}）" if field else ""
        raise TaskError("INVALID_ARGUMENT", f"任务参数{hint}不符合要求，请核对必填项、类型和取值范围。")


def execute(run, action: str, params: dict, *, handlers=None) -> Result:
    from .paths import absolute_path

    spec, handler = (_handlers() if handlers is None else handlers)[action]
    for key in (*spec.inputs, *spec.outputs):
        if key in params:
            values = params[key]
            for value in values if isinstance(values, list) else (values,):
                absolute_path(value)
    return handler(run, action, params)
