# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult
from transbridge.fileops import FilterRules, diff_directories


class DiffStage:
    stage_id = FomodStageId.DIFF
    required_artifacts = ("new_root",)

    def __init__(self, rules: FilterRules | None = None) -> None:
        self._rules = rules or FilterRules()

    def execute(self, context: StageContext) -> StageResult:
        report_path = context.workspace / "diff.json"
        baseline = "old_original_root" if context.spec.old_original_archive else "old_root"
        if context.spec.old_archive is None and context.spec.old_original_archive is None:
            payload = {"added": [], "removed": [], "changed": [], "unchanged": []}
            metrics = (("skipped", True),)
        else:
            result = diff_directories(
                context.require(baseline).location,
                context.require("new_root").location,
                skip_hash_exts=self._rules.strip_exts,
            )
            payload = result.to_dict()
            summary = payload["summary"]
            metrics = tuple((key, int(value)) for key, value in summary.items())
        report_path.write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        return StageResult.completed(
            self.stage_id,
            artifacts=(ArtifactRef("diff_report", "diff-report", str(report_path)),),
            metrics=metrics,
        )
