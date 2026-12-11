# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""On-disk source and merged snapshots for legacy terminology retrieval."""

from __future__ import annotations

from datetime import datetime
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .term_formats import TermEntry, term_entries_from_data, term_entry_to_canonical_dict

logger = logging.getLogger(__name__)

CACHE_FILES = {
    "paratranz": "paratranz_terms.json",
    "json": "json_terms.json",
    "csv": "csv_terms.json",
    "excel": "excel_terms.json",
    "merged": "merged_terms.json",
}


class TermSourceCache:
    def __init__(self, esp_path: str, *, create: bool = True):
        from transbridge.paratranz.config_manager import LLMConfig

        stem = os.path.splitext(os.path.basename(esp_path))[0]
        self.directory = Path(LLMConfig.get_ai_translator_dir(stem)) / "cache"
        if create:
            self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, source: str) -> Path:
        return self.directory / CACHE_FILES.get(source, f"{source}_terms.json")

    def read(self, source: str) -> list[TermEntry] | None:
        """Return None for a missing or unreadable cache, preserving a cached empty result."""
        try:
            with self._path(source).open(encoding="utf-8") as stream:
                data = json.load(stream)
            return term_entries_from_data(data.get("entries", []), source=None)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            logger.warning("加载 %s 术语缓存失败: %s", source, exc)
            return None

    def write(self, source: str, entries: list[TermEntry], *, sources: list[str] | None = None) -> None:
        payload = {"cached_at": datetime.now().isoformat(), "count": len(entries)}
        if sources is not None:
            payload["sources"] = sources
        payload["entries"] = [term_entry_to_canonical_dict(entry) for entry in entries]
        target = self._path(source)
        temporary = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False
            ) as stream:
                temporary = Path(stream.name)
                json.dump(payload, stream, ensure_ascii=False, indent=2)
            temporary.replace(target)
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("保存 %s 术语缓存失败: %s", source, exc)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
