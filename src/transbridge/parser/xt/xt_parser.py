# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
# parser/xt_parser.py
from collections.abc import Callable, Iterator
import csv
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from transbridge.parser.translation_xml_names import tag_namespace, xt_string_nodes


@dataclass(frozen=True)
class XT_Entry:
    """对应 <Content><String>...</String> 的一条记录。"""

    list_id: int | None
    edid: str
    rec: str
    source: str
    dest: str
    index: int = 1

    @staticmethod
    def _to_int(value: str | None) -> int | None:
        if value is None:
            return None
        value = value.strip()
        if value == "":
            return None
        try:
            return int(value)
        except ValueError:
            return None


def _read_params(root: ET.Element) -> dict[str, str]:
    ns = tag_namespace(root)
    params = root.find(f"{ns}Params")
    if params is None:
        return {}
    return {child.tag.removeprefix(ns): (child.text or "").strip() for child in params if tag_namespace(child) == ns}


def _parse_entry(node: ET.Element) -> XT_Entry:
    """只清理定位字段，原文和译文的首尾空白属于正文。"""
    ns = tag_namespace(node)
    rec = node.find(f"{ns}REC")
    rec_id = XT_Entry._to_int(rec.get("id")) if rec is not None else None
    return XT_Entry(
        list_id=XT_Entry._to_int(node.get("List")),
        edid=node.findtext(f"{ns}EDID", "").strip(),
        rec=(rec.text or "").strip() if rec is not None else "",
        source=node.findtext(f"{ns}Source", ""),
        dest=node.findtext(f"{ns}Dest", ""),
        index=(rec_id or 0) + 1,  # XT 的 REC id 从 0 开始，内部索引从 1 开始。
    )


class XT_XmlParser:
    """
    解析固定结构的 XML：

    <SSTXMLRessources>
      <Params>...</Params>
      <Content>
        <String List="0">
          <EDID>...</EDID>
          <REC>...</REC>
          <Source>...</Source>
          <Dest>...</Dest>
        </String>
        ...
      </Content>
    </SSTXMLRessources>
    """

    def __init__(self, params: dict[str, str], entries: list[XT_Entry]):
        self.params = params
        self.entries = entries
        self._index_by_edid: dict[str, list[XT_Entry]] = {}
        for e in entries:
            self._index_by_edid.setdefault(e.edid, []).append(e)

    # ---------- 工厂方法 ----------
    @classmethod
    def from_file(cls, xml_path: str) -> "XT_XmlParser":
        """
        解析 XML 并保存 tree 供 writer 使用。
        """
        path = Path(xml_path)
        return cls.from_tree(ET.parse(path), xml_path=path)

    @classmethod
    def from_tree(cls, tree: ET.ElementTree, *, xml_path: Path) -> "XT_XmlParser":
        """从已解析的 XML 树提取参数和词条，并保留原树和来源路径。"""
        root = tree.getroot()

        entries = [_parse_entry(node) for node in xt_string_nodes(root)]
        parser = cls(params=_read_params(root), entries=entries)
        parser._xml_path = xml_path
        parser._tree = tree
        return parser

    # ---------- 解析 Params ----------
    @staticmethod
    def _parse_params(xml_path: str) -> dict[str, str]:
        return _read_params(ET.parse(xml_path).getroot())

    # ---------- 流式迭代 Content/String ----------
    @staticmethod
    def _iter_entries(xml_path: str) -> Iterator[XT_Entry]:
        """
        流式解析所有 <String> 节点，避免一次性加载全部节点树。
        """
        context = ET.iterparse(xml_path, events=("start", "end"))
        _, root = next(context)
        ns = tag_namespace(root)
        content_tag, string_tag = f"{ns}Content", f"{ns}String"
        parents = [root.tag]
        for event, elem in context:
            if event == "start":
                parents.append(elem.tag)
                continue
            parents.pop()
            if elem.tag != string_tag or not parents or parents[-1] != content_tag:
                continue

            yield _parse_entry(elem)

            # 清理已处理节点，降低内存占用
            elem.clear()

    # ---------- 查询 ----------
    def get_by_edid(self, edid: str) -> list[XT_Entry]:
        """按 EDID 精确匹配（可能有重复 EDID，因此返回 list）。"""
        return list(self._index_by_edid.get(edid, []))

    def find(self, predicate: Callable[[XT_Entry], bool]) -> list[XT_Entry]:
        """按自定义条件过滤。"""
        return [e for e in self.entries if predicate(e)]

    def iter(self) -> Iterator[XT_Entry]:
        """迭代所有条目。"""
        return iter(self.entries)

    # ---------- 导出 ----------
    def to_json(self, ensure_ascii: bool = False, indent: int = 2) -> str:
        data = {
            "params": self.params,
            "entries": [asdict(e) for e in self.entries],
        }
        return json.dumps(data, ensure_ascii=ensure_ascii, indent=indent)

    def to_json_file(self, path: str, ensure_ascii: bool = False, indent: int = 2) -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.to_json(ensure_ascii=ensure_ascii, indent=indent))

    def to_csv_file(self, path: str) -> None:
        fieldnames = ["list_id", "edid", "rec", "source", "dest", "index"]
        with open(path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for e in self.entries:
                writer.writerow(asdict(e))
