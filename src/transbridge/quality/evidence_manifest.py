# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate the evidence envelope, exit status, artifacts and replay inputs."""

from __future__ import annotations

from collections.abc import Sequence
import json
from pathlib import Path
import re
from typing import Any

from .evidence_capture import sha256_file

MANIFEST_ID = "transbridge.qa.evidence"
SCHEMA_VERSION = 1
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class EvidenceValidationError(ValueError):
    """Raised when evidence is malformed, inconsistent, or has changed."""


def derived_verdict(exit_code: int | None, evidence_errors: Sequence[str]) -> str:
    if exit_code is None:
        return "blocked"
    if exit_code != 0 or evidence_errors:
        return "failed"
    return "passed"


def wrapper_return_code(exit_code: int | None, evidence_errors: Sequence[str]) -> int:
    if exit_code is None:
        return 2
    if exit_code != 0:
        return exit_code
    return 1 if evidence_errors else 0


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvidenceValidationError(f"Cannot read evidence manifest: {exc}") from exc
    if not isinstance(value, dict):
        raise EvidenceValidationError("Manifest root must be an object")
    return value


def validate_manifest(manifest_path: Path, *, repository_root: Path | None = None) -> dict[str, Any]:
    """Validate schema, authoritative verdict, input hashes, and artifacts."""

    manifest_path = manifest_path.resolve()
    manifest = _load_manifest(manifest_path)
    errors: list[str] = []
    if manifest.get("manifest_id") != MANIFEST_ID:
        errors.append("unsupported_manifest_id")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        errors.append("unsupported_schema_version")
    if not isinstance(manifest.get("run_id"), str) or not manifest["run_id"].startswith("qa-"):
        errors.append("invalid_run_id")
    repository = manifest.get("repository")
    if not isinstance(repository, dict) or not isinstance(repository.get("name"), str):
        errors.append("invalid_repository_record")
    environment = manifest.get("environment")
    if not isinstance(environment, dict) or not isinstance(environment.get("python"), dict):
        errors.append("invalid_environment_record")

    command = manifest.get("command")
    evidence_errors = manifest.get("evidence_errors")
    if not isinstance(command, dict) or not isinstance(evidence_errors, list):
        errors.append("invalid_command_record")
    else:
        exit_code = command.get("process_exit_code")
        if exit_code is not None and not isinstance(exit_code, int):
            errors.append("invalid_process_exit_code")
        else:
            derived = derived_verdict(exit_code, evidence_errors)
            wrapper_code = wrapper_return_code(exit_code, evidence_errors)
            if command.get("verdict") != derived:
                errors.append("verdict_does_not_match_exit_code")
            if command.get("wrapper_exit_code") != wrapper_code:
                errors.append("wrapper_exit_code_mismatch")

    inputs = manifest.get("inputs")
    if not isinstance(inputs, list):
        errors.append("invalid_inputs")
        inputs = []
    for record in inputs:
        if not isinstance(record, dict) or not isinstance(record.get("path"), str):
            errors.append("invalid_input_record")
            continue
        if not is_sha256(record.get("sha256")) or not isinstance(record.get("size"), int):
            errors.append(f"invalid_input_hash:{record['path']}")

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        errors.append("invalid_artifacts")
        artifacts = []
    for record in artifacts:
        if not isinstance(record, dict) or not isinstance(record.get("snapshot_path"), str):
            errors.append("invalid_artifact_record")
            continue
        if not is_sha256(record.get("sha256")) or not isinstance(record.get("size"), int):
            errors.append(f"invalid_artifact_hash:{record['snapshot_path']}")
            continue
        artifact = (manifest_path.parent / record["snapshot_path"]).resolve()
        try:
            artifact.relative_to(manifest_path.parent)
        except ValueError:
            errors.append(f"artifact_path_escape:{record['snapshot_path']}")
            continue
        if not artifact.is_file():
            errors.append(f"artifact_missing:{record['snapshot_path']}")
            continue
        if record.get("sha256") != sha256_file(artifact):
            errors.append(f"artifact_hash_mismatch:{record['snapshot_path']}")
        if record.get("size") != artifact.stat().st_size:
            errors.append(f"artifact_size_mismatch:{record['snapshot_path']}")

    if repository_root is not None:
        root = repository_root.resolve()
        for record in inputs:
            if not isinstance(record, dict) or not isinstance(record.get("path"), str):
                errors.append("invalid_input_record")
                continue
            source = (root / record["path"]).resolve()
            try:
                source.relative_to(root)
            except ValueError:
                errors.append(f"input_path_escape:{record['path']}")
                continue
            if not source.is_file():
                errors.append(f"input_missing:{record['path']}")
            elif record.get("sha256") != sha256_file(source):
                errors.append(f"input_hash_mismatch:{record['path']}")

    if errors:
        raise EvidenceValidationError("; ".join(errors))
    return manifest


def is_sha256(value: object) -> bool:
    """Return whether a value is a lowercase SHA-256 hex digest."""

    return isinstance(value, str) and bool(_SHA256.fullmatch(value))
