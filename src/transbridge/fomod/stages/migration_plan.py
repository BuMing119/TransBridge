# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult


class MigrationPlanStage:
    stage_id = FomodStageId.MIGRATE
    required_artifacts = ("new_root", "diff_report")

    def execute(self, context: StageContext) -> StageResult:
        new_root = Path(context.require("new_root").location)
        old_root = Path(context.require("old_root").location) if context.spec.old_archive is not None else None
        items = []
        matched = 0
        for plugin in sorted(
            (path for path in new_root.rglob("*") if path.suffix.casefold() in {".esp", ".esm", ".esl"}),
            key=lambda path: path.as_posix().casefold(),
        ):
            relative = plugin.relative_to(new_root).as_posix()
            old_plugin = old_root / Path(relative) if old_root is not None else None
            old_location = str(old_plugin) if old_plugin is not None and old_plugin.is_file() else None
            matched += int(old_location is not None)
            items.append({"relative_path": relative, "new": str(plugin), "old": old_location})
        plan_path = context.workspace / "migration-plan.json"
        plan_path.write_text(
            json.dumps(items, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        return StageResult.completed(
            self.stage_id,
            artifacts=(ArtifactRef("migration_plan", "migration-plan", str(plan_path)),),
            metrics=(("plugins", len(items)), ("old_matches", matched)),
        )
