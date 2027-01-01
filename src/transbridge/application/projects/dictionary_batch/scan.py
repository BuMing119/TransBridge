# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Discover inputs in the user's selection order and suggest plugin bindings without writing."""

import logging
from pathlib import Path

from transbridge.application.tasks.controls import CancellationToken

from ..source_input_candidates import collect_input_files
from .formats import PLUGIN_SUFFIXES
from .models import ScanResult
from .pairing import suggest_pair

_logger = logging.getLogger(__name__)
_STRINGS = {".strings", ".dlstrings", ".ilstrings"}


def _expand(
    paths: tuple[Path, ...], issues: list[str], cancellation: CancellationToken, *, originals: bool
) -> tuple[Path, ...]:
    selected: dict[Path, None] = {}
    for path in dict.fromkeys(paths):
        cancellation.raise_if_cancelled()
        path = path.absolute()
        try:
            directory = path.is_dir()
        except OSError:
            _logger.exception("无法访问 %s", path)
            issues.append(f"无法访问“{path.name}”，请检查文件位置和读取权限。")
            continue
        if directory and not originals and path.name.casefold() == "strings":
            selected[path] = None
            continue
        if directory:
            scan = collect_input_files(directory=path, checkpoint=cancellation.raise_if_cancelled)
            if scan.errors:
                _logger.warning("扫描文件夹失败 %s", scan.errors)
                issues.append(f"“{path.name}”中有 {len(scan.errors)} 处无法读取，请检查文件夹权限。")
            candidates = map(Path, scan.paths)
        else:
            candidates = (path,)
        for candidate in candidates:
            cancellation.raise_if_cancelled()
            suffix = candidate.suffix.casefold()
            if originals and suffix not in PLUGIN_SUFFIXES:
                if not directory:
                    issues.append(f"{candidate.name} 不是原文插件，请选择 ESP、ESM 或 ESL 文件。")
                continue
            if originals and not directory:
                try:
                    if not candidate.is_file():
                        issues.append(f"找不到原文插件 {candidate}，请重新选择。")
                        continue
                except OSError:
                    _logger.exception("无法读取原文插件 %s", candidate)
                    issues.append(f"无法访问“{candidate.name}”，请检查文件位置和读取权限。")
                    continue
            selected[candidate.parent if suffix in _STRINGS else candidate] = None
    return tuple(selected)


def scan_inputs(
    plugins: tuple[Path, ...],
    translations: tuple[Path, ...],
    *,
    cancellation: CancellationToken,
    fixed_inputs: tuple[Path, ...] = (),
) -> ScanResult:
    """A broken translation remains visible alongside the other rows for diagnosis."""
    issues: list[str] = []
    originals = _expand(plugins, issues, cancellation, originals=True)
    inputs = _expand(translations, issues, cancellation, originals=False)
    pairs = []
    # Already listed inputs and explicitly chosen Strings folders each represent one row.
    for path in dict.fromkeys((*fixed_inputs, *inputs)):
        cancellation.raise_if_cancelled()
        pairs.append(suggest_pair(path, originals, cancellation=cancellation))
    cancellation.raise_if_cancelled()
    return ScanResult(originals, tuple(pairs), tuple(issues))
