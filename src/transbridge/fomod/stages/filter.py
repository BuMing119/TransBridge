# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult
from transbridge.fileops import RESOURCE_FILTER_POLICY_VERSION, FilterAction, FilterRules, classify_files

from .fingerprint import directory_manifest_fingerprint


class FilterStage:
    stage_id = FomodStageId.FILTER
    required_artifacts = ("xml_root", "xml_fidelity_report")

    def __init__(self, rules: FilterRules | None = None) -> None:
        self._rules = rules or FilterRules()

    def execute(self, context: StageContext) -> StageResult:
        root = Path(context.require("xml_root").location)
        relative_files = [path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()]
        xml_report = json.loads(Path(context.require("xml_fidelity_report").location).read_text(encoding="utf-8"))
        references = tuple(
            reference for report in xml_report.get("files", ()) for reference in report.get("preserved_resources", ())
        )
        decisions = classify_files(relative_files, self._rules, references=references)
        source_fingerprint = directory_manifest_fingerprint(root)
        manifest_path = context.workspace / "filter-manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "policy_version": RESOURCE_FILTER_POLICY_VERSION,
                    "source_fingerprint": source_fingerprint,
                    "references": list(references),
                    "decisions": [item.to_dict() for item in decisions],
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        kept = sum(item.action is FilterAction.KEEP for item in decisions)
        stripped = len(decisions) - kept
        return StageResult.completed(
            self.stage_id,
            artifacts=(ArtifactRef("filter_manifest", "filter-manifest", str(manifest_path)),),
            metrics=(("kept_count", kept), ("stripped_count", stripped)),
        )
