# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageExecutionError, StageResult
from transbridge.fileops import RESOURCE_FILTER_POLICY_VERSION, FilterAction, FilterDecision, FilterRules, ResourceRole
from transbridge.fomod.builder import assemble_output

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
        manifest = json.loads(Path(context.require("filter_manifest").location).read_text(encoding="utf-8"))
        if manifest.get("policy_version") != RESOURCE_FILTER_POLICY_VERSION:
            raise StageExecutionError("FOMOD_FILTER_POLICY_STALE", "filter policy version changed")
        if manifest.get("source_fingerprint") != directory_manifest_fingerprint(source):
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
        result = assemble_output(str(source), str(output), self._rules, decisions=decisions)
        raise_if_cancelled(context.cancellation)
        return StageResult.completed(
            self.stage_id,
            artifacts=(ArtifactRef("build_directory", "build-directory", str(output)),),
            metrics=(
                ("kept_count", int(result["kept_count"])),
                ("stripped_count", int(result["stripped_count"])),
            ),
        )
