# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""XML decoding shared by translation adapters and translation imports."""

import xml.etree.ElementTree as ET


class UnknownXmlEncodingError(ET.ParseError):
    """Keep the encoding failure identifiable in type-only parse diagnostics."""


def parse_xml_root(content: bytes) -> ET.Element:
    # Limit LookupError handling to decoding, not subsequent record lookups.
    try:
        return ET.fromstring(content)
    except LookupError as exc:
        raise UnknownXmlEncodingError("XML 声明中的编码无法识别。") from exc
