# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD publication manifest and its versioned wire representation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import FomodRunSpec


@dataclass(frozen=True, slots=True)
class FomodManifest:
    """Corresponds the published archive to its exact input, policies and run."""

    schema_version: int = 1
    run_id: str = ""
    target_locale: str = ""
    config_hash: str = ""
    output_archive: str = ""
    output_format: str = ""
    new_archive_hash: str = ""
    old_archive_hash: str | None = None
    policy_ids: tuple[str, ...] = ()
    build_fingerprint: str = ""
    artifact_sha256: str = ""
    artifact_size: int = 0
    old_original_archive_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "target_locale": self.target_locale,
            "config_hash": self.config_hash,
            "output_archive": self.output_archive,
            "output_format": self.output_format,
            "new_archive_hash": self.new_archive_hash,
            "old_archive_hash": self.old_archive_hash,
            **({"old_original_archive_hash": self.old_original_archive_hash} if self.schema_version == 2 else {}),
            "policy_ids": list(self.policy_ids),
            "build_fingerprint": self.build_fingerprint,
            "artifact_sha256": self.artifact_sha256,
            "artifact_size": self.artifact_size,
        }

    @classmethod
    def from_dict(cls, value: Any) -> FomodManifest:
        if not isinstance(value, dict):
            raise ValueError("FOMOD manifest root must be an object")
        version = value.get("schema_version")
        if version not in (1, 2):
            raise ValueError("unsupported FOMOD manifest schema version")
        original_hash = value.get("old_original_archive_hash")
        if version == 2 and (not isinstance(original_hash, str) or not original_hash.strip()):
            raise ValueError("FOMOD manifest v2 requires the previous original archive digest")
        return cls(
            schema_version=version,
            run_id=str(value["run_id"]),
            target_locale=str(value["target_locale"]),
            config_hash=str(value["config_hash"]),
            output_archive=str(value["output_archive"]),
            output_format=str(value["output_format"]),
            new_archive_hash=str(value["new_archive_hash"]),
            old_archive_hash=value.get("old_archive_hash"),
            old_original_archive_hash=original_hash if version == 2 else None,
            policy_ids=tuple(value.get("policy_ids", ())),
            build_fingerprint=str(value["build_fingerprint"]),
            artifact_sha256=str(value["artifact_sha256"]),
            artifact_size=int(value["artifact_size"]),
        )

    @classmethod
    def from_spec(
        cls,
        spec: FomodRunSpec,
        *,
        build_fingerprint: str,
        artifact_sha256: str,
        artifact_size: int,
    ) -> FomodManifest:
        return cls(
            schema_version=2 if spec.old_original_archive_hash else 1,
            run_id=spec.run_id,
            target_locale=spec.target_locale,
            config_hash=spec.config_hash,
            output_archive=spec.output_archive,
            output_format=spec.output_format,
            new_archive_hash=spec.new_archive_hash,
            old_archive_hash=spec.old_archive_hash,
            old_original_archive_hash=spec.old_original_archive_hash,
            policy_ids=spec.policies.as_tuple(),
            build_fingerprint=build_fingerprint,
            artifact_sha256=artifact_sha256,
            artifact_size=artifact_size,
        )
