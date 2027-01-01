# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
import inspect
import json
from pathlib import Path
from typing import Protocol

from transbridge.application.contracts import Diagnostic
from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult

from .cancellation import raise_if_cancelled


class PluginTranslationPort(Protocol):
    def translate_plugins(
        self,
        new_root: Path,
        old_root: Path | None,
        *,
        run_id: str,
        target_locale: str,
        ai_enabled: bool,
        cancellation: object | None,
    ) -> PluginTranslationSummary: ...


@dataclass(frozen=True, slots=True)
class PluginTranslationSummary:
    inherited: int = 0
    needs_review: tuple[str, ...] = ()
    dictionary_applied: int = 0
    ai_translated: int = 0
    plugins_processed: int = 0
    unresolved: int = 0
    publish_blockers: tuple[Diagnostic, ...] = ()
    provenance_sources: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        if (
            min(
                self.inherited,
                self.dictionary_applied,
                self.ai_translated,
                self.plugins_processed,
                self.unresolved,
            )
            < 0
        ):
            raise ValueError("plugin translation metrics must not be negative")
        if any(value < 0 for _, value in self.provenance_sources):
            raise ValueError("plugin provenance counts must not be negative")


class TranslationStage:
    stage_id = FomodStageId.TRANSLATE
    required_artifacts = ("new_root", "migration_plan")

    def __init__(self, port: PluginTranslationPort | None = None) -> None:
        self._port = port

    def execute(self, context: StageContext) -> StageResult:
        raise_if_cancelled(context.cancellation)
        new_root = Path(context.require("new_root").location)
        old_root = Path(context.require("old_root").location) if context.spec.old_archive is not None else None
        keywords = {}
        if self._port is not None and "context" in inspect.signature(self._port.translate_plugins).parameters:
            keywords["context"] = context
        summary = (
            self._port.translate_plugins(
                new_root,
                old_root,
                run_id=context.spec.run_id,
                target_locale=context.spec.target_locale,
                ai_enabled=context.spec.ai_enabled and not context.spec.options.analyze_only,
                **keywords,
                cancellation=context.cancellation,
            )
            if self._port is not None and context.spec.options.scope != "xml"
            else PluginTranslationSummary()
        )
        raise_if_cancelled(context.cancellation)
        if summary.publish_blockers:
            return StageResult.failed(
                self.stage_id,
                summary.publish_blockers[0].code,
                summary.publish_blockers[0].message,
            )
        attributes = (
            ("target_locale", context.spec.target_locale),
            ("needs_review", json.dumps(summary.needs_review, ensure_ascii=False)),
            ("provenance", json.dumps(dict(summary.provenance_sources), ensure_ascii=False)),
        )
        return StageResult.completed(
            self.stage_id,
            artifacts=(
                ArtifactRef(
                    "translated_root",
                    "translated-staging-directory",
                    str(new_root),
                    attributes=attributes,
                ),
            ),
            metrics=(
                ("inherited", summary.inherited),
                ("dictionary_applied", summary.dictionary_applied),
                ("ai_translated", summary.ai_translated),
                ("plugins_processed", summary.plugins_processed),
                ("unresolved", summary.unresolved),
            ),
        )
