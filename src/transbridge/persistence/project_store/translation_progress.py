# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Saved project progress, counted in the same read transaction as its active variant."""

from collections import Counter
import sqlite3

from transbridge.application.workbench_statistics import StatisticsSummary
from transbridge.persistence.v2.ids import VariantId

from .entry_codec import DEFAULT_STATE_JOIN, VISIBLE_STATE


def read_translation_progress(connection: sqlite3.Connection, variant: VariantId) -> StatisticsSummary:
    stages = connection.execute(
        f"""
        SELECT COALESCE(vs.stage, ds.stage, 0), COUNT(*)
        FROM project_source ps JOIN source_entry e ON e.source_id = ps.source_id
        LEFT JOIN entry_state vs ON vs.entry_id = e.id AND vs.variant_id = ?
        {DEFAULT_STATE_JOIN}
        WHERE {VISIBLE_STATE}
        GROUP BY 1
        """,
        (variant.value,),
    )
    return StatisticsSummary.from_stage_counts(Counter(dict(stages)))
