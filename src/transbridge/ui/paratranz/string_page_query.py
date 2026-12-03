# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read a valid strings page when the remote result set changes size."""

from transbridge.application.tasks import CancellationToken
from transbridge.paratranz.api.paratranz_strings_api import ParatranzStringsAPI

from ._strings_common import extract_strings_page


def read_strings_page(api: ParatranzStringsAPI, project_id: int, query: dict, cancellation: CancellationToken) -> dict:
    page = query["page"]
    while True:
        cancellation.raise_if_cancelled()
        payload = api.list_strings(
            project_id,
            page=page,
            page_size=query["page_size"],
            file=query["file_id"],
            stage=query["stage"],
            cancellation=cancellation,
        )
        rows, total_pages, total_rows = extract_strings_page(payload)
        if not isinstance(payload, dict):
            return {"results": rows, "page": page}
        page_count = payload.get("pageCount")
        if not rows and (total_rows == 0 or (type(page_count) is int and page_count == 0)):
            return {**payload, "page": 1, "pageCount": 1}
        actual = payload.get("page")
        if type(actual) is int and actual > 0 and (total_pages is None or actual <= total_pages):
            return payload
        if total_pages is None or page <= total_pages:
            return {**payload, "page": page}
        # A concurrent deletion can shrink the last page again. Every retry moves strictly backwards.
        page = total_pages
