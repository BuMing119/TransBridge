# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Record the repository, execution environment and versioned input files."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import hashlib
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from typing import Any

DEFAULT_ENV_ALLOWLIST = frozenset({
    "CI",
    "GITHUB_ACTIONS",
    "LANG",
    "LC_ALL",
    "PROCESSOR_ARCHITECTURE",
    "PYTHONHASHSEED",
    "RUNNER_ARCH",
    "RUNNER_OS",
    "TZ",
})
_SENSITIVE_NAME = re.compile(
    r"(?:^|_)(?:API_?KEY|AUTH|COOKIE|CREDENTIAL|PASS(?:WORD)?|PRIVATE|SECRET|TOKEN)(?:$|_)",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_git(repository_root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(repository_root), *args],
        check=False,
        capture_output=True,
    )


def repository_evidence(repository_root: Path) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    try:
        head = _run_git(repository_root, "rev-parse", "HEAD")
        status = _run_git(repository_root, "status", "--porcelain=v1", "--untracked-files=all")
    except OSError:
        head = status = None
    if head is None or status is None:
        return (
            {
                "available": False,
                "name": repository_root.name,
                "head_commit": None,
                "dirty": None,
                "diff_sha256": None,
            },
            ["repository_unavailable"],
        )
    if head.returncode != 0 or status.returncode != 0:
        return (
            {
                "available": False,
                "name": repository_root.name,
                "head_commit": None,
                "dirty": None,
                "diff_sha256": None,
            },
            ["repository_unavailable"],
        )

    diff = _run_git(repository_root, "diff", "--binary", "HEAD", "--")
    untracked = _run_git(repository_root, "ls-files", "--others", "--exclude-standard", "-z")
    if diff.returncode != 0 or untracked.returncode != 0:
        errors.append("worktree_hash_unavailable")

    digest = hashlib.sha256()
    digest.update(status.stdout)
    digest.update(diff.stdout)
    for raw_name in sorted(filter(None, untracked.stdout.split(b"\0"))):
        digest.update(raw_name)
        path = repository_root / os.fsdecode(raw_name)
        if path.is_file():
            digest.update(sha256_file(path).encode("ascii"))

    return (
        {
            "available": True,
            "name": repository_root.name,
            "head_commit": head.stdout.decode("ascii", errors="replace").strip(),
            "dirty": bool(status.stdout),
            "diff_sha256": digest.hexdigest(),
        },
        errors,
    )


def capture_allowed_environment(
    environ: Mapping[str, str] | None = None,
    allowlist: Iterable[str] = DEFAULT_ENV_ALLOWLIST,
) -> dict[str, str]:
    """Return only explicitly safe environment values.

    A sensitive-looking name is rejected even when it is accidentally placed
    in the caller's allowlist.  Secret values and arbitrary user environment
    variables therefore never enter a manifest.
    """

    source = os.environ if environ is None else environ
    result: dict[str, str] = {}
    for name in sorted(set(allowlist)):
        if _SENSITIVE_NAME.search(name):
            continue
        if name in source:
            result[name] = source[name]
    return result


def _display_python_path(repository_root: Path) -> str:
    executable = Path(sys.executable).resolve()
    try:
        return executable.relative_to(repository_root).as_posix()
    except ValueError:
        return "<external-python>"


def _is_project_python(repository_root: Path) -> bool:
    executable = Path(sys.executable).resolve()
    expected = (repository_root / ".venv").resolve()
    try:
        executable.relative_to(expected)
    except ValueError:
        return False
    return True


def environment_evidence(
    repository_root: Path,
    allowlist: Iterable[str],
) -> dict[str, Any]:
    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": {
            "implementation": platform.python_implementation(),
            "version": platform.python_version(),
            "executable": _display_python_path(repository_root),
            "project_environment": _is_project_python(repository_root),
        },
        "environment_allowlist": sorted(set(allowlist)),
        "environment": capture_allowed_environment(allowlist=allowlist),
    }


def python_blockers(environment: Mapping[str, Any]) -> list[str]:
    python = environment["python"]
    blockers: list[str] = []
    if not python["project_environment"]:
        blockers.append("project_python_unavailable")
    if sys.version_info[:2] != (3, 12) or sys.version_info[:3] < (3, 12, 12):
        blockers.append("python_3_12_12_required")
    return blockers


def input_evidence(repository_root: Path, relative_paths: Sequence[str]) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for relative in relative_paths:
        candidate = (repository_root / relative).resolve()
        try:
            normalized = candidate.relative_to(repository_root).as_posix()
        except ValueError:
            errors.append(f"input_outside_repository:{relative}")
            continue
        if not candidate.is_file():
            errors.append(f"input_missing:{normalized}")
            continue
        records.append({
            "path": normalized,
            "size": candidate.stat().st_size,
            "sha256": sha256_file(candidate),
        })
    return records, errors
