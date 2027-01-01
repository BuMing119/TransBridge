# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve the files referenced by installer XML against the actual distribution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import stat
import xml.etree.ElementTree as ET

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity
from transbridge.application.fomod import StageExecutionError
from transbridge.fileops import FilterAction, FilterDecision, FilterRules, classify_files
from transbridge.fomod.xml_fidelity import find_fomod_xml_files, parse_fomod_xml

_REQUIRED_SUFFIXES = {".esp", ".esm", ".esl", ".strings", ".dlstrings", ".ilstrings"}
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tga", ".dds"}


@dataclass(frozen=True, slots=True)
class OutputPlan:
    decisions: tuple[FilterDecision, ...]
    references: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]

    def preview(self, sizes: Mapping[str, int]) -> tuple[dict, ...]:
        return tuple({**item.to_dict(), "size": sizes[item.path]} for item in self.decisions)


def source_inventory(root: Path) -> dict[str, int]:
    """Take a fresh path and size inventory without reading file payloads."""
    inventory = {}
    for path in root.rglob("*"):
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            inventory[path.relative_to(root).as_posix()] = info.st_size
        elif not stat.S_ISDIR(info.st_mode):
            raise StageExecutionError("FOMOD_FILTER_INVALID_SOURCE", f"不支持的资源类型 {path.name}")
    return dict(sorted(inventory.items()))


def prepare_output_preview(root: Path, rules: FilterRules, scope: str) -> tuple[dict, ...]:
    inventory = source_inventory(root)
    return plan_output(root, inventory, rules, scope, preview_only=True).preview(inventory)


def read_output_preview(path: str | Path) -> tuple[dict, ...]:
    """Read the exact decision rows consumed by BuildStage."""
    return tuple(json.loads(Path(path).read_text(encoding="utf-8"))["decisions"])


def plan_output(
    root: Path,
    inventory: Mapping[str, int],
    rules: FilterRules,
    scope: str,
    *,
    preview_only: bool = False,
    xml_outputs: tuple[str, ...] = (),
) -> OutputPlan:
    scope = rules.scope if scope == "all" else scope
    available = {name.casefold(): name for name in inventory}
    if len(available) != len(inventory):
        raise StageExecutionError("FOMOD_OUTPUT_AMBIGUOUS", "输出文件存在仅大小写不同的重名路径。")
    images: set[str] = set()
    sources: set[tuple[str, str]] = set()
    metadata: set[str] = set()
    diagnostics: list[Diagnostic] = []

    def problem(code: str, message: str) -> None:
        if not preview_only:
            raise StageExecutionError(code, message)
        diagnostics.append(Diagnostic(code, f"打包前需处理：{message}", DiagnosticSeverity.WARNING))

    if scope != "plugins":
        documents = find_fomod_xml_files(root)
        if xml_outputs and len(xml_outputs) != len(documents):
            raise StageExecutionError("FOMOD_XML_SOURCE_CHANGED", "安装界面文件数量已变化，请重新分析。")
        for index, path in enumerate(documents):
            metadata.add(path.relative_to(root).as_posix())
            actual = _read_references(path, available, images, sources)
            if xml_outputs and actual != xml_outputs[index]:
                raise StageExecutionError("FOMOD_XML_SOURCE_CHANGED", f"安装界面文件 {path.name} 在校验后发生变化。")
    decisions = classify_files(inventory, rules, references=images, scope=scope)
    kept = {item.path.casefold() for item in decisions if item.action is FilterAction.KEEP}
    if not kept or (scope == "xml" and not metadata):
        problem("FOMOD_OUTPUT_EMPTY", "没有可打包的文件，请调整打包内容。")
    for name in sorted(images | metadata):
        if name.casefold() not in available:
            problem("FOMOD_OUTPUT_MISSING_UI", f"找不到安装界面图片 {name}")
        elif name.casefold() not in kept:
            problem("FOMOD_OUTPUT_MISSING_UI", f"请在打包时保留安装界面需要的文件 {name}")
    if scope != "xml":
        for name in inventory:
            if PurePosixPath(name).suffix.casefold() in _REQUIRED_SUFFIXES and name.casefold() not in kept:
                if scope == "plugins" and not name.casefold().endswith((".esp", ".esm", ".esl")):
                    # The plugin-only scope intentionally omits unrelated strings.
                    continue
                problem("FOMOD_OUTPUT_MISSING_PLUGIN", f"请在打包时保留插件及其语言文件 {name}")
    missing = _missing_sources(kept, sources)
    invalid = set(_missing_sources(set(available), set(missing))) if scope != "xml" and missing else set()
    dependencies = []
    for kind, source in missing:
        if scope != "xml" and kind == "file" and PurePosixPath(source).suffix.casefold() in _REQUIRED_SUFFIXES:
            problem("FOMOD_OUTPUT_MISSING_PLUGIN", f"安装选项缺少插件或语言文件 {source}")
        elif (kind, source) in invalid:
            problem("FOMOD_OUTPUT_MISSING_SOURCE", f"原版安装包内未找到 {source}")
        else:
            dependencies.append(source)
    if dependencies:
        diagnostics.append(
            Diagnostic(
                "FOMOD_OUTPUT_REQUIRES_ORIGINAL",
                f"请先安装原 MOD。汉化包未包含 {dependencies[0]} 等 {len(dependencies)} 项内容。",
                DiagnosticSeverity.WARNING,
                details=(("sources", tuple(dependencies)),),
            )
        )
    return OutputPlan(decisions, tuple(sorted(images)), tuple(diagnostics))


def _read_references(path: Path, available: dict[str, str], images: set[str], sources: set[tuple[str, str]]) -> str:
    snapshot = parse_fomod_xml(path.read_bytes())
    document = ET.fromstring(snapshot.raw[len(snapshot.bom) :].decode(snapshot.encoding))
    namespace = document.tag.rpartition("}")[0]
    for element in document.iter():
        element_namespace, _, tag = element.tag.rpartition("}")
        if element_namespace != namespace:
            # Preserve extension-owned images without treating their tags as installation instructions.
            for value in element.attrib.values():
                image = value.replace("\\", "/").casefold()
                if PurePosixPath(image).suffix in _IMAGE_SUFFIXES and image in available:
                    images.add(available[image])
            continue
        tag = tag.casefold()
        if tag in {"file", "folder"} and "source" in element.attrib:
            sources.add((tag, _relative(element.get("source", ""))))
        if tag not in {"image", "moduleimage"}:
            continue
        value = element.get("path") or element.text
        if not value or not value.strip():
            continue
        relative = _relative(value)
        if PurePosixPath(relative).suffix.casefold() not in _IMAGE_SUFFIXES:
            raise StageExecutionError("FOMOD_OUTPUT_INVALID_IMAGE", f"安装界面图片路径无效 {relative}")
        match = available.get(relative.casefold()) or available.get(f"fomod/{relative.casefold()}")
        images.add(match or relative)
    return snapshot.source_hash


def _relative(value: str) -> str:
    path = PurePosixPath(value.strip().replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or ":" in path.as_posix():
        raise StageExecutionError("FOMOD_OUTPUT_INVALID_REFERENCE", f"无效的安装包内引用 {value}")
    return path.as_posix()


def _missing_sources(kept: set[str], sources: set[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    if not sources:
        return ()
    directories = (
        {parent.as_posix() for name in kept for parent in PurePosixPath(name).parents}
        if any(kind == "folder" for kind, _ in sources)
        else set()
    )
    return tuple(
        (kind, source)
        for kind, source in sorted(sources)
        if source.casefold() not in (directories if kind == "folder" else kept)
    )
