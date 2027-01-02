# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exclusive, readable log group names under the desktop data directory."""

from datetime import datetime
from pathlib import Path
import re

from .protection import check_directory

CATEGORIES = ("application", "translation", "project", "paratranz", "export")


def _component(value: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "_", value).strip(" ._")


def create_directory(root: Path, category: str, name: str, operation: str, run_id: str) -> Path:
    if category not in CATEGORIES:
        raise ValueError("Unexpected log category")
    parent = root / category
    root.mkdir(exist_ok=True, parents=True)
    check_directory(root, parent, create=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    readable = "_".join(filter(None, (_component(name), _component(operation)[:16])))
    short = _component(run_id)[:8].rstrip(" ._") or "run"
    budget = max(0, 208 - len(str(parent)) - len(timestamp) - len(short))
    base = "_".join(filter(None, (timestamp, readable[:budget].rstrip(" ._"), short)))
    for index in range(10000):
        suffix = f"_{index}" if index else ""
        directory = parent / f"{base}{suffix}"
        try:
            directory.mkdir()
        except FileExistsError:
            continue
        return directory
    raise FileExistsError("Log group name collision limit reached")
