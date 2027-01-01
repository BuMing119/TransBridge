# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageExecutionError, StageResult
from transbridge.fomod.discovery import FomodExtractionResult, extract_fomod_archive


class ExtractStage:
    stage_id = FomodStageId.EXTRACT
    required_artifacts = ("new_archive_manifest",)

    def execute(self, context: StageContext) -> StageResult:
        new_result = extract_fomod_archive(
            context.spec.new_archive,
            context.workspace / "new",
            cancellation=context.cancellation,
        )
        new_root = _select_root(new_result, "new")
        artifacts = [
            ArtifactRef("new_extracted", "staging-directory", new_result.extraction.dest_dir),
            ArtifactRef("new_root", "mod-root", str(new_root)),
        ]
        extracted_count = new_result.extraction.extracted_count

        for label, archive in (("old", context.spec.old_archive), ("old_original", context.spec.old_original_archive)):
            if archive is None:
                continue
            manifest = context.require(f"{label}_archive_manifest")
            old_result = extract_fomod_archive(
                manifest.location,
                context.workspace / label,
                cancellation=context.cancellation,
            )
            old_root = _select_root(old_result, label)
            artifacts.extend((
                ArtifactRef(f"{label}_extracted", "staging-directory", old_result.extraction.dest_dir),
                ArtifactRef(f"{label}_root", "mod-root", str(old_root)),
            ))
            extracted_count += old_result.extraction.extracted_count

        return StageResult.completed(
            self.stage_id,
            artifacts=tuple(artifacts),
            metrics=(("extracted_count", extracted_count),),
        )


def _select_root(result: FomodExtractionResult, label: str) -> Path:
    roots = result.roots
    if roots.selected is None:
        if roots.confirmation_required:
            candidates = ", ".join(candidate.relative_path for candidate in roots.candidates)
            raise StageExecutionError(
                "FOMOD_ROOT_CONFIRMATION_REQUIRED",
                f"{label} archive has multiple root candidates: {candidates}",
            )
        raise StageExecutionError(
            "FOMOD_ROOT_NOT_FOUND",
            f"{label} archive has no recognizable MOD root",
        )
    base = Path(result.extraction.dest_dir)
    return base if roots.selected.relative_path == "." else base / roots.selected.relative_path
