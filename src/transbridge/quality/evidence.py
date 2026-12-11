# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Versioned, replayable QA evidence manifests.

The command exit code is the source of truth.  A manifest cannot turn a
failing process into a passing run by changing a summary field: validation
always derives the verdict again from the recorded exit code and evidence
checks.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any
import uuid

from .evidence_capture import (
    DEFAULT_ENV_ALLOWLIST,
    capture_allowed_environment as capture_allowed_environment,
    environment_evidence,
    input_evidence,
    python_blockers,
    repository_evidence,
    sha256_file,
)
from .evidence_manifest import (
    MANIFEST_ID,
    SCHEMA_VERSION,
    EvidenceValidationError as EvidenceValidationError,
    derived_verdict,
    is_sha256 as is_sha256,
    validate_manifest,
    wrapper_return_code,
)

DEFAULT_INPUTS = ("pyproject.toml", "uv.lock")
_SENSITIVE_ARGUMENT = re.compile(
    r"^--?(?:api[-_]?key|auth|cookie|credential|pass(?:word)?|private[-_]?key|secret|token)(?:=|$)",
    re.IGNORECASE,
)
_UTC_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """Result of an evidence-wrapped command or blocked invocation."""

    manifest_path: Path
    return_code: int
    verdict: str


def _utc_now() -> str:
    return datetime.now(UTC).strftime(_UTC_FORMAT)


def _artifact_source(repository_root: Path, source: Path) -> tuple[Path | None, str | None]:
    resolved = source.resolve()
    try:
        relative = resolved.relative_to(repository_root).as_posix()
    except ValueError:
        return None, "artifact_outside_repository"
    return resolved, relative


def _copy_artifacts(
    repository_root: Path,
    run_directory: Path,
    artifact_paths: Sequence[Path],
) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    target_directory = run_directory / "artifacts"
    for index, source in enumerate(artifact_paths):
        resolved, source_relative = _artifact_source(repository_root, source)
        if resolved is None:
            errors.append(f"artifact_outside_repository:{source}")
            continue
        if not resolved.is_file():
            errors.append(f"artifact_missing:{source_relative}")
            continue
        target_directory.mkdir(parents=True, exist_ok=True)
        target = target_directory / f"{index:03d}-{resolved.name}"
        shutil.copyfile(resolved, target)
        records.append({
            "source_path": source_relative,
            "snapshot_path": target.relative_to(run_directory).as_posix(),
            "size": target.stat().st_size,
            "sha256": sha256_file(target),
        })
    return records, errors


def _sanitize_command(command: Sequence[str]) -> tuple[list[str], list[str]]:
    sanitized: list[str] = []
    errors: list[str] = []
    redact_next = False
    for argument in command:
        if redact_next:
            sanitized.append("<redacted>")
            redact_next = False
            continue
        if _SENSITIVE_ARGUMENT.match(argument):
            errors.append("secret_in_command")
            if "=" in argument:
                sanitized.append(f"{argument.split('=', 1)[0]}=<redacted>")
            else:
                sanitized.append(argument)
                redact_next = True
            continue
        sanitized.append(argument)
    return sanitized, errors


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite evidence manifest: {path}")
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _new_run_directory(output_root: Path) -> tuple[str, Path]:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    run_id = f"qa-{timestamp}-{uuid.uuid4().hex[:12]}"
    directory = output_root / run_id
    directory.mkdir(parents=True, exist_ok=False)
    return run_id, directory


def run_with_evidence(
    command: Sequence[str],
    *,
    repository_root: Path,
    output_root: Path,
    input_paths: Sequence[str] = DEFAULT_INPUTS,
    artifact_paths: Sequence[Path] = (),
    env_allowlist: Iterable[str] = DEFAULT_ENV_ALLOWLIST,
    require_project_python: bool = True,
    require_git: bool = True,
    expected_artifact_hashes: Mapping[str, str] | None = None,
) -> RunOutcome:
    """Run a command and atomically persist its reproducible evidence.

    Prerequisite failures produce a ``blocked`` manifest without running the
    command.  A non-zero process code is returned unchanged.  Evidence failures
    after a successful process use wrapper code 1.
    """

    if not command:
        raise ValueError("command must not be empty")
    repository_root = repository_root.resolve()
    output_root = output_root.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    run_id, run_directory = _new_run_directory(output_root)

    repository, repository_errors = repository_evidence(repository_root)
    environment = environment_evidence(repository_root, env_allowlist)
    inputs, input_errors = input_evidence(repository_root, input_paths)
    recorded_command, command_errors = _sanitize_command(command)
    prerequisites = list(input_errors) + command_errors
    if require_git:
        prerequisites.extend(repository_errors)
    if require_project_python:
        prerequisites.extend(python_blockers(environment))

    started_at = _utc_now()
    started = time.monotonic()
    process_exit_code: int | None = None
    if prerequisites:
        (run_directory / "stdout.log").write_text("", encoding="utf-8")
        (run_directory / "stderr.log").write_text("\n".join(prerequisites) + "\n", encoding="utf-8")
    else:
        with (run_directory / "stdout.log").open("wb") as stdout, (run_directory / "stderr.log").open("wb") as stderr:
            completed = subprocess.run(
                list(command),
                cwd=repository_root,
                stdout=stdout,
                stderr=stderr,
                check=False,
            )
        process_exit_code = completed.returncode
    ended_at = _utc_now()
    duration_ms = round((time.monotonic() - started) * 1000, 3)

    artifacts, artifact_errors = _copy_artifacts(repository_root, run_directory, artifact_paths)
    for log_name in ("stdout.log", "stderr.log"):
        log_path = run_directory / log_name
        artifacts.append({
            "source_path": None,
            "snapshot_path": log_name,
            "size": log_path.stat().st_size,
            "sha256": sha256_file(log_path),
        })

    evidence_errors = list(prerequisites) + artifact_errors
    expected = expected_artifact_hashes or {}
    actual_by_source = {record["source_path"]: record["sha256"] for record in artifacts if record["source_path"]}
    for source_path, expected_hash in expected.items():
        if actual_by_source.get(source_path) != expected_hash:
            evidence_errors.append(f"artifact_replay_mismatch:{source_path}")

    verdict = derived_verdict(process_exit_code, evidence_errors)
    wrapper_exit_code = wrapper_return_code(process_exit_code, evidence_errors)
    manifest = {
        "manifest_id": MANIFEST_ID,
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "created_at": started_at,
        "repository": repository,
        "environment": environment,
        "inputs": inputs,
        "command": {
            "argv": recorded_command,
            "cwd": ".",
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_ms": duration_ms,
            "process_exit_code": process_exit_code,
            "wrapper_exit_code": wrapper_exit_code,
            "verdict": verdict,
        },
        "evidence_errors": sorted(set(evidence_errors)),
        "artifacts": artifacts,
    }
    manifest_path = run_directory / "manifest.json"
    _atomic_json(manifest_path, manifest)
    return RunOutcome(manifest_path=manifest_path, return_code=wrapper_exit_code, verdict=verdict)


def replay_manifest(
    manifest_path: Path,
    *,
    repository_root: Path,
    output_root: Path,
    require_project_python: bool = True,
    require_git: bool = True,
) -> RunOutcome:
    """Validate an existing manifest, rerun its command, and compare artifacts."""

    original = validate_manifest(manifest_path, repository_root=repository_root)
    artifacts = [
        Path(repository_root) / record["source_path"] for record in original["artifacts"] if record.get("source_path")
    ]
    expected = {
        record["source_path"]: record["sha256"] for record in original["artifacts"] if record.get("source_path")
    }
    return run_with_evidence(
        original["command"]["argv"],
        repository_root=repository_root,
        output_root=output_root,
        input_paths=tuple(record["path"] for record in original["inputs"]),
        artifact_paths=artifacts,
        env_allowlist=original["environment"]["environment_allowlist"],
        require_project_python=require_project_python,
        require_git=require_git,
        expected_artifact_hashes=expected,
    )
