# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Suggest a plugin among user-provided paths without opening any embedded path."""

from __future__ import annotations

from collections.abc import Iterable
import json
import logging
from pathlib import Path, PureWindowsPath
import re
import xml.etree.ElementTree as ET

from transbridge.application.io.catalog import FormatCatalog
from transbridge.application.io.contracts import FormatId, ProbeRequest, ProbeStatus, SourceDescriptor
from transbridge.application.io.xml_parsing import parse_xml_root
from transbridge.application.tasks.controls import CancellationToken
from transbridge.config.text_encoding import TEXT_LANGUAGES
from transbridge.parser.eet_binary_codec import EetDocument
from transbridge.parser.translation_xml_names import tag_namespace
from transbridge.parser.xt.sst_codec import SstDocument

from .formats import PLUGIN_SUFFIXES, TRANSLATION_LABELS
from .models import BatchPair

_logger = logging.getLogger(__name__)
_LANGUAGES = {language for language, _ in TEXT_LANGUAGES}
_EET_SUFFIX = re.compile(r"(?: \(\d+\))?(?:_[a-f0-9]{8}){1,2}$|_partial_\d{8}$", re.IGNORECASE)
_VOICE_PATH = re.compile(r"\bsound[\\/]voice[\\/]([^\\/\r\n]+\.es[mpl])[\\/]", re.IGNORECASE)


def suggest_pair(
    translation: Path, plugins: tuple[Path, ...], *, cancellation: CancellationToken | None = None
) -> BatchPair:
    """Resolve unambiguous hints only. Record matching still runs at import time."""
    token = cancellation or CancellationToken()
    token.raise_if_cancelled()
    label = "未知格式"
    try:
        if translation.is_dir():
            return BatchPair(translation, None, "Strings 文件夹", "请选择对应的原文插件。", issue="missing")
        format_id, content = _probe(translation)
        token.raise_if_cancelled()
        if format_id not in TRANSLATION_LABELS:
            return BatchPair(translation, None, label, "无法识别文件格式。", blocked=True, issue="unsupported")
        label = TRANSLATION_LABELS[format_id]
        if format_id == FormatId.BINARY_EET:
            document = EetDocument.from_bytes(content)
            if document.type_dt == 2:
                return BatchPair(
                    translation,
                    None,
                    "EET BDD",
                    "这是 BDD 词典。请选择单个插件的 EET 译文文件。",
                    blocked=True,
                    issue="unsupported",
                )
            label = "EET Classique"
            hints = _voice_plugins((record.comment for record in document.records), token)
        else:
            hints = _plugin_hints(format_id, content, token)
        token.raise_if_cancelled()
        return _match(translation, plugins, format_id, label, hints)
    except (OSError, ValueError, ET.ParseError, RecursionError):
        _logger.exception("无法识别译文 %s", translation.name)
        return BatchPair(
            translation,
            None,
            label,
            "无法读取译文。请检查文件是否完整，或重新选择文件。",
            blocked=True,
            issue="unreadable",
        )


def _probe(path: Path) -> tuple[FormatId | None, bytes]:
    # Plugins need only a signature and filename. Avoid loading large masters here.
    source = SourceDescriptor(str(path), path.name)
    catalog = FormatCatalog()
    with path.open("rb") as stream:
        prefix = stream.read(65536)
        probe = catalog.resolve(ProbeRequest(source, prefix))
        if probe.candidates == (FormatId.PLUGIN_SSE,):
            return FormatId.PLUGIN_SSE, prefix
        content = prefix + stream.read()
    if len(content) != len(prefix) and (
        probe.status != ProbeStatus.EXACT or probe.candidates[0] in (FormatId.JSON_DSD, FormatId.JSON_PARATRANZ)
    ):
        probe = catalog.resolve(ProbeRequest(source, content))
    return (probe.candidates[0] if probe.status == ProbeStatus.EXACT else None), content


def _voice_plugins(comments: Iterable[str], token: CancellationToken) -> set[str]:
    names = set()
    for comment in comments:
        token.raise_if_cancelled()
        names.update(match[1].casefold() for match in _VOICE_PATH.finditer(comment))
        if len(names) > 1:
            break
    return names


def _plugin_hints(format_id: FormatId, content: bytes, token: CancellationToken) -> set[str]:
    if format_id in (FormatId.XML_XT, FormatId.XML_EET):
        root = parse_xml_root(content)
        ns = tag_namespace(root)
        if format_id == FormatId.XML_EET:
            comments = (node.findtext(f"{ns}COMMENTAIRE", "") for node in root.iterfind(f"{ns}ESP"))
            return _voice_plugins(comments, token)
        names = (
            PureWindowsPath((field.text or "").strip())
            for params in root.iterfind(f"{ns}Params")
            for field in params
            if field.tag in {f"{ns}Addon", f"{ns}Filename"}
        )
        return {name.name for name in names if name.suffix.casefold() in PLUGIN_SUFFIXES}
    if format_id in (FormatId.SST_SSU8, FormatId.SST_SSU9):
        # SSU9 stores the current plugin after its dependencies. SSU8 has no table.
        masters = SstDocument.from_bytes(content).masters
        current = PureWindowsPath(masters[-1].strip()).name if masters else ""
        return {current} if current else set()
    if format_id == FormatId.JSON_DSD:
        names = set()
        for row in json.loads(content.decode("utf-8-sig")):
            token.raise_if_cancelled()
            form = row.get("form_id")
            if isinstance(form, str) and "|" in form:
                owner = form.rsplit("|", 1)[1].strip().casefold()
                if PureWindowsPath(owner).suffix in PLUGIN_SUFFIXES:
                    names.add(owner)
        return names
    return set()


def _filename_hints(path: Path, format_id: FormatId) -> set[str]:
    if format_id == FormatId.PLUGIN_SSE:
        return {path.name.casefold()}
    # Also retain the literal stem in case a plugin name ends with a date or hex digits.
    stem = path.stem.casefold()
    names = {stem}
    if format_id in (FormatId.XML_EET, FormatId.BINARY_EET):
        names.add(_EET_SUFFIX.sub("", stem))
    parts = stem.rsplit("_", 2)
    if len(parts) == 3 and parts[1] in _LANGUAGES and parts[2] in _LANGUAGES:
        names.add(parts[0])
    return names


def _match(translation: Path, plugins: tuple[Path, ...], format_id: FormatId, label: str, hints: set[str]) -> BatchPair:
    if len({hint.casefold() for hint in hints}) > 1:
        names = {hint.casefold() for hint in hints}
        return BatchPair(
            translation,
            None,
            label,
            "译文中提到了多个插件，请选择原文插件。",
            candidates=tuple(path for path in plugins if path.name.casefold() in names),
            issue="ambiguous",
        )
    names = _filename_hints(translation, format_id)
    candidates = {path for path in plugins if path.suffix.casefold() in PLUGIN_SUFFIXES}
    by_name = {
        path
        for path in candidates
        if path.name.casefold() in names or (format_id != FormatId.PLUGIN_SSE and path.stem.casefold() in names)
    }
    suggested_name = min(hints, default="")
    target = suggested_name.casefold()
    if target:
        if PureWindowsPath(target).suffix in PLUGIN_SUFFIXES:
            matches = {path for path in candidates if path.name.casefold() == target}
        else:
            matches = {path for path in candidates if path.stem.casefold() == target}
        if by_name and not by_name.intersection(matches):
            return BatchPair(
                translation,
                None,
                label,
                "文件名和译文中提到的插件不同，请确认原文插件。",
                candidates=tuple(sorted(matches | by_name)),
                issue="conflict",
            )
    else:
        matches = by_name
    if not matches:
        name = f"“{suggested_name}”" if suggested_name else ""
        return BatchPair(
            translation,
            None,
            label,
            f"找不到原文插件{name}，请选择插件文件。",
            suggested_name=suggested_name,
            issue="missing",
        )
    if len(matches) > 1:
        return BatchPair(
            translation,
            None,
            label,
            "找到多个匹配的插件，请选择一个。",
            candidates=tuple(sorted(matches)),
            issue="ambiguous",
        )
    plugin = matches.pop()
    if translation.samefile(plugin):
        return BatchPair(translation, None, label, "原文与译文不能是同一文件，请另选原文插件。", issue="conflict")
    return BatchPair(translation, plugin, label, "按译文内的插件信息配对" if hints else "按文件名配对")
