# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Iterable
import hashlib
from pathlib import Path

from .cancellation import raise_if_cancelled


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def directory_manifest_fingerprint(
    root: Path, *, files: Iterable[str] | None = None, cancellation: object | None = None
) -> str:
    if files is None:
        files = (item.relative_to(root).as_posix() for item in root.rglob("*") if item.is_file())
    digest = hashlib.sha256()
    for relative in sorted(files):
        raise_if_cancelled(cancellation)
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hash_file(root / relative).encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()
