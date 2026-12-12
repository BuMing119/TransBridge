# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Serialize translation XML without normalizing character references on reparse."""

import xml.etree.ElementTree as ET

_UTF16_XML_NAMES = {"utf-16-le": "UTF-16LE", "utf-16-be": "UTF-16BE"}


def reference_carriage_returns(serialized_xml: str) -> str:
    """XML parsers normalize literal CR and CRLF to LF, but leave referenced CR intact."""
    return serialized_xml.replace("\r", "&#13;")


def serialize_xml_fragment(element: ET.Element) -> str:
    # Escape XML first so literal text such as "&#13;" stays distinct from a CR.
    return reference_carriage_returns(ET.tostring(element, encoding="unicode"))


def serialize_translation_xml(root: ET.Element, *, encoding: str = "utf-8", bom: bytes = b"") -> bytes:
    declared = encoding
    if encoding in _UTF16_XML_NAMES:
        # Expat rejects the Python codec names in XML declarations.
        declared = "UTF-16" if bom else _UTF16_XML_NAMES[encoding]
    header = f"<?xml version='1.0' encoding='{declared}'?>\n"
    rendered = (header + serialize_xml_fragment(root)).encode(encoding, errors="xmlcharrefreplace")
    return bom + rendered if bom and not rendered.startswith(bom) else rendered
