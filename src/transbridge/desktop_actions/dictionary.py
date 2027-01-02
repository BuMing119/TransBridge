# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route frozen SDK row scopes to the workbench's personal dictionary commands."""

from transbridge.application.mod_tasks.types import Action, Result, TaskError
from transbridge.application.security import diagnostic_exception_text

from .scope import TARGET_PROPERTIES

ACTIONS = {
    "dictionary.apply": Action(
        "Fill empty stage-0 entries from the personal and active main dictionaries. "
        "Exact matches become translated (1), text matches questionable (2). Defaults to the current source.",
        TARGET_PROPERTIES,
    ),
    "dictionary.save": Action(
        "Save nonempty stage 1, 3 and 5 translations to the personal dictionary for the current game and "
        "language pair. Does not delete records. Defaults to the current source.",
        TARGET_PROPERTIES,
    ),
}


def execute(run, action: str, params: dict) -> Result:
    from transbridge.desktop_actions.execution.dictionary_application import apply_dictionary, save_dictionary

    execution = run.execution()
    try:
        if action == "dictionary.apply":
            run.progress("正在匹配词典并核对待填入的词条")
            outcome = apply_dictionary(execution, keys=run.keys, require_editable=run.require_editable)
        elif action == "dictionary.save":
            run.progress("正在核对可存入个人词典的译文")
            outcome = save_dictionary(execution, selected_only=False, keys=run.keys, checkpoint=run.check)
        else:
            raise TaskError("INVALID_ARGUMENT", "未知的词典操作。")
    except (ValueError, RuntimeError, OSError) as exc:
        run.check()
        raise TaskError("DICTIONARY_FAILED", diagnostic_exception_text(exc)) from exc
    if not outcome.success:
        raise TaskError(outcome.error_code or "DICTIONARY_FAILED", outcome.message)
    return Result({**outcome.data, "warnings": outcome.warnings or []})
