# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Static metadata, legal document lookup, and environment summary for AboutDialog."""

from __future__ import annotations

from importlib import metadata
from pathlib import Path
import platform
import sys
from typing import Literal

APP_NAME = "TransBridge"
APP_TAGLINE = "面向 Bethesda 插件与多格式本地化文件的桌面翻译工作台"
REPOSITORY_URL = "https://github.com/BuMing119/TransBridge"
ISSUES_URL = f"{REPOSITORY_URL}/issues"
RELEASES_URL = f"{REPOSITORY_URL}/releases"

CAPABILITY_SUMMARY = (
    "整合本地翻译工程、翻译版本与历史还原点、AI 批量翻译与校对、项目术语库与译名方案、"
    "词典与历史检索、智能助手、ParaTranz 团队协作同步以及 FOMOD 安装包翻译。"
)
FORMAT_SUMMARY = (
    "ESP / ESM / ESL 插件 · EET / EET XML · xTranslator XML / SST (SSU8 / SSU9) · "
    "DSD JSON · ParaTranz JSON · Skyrim Strings · FOMOD ModuleConfig"
)
ATTRIBUTION_SUMMARY = "原作者：BuMing119 及项目贡献者（历史插件与 XML 解析代码含 Vloup 贡献）。"
LICENSE_SUMMARY = (
    "依据 GNU GPL v3 (GPL-3.0-only) 开源发布；历史 Apache-2.0 部分、Tabler Icons "
    "及 PyQt6 / Qt 等第三方组件各自保留原有许可与声明（详见 NOTICE 与 LICENSE）。"
)

_FALLBACK_NOTICE = "\n".join((
    "TransBridge",
    "Copyright (c) 2026 BuMing119 and contributors",
    f"Original project: {REPOSITORY_URL}",
    "",
    "TransBridge is distributed under the GNU General Public License, version 3 (GPL-3.0-only).",
    "Historical contributions include plugin and XML parsing code by Vloup.",
    "Windows distributions use PyQt6 under GPLv3 and Qt under LGPLv3.",
))


def build_diagnostic_summary(
    version: str,
    *,
    frozen: bool | None = None,
    qt_version: str | None = None,
    pyqt_version: str | None = None,
) -> str:
    """Return a concise environment summary suitable for issue reports."""

    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    runtime_mode = "安装版 (Frozen)" if is_frozen else "源码运行"
    lines = [
        f"TransBridge: v{version}",
        f"运行方式: {runtime_mode}",
        f"Python: {platform.python_version()} ({platform.machine() or 'unknown'})",
        f"操作系统: {platform.platform()}",
    ]
    if qt_version:
        lines.append(f"Qt: {qt_version}")
    if pyqt_version:
        lines.append(f"PyQt6: {pyqt_version}")
    return "\n".join(lines)


def resolve_legal_document_path(kind: Literal["notice", "license"]) -> Path | None:
    """Locate NOTICE or LICENSE across source tree, PyInstaller, and installed layouts."""

    names = ("NOTICE", "NOTICE.txt") if kind == "notice" else ("LICENSE", "LICENSE.txt")
    if getattr(sys, "frozen", False):
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root and (candidate := _find_legal_document(Path(bundle_root), names)) is not None:
            return candidate
        return _find_legal_document(Path(sys.executable).resolve().parent, names)

    source_dir = Path(__file__).resolve().parents[3]
    if source_dir.name == "src":
        return _find_legal_document(source_dir.parent, names)
    return _find_wheel_legal_document(names)


def _find_legal_document(root: Path, names: tuple[str, ...]) -> Path | None:
    for filename in names:
        candidate = root / filename
        if candidate.is_file():
            return candidate
    return None


def _find_wheel_legal_document(names: tuple[str, ...]) -> Path | None:
    try:
        files = metadata.files(APP_NAME) or ()
    except metadata.PackageNotFoundError:
        return None

    entries = {
        entry.parts[1:]: entry
        for entry in files
        if entry.parts and entry.parts[0].startswith("transbridge-") and entry.parts[0].endswith(".dist-info")
    }
    for directory in (("licenses",), ()):
        for filename in names:
            entry = entries.get((*directory, filename))
            if entry is not None:
                candidate = entry.locate()
                if isinstance(candidate, Path) and candidate.is_file():
                    return candidate
    return None


def read_legal_document(kind: Literal["notice", "license"]) -> str:
    """Read NOTICE or LICENSE text with a safe fallback summary."""

    path = resolve_legal_document_path(kind)
    if path is not None:
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    if kind == "notice":
        return _FALLBACK_NOTICE
    return (
        "GNU General Public License v3.0 (GPL-3.0-only)\n\n"
        "当前环境中未找到本地 LICENSE 文件，请前往项目仓库查看完整协议文本：\n"
        f"{REPOSITORY_URL}/blob/main/LICENSE"
    )


__all__ = [
    "APP_NAME",
    "APP_TAGLINE",
    "ATTRIBUTION_SUMMARY",
    "CAPABILITY_SUMMARY",
    "FORMAT_SUMMARY",
    "ISSUES_URL",
    "LICENSE_SUMMARY",
    "RELEASES_URL",
    "REPOSITORY_URL",
    "build_diagnostic_summary",
    "read_legal_document",
    "resolve_legal_document_path",
]
