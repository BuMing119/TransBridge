# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from pathlib import Path

from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageExecutionError, StageResult
from transbridge.fileops import inspect_archive

from .fingerprint import hash_file


class DiscoverStage:
    stage_id = FomodStageId.DISCOVER
    required_artifacts: tuple[str, ...] = ()

    def execute(self, context: StageContext) -> StageResult:
        spec = context.spec
        artifacts = [self._inspect("new_archive_manifest", spec.new_archive, spec.new_archive_hash)]
        if spec.old_archive is not None and spec.old_archive_hash is not None:
            artifacts.append(self._inspect("old_archive_manifest", spec.old_archive, spec.old_archive_hash))
        if spec.old_original_archive is not None:
            artifacts.append(
                self._inspect(
                    "old_original_archive_manifest", spec.old_original_archive, spec.old_original_archive_hash
                )
            )
        return StageResult.completed(
            self.stage_id,
            artifacts=tuple(artifacts),
            metrics=(("archive_count", len(artifacts)),),
        )

    @staticmethod
    def _inspect(artifact_id: str, path: str, expected_hash: str) -> ArtifactRef:
        actual_hash = hash_file(Path(path))
        if actual_hash != expected_hash:
            raise StageExecutionError(
                "FOMOD_INPUT_CHANGED",
                f"input fingerprint changed for {artifact_id}",
            )
        manifest = inspect_archive(path)
        return ArtifactRef(
            artifact_id,
            "archive-manifest",
            path,
            expected_hash,
            attributes=(
                ("format", manifest.archive_format),
                ("members", str(len(manifest.members))),
                ("uncompressed_bytes", str(manifest.total_uncompressed)),
            ),
        )
