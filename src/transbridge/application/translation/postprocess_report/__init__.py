# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Canonical report renderers for ReportSnapshot.

UI, Excel and durable history all consume the same ReportSnapshot; a renderer
is a pure projection. Renderer failures never roll back already-committed
business: :func:`render_report` returns a typed partial/failed result carrying
a REPORT_RENDER_FAILED diagnostic instead of raising.
Renderers receive only the snapshot — prompts, credentials and model messages
never enter report content.
"""

from .contract import ReportRendererPort, ReportRenderOutcome, ReportRenderResult
from .csv_renderer import CsvReportRenderer
from .excel_renderer import ExcelReportRenderer
from .json_renderer import JsonReportRenderer
from .render import default_report_renderers, render_report, render_report_bundle

__all__ = [
    "ReportRenderResult",
    "ReportRendererPort",
    "ReportRenderOutcome",
    "JsonReportRenderer",
    "CsvReportRenderer",
    "ExcelReportRenderer",
    "default_report_renderers",
    "render_report_bundle",
    "render_report",
]
