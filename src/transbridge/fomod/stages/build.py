# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageExecutionError, StageResult
from transbridge.fileops import RESOURCE_FILTER_POLICY_VERSION, FilterAction, FilterDecision, FilterRules, ResourceRole
from transbridge.fomod.builder import assemble_inventory
from transbridge.fomod.output_references import source_inventory

from .cancellation import raise_if_cancelled
from .fingerprint import directory_manifest_fingerprint


class BuildStage:
    stage_id = FomodStageId.BUILD
    required_artifacts = ("xml_root", "filter_manifest")

    def __init__(self, rules: FilterRules | None = None) -> None:
        self._rules = rules or FilterRules()

    def execute(self, context: StageContext) -> StageResult:
        raise_if_cancelled(context.cancellation)
        output = context.workspace / "build"
        source = Path(context.require("xml_root").location)
        plan = context.require("filter_manifest")
        manifest = json.loads(Path(plan.location).read_text(encoding="utf-8"))
        if manifest.get("policy_version") != RESOURCE_FILTER_POLICY_VERSION:
            raise StageExecutionError("FOMOD_FILTER_POLICY_STALE", "filter policy version changed")
        expected = plan.attribute("source_fingerprint")
        if (
            not expected
            or manifest.get("source_fingerprint") != expected
            or manifest.get("decisions") != list(context.review.files)
        ):
            raise StageExecutionError("FOMOD_FILTER_PLAN_CHANGED", "过滤清单已变化或仅供预览，请重新生成。")
        inventory = source_inventory(source)
        if expected != directory_manifest_fingerprint(source, files=inventory, cancellation=context.cancellation):
            raise StageExecutionError("FOMOD_FILTER_SOURCE_CHANGED", "source changed after filtering")
        decision_payload = manifest.get("decisions", ())
        if any(item.get("policy_version") != RESOURCE_FILTER_POLICY_VERSION for item in decision_payload):
            raise StageExecutionError("FOMOD_FILTER_POLICY_STALE", "filter decision policy version changed")
        decisions = tuple(
            FilterDecision(
                str(item["path"]),
                ResourceRole(item["role"]),
                FilterAction(item["action"]),
                str(item["reason"]),
                str(item["policy_version"]),
            )
            for item in decision_payload
        )
        result = assemble_inventory(source, output, inventory, decisions)
        raise_if_cancelled(context.cancellation)
        return StageResult.completed(
            self.stage_id,
            artifacts=(ArtifactRef("build_directory", "build-directory", str(output)),),
            metrics=(
                ("kept_count", int(result["kept_count"])),
                ("stripped_count", int(result["stripped_count"])),
            ),
        )
