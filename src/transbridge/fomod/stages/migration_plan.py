# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult
from transbridge.fomod.plugin_pairing import pair_plugins

from .cancellation import raise_if_cancelled


class MigrationPlanStage:
    stage_id = FomodStageId.MIGRATE
    required_artifacts = ("new_root", "diff_report")

    def execute(self, context: StageContext) -> StageResult:
        new_root = Path(context.require("new_root").location)
        old_root = Path(context.require("old_root").location) if context.spec.old_archive is not None else None
        original_root = (
            Path(context.require("old_original_root").location) if context.spec.old_original_archive else None
        )
        items = (
            ()
            if context.spec.options.scope == "xml"
            else pair_plugins(new_root, old_root, original_root, check=lambda: raise_if_cancelled(context.cancellation))
        )
        matched = sum(pair.old is not None for pair in items)
        plan_path = context.workspace / "migration-plan.json"
        content = json.dumps([asdict(pair) for pair in items], ensure_ascii=False, sort_keys=True, default=str)
        plan_path.write_text(content, encoding="utf-8")
        return StageResult.completed(
            self.stage_id,
            artifacts=(
                ArtifactRef("migration_plan", "migration-plan", str(plan_path), attributes=(("content", content),)),
            ),
            metrics=(("plugins", len(items)), ("old_matches", matched)),
        )
