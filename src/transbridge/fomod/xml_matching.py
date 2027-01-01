# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD display-field grammar and cross-version identity, independent of XML position."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
import json
from pathlib import PurePosixPath
import xml.etree.ElementTree as ET

# Restrict display text to known document branches, including the short forms
# used by installers omitting one or more list containers.
_CHILDREN = {
    "fomod": {"name", "description"},
    "config": {"modulename", "installsteps", "installstep"},
    "installsteps": {"installstep"},
    "installstep": {"optionalfilegroups", "group"},
    "optionalfilegroups": {"group"},
    "group": {"plugins", "plugin"},
    "plugins": {"plugin"},
    "plugin": {"description"},
}
_LABELS = {
    "name": "名称",
    "modulename": "模组名称",
    "installstep": "安装步骤",
    "group": "选项组",
    "plugin": "选项名称",
    "description": "描述",
}


@dataclass(frozen=True, slots=True)
class DisplayField:
    path: tuple[tuple[str, int], ...]
    attribute: str | None
    text: str
    context: str
    group: tuple[int, ...]
    image: str
    files: tuple[str, ...]
    identity: str
    ambiguous: bool = False


def _relative(value: str) -> str:
    return PurePosixPath(value.strip().replace("\\", "/")).as_posix() if value.strip() else ""


def _identity(root: str, tag: str, action: tuple) -> str:
    return json.dumps([root, tag, action], ensure_ascii=False, separators=(",", ":"))


def _action(element: ET.Element, namespace: str) -> tuple:
    """Compare actual install actions. Display names, images and sibling order may change."""
    actions = []
    for files in element.findall(f"{namespace}files"):
        for tag in ("file", "folder"):
            for node in files.findall(namespace + tag):
                if node.get("source"):
                    actions.append((
                        tag,
                        _relative(node.get("source")).casefold(),
                        _relative(node.get("destination", "")).casefold(),
                    ))
    for flag in element.findall(f"{namespace}conditionFlags/{namespace}flag"):
        if flag.get("name"):
            actions.append(("flag", flag.get("name"), (flag.text or "").strip()))
    return tuple(sorted(actions))


def _image(element: ET.Element, namespace: str, inherited: str) -> str:
    for name in ("image", "moduleImage"):
        node = element.find(namespace + name)
        if node is not None and node.get("path"):
            return _relative(node.get("path"))
    return inherited


def _walk(root: ET.Element, option_counts: Counter) -> Iterator[DisplayField]:
    namespace, _, root_name = root.tag.rpartition("}")
    namespace = namespace + "}" if namespace else ""
    root_name = root_name.casefold()
    if root_name not in {"config", "fomod"}:
        return

    def visit(element, tag, path, parents, group, image, action, files):
        attribute = None
        image = _image(element, namespace, image)
        if tag in {"installstep", "group", "plugin"}:
            attribute = "name"
            title = element.get(attribute, "").strip()
            parents = (*parents, title or _LABELS[tag])
            if tag in {"group", "installstep"}:
                group = tuple(i for _, i in path)
            if tag == "plugin":
                action = _action(element, namespace)
                option_counts[action] += 1
                files = tuple(
                    _relative(item.get("source"))
                    for item in element.findall(f"{namespace}files/*")
                    if item.tag in {namespace + "file", namespace + "folder"} and item.get("source")
                )
            else:
                actions = (_action(plugin, namespace) for plugin in element.iter(namespace + "plugin"))
                action = tuple(sorted(x for x in actions if x))
        if tag in _LABELS:
            value = element.get(attribute, "") if attribute else (element.text or "").strip()
            if value.strip():
                field = "选项描述" if tag == "description" and parents else _LABELS[tag]
                # Document title and info fields are singletons by schema. All
                # option fields require install behaviour to identify their owner.
                identity = _identity(root_name, tag, action) if action or not parents else ""
                yield DisplayField(path, attribute, value, " > ".join((*parents, field)), group, image, files, identity)

        for index, child in enumerate(element):
            if not isinstance(child.tag, str) or not child.tag.startswith(namespace):
                continue
            child_name = child.tag[len(namespace) :].casefold()
            if child_name in _CHILDREN.get(tag, ()):
                yield from visit(child, child_name, (*path, (child.tag, index)), parents, group, image, action, files)

    yield from visit(root, root_name, ((root.tag, 0),), (), (), "", (), ())


def display_fields(root: ET.Element) -> Iterator[DisplayField]:
    option_counts = Counter()
    fields = list(_walk(root, option_counts))
    counts = Counter(item.identity for item in fields if item.identity)
    # A missing name or description in one of two identical options must
    # never turn the remaining field into an apparently unique match.
    for action, count in option_counts.items():
        if action and count > 1:
            for tag in ("plugin", "description"):
                identity = _identity("config", tag, action)
                counts[identity] = max(counts[identity], count)
    for field in fields:
        yield replace(field, ambiguous=True) if counts[field.identity] > 1 else field


def by_identity(fields: tuple[DisplayField, ...]) -> dict[str, list[DisplayField]]:
    index = defaultdict(list)
    for item in fields:
        if item.identity:
            index[item.identity].append(item)
    return dict(index)
