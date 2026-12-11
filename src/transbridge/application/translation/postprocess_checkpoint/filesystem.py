# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading

from transbridge.filesystem_paths import native_path

from .checkpoint import PostProcessCheckpoint


class FilesystemPostProcessCheckpointPort:
    """Atomic same-directory checkpoint storage; legacy unversioned files rejected."""

    def __init__(self, root: str | Path) -> None:
        self._root = native_path(root)
        self._lock = threading.Lock()

    def load(self, run_id: str) -> PostProcessCheckpoint | None:
        target = self._path(run_id)
        if not target.exists():
            return None
        try:
            value = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("post-process checkpoint is corrupt") from exc
        checkpoint = PostProcessCheckpoint.from_dict(value)
        if checkpoint.run_id != run_id:
            raise ValueError("post-process checkpoint run_id mismatch")
        return checkpoint

    def save(self, checkpoint: PostProcessCheckpoint) -> None:
        with self._lock:
            self._root.mkdir(parents=True, exist_ok=True)
            current = self.load(checkpoint.run_id)
            if current is not None and checkpoint.revision <= current.revision:
                raise ValueError("post-process checkpoint revision did not advance")
            target = self._path(checkpoint.run_id)
            payload = json.dumps(
                checkpoint.to_dict(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            # Do not extend the durable filename beyond Windows' legacy path limit.
            descriptor, name = tempfile.mkstemp(prefix=".post-", suffix=".tmp", dir=target.parent)
            temporary = Path(name)
            try:
                with os.fdopen(descriptor, "wb", closefd=True) as stream:
                    descriptor = -1
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                PostProcessCheckpoint.from_dict(json.loads(temporary.read_text(encoding="utf-8")))
                os.replace(temporary, target)
                _fsync_directory(self._root)
            finally:
                if descriptor >= 0:
                    os.close(descriptor)
                temporary.unlink(missing_ok=True)

    def _path(self, run_id: str) -> Path:
        digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()
        return native_path(self._root / f"postprocess-{digest}.json")


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
