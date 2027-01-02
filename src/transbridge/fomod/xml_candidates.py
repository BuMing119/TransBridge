# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Connect installer identities, translation evidence and validated XML writeback."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
import json
from pathlib import Path, PurePosixPath

from transbridge.application.fomod.review import ReviewRow, ReviewSession
from transbridge.fomod.stages.cancellation import raise_if_cancelled
from transbridge.fomod.xml_fidelity import (
    FomodXmlError,
    XmlFidelityReport,
    XmlTextCandidate,
    apply_xml_candidates,
    find_fomod_xml_files,
    parse_fomod_xml,
)
from transbridge.fomod.xml_matching import DisplayField, by_identity
from transbridge.fomod.xml_translation import XmlTranslator, valid_translation


def _evidence(
    row: ReviewRow,
    field: DisplayField,
    old: dict[str, list[DisplayField]],
    baseline: dict[str, list[DisplayField]],
) -> ReviewRow:
    translations = old.get(field.identity, [])
    originals = baseline.get(field.identity, [])
    if not translations:
        if originals and not originals[0].ambiguous and originals[0].text != row.original and not field.ambiguous:
            return replace(row, source="changed", reason="与旧版原文不同", previous_original=originals[0].text)
        return row
    if field.ambiguous or translations[0].ambiguous or (originals and originals[0].ambiguous):
        return replace(
            row,
            source="conflict",
            reason="多个安装项使用相同文件和标志，请核对选项",
            candidates=tuple(dict.fromkeys(item.text for item in translations)),
        )
    previous = translations[0].text
    if not originals:
        if previous == row.original:
            return row
        return replace(row, source="inferred", reason="缺少可核对的旧版原文", candidates=(previous,))
    if originals[0].text != row.original:
        return replace(
            row,
            source="changed",
            reason="与旧版原文不同",
            previous_original=originals[0].text,
            candidates=(previous,) if previous != originals[0].text else (),
        )
    if previous == row.original:
        return row
    if not valid_translation(row.original, previous):
        return replace(row, source="conflict", reason="旧译中的文件名或格式标记不同", candidates=(previous,))
    return replace(row, source="old", translation=previous)


def _read_history(root: Path | None, relative: Path, review: ReviewSession) -> dict[str, list[DisplayField]]:
    if root is None:
        return {}
    files = [p for p in find_fomod_xml_files(root) if p.name.casefold() == relative.name.casefold()]
    if not files:
        return {}
    path = root / relative
    if not path.is_file():
        if len(files) != 1:
            review.notices.append(f"{relative} 有多个历史文件，已跳过旧译")
            return {}
        path = files[0]
    try:
        snapshot = parse_fomod_xml(path.read_bytes())
    except (OSError, FomodXmlError) as exc:
        review.notices.append(f"{relative} 历史文件无法读取，已跳过（{type(exc).__name__}）")
        return {}
    return by_identity(snapshot.fields)


def _preview(root: Path, relative: Path, name: str, review: ReviewSession) -> str:
    local = PurePosixPath(name)
    if not name or local.is_absolute() or ":" in name or ".." in local.parts:
        return ""
    if local.suffix.casefold() not in {".png", ".jpg", ".jpeg", ".bmp", ".gif"}:
        return ""
    for path in (root / local, root / relative.parent / local):
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            continue
        key = path.relative_to(root).as_posix()
        try:
            if path.stat().st_size <= 4 * 1024 * 1024:
                review.image(key, path.read_bytes())
        except OSError as exc:
            review.notices.append(f"无法读取预览图 {key}（{type(exc).__name__}）")
        return key
    return ""


def prepare_xml(
    new_root: Path,
    old_root: Path | None,
    original_root: Path | None,
    *,
    review: ReviewSession,
    llm,
    target_locale: str,
    cancellation: object | None,
    structured_output: bool = False,
    max_output_tokens: int = 0,
) -> tuple[XmlFidelityReport, ...]:
    from transbridge.fomod.plugin_pairing import historical_versions_match

    documents = []
    preview = {}
    translator = None
    if llm and not review.options.analyze_only:
        translator = XmlTranslator(
            llm, target_locale, cancellation, structured_output=structured_output, max_output_tokens=max_output_tokens
        )
    if old_root and original_root and not historical_versions_match(old_root, original_root):
        original_root = None
        review.notices.append("旧译包与旧原包版本不同，安装界面旧译需要确认")
    for path in find_fomod_xml_files(new_root):
        raise_if_cancelled(cancellation)
        relative = path.relative_to(new_root)
        snapshot = parse_fomod_xml(path.read_bytes())
        old = _read_history(old_root, relative, review)
        baseline = _read_history(original_root, relative, review)
        rows = []
        groups = defaultdict(list)
        for field, value in zip(snapshot.fields, snapshot.values, strict=True):
            raise_if_cancelled(cancellation)
            image_key = (relative.parent, field.image)
            if image_key not in preview:
                preview[image_key] = _preview(new_root, relative, field.image, review)
            row = ReviewRow(
                key=json.dumps(["xml", relative.as_posix(), value.locator.serialize()], ensure_ascii=False),
                kind="xml",
                path=relative.as_posix(),
                original=field.text,
                context=field.context,
                image=preview[image_key],
                reference="\n".join(field.files),
                identity="" if field.ambiguous else field.identity,
            )
            if snapshot.lexical_diagnostics:
                row = replace(row, source="skipped", reason="为保留原始 XML 特殊结构，已跳过该文档")
            else:
                row = review.resolve(_evidence(row, field, old, baseline))
                groups[field.group].append(row)
            rows.append(row)

        updates = translator.translate(list(groups.values()), review.can_translate) if translator else {}
        patches = []
        for value, row in zip(snapshot.values, rows, strict=True):
            row = updates.get(row.key, row)
            if not row.needs_review and row.translation and row.translation != value.text:
                if not valid_translation(value.text, row.translation):
                    raise FomodXmlError("FOMOD_XML_TRANSLATION_INVALID", f"{row.context} 译文中的文件名或格式标记不同")
                patches.append(XmlTextCandidate(value.locator, value.text, row.translation, row.source))
            review.add(row)
        documents.append((path, snapshot, tuple(patches)))
    should_write = not (review.options.analyze_only or review.needs_review)
    return tuple(
        apply_xml_candidates(path, snapshot, patches if should_write else (), cancellation=cancellation)
        for path, snapshot, patches in documents
    )
