# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Public workbench facts shared by desktop clients. Keep credentials and full paths out of status."""

from pathlib import PureWindowsPath

from transbridge.application.workbench_filters import FilterState
from transbridge.application.workbench_statistics import ScopeStatistics
from transbridge.converter.translation_entry import STAGE_LABELS


def workbench_state(app, filters) -> dict:
    """Call on the workbench thread with the filters admitted for this request."""
    slot = app.active_slot
    return {
        "active_collection": slot.content_name(app.active_key) if slot else None,
        "esp_file": PureWindowsPath(slot.esp_path).name if slot and slot.esp_path else None,
        "eet_file": PureWindowsPath(slot.eet_path).name if slot and slot.eet_path else None,
        "xt_file": PureWindowsPath(slot.xt_path).name if slot and slot.xt_path else None,
        "project": app.project_name,
        "variant": app.active_variant,
        "filters": FilterState.from_mapping(filters).to_mapping(),
        "collection_count": len(app.slots),
        "has_active_collection": slot is not None and slot.collection is not None,
        "paratranz_configured": app.config.credential_configured,
    }


def collection_summary(key, slot, active_key) -> dict:
    return {
        "key": key,
        "label": slot.label,
        "esp_name": PureWindowsPath(slot.esp_path).name if slot.esp_path else None,
        "entry_count": len(slot.collection) if slot.collection is not None else 0,
        "is_active": key == active_key,
    }


def statistics_summary(statistics: ScopeStatistics) -> dict:
    summary = statistics.summary
    return {
        "total": summary.total,
        "translated": summary.completed,
        "untranslated": summary.untranslated,
        "needs_review": summary.needs_review,
        "hidden": summary.hidden,
        "translation_rate": summary.translation_rate,
        "stage_distribution": {
            STAGE_LABELS.get(stage, f"unknown({stage})"): count for stage, count in statistics.stages.most_common()
        },
        "category_distribution": dict(statistics.categories.most_common()),
        "label_distribution": dict(statistics.labels),
    }
