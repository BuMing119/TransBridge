# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Find translation records in the root element's XML namespace."""

import xml.etree.ElementTree as ET


def tag_namespace(element: ET.Element) -> str:
    """Return ElementTree's '{uri}' qualifier, or '' for unqualified tags."""
    namespace, separator, _ = element.tag.rpartition("}")
    return namespace + separator


def xt_string_nodes(root: ET.Element) -> list[ET.Element]:
    ns = tag_namespace(root)
    return root.findall(f".//{ns}Content/{ns}String")


def eet_record_nodes(root: ET.Element) -> list[ET.Element]:
    return root.findall(f".//{tag_namespace(root)}ESP")
