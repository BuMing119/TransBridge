# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve desktop requests against the same translation scope and execution rules."""

from transbridge.application.translation.task_scope import TranslationScope, task_entry_groups
from transbridge.application.workbench_filters import FilterState

from .translation_options import translation_config, validate_polish_options
from .workbench_rows import filtered_workbench_rows


def _request_scope(args, ctx, mode):
    if "target_scope" in args:
        # A workbench request has already resolved its handles to full EntryKeys.
        if not isinstance(args["target_scope"], TranslationScope):
            raise ValueError("无效的工作台翻译范围。")
        return args["target_scope"]
    saved = TranslationScope.from_filters(getattr(ctx, "translation_scope", None) or {})
    if saved.stage_filters or saved.label_filters or saved.category_filters or saved.preset:
        return saved
    return TranslationScope.default_for_mode(mode)


def translation_candidates(args, ctx, collection, *, mode):
    if mode not in {"translate", "polish", "mixed"}:
        raise ValueError(f"无效翻译模式：{mode}")
    if mode == "polish":
        validate_polish_options(args)
    scope = _request_scope(args, ctx, mode)
    rows = (
        filtered_workbench_rows(ctx, collection, FilterState(), getattr(ctx, "entry_labels", None))
        if collection
        else ()
    )
    memberships = {}

    def observed_rows():
        for entry, key, labels in rows:
            if mode == "mixed" and labels:
                memberships[entry.identity] = labels
            yield entry, key, labels

    entries = scope.candidates_from_rows(observed_rows(), require_selection="target_scope" in args)
    if mode == "polish":
        entries = [entry for entry in entries if entry.translation]
    return scope, entries, memberships


def preview_translation_scope(args, ctx, collection, *, mode):
    scope, candidates, memberships = translation_candidates(args, ctx, collection, mode=mode)
    config = translation_config(mode, args) if candidates and (mode != "translate" or "profile" in args) else None
    translate, polish = task_entry_groups(candidates, mode=mode, config=config, memberships=memberships)
    return scope, [*translate, *polish]


def translation_targets(args, ctx, collection, *, mode):
    _, entries = preview_translation_scope(args, ctx, collection, mode=mode)
    return entries
