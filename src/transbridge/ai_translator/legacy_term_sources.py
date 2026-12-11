# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read optional legacy sources for a translation task's prioritized term list."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Literal

from .term_formats import TermEntry, load_terms_csv, load_terms_excel, load_terms_json, term_entry_from_mapping

if TYPE_CHECKING:
    from transbridge.paratranz.config_manager import LLMConfig


def load_paratranz_terms(client, project_id: int | None) -> list[TermEntry]:
    if not client or not project_id:
        return []
    results = []
    page = 1
    while True:
        data = client.list_terms(project_id, page=page, page_size=100)
        items = []
        if isinstance(data, dict):
            items = next(
                (data[key] for key in ("results", "terms", "items", "data") if isinstance(data.get(key), list)),
                [],
            )
        if not items:
            break
        for item in items:
            if isinstance(item, dict):
                entry = term_entry_from_mapping(item, source="paratranz")
                if entry is not None:
                    results.append(entry)
        if len(items) < 100:
            break
        page += 1
    return results


def load_local_terms(config: LLMConfig, source: Literal["json", "csv", "excel"]) -> list[TermEntry]:
    if source == "excel":
        path = config.local_excel_path
    elif source == "json":
        path = config.local_json_path
    else:
        path = getattr(config, "local_csv_path", "")
    if not path or not os.path.exists(path):
        return []
    if source == "excel":
        return load_terms_excel(
            path,
            source=source,
            original_column=config.excel_original_col,
            translation_column=config.excel_translation_col,
        )
    loader = load_terms_csv if source == "csv" else load_terms_json
    return loader(path, source=source)
