# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One-to-one FOMOD plugin pairing, without using translated strings as keys."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
import json
import logging
from pathlib import Path
import xml.etree.ElementTree as ET

from transbridge.application.io.xml_parsing import parse_xml_root
from transbridge.parser.plugin.dialogue_order_binary import binary_records

_SUFFIXES = {".esp", ".esm", ".esl"}
_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PluginPair:
    relative_path: str
    new: Path
    old: Path | None = None
    old_original: Path | None = None
    alternatives: tuple[str, ...] = ()
    reason: str = ""


def _plugins(root: Path | None) -> tuple[Path, ...]:
    if root is None:
        return ()
    files = (path for path in root.rglob("*") if path.suffix.casefold() in _SUFFIXES and path.is_file())
    return tuple(sorted(files, key=lambda path: path.as_posix().casefold()))


def _metadata(root: Path, name: str) -> ET.Element | None:
    for path in (root / "fomod" / name, root / name):
        if path.is_file():
            return parse_xml_root(path.read_bytes())
    return None


def _version(root: Path) -> str:
    info = _metadata(root, "info.xml")
    if info is not None:
        for node in info:
            if node.tag.rsplit("}", 1)[-1].casefold() == "version":
                return (node.text or "").strip() or node.get("MachineVersion", "").strip()
    return ""


def historical_versions_match(old_root: Path | None, old_original_root: Path | None) -> bool:
    """Absence of version metadata leaves record-level alignment to the caller."""
    if old_root is None or old_original_root is None:
        return False
    try:
        translated, original = _version(old_root), _version(old_original_root)
    except (OSError, ET.ParseError, ValueError):
        _logger.warning("旧版元数据不可读，无法确认译包与原包版本。", exc_info=True)
        return False
    return not translated or not original or translated == original


def _install_hints(root: Path) -> dict[str, set[tuple]]:
    try:
        config = _metadata(root, "ModuleConfig.xml")
    except (OSError, ET.ParseError, ValueError):
        _logger.warning("安装选项不可读，不能用于区分同名插件。", exc_info=True)
        return {}
    hints = defaultdict(set)
    if config is None:
        return hints
    for option in config.iterfind(".//{*}plugin"):
        flags = tuple(sorted((flag.get("name", ""), flag.text or "") for flag in option.iterfind(".//{*}flag")))
        for file in option.iterfind(".//{*}file"):
            source = file.get("source", "").replace("\\", "/").casefold()
            destination = file.get("destination", "").replace("\\", "/").casefold()
            if flags or destination:
                hints[source].add((flags, destination))
    return hints


def _record_keys(path: Path) -> frozenset[tuple[str, str]]:
    # Read the existing compact record index. No locale or Strings lookup is involved.
    identities = {}
    try:
        for _ in binary_records(path.read_bytes(), identities=identities):
            pass
    except (OSError, ValueError) as exc:
        _logger.warning("无法读取插件记录索引 %s，跳过推断配对。%s", path, exc)
        return frozenset()
    return frozenset((form, kind) for form, kind in identities.items() if kind and kind != "TES4")


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix().casefold()


def _match(
    targets: tuple[Path, ...],
    sources: tuple[Path, ...],
    target_root: Path,
    source_root: Path,
    records: Callable,
    check: Callable[[], None],
) -> tuple[dict[Path, Path], dict[Path, tuple[Path, ...]]]:
    """Reserve exact paths before considering moves, never use iteration order to break ties."""
    by_path = {_relative(path, source_root): path for path in sources}
    pairs = {p: by_path[key] for p in targets if (key := _relative(p, target_root)) in by_path}
    unpaired = [path for path in targets if path not in pairs]
    if not unpaired:
        return pairs, {}
    reserved = set(pairs.values())
    by_name = defaultdict(list)
    by_records = defaultdict(list)
    for path in sources:
        if path not in reserved:
            by_name[path.name.casefold()].append(path)
    proposed = defaultdict(list)
    alternatives = {}
    hints = cache(_install_hints)
    for path in unpaired:
        check()
        named = by_name.get(path.name.casefold(), ())
        if not named:
            continue
        compatible = tuple(candidate for candidate in named if not records(candidate).isdisjoint(records(path)))
        if len(compatible) > 1:
            context = hints(target_root).get(_relative(path, target_root))
            if context:
                same_option = tuple(
                    c for c in compatible if hints(source_root).get(_relative(c, source_root)) == context
                )
                compatible = same_option or compatible
        if len(compatible) == 1:
            proposed[compatible[0]].append(path)
        else:
            alternatives[path] = compatible or tuple(named)
    for source, matching in proposed.items():
        if len(matching) == 1:
            pairs[matching[0]] = source
        else:
            for path in matching:
                alternatives[path] = (source,)
    # Renames are suggestions only, even when the record sets coincide.
    unmatched = [path for path in unpaired if path not in pairs and path not in alternatives]
    if unmatched:
        for path in sources:
            check()
            if path not in reserved and path not in proposed and (keys := records(path)):
                by_records[keys].append(path)
        if by_records:
            for path in unmatched:
                check()
                if candidates := by_records.get(records(path)):
                    alternatives[path] = tuple(candidates)
    taken = set(pairs.values())
    return pairs, {p: tuple(path for path in paths if path not in taken) for p, paths in alternatives.items()}


def pair_plugins(
    new_root: Path,
    old_root: Path | None,
    old_original_root: Path | None,
    *,
    check: Callable[[], None] = lambda: None,
) -> tuple[PluginPair, ...]:
    new, old, original = map(_plugins, (new_root, old_root, old_original_root))
    records = cache(_record_keys)
    versions_match = historical_versions_match(old_root, old_original_root)
    originals = {}
    if old and original and versions_match:
        originals, _ = _match(old, original, old_root, old_original_root, records, check)
    elif original and not old:
        originals, _ = _match(new, original, new_root, old_original_root, records, check)
    matches, alternatives = _match(new, old, new_root, old_root, records, check) if old else ({}, {})
    result = []
    for target in new:
        check()
        previous = matches.get(target)
        candidates = tuple(path.relative_to(old_root).as_posix() for path in alternatives.get(target, ()))
        baseline = originals.get(previous if old else target)
        reason = ""
        if candidates:
            reason = "旧插件改名、重名或记录不一致，请核对配对。"
        elif previous and original:
            if not versions_match:
                reason = "旧译包与原包版本不一致或无法核对。"
            elif baseline is None or not records(previous) or records(baseline) != records(previous):
                reason = "旧原包与译包记录无法一一对应。"
                baseline = None
        result.append(
            PluginPair(target.relative_to(new_root).as_posix(), target, previous, baseline, candidates, reason)
        )
    return tuple(result)


def read_plugin_pairs(
    plan_path: Path,
    new_root: Path,
    old_root: Path | None,
    old_original_root: Path | None,
    *,
    expected: str | None = None,
) -> tuple[PluginPair, ...]:
    """Consume only verified, existing paths from this run's extracted roots."""
    content = Path(plan_path).read_text(encoding="utf-8")
    if expected is not None and content != expected:
        raise ValueError("插件配对清单已变化，请重新分析。")

    def checked(path: str, root: Path | None) -> Path:
        plugin = Path(path)
        if (
            not root
            or plugin.suffix.casefold() not in _SUFFIXES
            or not plugin.is_file()
            or not plugin.resolve().is_relative_to(root.resolve())
        ):
            raise ValueError(f"插件配对来源不存在或越界：{plugin}")
        return plugin

    pairs = []
    seen = set()
    for item in json.loads(content):
        new = checked(item["new"], new_root)
        relative = new.relative_to(new_root).as_posix()
        if relative != item["relative_path"] or relative.casefold() in seen:
            raise ValueError("插件路径重复或与配对清单不一致。")
        seen.add(relative.casefold())
        old = checked(item["old"], old_root) if item["old"] else None
        original = checked(item["old_original"], old_original_root) if item["old_original"] else None
        alternatives = tuple(item["alternatives"])
        for path in alternatives:
            if not old_root or Path(path).is_absolute():
                raise ValueError("旧译插件候选路径无效。")
            checked(str(old_root / path), old_root)
        pairs.append(PluginPair(relative, new, old, original, alternatives, item["reason"]))
    return tuple(pairs)
