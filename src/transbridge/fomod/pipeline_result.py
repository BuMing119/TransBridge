# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translate stage artifacts into the compatibility result returned by FomodPipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

from transbridge.application.fomod import FomodStageId, PipelineResult as TypedPipelineResult
from transbridge.application.fomod.review import ReviewReport


@dataclass
class PipelineResult:
    extracted_count: int = 0
    diff: dict = field(default_factory=dict)
    inherited: int = 0  # 键对齐继承
    needs_review: list = field(default_factory=list)
    dict_applied: int = 0  # 词典套用命中
    ai_translated: int = 0  # AI 翻译条数
    plugins_processed: int = 0  # 处理的插件数
    unresolved: int = 0
    publish_blockers: list = field(default_factory=list)
    provenance_sources: dict[str, int] = field(default_factory=dict)
    kept_count: int = 0
    stripped_count: int = 0
    archive_path: str = ""
    review: ReviewReport | None = None

    def to_dict(self) -> dict:
        return {
            "extracted_count": self.extracted_count,
            "diff": self.diff,
            "inherited": self.inherited,
            "needs_review": self.needs_review,
            "dict_applied": self.dict_applied,
            "ai_translated": self.ai_translated,
            "plugins_processed": self.plugins_processed,
            "unresolved": self.unresolved,
            "publish_blockers": [item.to_dict() for item in self.publish_blockers],
            "provenance_sources": dict(self.provenance_sources),
            "kept_count": self.kept_count,
            "stripped_count": self.stripped_count,
            "archive_path": self.archive_path,
        }


def from_stage_report(report: TypedPipelineResult) -> PipelineResult:
    result = PipelineResult(
        review=report.review,
        extracted_count=int(report.metric(FomodStageId.EXTRACT, "extracted_count", 0)),
        inherited=int(report.metric(FomodStageId.TRANSLATE, "inherited", 0)),
        dict_applied=int(report.metric(FomodStageId.TRANSLATE, "dictionary_applied", 0)),
        ai_translated=int(report.metric(FomodStageId.TRANSLATE, "ai_translated", 0)),
        plugins_processed=int(report.metric(FomodStageId.TRANSLATE, "plugins_processed", 0)),
        unresolved=int(report.metric(FomodStageId.TRANSLATE, "unresolved", 0)),
        kept_count=int(report.metric(FomodStageId.BUILD, "kept_count", 0)),
        stripped_count=int(report.metric(FomodStageId.BUILD, "stripped_count", 0)),
    )
    by_id = {artifact.artifact_id: artifact for artifact in report.artifacts}
    diff = by_id.get("diff_report")
    if diff is not None and not report.metric(FomodStageId.DIFF, "skipped", False):
        result.diff = json.loads(Path(diff.location).read_text(encoding="utf-8"))
    translated = by_id.get("translated_root")
    if translated is not None:
        result.needs_review = list(json.loads(translated.attribute("needs_review") or "[]"))
        result.provenance_sources = dict(json.loads(translated.attribute("provenance") or "{}"))
    published = by_id.get("published_archive")
    if published is not None:
        result.archive_path = published.location
    return result
