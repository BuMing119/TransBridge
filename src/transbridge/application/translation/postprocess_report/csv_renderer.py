# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from ..postprocess_snapshot import ReportSnapshot
from ..review_report import review_label
from .artifacts import report_artifact
from .contract import ReportRenderResult
from .spreadsheet import spreadsheet_value


class CsvReportRenderer:
    name = "csv"

    def render(self, snapshot: ReportSnapshot, *, base_dir: Path | None = None) -> ReportRenderResult:
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow((
            "schema",
            "run_id",
            "outcome",
            "namespace",
            "local_key",
            "stage",
            "accepted",
            "before",
            "candidate",
            "result_status",
            "confidence",
            "needs_arbitration",
            "verdict",
            "refined_translation",
            "changes",
            "note",
            "issues",
            "original",
            "review_status",
            "review_label",
            "review_reason",
            "detected_issues",
            "review_before_text",
        ))
        for candidate in snapshot.candidates:
            key = candidate.entry_key.to_dict()
            details = dict(candidate.report_details)
            writer.writerow(
                tuple(
                    spreadsheet_value(value)
                    for value in (
                        snapshot.schema,
                        snapshot.run_id,
                        snapshot.outcome.value,
                        key.get("namespace", ""),
                        key.get("local_key", ""),
                        candidate.stage,
                        "1" if candidate.accepted else "0",
                        candidate.before_text,
                        candidate.text,
                        details.get("result_status", ""),
                        details.get("confidence", ""),
                        "1" if details.get("needs_arbitration") else "0",
                        details.get("verdict", ""),
                        details.get("refined_translation", ""),
                        _csv_json(details.get("changes", ())),
                        details.get("note", ""),
                        _csv_json(details.get("issues", ())),
                        candidate.original,
                        details.get("review_status", ""),
                        review_label(details),
                        details.get("review_reason", ""),
                        _csv_json(details.get("detected_issues", ())),
                        details.get("review_before_text", candidate.before_text),
                    )
                )
            )
        content = stream.getvalue().encode("utf-8")
        return report_artifact(snapshot, content, renderer=self.name, suffix="csv", base_dir=base_dir)


def _csv_json(value: object) -> str:
    if value in (None, "", (), [], {}):
        return ""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
