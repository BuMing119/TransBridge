# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from collections import Counter, defaultdict
import logging
from pathlib import Path
import xml.etree.ElementTree as ET

from transbridge.application.io.stage_policy import (
    DEFAULT_STAGE_POLICY,
    Stage,
    StageOperation,
)
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.eet_parser import EET_XmlParser, eet_node_local_key
from transbridge.parser.translation_xml_names import eet_record_nodes, tag_namespace


class EETWriter:
    """
    根据 TranslationEntryCollection 更新 EET XML 内容。
    """

    def __init__(self, parser: EET_XmlParser):
        self.parser = parser
        self.tree: ET.ElementTree = parser._tree
        self.root: ET.Element = self.tree.getroot()

    def apply_collection(self, collection: TranslationEntryCollection) -> int:
        """
        更新翻译文本（<TRADUIT>）与状态（<STATUS>）。

        Phase 1：按完整 entry.id 精确查找（需要 EDID/ID/INDEX/GRUP/CHAMP）。
        Phase 2：按 (original, grup:champ) 回退匹配。

        返回成功更新的条数。
        """
        # --- 预构建 Phase 2 回退索引：(original, type_field_base) → entry ---
        fallback_index: dict[tuple[str, str], TranslationEntry] = {}
        by_id: dict[str, list[TranslationEntry]] = defaultdict(list)
        for entry in collection:
            by_id[entry.id].append(entry)
            if entry.requires_original_match:
                continue
            if not entry.translation:
                continue
            ctx_base = entry.context.split("|")[0] if entry.context else ""
            fb_key = (entry.original, ctx_base)
            if fb_key not in fallback_index:
                fallback_index[fb_key] = entry

        updated = 0

        ns = tag_namespace(self.root)
        nodes = eet_record_nodes(self.root)
        node_counts = Counter(_node_identity(esp) for esp in nodes)
        for esp in nodes:
            # Phase 1：精确 id 匹配
            full_id, original = _node_identity(esp)
            candidates = by_id.get(full_id, ())
            if any(item.requires_original_match for item in candidates):
                matches = [item for item in candidates if item.original == original]
                if len(matches) != 1 or node_counts[(full_id, original)] != 1:
                    logging.getLogger(__name__).warning(
                        "SOURCE_ORIGINAL_MATCH_REQUIRED: EET 词条 %s 无法由原文唯一定位，已跳过。", full_id
                    )
                    continue
                entry = matches[0]
            else:
                entry = collection.get(full_id)
            if entry is None:
                # Phase 2：(original, type_field) 回退
                type_field = f"{esp.findtext(ns + 'GRUP', '').strip()}:{esp.findtext(ns + 'CHAMP', '').strip()}"
                entry = fallback_index.get((original, type_field))

            if entry is None:
                continue

            decision = DEFAULT_STAGE_POLICY.evaluate(
                entry.stage,
                entry.translation,
                StageOperation.PUBLISH,
                original=entry.original,
            )
            if decision.blocks_publish or decision.publish_text is None:
                code = decision.code or "STAGE_PUBLISH_BLOCKED"
                raise ValueError(f"{code}: EET write is blocked by stage policy")
            if decision.preserve_source:
                continue

            translated_stages = {
                Stage.TRANSLATED,
                Stage.QUESTIONABLE,
                Stage.CHECKED,
                Stage.REVIEWED,
                Stage.LOCKED,
            }
            status = "99" if decision.stage in translated_stages and bool(entry.translation) else "0"
            trad_node = esp.find(f"{ns}TRADUIT")
            if trad_node is None:
                continue
            trad_node.text = decision.publish_text

            status_node = esp.find(f"{ns}STATUS")
            if status_node is not None:
                status_node.text = status

            updated += 1

        return updated

    def write(self, path: str | Path):
        """
        保存更新后的 XML。
        """
        self.tree.write(path, encoding="utf-8", xml_declaration=True)


def _node_identity(node: ET.Element) -> tuple[str, str]:
    return eet_node_local_key(node), node.findtext(f"{tag_namespace(node)}ORIGINAL", "") or ""
