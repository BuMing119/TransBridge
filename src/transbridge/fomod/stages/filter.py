# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult
from transbridge.fileops import RESOURCE_FILTER_POLICY_VERSION, FilterAction, FilterRules
from transbridge.fomod.output_references import plan_output, source_inventory

from .fingerprint import directory_manifest_fingerprint


class FilterStage:
    stage_id = FomodStageId.FILTER
    required_artifacts = ("xml_root", "xml_fidelity_report")

    def __init__(self, rules: FilterRules | None = None) -> None:
        self._rules = rules or FilterRules()

    def execute(self, context: StageContext) -> StageResult:
        root = Path(context.require("xml_root").location)
        xml_report = json.loads(Path(context.require("xml_fidelity_report").location).read_text(encoding="utf-8"))
        inventory = source_inventory(root)
        preview_only = context.spec.options.analyze_only or context.review.needs_review
        plan = plan_output(
            root,
            inventory,
            self._rules,
            context.spec.options.scope,
            preview_only=preview_only,
            xml_outputs=tuple(item["output_hash"] for item in xml_report["files"]),
        )
        context.review.files = plan.preview(inventory)
        context.review.notices.extend(item.message for item in plan.diagnostics)
        # A preview never reaches the builder. Do not read every large stripped asset for a single-use preview.
        source_fingerprint = (
            None
            if preview_only
            else directory_manifest_fingerprint(root, files=inventory, cancellation=context.cancellation)
        )
        manifest_path = context.workspace / "filter-manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "policy_version": RESOURCE_FILTER_POLICY_VERSION,
                    "source_fingerprint": source_fingerprint,
                    "references": plan.references,
                    "decisions": context.review.files,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        kept = sum(item.action is FilterAction.KEEP for item in plan.decisions)
        stripped = len(plan.decisions) - kept
        kept_bytes = sum(inventory[item.path] for item in plan.decisions if item.action is FilterAction.KEEP)
        return StageResult.completed(
            self.stage_id,
            artifacts=(
                ArtifactRef(
                    "filter_manifest",
                    "filter-manifest",
                    str(manifest_path),
                    attributes=(("source_fingerprint", source_fingerprint),) if source_fingerprint else (),
                ),
            ),
            diagnostics=plan.diagnostics,
            metrics=(("kept_count", kept), ("stripped_count", stripped), ("kept_bytes", kept_bytes)),
        )
