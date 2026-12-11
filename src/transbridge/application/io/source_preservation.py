# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read unchanged output values from the captured source for fidelity checks."""

from __future__ import annotations

from .contracts import FormatId, WriteRequest
from .xml_template import TranslationXmlTemplate


def source_entry_texts(request: WriteRequest) -> dict[str, tuple[str, str]]:
    """Index protected output values once, without reopening the mutable source."""
    snapshot = request.source_snapshot
    if snapshot is None or snapshot.content is None:
        raise ValueError("preserving source content requires a captured source snapshot")
    if request.format_id in {FormatId.XML_EET, FormatId.XML_XT}:
        return TranslationXmlTemplate(snapshot.content, request.format_id).source_texts()
    raise ValueError("source preservation is not supported by this exchange format")
