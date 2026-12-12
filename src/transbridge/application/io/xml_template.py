# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Locate and update translation fields in captured EET and xTranslator XML."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from transbridge.application.contracts import Diagnostic
from transbridge.parser.eet_parser import eet_node_local_key
from transbridge.parser.translation_xml_names import eet_record_nodes, tag_namespace, xt_string_nodes
from transbridge.writer.translation_xml import serialize_translation_xml

from .contracts import FormatId, SourceSnapshot
from .identity import EntryKey, SourceNamespace
from .stage_policy import StageOperation, StagePolicyPort


class TranslationXmlTemplate:
    def __init__(self, content: bytes, format_id: FormatId) -> None:
        self.root = ET.fromstring(content)
        ns = tag_namespace(self.root)
        if format_id is FormatId.XML_EET:
            self.nodes = _eet_nodes(self.root)
            self.original_tag, self.translation_tag, self.status_tag = f"{ns}ORIGINAL", f"{ns}TRADUIT", f"{ns}STATUS"
        elif format_id is FormatId.XML_XT:
            self.nodes = _xt_nodes(self.root)
            self.original_tag, self.translation_tag, self.status_tag = f"{ns}Source", f"{ns}Dest", None
        else:
            raise ValueError("source preservation is not supported by this exchange format")

    def source_texts(self) -> dict[str, tuple[str, str]]:
        return {
            key: (matches[0].findtext(self.original_tag, "") or "", matches[0].findtext(self.translation_tag, "") or "")
            for key, matches in self.nodes.items()
            if len(matches) == 1
        }

    def apply(
        self, entries: tuple[object, ...], expected_namespace: SourceNamespace, stage_policy: StagePolicyPort
    ) -> tuple[Diagnostic, ...]:
        diagnostics: list[Diagnostic] = []
        seen: set[str] = set()
        for index, entry in enumerate(entries):
            entry_key = getattr(entry, "entry_key", None)
            if not isinstance(entry_key, EntryKey) or entry_key.namespace != expected_namespace:
                diagnostics.append(
                    Diagnostic(
                        "SOURCE_IDENTITY_CONFLICT",
                        "The write entry belongs to a different source snapshot.",
                        details=(("record_index", index), ("entry_key", str(entry_key))),
                    )
                )
                continue
            locator = entry_key.local_key
            candidates = self.nodes.get(locator, ())
            if locator in seen or len(candidates) != 1:
                diagnostics.append(
                    Diagnostic(
                        "SOURCE_LOCATOR_CONFLICT",
                        "The write entry cannot be uniquely located in the source snapshot.",
                        details=(("record_index", index), ("locator", locator), ("matches", len(candidates))),
                    )
                )
                continue
            seen.add(locator)
            translation = getattr(entry, "translation", "")
            if not isinstance(translation, str):
                diagnostics.append(
                    Diagnostic(
                        "ENTRY_TRANSLATION_INVALID",
                        "The write entry translation must be a string.",
                        details=(("record_index", index), ("locator", locator)),
                    )
                )
                continue
            node = candidates[0]
            decision = stage_policy.evaluate(entry.stage, translation, StageOperation.PUBLISH, original=entry.original)
            if decision.blocks_publish:
                diagnostics.append(decision.diagnostic or Diagnostic("STAGE_PUBLISH_BLOCKED", "Invalid entry stage."))
                continue
            if decision.preserve_source:
                continue
            target = node.find(self.translation_tag)
            if target is None:
                diagnostics.append(
                    Diagnostic(
                        "SOURCE_TRANSLATION_NODE_MISSING",
                        "The source locator has no writable translation node.",
                        details=(("record_index", index), ("locator", locator)),
                    )
                )
                continue
            target.text = translation
            if self.status_tag is not None:
                status = node.find(self.status_tag)
                if status is not None:
                    status.text = "99" if translation else "0"
        return tuple(diagnostics)

    def write_to(self, target: Path, snapshot: SourceSnapshot) -> None:
        rendered = serialize_translation_xml(self.root, encoding=snapshot.encoding or "utf-8", bom=snapshot.bom)
        target.write_bytes(rendered)


def _eet_nodes(root: ET.Element) -> dict[str, list[ET.Element]]:
    nodes: dict[str, list[ET.Element]] = defaultdict(list)
    for node in eet_record_nodes(root):
        nodes[eet_node_local_key(node)].append(node)
    return nodes


def xt_locator(list_id: int | None, edid: str, rec: str, index: int) -> str:
    return json.dumps(["xt", list_id, edid, rec, index], ensure_ascii=False, separators=(",", ":"))


def _xt_nodes(root: ET.Element) -> dict[str, list[ET.Element]]:
    nodes: dict[str, list[ET.Element]] = defaultdict(list)
    ns = tag_namespace(root)
    for node in xt_string_nodes(root):
        list_id = _optional_int(node.attrib.get("List"))
        rec_node = node.find(f"{ns}REC")
        index = (_optional_int(rec_node.attrib.get("id")) or 0) + 1 if rec_node is not None else 1
        locator = xt_locator(
            list_id,
            (node.findtext(f"{ns}EDID", "") or "").strip(),
            (node.findtext(f"{ns}REC", "") or "").strip(),
            index,
        )
        nodes[locator].append(node)
    return nodes


def _optional_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        return int(value)
    except ValueError:
        return None
