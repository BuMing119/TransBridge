# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read collection exchange files and project replacement records for native DSD output."""

from collections.abc import Iterable, Iterator
import json
from pathlib import Path
from typing import Any

from .dsd_entries import parse_dsd_entries
from .translation_entry import TranslationEntry


def _read_records(path: str | Path, format_name: str) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"无效的 {format_name} 格式：应该是一个条目数组")
    return data


def read_translation_entries(path: str | Path) -> Iterator[TranslationEntry]:
    return (TranslationEntry.from_dict(record) for record in _read_records(path, "JSON"))


def read_dsd_entries(path: str | Path) -> list[TranslationEntry]:
    return parse_dsd_entries(_read_records(path, "DSD JSON"))


def dsd_records(entries: Iterable[TranslationEntry]) -> list[dict[str, Any]]:
    records = []
    for entry in entries:
        record = entry.to_dsd_dict()
        if record:
            records.append(record)
    return records
