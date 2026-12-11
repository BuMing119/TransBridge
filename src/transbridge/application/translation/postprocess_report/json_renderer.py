# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from ..postprocess_snapshot import ReportSnapshot
from .artifacts import report_artifact
from .contract import ReportRenderResult


class JsonReportRenderer:
    name = "json"

    def render(self, snapshot: ReportSnapshot, *, base_dir: Path | None = None) -> ReportRenderResult:
        content = json.dumps(
            snapshot.to_dict(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return report_artifact(snapshot, content, renderer=self.name, suffix="json", base_dir=base_dir)
